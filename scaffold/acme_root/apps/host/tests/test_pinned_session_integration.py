"""A session pinned to a host pool, over Postgres, as the session runner and
a host of the pool run it: the runner's container, wired as it boots, and
the host's own agent against the API in process, each over a storage root
of its own, as two processes hold them, and one key service, as a cloud's.

While no host of the pool is online, the loop parks on the resource at the
first call that reaches the workspace, with that call open, and a prepare
waits on the pool's lane. A host that comes online claims it, makes the
workspace, and the session is bound to it; the call then runs there, in the
directory that host made, and nowhere on the runner.

Needs a migrated database (`make migrate`)."""

import asyncio
from collections.abc import AsyncIterator
from pathlib import Path
from uuid import UUID

import pytest
from host_support import Pace, Stack, directory_host, postgres, stack
from runner_support import TOOLS, answers, assistant, runs

from acme.integrations.identity.absent import IdentityProviderAbsentImpl
from acme.integrations.impl.configured import IntegrationsOverImpl
from acme.integrations.model_providers.registry import scripted_model_providers
from acme.integrations.model_providers.scripted import ModelProviderScriptedImpl
from acme.integrations.model_providers.types import ProviderName
from acme.om.agent_steps.rules import message_step
from acme.om.agent_steps.types.agent_step import AgentStepType
from acme.om.agent_steps.types.header import LoopOutcome, ParkReason
from acme.om.agents.types.request import Start
from acme.om.agents.types.run import RunEnd
from acme.om.base import new_id, utcnow
from acme.om.placement.kinds import PlacementWorkKind
from acme.om.platform_root import PlatformPorts, ProductKinds
from acme.services.api.seed import seed_platform
from acme.workers.agent_session_runner.container import RunnerContainer
from acme.workers.agent_session_runner.settings import AgentSessionRunnerSettings

pytestmark = pytest.mark.integration

KIND = assistant()


SETTINGS = AgentSessionRunnerSettings.model_validate(
    {"_env_file": None, "environment": "test", "runner_id": "runner-pinned"}
)


@pytest.fixture
async def api(tmp_path: Path) -> AsyncIterator[Stack]:
    storage = postgres()
    async with stack(tmp_path / "api", storage) as running:
        yield running
    await storage.close()


@pytest.fixture
async def runner(api: Stack) -> AsyncIterator[RunnerContainer]:
    container = RunnerContainer.over(
        SETTINGS,
        postgres(),
        api.container.infra,
        IntegrationsOverImpl(
            IdentityProviderAbsentImpl(), IdentityProviderAbsentImpl(), scripted_model_providers()
        ),
        ports=PlatformPorts(kinds=ProductKinds(agents=(KIND,), tools=lambda _: TOOLS)),
    )
    yield container
    await container.storage.close()


def resolved(location: str) -> str:
    """The workspace's directory as the command run in it prints it."""
    return str(Path(location).resolve())


async def test_a_pinned_session_waits_at_its_call_then_runs_it_on_its_pools_host(
    runner: RunnerContainer, api: Stack, tmp_path: Path
) -> None:
    owner = api.owner
    managers = runner.managers
    await seed_platform(runner.storage, managers, owner, (KIND,))
    model = runner.integrations.get_model_providers().get(ProviderName.ANTHROPIC)
    assert isinstance(model, ModelProviderScriptedImpl)
    pool = await api.pool("pool-a")
    session = await managers.agents.start_agent_session(
        owner, Start(id=new_id(), kind=KIND.name, title="where it runs")
    )
    await api.container.managers.hosts.place_session(owner, session.id, pool.id)
    said = message_step(new_id(), utcnow(), session.id, owner, "Where do you run?")
    await managers.agent_sessions.receive(owner, session.id, [said])

    # No host of the pool is online: the loop waits on the resource at the
    # call that reaches the workspace, the call open.
    model.add(runs("pwd"))
    parked = await managers.loop.run(owner, session.id)
    assert parked.end is RunEnd.PARKED and parked.park is not None
    assert parked.park.reason is ParkReason.LEASABLE_RESOURCE
    assert len(model.calls) == 1
    assert await managers.work.has_open(owner, PlacementWorkKind.WORKSPACE, session.id)
    assert await managers.exec_relay.binding_of(owner, session.id) is None

    # A host comes online, claims the prepare, and makes the workspace: the
    # session is bound to it.
    host, root = await directory_host(api, pool.id, tmp_path / "host")
    assert await host.tick() is not None  # its first beat, and the prepare it claims
    await host.idle()
    binding = await managers.exec_relay.binding_of(owner, session.id)
    assert binding is not None and binding.host_id == UUID(host.credential.claimant_id)
    assert Path(binding.location).is_relative_to(root.resolve())
    assert not await managers.work.has_open(owner, PlacementWorkKind.WORKSPACE, session.id)

    # The call that waited runs on that host, in the directory it made.
    await managers.agent_sessions.wake_agent_session(owner, session.id, parked.park)
    model.add(answers("On a host of my pool."))
    running = asyncio.ensure_future(managers.loop.run(owner, session.id))
    pace = Pace()
    while not running.done():
        await pace.after(await host.claim_once() is not None)
    ended = await running
    assert ended.outcome is LoopOutcome.SUCCEEDED, ended
    page = await managers.agent_steps.get_agent_steps(owner, session.id, 0, 100)
    assert [s.type for s in page.items].count(AgentStepType.TOOL_RESPONSE) == 1
    # What the command printed, as the model read it on its second call: the
    # directory the host made.
    assert len(model.calls) == 2
    assert resolved(binding.location) in repr(model.calls[1])
