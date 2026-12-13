"""A work product of a session pinned to a host pool, validated as the platform
validates any: the runner's root, as it boots, and hosts of the tenant's
pools, each the host's own agent against the API in process. The checks
run on a host of the session's pool, in an instance made for the run alone
under an id of its own, never in the session's workspace and never on the
platform's VMs. Its results stream is read back through the exec relay and
hashed, the gate confirms the success it shows, and the instance goes with
its files and its records once the run ends, whatever ended it. A host of
another pool of the tenant, or of another tenant, is handed nothing.

The first case runs over Postgres and needs a migrated database (`make
migrate`); the others run over the memory storage."""

import asyncio
import sys
from collections.abc import AsyncIterator, Awaitable
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
from api_support import seed_request
from host_support import Pace, Stack, directory_host, postgres, stack, started_host
from runner_support import TOOLS, assistant

from acme.apps.host.agent import HostAgent
from acme.apps.host.ceilings import Ceilings
from acme.client.types.hosts import IsolationMode
from acme.infra.agent_workspaces import AgentWorkspace
from acme.infra.agent_workspaces import IsolationMode as ProviderMode
from acme.infra.agent_workspaces.host import AgentWorkspaceHostImpl
from acme.infra.secrets.local import SecretsLocalImpl
from acme.infra.transports.broker import BrokerNullImpl
from acme.infra.transports.local import DEFAULT_PATH, TransportLocalImpl
from acme.integrations.identity.absent import IdentityProviderAbsentImpl
from acme.integrations.impl.configured import IntegrationsOverImpl
from acme.integrations.model_providers.registry import scripted_model_providers
from acme.om import platform_root
from acme.om.agent_workspaces.impl.reader import RepositoryReaderGitImpl
from acme.om.agents.types.request import Start
from acme.om.agents.types.result import Claim, Result
from acme.om.base import new_id
from acme.om.evidence.collector import digest
from acme.om.evidence.impl.ports import WorkProductMemoryImpl
from acme.om.evidence.rules import policy_key
from acme.om.evidence.types.contract import CheckDeclaration
from acme.om.evidence.types.policy import ValidationPolicy
from acme.om.evidence.types.record import RunOutcome, RunPurpose
from acme.om.evidence.types.validation import WorkProduct
from acme.om.placement.kinds import PlacementWorkKind
from acme.om.placement.types.work import WorkspaceOperation, WorkspacePayload
from acme.om.platform_root import PlatformPorts, ProductKinds
from acme.om.storage.root import StorageInterface
from acme.om.work.types.work_item import WorkStatus
from acme.services.api.seed import seed_platform
from acme.workers.agent_session_runner.container import RunnerContainer
from acme.workers.agent_session_runner.settings import AgentSessionRunnerSettings

from contracts.agent_project_storage import in_agent_project
from contracts.checks_repository import UNIT, OnDisk, Repository
from contracts.evidence_storage import make_policy

KIND = assistant()
"""The session's kind: its workspace is a directory on a host, as the
pool's hosts make one."""
SETTINGS = AgentSessionRunnerSettings.model_validate(
    {"_env_file": None, "environment": "test", "runner_id": "runner-validation"}
)
SILENT = CheckDeclaration(
    name="unit",
    version="1",
    command=("python3", "-c", "pass", "{version}", "{out}"),
    kind="suite",
    schema_version=1,
)
"""A check that runs and writes no results stream."""
LONG_BYTES = 16 * 1024 * 1024
"""Twice what a relayed read once carried, and well within a run's bound."""
LONG = CheckDeclaration(
    name="unit",
    version="1",
    command=(
        "python3",
        "-c",
        f"import sys; open(sys.argv[2], 'w').write('r' * {LONG_BYTES})",
        "{version}",
        "{out}",
    ),
    kind="suite",
    schema_version=1,
)
"""A check whose results stream is longer than one relayed result once
carried, and well within the run's bound; it holds no record."""


