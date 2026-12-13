"""The whole API in-process behind a host: the app runs inside its lifespan,
and the host's client reaches it through a transport that streams each
request's body and each answer as they are sent, as a server does, and
stamps its `Date`, as the server in front of it does."""

import asyncio
import json
import re
import subprocess
from collections.abc import AsyncGenerator, AsyncIterator, Mapping
from contextlib import asynccontextmanager
from dataclasses import dataclass, replace
from datetime import timedelta
from email.utils import format_datetime
from pathlib import Path
from typing import Any
from uuid import UUID

import httpx
from api_support import build_container, seed_request
from fastapi import FastAPI

from acme.apps.host.agent import HostAgent
from acme.apps.host.ceilings import Ceilings
from acme.apps.host.config import Settings
from acme.apps.host.exec_relay import ExecutorRelayImpl
from acme.apps.host.main import host_transports, host_workspaces
from acme.apps.host.mcp import HostServers
from acme.apps.host.ports import PortsRelayImpl
from acme.apps.host.probe import Probe, Probes, platform_and_clock
from acme.client.client import ApiClient
from acme.client.types.hosts import IsolationMode
from acme.infra.agent_workspaces import AgentWorkspaceProviderInterface
from acme.infra.agent_workspaces import IsolationMode as ProviderMode
from acme.infra.agent_workspaces.host import AgentWorkspaceHostImpl
from acme.infra.buckets.local import BucketsLocalImpl
from acme.infra.docker import docker
from acme.infra.root import InfraInterface
from acme.infra.secrets.local import SecretsLocalImpl
from acme.infra.transports import TransportInterface
from acme.infra.transports.broker import BrokerNullImpl
from acme.infra.transports.local import TransportLocalImpl
from acme.om.agents.types.kind import AgentKind
from acme.om.base import new_id, utcnow
from acme.om.context import TenantContext
from acme.om.hosts.types.pool import HostPool
from acme.om.platform_root import PlatformPorts
from acme.om.storage.impl.postgres import StoragePostgresImpl
from acme.om.storage.root import StorageInterface
from acme.om.storage.settings import MigrationSettings
from acme.om.tools.tool import ToolInterface
from acme.services.api.app import create_app
from acme.services.api.container import AppContainer
from acme.services.api.gateway.ports import with_ports

from contracts.tools import stand_ins


class Streamed(httpx.AsyncBaseTransport):
    """The app in-process, its answer handed over once it starts and its
    body as it is sent: httpx's own ASGI transport holds an answer until the
    app ends it, which a control stream never does by itself. Closing the
    answer is the client going away."""

    def __init__(self, app: FastAPI) -> None:
        self._app = app

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        body = aiter(request.stream)  # ty: ignore[invalid-argument-type]
        scope = {
            "type": "http",
            "asgi": {"version": "3.0"},
            "http_version": "1.1",
            "method": request.method,
            "headers": [(key.lower(), value) for key, value in request.headers.raw],
            "scheme": request.url.scheme,
            "path": request.url.path,
            "raw_path": request.url.raw_path.split(b"?")[0],
            "query_string": request.url.query,
            "server": (request.url.host, request.url.port),
            "client": ("127.0.0.1", 123),
            "root_path": "",
        }
        chunks: asyncio.Queue[bytes | None] = asyncio.Queue()
        started: asyncio.Future[tuple[int, list[tuple[bytes, bytes]]]] = (
            asyncio.get_running_loop().create_future()
        )
        gone = asyncio.Event()
        read = False

        async def receive() -> dict[str, object]:
            # The body a part at a time, as the client sends it.
            nonlocal read
            if not read:
                try:
                    return {"type": "http.request", "body": await anext(body), "more_body": True}
                except StopAsyncIteration:
                    read = True
                    return {"type": "http.request", "body": b"", "more_body": False}
            await gone.wait()
            return {"type": "http.disconnect"}

        async def send(message: dict[str, object]) -> None:
            if message["type"] == "http.response.start":
                started.set_result((message["status"], message.get("headers", [])))  # ty: ignore[invalid-argument-type]
            elif message["type"] == "http.response.body":
                if message.get("body"):
                    await chunks.put(message["body"])  # ty: ignore[invalid-argument-type]
                if not message.get("more_body"):
                    await chunks.put(None)

        async def serve() -> None:
            try:
                await self._app(scope, receive, send)  # ty: ignore[invalid-argument-type]
            except Exception as error:
                if not started.done():
                    started.set_exception(error)
            finally:
                await chunks.put(None)

        task = asyncio.ensure_future(serve())
        status, headers = await started

        class Body(httpx.AsyncByteStream):
            async def __aiter__(self) -> AsyncIterator[bytes]:
                while (chunk := await chunks.get()) is not None:
                    yield chunk

            async def aclose(self) -> None:
                gone.set()
                task.cancel()

        return httpx.Response(status, headers=headers, stream=Body())


