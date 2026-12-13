"""A product's agent kind that declares the port its workspace serves, over
Postgres, as the session runner and a host of the session's pool run it.
The agent builds a page in its workspace, a server there serves it, and a
member of the tenant, handed a handle by the API, reads the page from a
browser through the gateway and the host that holds the workspace: a
directory's server at the host's loopback, and a container's, which has
no network the host reaches, through the bridge the host runs inside it.

Needs a migrated database (`make migrate`); the container's case needs a
local Docker."""

import asyncio
import socket
import subprocess
import sys
from collections.abc import AsyncIterator
from datetime import timedelta
from pathlib import Path
from uuid import UUID

import httpx
import pytest
from api_support import sign_in_as
from host_support import Pace, Stack, container_host, directory_host, docker_runs, postgres, stack
from runner_support import TOOLS, answers, assistant, runs

from acme.apps.host.agent import HostAgent
from acme.apps.host.ceilings import Ceilings
from acme.apps.host.config import DEFAULT_IMAGE
from acme.client.types.hosts import IsolationMode as HostIsolation
from acme.infra.agent_workspaces import EgressMode, EgressPolicy, IsolationMode, IsolationSpec
from acme.infra.agent_workspaces.container import AgentWorkspaceContainerImpl
from acme.integrations.identity.absent import IdentityProviderAbsentImpl
from acme.integrations.impl.configured import IntegrationsOverImpl
from acme.integrations.model_providers.registry import scripted_model_providers
from acme.integrations.model_providers.scripted import ModelProviderScriptedImpl
from acme.integrations.model_providers.types import ProviderName
from acme.om.agent_steps.rules import message_step
from acme.om.agent_steps.types.header import LoopOutcome
from acme.om.agents.types.request import Start
from acme.om.agents.types.run import RunEnd
from acme.om.base import new_id, utcnow
from acme.om.platform_root import PlatformPorts, ProductKinds
from acme.om.watch.rules import PORT_HANDLE
from acme.services.api.seed import seed_platform
from acme.workers.agent_session_runner.container import RunnerContainer
from acme.workers.agent_session_runner.settings import AgentSessionRunnerSettings

from contracts.agent_session_storage import make_agent_session

pytestmark = pytest.mark.integration

KEY = "a-live-read-key-for-tests-only-32+"
ORIGIN = "http://ports.test"
PAGE = "<h1>built by the agent</h1>"
SEALED = IsolationSpec(mode=IsolationMode.CONTAINER, egress=EgressPolicy(mode=EgressMode.NONE))
SETTINGS = AgentSessionRunnerSettings.model_validate(
    {"_env_file": None, "environment": "test", "runner_id": "runner-ports"}
)


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


def preview(port: int) -> ProductKinds:
    """A product whose assistant serves what it builds on `port`."""
    kind = assistant()
    return ProductKinds(agents=(kind,), tools=lambda _managers: TOOLS, ports={kind.name: port})


@pytest.fixture
def port() -> int:
    return free_port()


@pytest.fixture
async def api(tmp_path: Path, port: int) -> AsyncIterator[Stack]:
    storage = postgres()
    async with stack(
        tmp_path / "api",
        storage,
        ports=PlatformPorts(kinds=preview(port)),
        live_read_key=KEY,
        port_origin=ORIGIN,
    ) as running:
        yield running
    await storage.close()


@pytest.fixture
async def runner(api: Stack, port: int) -> AsyncIterator[RunnerContainer]:
    container = RunnerContainer.over(
        SETTINGS,
        postgres(),
        api.container.infra,
        IntegrationsOverImpl(
            IdentityProviderAbsentImpl(), IdentityProviderAbsentImpl(), scripted_model_providers()
        ),
        ports=PlatformPorts(kinds=preview(port)),
    )
    yield container
    await container.storage.close()


async def built_on(api: Stack, runner: RunnerContainer, host: HostAgent, pool_id: UUID) -> UUID:
    """A session of the product's kind on the pool: its loop's agent writes
    the page into its workspace, on the pool's host."""
    owner, managers = api.owner, runner.managers
    kind = runner.platform.kinds.agents[0]
    await seed_platform(runner.storage, managers, owner, (kind,))
    model = runner.integrations.get_model_providers().get(ProviderName.ANTHROPIC)
    assert isinstance(model, ModelProviderScriptedImpl)
    session = await managers.agents.start_agent_session(
        owner, Start(id=new_id(), kind=kind.name, title="a page")
    )
    await api.container.managers.hosts.place_session(owner, session.id, pool_id)
    said = message_step(new_id(), utcnow(), session.id, owner, "Build me a page.")
    await managers.agent_sessions.receive(owner, session.id, [said])

    model.add(runs("sh", "-c", f"printf '{PAGE}' > index.html"))
    parked = await managers.loop.run(owner, session.id)
    assert parked.end is RunEnd.PARKED and parked.park is not None  # its workspace is prepared
    assert await host.tick() is not None
    await host.idle()
    await managers.agent_sessions.wake_agent_session(owner, session.id, parked.park)
    model.add(answers("The page is in the workspace."))
    running = asyncio.ensure_future(managers.loop.run(owner, session.id))
    pace = Pace()
    while not running.done():
        await pace.after(await host.claim_once() is not None)
    ended = await running
    assert ended.outcome is LoopOutcome.SUCCEEDED, ended
    return session.id