class ReadBack(TransportLocalImpl):
    """A host's local transport that finds this interpreter first, as the
    checks' runner needs, and keeps where it read each file back."""

    def __init__(self, where: Path) -> None:
        super().__init__(
            where / "records",
            SecretsLocalImpl(None),
            BrokerNullImpl(),
            search_path=f"{Path(sys.executable).parent}:{DEFAULT_PATH}",
        )
        self.records = where / "records"
        self.read: list[tuple[str, bytes]] = []

    async def read_file(
        self, workspace: AgentWorkspace, path: str, max_bytes: int, offset: int = 0
    ) -> bytes:
        data = await super().read_file(workspace, path, max_bytes, offset)
        self.read.append((workspace.location, data))
        return data


@dataclass
class Hosted:
    """The host of the session's pool, its provider, its transport, and
    where it makes each workspace."""

    agent: HostAgent
    provider: AgentWorkspaceHostImpl
    transport: ReadBack
    root: Path
    claimed: list[UUID] = field(default_factory=list)


async def pool_host(api: Stack, pool_id: UUID, where: Path) -> Hosted:
    """A host of the pool that makes a directory per workspace under its
    root, as `directory_host` does, through a transport that keeps what it
    read back."""
    root = where / "workspaces"
    provider = AgentWorkspaceHostImpl(root)
    transport = ReadBack(where)
    agent = await started_host(
        api,
        pool_id,
        replace(api.settings(where / "home", None), name="host-a"),
        Ceilings(
            agent_projects=None,
            min_isolation=IsolationMode.directory,
            egress=None,
            readable=(str(root),),
        ),
        IsolationMode.directory,
        {ProviderMode.HOST: transport},
        {ProviderMode.HOST: provider},
    )
    return Hosted(agent=agent, provider=provider, transport=transport, root=root)


async def pumped[T](call: Awaitable[T], hosts: dict[HostAgent, list[UUID]]) -> T:
    """What `call` answers, or raises, while every host claims and runs what
    it is handed, as each does beside the runner; and then what is left on
    their lanes, such as a purge the run's end asked for. Each host's
    claimed items are kept under it."""

    async def turn() -> bool:
        took = False
        for host, claimed in hosts.items():
            handled = await host.claim_once()
            if handled is not None:
                claimed.append(handled.item.id)
                took = True
        return took

    running = asyncio.ensure_future(call)
    pace = Pace()
    while not running.done():
        await pace.after(await turn())
    for host in hosts:
        await host.idle()
    while await turn():
        for host in hosts:
            await host.idle()
    return await running


@dataclass
class Runner:
    """The runner's root, the agent project's repository its agent projects bind, and
    the work product its sessions deliver to."""

    container: RunnerContainer
    repository: Repository
    work: WorkProductMemoryImpl


def runner(storage: StorageInterface, api: Stack, where: Path) -> Runner:
    """The runner's root over `storage`, as it boots outside `local`: its
    executor is the platform's fresh one, which reaches a pinned session's
    pool through the exec relay."""
    where.mkdir()
    repository, work = Repository(where), WorkProductMemoryImpl()
    container = RunnerContainer.over(
        SETTINGS,
        storage,
        api.container.infra,
        IntegrationsOverImpl(
            IdentityProviderAbsentImpl(), IdentityProviderAbsentImpl(), scripted_model_providers()
        ),
        ports=PlatformPorts(
            workspace_agent_projects=OnDisk(repository),
            work_product=work,
            kinds=ProductKinds(agents=(KIND,), tools=lambda _managers: TOOLS),
        ),
    )
    return Runner(container=container, repository=repository, work=work)


async def delivered(
    run: Runner, api: Stack, pool_id: UUID, check: CheckDeclaration = UNIT
) -> tuple[UUID, str]:
    """A session of the tenant pinned to the pool, in an agent project whose policy
    runs `check` from the base, and the head it delivered, whose cart the
    base's fixture passes."""
    container, repository = run.container, run.repository
    owner, managers = api.owner, container.managers
    await seed_platform(container.storage, managers, owner, (KIND,))
    session = await managers.agents.start_agent_session(
        owner, Start(id=new_id(), kind=KIND.name, title="Fix the cart's total")
    )
    await api.container.managers.hosts.place_session(owner, session.id, pool_id)
    agent_project_id = await in_agent_project(
        container.storage.get_agent_project_storage(), owner.org_id, session.id
    )
    policy = make_policy(policy_key(agent_project_id))
    await managers.evidence.write_policy(
        owner,
        ValidationPolicy.model_validate(
            {**dict(policy), "checks": (check,), "protected": ("checks/**",)}
        ),
    )
    head = repository.deliver({"src/cart.py": "TOTAL = 3\n"})
    run.work.deliver(
        owner.org_id,
        session.id,
        WorkProduct(
            agent_project=policy.agent_project,
            base=repository.base,
            head=head,
            dirty=False,
            changed=("src/cart.py",),
        ),
    )
    return session.id, head