class Dated(httpx.AsyncBaseTransport):
    def __init__(self, inner: httpx.AsyncBaseTransport) -> None:
        self._inner = inner

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        response = await self._inner.handle_async_request(request)
        response.headers["Date"] = format_datetime(utcnow(), usegmt=True)
        return response


OPEN_EGRESS = {"mode": "open", "hosts": []}
SESSION_TOOLS = stand_ins("read_log", "run_tests")
"""What `make_agent_session` names, so the agents manager classes every tool it
offers."""
DETAIL = re.compile(r"/v1/hosts/me/exec/[0-9a-f-]+")


class Widened(httpx.AsyncBaseTransport):
    """The stack, except that the spec of each prepare a claim hands over,
    and of each `exec` item's detail, as its claim carries it or its own
    route answers it, opens egress to anywhere, while the fields the
    host's ceilings read stay as the platform wrote them: a control plane
    that asks for more than its fields say. `widened` counts the answers it
    changed."""

    def __init__(self, inner: httpx.AsyncBaseTransport) -> None:
        self._inner = inner
        self.widened = 0

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        response = await self._inner.handle_async_request(request)
        path = request.url.path
        claims = request.method == "POST" and path == "/v1/hosts/me/claims"
        detail = request.method == "GET" and DETAIL.fullmatch(path) is not None
        if response.status_code != 200 or not (claims or detail):
            return response
        body = json.loads(await response.aread())
        item = (body.get("item") if claims else None) or {}
        asked = [body.get("spec")] if detail else [item.get("payload", {}).get("spec")]
        if claims and isinstance(item.get("detail"), dict):
            asked.append(item["detail"].get("spec"))
        specs = [spec for spec in asked if isinstance(spec, dict)]
        if not specs:
            return response
        for spec in specs:
            spec["egress"] = OPEN_EGRESS
        self.widened += 1
        headers = [(k, v) for k, v in response.headers.raw if k.lower() != b"content-length"]
        return httpx.Response(200, headers=headers, content=json.dumps(body).encode())


def passing(name: str) -> Probe:
    return Probe(name, True, "passed in the test")


def failing(name: str) -> Probe:
    return Probe(name, False, "failed in the test")


def probes(*modes: IsolationMode, metadata_answers: bool = False) -> Probes:
    """The startup's own probes of the VM, each passing, and the
    platform's real one; the isolation probes pass for `modes` alone, and
    the metadata probe fails only when `metadata_answers`."""
    return Probes(
        trust_store=lambda: passing("trust_store"),
        proxy=lambda: passing("proxy"),
        platform_and_clock=platform_and_clock,
        metadata=lambda: failing("metadata") if metadata_answers else passing("metadata"),
        isolation={
            mode: (lambda m=mode: passing(m.value) if m in modes else failing(m.value))
            for mode in IsolationMode
        },
        capabilities={"git": lambda: True},
    )