async def read_by_a_member(api: Stack, agent_session_id: UUID) -> httpx.Response:
    """What a member reads at the session's port, from a browser: the
    handle the API mints, traded for the origin's cookie, then the page,
    asked again while the workspace's server starts."""
    async with httpx.AsyncClient(transport=api.transport, base_url="http://test") as client:
        member = await sign_in_as(client, api.container, api.email, api.owner.org_id)
        minted = await client.post(f"/v1/agent-sessions/{agent_session_id}/port", headers=member)
    assert minted.status_code == 200, minted.text
    async with httpx.AsyncClient(transport=api.transport) as browser:
        first = await browser.get(minted.json()["url"])
        assert first.status_code == 303 and browser.cookies.get(PORT_HANDLE)
        page = await browser.get(f"http://{agent_session_id}.ports.test/")
        for _ in range(100):
            if page.status_code != 502:
                break
            await asyncio.sleep(0.1)
            page = await browser.get(f"http://{agent_session_id}.ports.test/")
    return page


async def test_a_members_handle_reaches_the_server_in_a_directorys_workspace(
    api: Stack, runner: RunnerContainer, tmp_path: Path, port: int
) -> None:
    pool = await api.pool("pool-a")
    host, _ = await directory_host(
        api,
        pool.id,
        tmp_path / "host",
        ceilings=Ceilings(
            agent_projects=None,
            min_isolation=HostIsolation.directory,
            egress=None,
            readable=(str(tmp_path / "host" / "workspaces"),),
            serves_ports=True,
        ),
    )
    agent_session_id = await built_on(api, runner, host, pool.id)
    binding = await api.container.managers.exec_relay.binding_of(api.owner, agent_session_id)
    assert binding is not None
    server = await asyncio.create_subprocess_exec(
        sys.executable,
        "-m",
        "http.server",
        str(port),
        "--bind",
        "127.0.0.1",
        "--directory",
        binding.location,
        stdout=asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.DEVNULL,
    )
    listening = asyncio.ensure_future(host.listen())
    try:
        page = await read_by_a_member(api, agent_session_id)
        assert page.status_code == 200, page.text
        assert PAGE in page.text, "the page the agent built, from the server in its workspace"
    finally:
        listening.cancel()
        server.kill()
        await server.wait()


@pytest.mark.skipif(not docker_runs(), reason="needs a local Docker")
async def test_a_members_handle_reaches_the_server_in_a_sealed_container(
    api: Stack, tmp_path: Path, port: int
) -> None:
    """A container with no network: the host reaches its port only through
    the bridge it runs inside it."""
    pool = await api.pool("pool-a")
    host = await container_host(api, pool.id, tmp_path, serves_ports=True)
    managers = api.container.managers
    session = await managers.agent_sessions.create_agent_session(
        api.owner, make_agent_session().model_copy(update={"kind": "assistant", "tools": ()})
    )
    await managers.hosts.place_session(api.owner, session.id, pool.id)
    await managers.exec_relay.ask_prepare(api.owner, session.id, SEALED)
    assert await host.claim_once() is not None
    await host.idle()
    binding = await managers.exec_relay.binding_of(api.owner, session.id)
    assert binding is not None
    name = binding.location
    try:
        written = f"printf '{PAGE}' > /workspace/index.html"
        await _docker("exec", name, "sh", "-c", written)
        await _docker(
            "exec",
            "-d",
            name,
            "python3",
            "-m",
            "http.server",
            str(port),
            "--bind",
            "127.0.0.1",
            "--directory",
            "/workspace",
        )
        listening = asyncio.ensure_future(host.listen())
        try:
            page = await read_by_a_member(api, session.id)
            assert page.status_code == 200, page.text
            assert PAGE in page.text
        finally:
            listening.cancel()
    finally:
        provider = AgentWorkspaceContainerImpl(DEFAULT_IMAGE, timedelta(seconds=30), "purge")
        await provider.purge(api.owner.org_id, session.id)


async def _docker(*args: str) -> None:
    # ty reads subprocess.run through to_thread as all of its overloads at once.
    done: subprocess.CompletedProcess[bytes] = await asyncio.to_thread(  # ty: ignore[invalid-assignment]
        subprocess.run, ["docker", *args], capture_output=True
    )
    assert done.returncode == 0, done.stderr.decode()