def instance_of(executor: str) -> UUID:
    return UUID(executor.removeprefix("executor:"))


def gone(path: Path | str) -> bool:
    """Whether nothing is left at `path`, or under it."""
    return not Path(path).exists() or not any(Path(path).iterdir())


@pytest.fixture(autouse=True)
def reads_from_disk(monkeypatch: pytest.MonkeyPatch) -> None:
    """The reader the runner's root builds, allowed to read the agent project's
    repository from a path, as a deployed one is not."""

    def from_disk(**options: Any) -> RepositoryReaderGitImpl:
        options["on_disk"] = True
        return RepositoryReaderGitImpl(**options)

    monkeypatch.setattr(platform_root, "RepositoryReaderGitImpl", from_disk)


# Check 1: a pinned agent project's work product is validated on a host of its pool,
# in an instance nobody used, the record hashes to its results, and the
# gate confirms it.


@pytest.fixture
async def over_postgres(tmp_path: Path) -> AsyncIterator[tuple[Stack, Runner]]:
    storage = postgres()
    async with stack(tmp_path / "api", storage) as api:
        run = runner(postgres(), api, tmp_path / "project")
        yield api, run
        await run.container.storage.close()
    await storage.close()


@pytest.mark.integration
async def test_a_pinned_agent_projects_delivery_is_validated_on_its_pools_host_and_the_gate_confirms_it(
    over_postgres: tuple[Stack, Runner], tmp_path: Path
) -> None:
    api, run = over_postgres
    owner, managers = api.owner, run.container.managers
    pool = await api.pool("pool-a")
    host = await pool_host(api, pool.id, tmp_path / "host")
    agent_session_id, head = await delivered(run, api, pool.id)

    # The baseline at the base comes first, on the same host.
    await pumped(
        managers.evidence.validate(owner, agent_session_id, RunPurpose.BASELINE),
        {host.agent: host.claimed},
    )
    (validation,) = await pumped(
        managers.evidence.validate(owner, agent_session_id, RunPurpose.VALIDATION),
        {host.agent: host.claimed},
    )

    instance = instance_of(validation.executor)
    assert instance != agent_session_id, "the run's instance is never the session's workspace"
    location, stream = host.transport.read[-1]
    assert Path(location) == host.root.resolve() / owner.org_id.hex / instance.hex, (
        "the results stream was read on the pool's host, in the run's own instance"
    )
    assert validation.results_sha256 == digest(stream.rstrip(b"\n"))
    runs = (await managers.evidence.get_runs(owner, agent_session_id, None, 10)).items
    (record,) = [found for found in runs if found.purpose is RunPurpose.VALIDATION]
    assert validation.records == (record.id,) and record.executor == validation.executor
    assert (record.version, record.outcome, record.purpose) == (
        head,
        RunOutcome.PASSED,
        RunPurpose.VALIDATION,
    ), "the delivered commit's cart, against the base's fixture"
    verdict = await managers.agents.judge_result(
        owner, agent_session_id, Result(claim=Claim.SUCCEEDED, evidence=(record.id,))
    )
    assert (verdict.accepted, verdict.verified) == (True, True), verdict.reason
    assert gone(location), "the instance went when the run ended"


# Check 2: the host's instance is destroyed after the run, and a host of
# another pool or of another tenant never runs it.


@pytest.fixture
def over_memory(api: Stack, tmp_path: Path) -> Runner:
    return runner(api.container.storage, api, tmp_path / "project")