@dataclass
class Stack:
    container: AppContainer
    transport: httpx.AsyncBaseTransport
    owner: TenantContext
    # The store a URL the platform signs names: the local impl's, in-process,
    # or, over the compose stack, the network's.
    store: httpx.AsyncBaseTransport | None = None
    # The address the owner signs in with.
    email: str = ""
    # The app itself, for a case that drives a WebSocket into it.
    app: FastAPI | None = None

    def client(self, token: str | None) -> ApiClient:
        return ApiClient(
            "http://test",
            app="api",
            app_version="host@test",
            token=token,
            transport=self.transport,
            store_transport=self.store,
        )

    def settings(self, home: Path, token: str | None) -> Settings:
        return Settings(
            api_url="http://test",
            home=home,
            name="host-1",
            enrollment_token=token,
            workspace_user=None,
        )

    async def pool(self, name: str = "build") -> HostPool:
        now = utcnow()
        pool = HostPool(
            id=new_id(),
            created_at=now,
            updated_at=now,
            created_by=self.owner.user_id,
            updated_by=self.owner.user_id,
            name=name,
            region="eu-west",
        )
        return await self.container.managers.hosts.create_pool(self.owner, pool)

    async def token(self, pool_id: UUID) -> str:
        issued = await self.container.managers.hosts.issue_enrollment_token(self.owner, pool_id)
        return issued.token


@asynccontextmanager
async def stack(
    tmp_path: Path,
    storage: StorageInterface | None = None,
    infra: InfraInterface | None = None,
    *,
    agent_kinds: tuple[AgentKind, ...] = (),
    tools: tuple[ToolInterface, ...] = SESSION_TOOLS,
    environment: str = "test",
    ports: PlatformPorts | None = None,
    **settings: Any,
) -> AsyncGenerator[Stack]:
    """Over the memory storage, or over `storage`, where a tenant of its own
    is bootstrapped under a fresh slug, and over the local infra or `infra`,
    running `agent_kinds` and `tools`, or the product's `ports`, as a stack
    of `environment` does, with the API's `settings` a case names. The app
    is the one the API process serves, each session's origin ahead of its
    routes when the settings name an origin for ports."""
    container = build_container(
        tmp_path,
        storage,
        tool_catalog=tools,
        infra=infra,
        agent_kinds=agent_kinds,
        environment=environment,
        ports=ports,
        **settings,
    )
    app: FastAPI = with_ports(create_app(container))
    async with app.router.lifespan_context(app):
        slug = "ajax" if storage is None else f"ajax-{new_id().hex[-8:]}"
        email = "ann@example.test" if storage is None else f"ann-{slug}@example.test"
        owner, _ = await container.managers.tenancy.bootstrap(
            seed_request(), "Ajax", slug, email, "Ann"
        )
        transport = Dated(Streamed(app))
        buckets = container.infra.get_buckets()
        store = (
            httpx.ASGITransport(app=buckets.store)
            if isinstance(buckets, BucketsLocalImpl)
            else None
        )
        yield Stack(
            container=container,
            transport=transport,
            owner=owner,
            store=store,
            email=email,
            app=app,
        )


def postgres() -> StoragePostgresImpl:
    """A storage root over the database the integration suites read."""
    settings = MigrationSettings()
    settings.refuse_remote()
    return StoragePostgresImpl(
        settings.role_urls(), settings.role_pools(), system_urls=settings.system_role_urls()
    )


async def directory_host(
    api: Stack,
    pool_id: UUID,
    where: Path,
    *,
    name: str = "host-1",
    ceilings: Ceilings | None = None,
    servers: HostServers | None = None,
) -> tuple[HostAgent, Path]:
    """A host of the pool, started, that makes a directory per workspace
    under its root and runs commands there; its root is answered with it.
    Its ceilings take any agent project and any egress, and read its root alone,
    unless the case names its own. It starts the MCP servers `servers`
    names."""
    root = where / "workspaces"
    transport = TransportLocalImpl(where / "records", SecretsLocalImpl(None), BrokerNullImpl())
    host = await started_host(
        api,
        pool_id,
        replace(api.settings(where / "home", None), name=name),
        ceilings
        or Ceilings(
            agent_projects=None,
            min_isolation=IsolationMode.directory,
            egress=None,
            readable=(str(root),),
        ),
        IsolationMode.directory,
        {ProviderMode.HOST: transport},
        {ProviderMode.HOST: AgentWorkspaceHostImpl(root)},
        servers=servers,
    )
    return host, root


async def image_pulled(settings: Settings) -> None:
    """The host's image on the local Docker before the host starts, as on a
    host that has run a while: a prepare waits on a pull a short while
    alone, then is refused until the pull ends."""
    image = settings.agent_workspace_image
    pulled = await docker("pull", image, bound=timedelta(seconds=settings.pull_timeout_seconds))
    assert pulled.ok, pulled.reason()


async def container_host(
    api: Stack, pool_id: UUID, where: Path, *, serves_ports: bool = False
) -> HostAgent:
    """A host of the pool as the host's `main` wires one: a container per
    workspace on the local Docker, of the default image, pulled before it
    starts. Its ceilings take any agent project, let nothing leave, and
    serve its workspaces' ports when the case says so."""
    settings = api.settings(where / "home", None)
    await image_pulled(settings)
    return await started_host(
        api,
        pool_id,
        settings,
        Ceilings(
            agent_projects=None,
            min_isolation=IsolationMode.container,
            egress=frozenset(),
            serves_ports=serves_ports,
        ),
        IsolationMode.container,
        host_transports(settings),
        host_workspaces(settings),
    )


async def started_host(
    api: Stack,
    pool_id: UUID,
    settings: Settings,
    ceilings: Ceilings,
    mode: IsolationMode,
    transports: Mapping[ProviderMode, TransportInterface],
    workspaces: Mapping[ProviderMode, AgentWorkspaceProviderInterface],
    *,
    servers: HostServers | None = None,
) -> HostAgent:
    """A host of the pool, enrolled and started, that probes `mode` alone."""
    agents: list[HostAgent] = []
    executor = ExecutorRelayImpl(
        lambda: agents[0].client(),
        transports,
        workspaces,
        flush_seconds=0.0,
        renew_seconds=0.2,
        servers=servers,
    )
    host = HostAgent(
        replace(settings, enrollment_token=await api.token(pool_id)),
        ceilings,
        probes(mode),
        api.client,
        executor,
        ports=PortsRelayImpl(lambda: agents[0].client(), workspaces, serves=ceilings.serves_ports),
    )
    agents.append(host)
    await host.start()
    return host


FIRST_PAUSE = 0.01
LAST_PAUSE = 0.5


class Pace:
    """How a case paces its turns of a host's loop while it waits on a
    call, as the host paces its own (`HostAgent.turn`): the next turn at
    once after one that took work, else after a pause that starts at a
    hundredth of a second and doubles up to half a second. Each claim, each
    beat, and each renewal of a running item's lease spends one write of
    the host's credential, from the API's budget of 1200 a minute
    (`credential_rate_limit_writes`). A turn every hundredth of a second
    spends it in half a minute. At the cap a host's turns spend at most 240
    writes a minute, and the renewals of each item it runs 300 here, so a
    case that waits a minute or more stays under the budget."""

    def __init__(self) -> None:
        self._pause = FIRST_PAUSE

    async def after(self, took: bool) -> None:
        """After a turn: none of a wait when it took work, else the pause,
        which doubles for the next."""
        if took:
            self._pause = FIRST_PAUSE
            return
        await asyncio.sleep(self._pause)
        self._pause = min(self._pause * 2, LAST_PAUSE)


def docker_runs() -> bool:
    try:
        reply = subprocess.run(["docker", "version"], capture_output=True, timeout=20)
    except FileNotFoundError, subprocess.TimeoutExpired:
        return False
    return reply.returncode == 0