async def other_tenant(api: Stack) -> Stack:
    """The same API, under the owner of a second tenant."""
    owner, _ = await api.container.managers.tenancy.bootstrap(
        seed_request(), "Brix", "brix", "bob@example.test", "Bob"
    )
    return replace(api, owner=owner)


async def test_the_instance_goes_after_its_run_and_no_other_pools_or_tenants_host_runs_it(
    api: Stack, over_memory: Runner, tmp_path: Path
) -> None:
    owner, managers = api.owner, over_memory.container.managers
    pool = await api.pool("pool-a")
    host = await pool_host(api, pool.id, tmp_path / "host-a")
    other_pool = await api.pool("pool-b")
    beside, beside_root = await directory_host(
        api, other_pool.id, tmp_path / "host-b", name="host-b"
    )
    brix = await other_tenant(api)
    theirs, theirs_root = await directory_host(
        brix, (await brix.pool("pool-c")).id, tmp_path / "host-c", name="host-c"
    )
    agent_session_id, _ = await delivered(over_memory, api, pool.id)
    elsewhere: dict[HostAgent, list[UUID]] = {beside: [], theirs: []}

    (validation,) = await pumped(
        managers.evidence.validate(owner, agent_session_id, RunPurpose.VALIDATION),
        {host.agent: host.claimed, **elsewhere},
    )

    instance = instance_of(validation.executor)
    ((location, _),) = host.transport.read
    assert Path(location).name == instance.hex
    assert gone(location), "the instance's files went with it"
    assert await host.provider.held_instances() == []
    assert gone(host.transport.records / instance.hex), "and its records"
    assert await managers.exec_relay.binding_of(owner, instance) is None
    purge = await managers.work.latest_for_target(owner, PlacementWorkKind.WORKSPACE, instance)
    assert purge is not None and purge.status is WorkStatus.DONE
    assert WorkspacePayload.model_validate(purge.payload).operation is WorkspaceOperation.PURGE
    assert purge.id in host.claimed, "the host of the session's pool destroyed it"
    assert elsewhere == {beside: [], theirs: []}, "no other host was handed any of it"
    assert gone(beside_root) and gone(theirs_root)


async def test_the_instance_goes_when_its_check_ends_the_run(
    api: Stack, over_memory: Runner, tmp_path: Path
) -> None:
    owner, managers = api.owner, over_memory.container.managers
    pool = await api.pool("pool-a")
    host = await pool_host(api, pool.id, tmp_path / "host-a")
    agent_session_id, _ = await delivered(over_memory, api, pool.id, SILENT)

    (validation,) = await pumped(
        managers.evidence.validate(owner, agent_session_id, RunPurpose.VALIDATION),
        {host.agent: host.claimed},
    )

    (record,) = (await managers.evidence.get_runs(owner, agent_session_id, None, 10)).items
    assert validation.records == (record.id,)
    assert record.outcome is RunOutcome.ERRORED, "a check that wrote no results counts, failed"
    assert host.claimed, "the run's instance was made on the pool's host"
    assert await host.provider.held_instances() == [], "and it went when the check ended the run"
    assert gone(host.root / owner.org_id.hex)


async def test_a_results_stream_longer_than_a_result_once_carried_is_read_whole_in_one_read(
    api: Stack, over_memory: Runner, tmp_path: Path
) -> None:
    owner, managers = api.owner, over_memory.container.managers
    pool = await api.pool("pool-a")
    host = await pool_host(api, pool.id, tmp_path / "host-a")
    agent_session_id, _ = await delivered(over_memory, api, pool.id, LONG)

    (validation,) = await asyncio.wait_for(
        pumped(
            managers.evidence.validate(owner, agent_session_id, RunPurpose.VALIDATION),
            {host.agent: host.claimed},
        ),
        timeout=60,
    )

    (record,) = (await managers.evidence.get_runs(owner, agent_session_id, None, 10)).items
    assert validation.records == (record.id,) and record.outcome is RunOutcome.ERRORED
    read = b"".join(data for _, data in host.transport.read)
    assert read == b"r" * LONG_BYTES, "one relayed read, whole, its host's chunks joined"
    assert await host.provider.held_instances() == [], "and the instance went"
