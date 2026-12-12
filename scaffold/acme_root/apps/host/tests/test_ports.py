"""A viewer's request to the port a session's kind declares, through the
whole API in process and a host of the session's pool, to a server in the
session's workspace. A request with no handle, a lapsed one, another
session's or another tenant's, or one for a port the kind does not declare
is refused at the gateway, and nothing of it reaches the host. A live
handle reaches the port, HTTP and WebSocket both, and the handle never
reaches the workspace. The host carries it over the calls it opens, and
opens no listening socket for it."""

import asyncio
import re
import socket
from collections.abc import AsyncIterator, Callable
from datetime import timedelta
from pathlib import Path
from typing import Any
from uuid import UUID

import httpx
import pytest
import uvicorn
from api_support import seed_request, sign_in_as
from fastapi import FastAPI
from host_support import Stack, stack, started_host
from runner_support import TOOLS, assistant
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import PlainTextResponse
from starlette.routing import Route, WebSocketRoute
from starlette.types import Message
from starlette.websockets import WebSocket, WebSocketDisconnect
from websockets.utils import accept_key

from acme.apps.host.agent import HostAgent
from acme.apps.host.ceilings import Ceilings
from acme.apps.host.ports import Conduit
from acme.client.client import ApiClient
from acme.client.types.exec_relay import RelayAskView
from acme.client.types.hosts import IsolationMode
from acme.infra.agent_workspaces import IsolationMode as ProviderMode
from acme.infra.agent_workspaces.host import AgentWorkspaceHostImpl
from acme.infra.secrets.local import SecretsLocalImpl
from acme.infra.transports.broker import BrokerNullImpl
from acme.infra.transports.local import TransportLocalImpl
from acme.om.base import utcnow
from acme.om.context import TenantContext
from acme.om.platform_root import PlatformPorts, ProductKinds
from acme.om.watch.exceptions import PortUnserved
from acme.om.watch.rules import PORT_HANDLE, signed
from acme.om.watch.types.port import PortGrant

from contracts.agent_session_storage import make_agent_session

KEY = "a-live-read-key-for-tests-only-32+"
ORIGIN = "http://ports.test"
KIND = assistant()
SILENT = assistant().model_copy(update={"name": "silent"})


class Workspace:
    """A server the session's agent runs in its workspace: a page that says
    what it was asked, and a socket that says back what it hears. It keeps
    what each request carried, and sets a cookie of the handle's name, as a
    server that knows of the handle might."""

    def __init__(self) -> None:
        self.seen: list[dict[str, Any]] = []
        self.sockets_ended = 0
        self.app = Starlette(
            routes=[
                WebSocketRoute("/live", self._live),
                Route("/{path:path}", self._page, methods=["GET", "POST"]),
            ]
        )

    async def _page(self, request: Request) -> PlainTextResponse:
        body = (await request.body()).decode()
        self.seen.append({"query": request.url.query, "headers": dict(request.headers)})
        answer = PlainTextResponse(f"{request.method} {request.url.path} {body}".strip())
        answer.set_cookie("theme", "dark")
        answer.set_cookie(PORT_HANDLE, "planted")
        return answer

    async def _live(self, socket: WebSocket) -> None:
        self.seen.append({"query": socket.url.query, "headers": dict(socket.headers)})
        offered = socket.scope.get("subprotocols") or []
        await socket.accept(subprotocol=offered[0] if offered else None)
        try:
            while True:
                message = await socket.receive()
                if message["type"] == "websocket.disconnect":
                    return
                if message.get("text") is not None:
                    await socket.send_text(f"heard {message['text']}")
                else:
                    await socket.send_bytes(b"heard " + message["bytes"])
        except WebSocketDisconnect:
            return
        finally:
            self.sockets_ended += 1


@pytest.fixture
async def served() -> AsyncIterator[tuple[Workspace, int]]:
    """The workspace's server, on a port of the host's loopback."""
    workspace = Workspace()
    bound = socket.socket()
    bound.bind(("127.0.0.1", 0))
    port = bound.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(workspace.app, lifespan="off", log_level="warning"))
    serving = asyncio.ensure_future(server.serve(sockets=[bound]))
    for _ in range(1000):
        if server.started:
            break
        await asyncio.sleep(0.01)
    yield workspace, port
    server.should_exit = True
    await serving


@pytest.fixture
async def api(tmp_path: Path, served: tuple[Workspace, int]) -> AsyncIterator[Stack]:
    _, port = served
    kinds = ProductKinds(
        agents=(KIND, SILENT), tools=lambda _managers: TOOLS, ports={KIND.name: port}
    )
    async with stack(
        tmp_path / "api",
        ports=PlatformPorts(kinds=kinds),
        live_read_key=KEY,
        port_origin=ORIGIN,
    ) as running:
        yield running


async def a_session(api: Stack, owner: TenantContext, kind: str = KIND.name) -> UUID:
    session = await api.container.managers.agent_sessions.create_agent_session(
        owner, make_agent_session().model_copy(update={"kind": kind, "tools": ()})
    )
    return session.id


async def a_host(
    api: Stack, tmp_path: Path, *, serves_ports: bool = True
) -> tuple[HostAgent, AgentWorkspaceHostImpl, UUID]:
    """A host of a pool that serves its workspaces' ports, unless the case
    says not, a directory each, started, and the pool."""
    pool = await api.pool("pool-a")
    root = tmp_path / "host" / "workspaces"
    provider = AgentWorkspaceHostImpl(root)
    transport = TransportLocalImpl(
        tmp_path / "host" / "records", SecretsLocalImpl(None), BrokerNullImpl()
    )
    host = await started_host(
        api,
        pool.id,
        api.settings(tmp_path / "host" / "home", None),
        Ceilings(
            agent_projects=None,
            min_isolation=IsolationMode.directory,
            egress=None,
            readable=(str(root),),
            serves_ports=serves_ports,
        ),
        IsolationMode.directory,
        {ProviderMode.HOST: transport},
        {ProviderMode.HOST: provider},
    )
    return host, provider, pool.id


async def held_on(
    api: Stack,
    host: HostAgent,
    provider: AgentWorkspaceHostImpl,
    pool_id: UUID,
    owner: TenantContext,
    agent_session_id: UUID,
) -> None:
    """The session's workspace, made on the host and bound to it, as a
    prepare leaves it."""
    workspace = await provider.prepare(owner.org_id, agent_session_id, KIND.isolation)
    managers = api.container.managers
    await managers.hosts.place_session(owner, agent_session_id, pool_id)
    await managers.exec_relay.bind_workspace(
        owner, agent_session_id, UUID(host.credential.claimant_id), workspace.location
    )


def origin_of(agent_session_id: UUID) -> str:
    return f"http://{agent_session_id}.ports.test"


def forged(owner: TenantContext, agent_session_id: UUID, port: int, life: timedelta) -> str:
    """A handle signed with the platform's key, as no mint makes one."""
    grant = PortGrant(
        org_id=owner.org_id,
        agent_session_id=agent_session_id,
        port=port,
        viewer_id=owner.user_id,
        expires_at=utcnow() + life,
    )
    return signed(KEY.encode(), grant)


class Viewer:
    """A browser's WebSocket into the app, at a session's origin."""

    def __init__(self, app: FastAPI | None, agent_session_id: UUID, cookie: str | None) -> None:
        assert app is not None, "the stack serves its app"
        headers = [
            (b"host", f"{agent_session_id}.ports.test".encode()),
            (b"origin", origin_of(agent_session_id).encode()),
            (b"sec-websocket-key", b"dGhlIHNhbXBsZSBub25jZQ=="),
            (b"sec-websocket-version", b"13"),
        ]
        if cookie is not None:
            headers.append((b"cookie", cookie.encode()))
        self._scope = {
            "type": "websocket",
            "asgi": {"version": "3.0"},
            "http_version": "1.1",
            "scheme": "ws",
            "path": "/live",
            "raw_path": b"/live",
            "query_string": b"",
            "headers": headers,
            "subprotocols": ["hmr"],
            "server": ("ports.test", 80),
            "client": ("127.0.0.1", 123),
            "root_path": "",
        }
        self._app = app
        self._in: asyncio.Queue[Message] = asyncio.Queue()
        self._out: asyncio.Queue[Message] = asyncio.Queue()
        self._task: asyncio.Future[None] | None = None

    async def _receive(self) -> Message:
        return await self._in.get()

    async def _send(self, message: Message) -> None:
        await self._out.put(message)

    async def open(self) -> Message:
        """What the gateway answers the open with: its accept, or its close."""
        await self._in.put({"type": "websocket.connect"})
        self._task = asyncio.ensure_future(self._app(self._scope, self._receive, self._send))
        return await self._next()

    async def _next(self) -> Message:
        """The app's next message; what it raised, when it ends with none."""
        assert self._task is not None
        message = asyncio.ensure_future(self._out.get())
        await asyncio.wait({message, self._task}, timeout=10, return_when=asyncio.FIRST_COMPLETED)
        if not message.done():
            message.cancel()
            if self._task.done():
                self._task.result()
            raise TimeoutError("the app sent nothing")
        return message.result()

    async def heard(self) -> Message:
        """The app's next message, unasked."""
        return await self._next()

    async def say(self, text: str | None = None, data: bytes | None = None) -> Message:
        message: Message = {"type": "websocket.receive"}
        message["text" if text is not None else "bytes"] = text if text is not None else data
        await self._in.put(message)
        return await self._next()

    async def close(self) -> None:
        await self._in.put({"type": "websocket.disconnect", "code": 1000})
        assert self._task is not None
        await asyncio.wait_for(self._task, 10)


class Balancer(httpx.AsyncBaseTransport):
    """What stands between a host and the API in a deployment: it closes a
    relay's call that carries no byte for `idle` seconds, as a load
    balancer closes a connection idle past its timeout, and closes the
    calls a case names when it says so."""

    def __init__(self, inner: httpx.AsyncBaseTransport, idle: float | None = None) -> None:
        self._inner = inner
        self._idle = idle
        self._cut: dict[str, asyncio.Event] = {"fetch": asyncio.Event(), "answer": asyncio.Event()}
        self.closed: list[str] = []

    def cut(self, call: str) -> None:
        self._cut[call].set()

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        if "/hosts/me/relays/" not in request.url.path:
            return await self._inner.handle_async_request(request)
        if request.method == "POST":
            request.stream = _Watched(self, "answer", request.stream)  # type: ignore[arg-type]
        response = await self._inner.handle_async_request(request)
        if request.method == "GET":
            response.stream = _Watched(self, "fetch", response.stream)  # type: ignore[arg-type]
        return response

    async def watched(self, call: str, chunks: AsyncIterator[bytes]) -> AsyncIterator[bytes]:
        while True:
            chunk = asyncio.ensure_future(_next_of(chunks))
            cut = asyncio.ensure_future(self._cut[call].wait())
            done, _ = await asyncio.wait(
                {chunk, cut}, timeout=self._idle, return_when=asyncio.FIRST_COMPLETED
            )
            cut.cancel()
            if chunk not in done:
                chunk.cancel()
                self.closed.append(f"{call}: {'cut' if done else 'idle'}")
                raise httpx.ReadError(f"the balancer closed the relay's {call}")
            data = chunk.result()
            if data is None:
                return
            yield data


async def _next_of(chunks: AsyncIterator[bytes]) -> bytes | None:
    try:
        return await anext(chunks)
    except StopAsyncIteration:
        return None


class _Watched(httpx.AsyncByteStream):
    def __init__(self, balancer: Balancer, call: str, inner: Any) -> None:
        self._balancer = balancer
        self._call = call
        self._inner = inner

    async def __aiter__(self) -> AsyncIterator[bytes]:
        async for data in self._balancer.watched(self._call, aiter(self._inner)):
            yield data

    async def aclose(self) -> None:
        await self._inner.aclose()


class OneWrite:
    """A WebSocket server in the workspace that answers the handshake and
    sends its first message in one write, as a dev server sends its state
    the moment a socket opens. It reads nothing after the handshake."""

    def __init__(self, first: bytes) -> None:
        self.reader = asyncio.StreamReader()
        self._first = first
        self._request = b""

    def write(self, data: bytes) -> None:
        if self._request.endswith(b"\r\n\r\n"):
            return
        self._request += data
        found = re.search(rb"(?i)sec-websocket-key: *(\S+)", self._request)
        if not self._request.endswith(b"\r\n\r\n") or found is None:
            return
        accept = accept_key(found.group(1).decode()).encode()
        self.reader.feed_data(
            b"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\n"
            b"Connection: Upgrade\r\nSec-WebSocket-Accept: " + accept + b"\r\n\r\n"
            b"\x81" + bytes([len(self._first)]) + self._first
        )

    async def drain(self) -> None:
        return None

    def close(self) -> None:
        self.reader.feed_eof()


class Listened:
    """Every listening socket opened while a case watches."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.opened: list[str] = []
        listen = socket.socket.listen
        create_server = asyncio.base_events.BaseEventLoop.create_server
        create_unix_server = asyncio.base_events.BaseEventLoop.create_unix_server

        def listening(sock: socket.socket, *args: Any) -> None:
            self.opened.append(f"listen {sock.getsockname()}")
            listen(sock, *args)

        def recorded(name: str, real: Callable[..., Any]) -> Callable[..., Any]:
            def call(*args: Any, **kwargs: Any) -> Any:
                self.opened.append(name)
                return real(*args, **kwargs)

            return call

        monkeypatch.setattr(socket.socket, "listen", listening)
        monkeypatch.setattr(
            asyncio.base_events.BaseEventLoop,
            "create_server",
            recorded("create_server", create_server),
        )
        monkeypatch.setattr(
            asyncio.base_events.BaseEventLoop,
            "create_unix_server",
            recorded("create_unix_server", create_unix_server),
        )


async def test_a_request_to_a_port_is_refused_at_the_gateway_unless_its_handle_is_live(
    api: Stack,
    tmp_path: Path,
    served: tuple[Workspace, int],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    workspace, port = served
    owner = api.owner
    host, provider, pool_id = await a_host(api, tmp_path)
    mine = await a_session(api, owner)
    other = await a_session(api, owner)
    silent = await a_session(api, owner, SILENT.name)
    for agent_session_id in (mine, other, silent):
        await held_on(api, host, provider, pool_id, owner, agent_session_id)
    asked: list[RelayAskView] = []
    carry = host.ports.carry
    monkeypatch.setattr(host.ports, "carry", lambda ask: (asked.append(ask), carry(ask))[1])
    listening = asyncio.ensure_future(host.listen())
    watch = api.container.services.get_watch_service()

    # Another tenant's session of the same kind, and its handle.
    stranger, _ = await api.container.managers.tenancy.bootstrap(
        seed_request(),
        "Bolt",
        "bolt",
        "bea@bolt.test",
        "Bea",
    )
    theirs = await a_session(api, stranger)
    their_handle = forged(stranger, theirs, port, timedelta(minutes=5))

    handles = {
        "no handle": None,
        "a lapsed handle": forged(owner, mine, port, -timedelta(seconds=1)),
        "another session's handle": (await watch.open_port(owner, other)).handle,
        "another tenant's handle": their_handle,
        "a handle to a port the kind does not declare": forged(
            owner, mine, port + 1, timedelta(minutes=5)
        ),
        "a handle no key of the platform signed": forged(owner, mine, port, timedelta(0))[:-4]
        + "AAAA",
    }
    async with httpx.AsyncClient(transport=api.transport, base_url=origin_of(mine)) as viewer:
        for why, handle in handles.items():
            first = await viewer.get("/", params=None if handle is None else {PORT_HANDLE: handle})
            assert first.status_code == 401, (why, first.status_code, first.text)
            assert first.json()["error"]["code"] == "port_refused", why
            cookie = {} if handle is None else {"cookie": f"{PORT_HANDLE}={handle}"}
            again = await viewer.get("/", headers=cookie)
            assert again.status_code == 401, (why, again.text)
        # A session whose kind declares no port mints no handle, and serves none.
        with pytest.raises(Exception, match="declares no port"):
            await watch.open_port(owner, silent)
    for handle in (None, handles["a lapsed handle"], their_handle):
        socket_ = Viewer(api.app, mine, None if handle is None else f"{PORT_HANDLE}={handle}")
        closed = await socket_.open()
        assert closed["type"] == "websocket.close" and closed["code"] == 1008, closed

    assert asked == [], "nothing of a refused request reaches the host"
    assert workspace.seen == [], "nor the workspace"
    listening.cancel()


async def test_a_live_handle_reaches_the_port_http_and_websocket_and_the_host_never_listens(
    api: Stack,
    tmp_path: Path,
    served: tuple[Workspace, int],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    workspace, port = served
    owner = api.owner
    host, provider, pool_id = await a_host(api, tmp_path)
    mine = await a_session(api, owner)
    await held_on(api, host, provider, pool_id, owner, mine)
    listened = Listened(monkeypatch)
    listening = asyncio.ensure_future(host.listen())

    async with httpx.AsyncClient(transport=api.transport, base_url="http://test") as client:
        member = await sign_in_as(client, api.container, api.email, owner.org_id)
        minted = await client.post(f"/v1/agent-sessions/{mine}/port", headers=member)
    assert minted.status_code == 200, minted.text
    read = minted.json()
    assert read["port"] == port and read["url"].startswith(f"{origin_of(mine)}/?{PORT_HANDLE}=")
    binding = await api.container.managers.exec_relay.binding_of(owner, mine)
    assert binding is not None and binding.held_until is not None, "the handle holds the instance"

    async with httpx.AsyncClient(transport=api.transport) as viewer:
        first = await viewer.get(read["url"])
        assert first.status_code == 303 and first.headers["location"] == "/"
        assert viewer.cookies.get(PORT_HANDLE) == read["handle"], (
            "the handle is the origin's cookie"
        )
        page = await viewer.get(f"{origin_of(mine)}/notes?q=1", headers={"authorization": "x"})
        assert page.status_code == 200, page.text
        assert page.text == "GET /notes"
        posted = await viewer.post(f"{origin_of(mine)}/echo", content=b"a body")
        assert posted.text == "POST /echo a body"
        assert "theme=dark" in page.headers.get_list("set-cookie")[0]
        assert all(PORT_HANDLE not in value for value in page.headers.get_list("set-cookie"))

    socket_ = Viewer(api.app, mine, f"{PORT_HANDLE}={read['handle']}")
    opened = await socket_.open()
    assert (opened["type"], opened["subprotocol"]) == ("websocket.accept", "hmr"), opened
    assert (await socket_.say("ping"))["text"] == "heard ping"
    assert (await socket_.say(data=b"\x00\x01"))["bytes"] == b"heard \x00\x01"
    await socket_.close()

    for seen in workspace.seen:
        carried = " ".join([seen["query"], *seen["headers"].values()])
        assert read["handle"] not in carried, "the handle never reaches the workspace"
        assert "authorization" not in seen["headers"]
    assert len(workspace.seen) == 3
    await host.ports.idle()
    assert listened.opened == [], "the host opens no listening socket"
    listening.cancel()


async def test_a_session_on_a_host_that_serves_no_port_gets_no_handle_and_its_host_no_ask(
    api: Stack,
    tmp_path: Path,
    served: tuple[Workspace, int],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A host advertises that it serves ports only when its owner's ceilings
    say so. For a session another host holds, as one of a release before
    ports holds it, the platform mints no handle, holds nothing, and
    refuses a request at the gateway: the host is sent no ask it could not
    read, and nothing reaches the workspace."""
    workspace, port = served
    owner = api.owner
    host, provider, pool_id = await a_host(api, tmp_path, serves_ports=False)
    advertised = host.probed.advertisement.model_dump(mode="json")["capabilities"]
    assert "ports" not in advertised, advertised
    mine = await a_session(api, owner)
    await held_on(api, host, provider, pool_id, owner, mine)
    asked: list[RelayAskView] = []
    carry = host.ports.carry
    monkeypatch.setattr(host.ports, "carry", lambda ask: (asked.append(ask), carry(ask))[1])
    listening = asyncio.ensure_future(host.listen())

    with pytest.raises(PortUnserved, match="serves no port"):
        await api.container.services.get_watch_service().open_port(owner, mine)
    binding = await api.container.managers.exec_relay.binding_of(owner, mine)
    assert binding is not None and binding.held_until is None, "nothing holds the instance"
    handle = forged(owner, mine, port, timedelta(minutes=5))
    async with httpx.AsyncClient(transport=api.transport, base_url=origin_of(mine)) as viewer:
        page = await viewer.get("/", headers={"cookie": f"{PORT_HANDLE}={handle}"})
    assert page.status_code == 503, page.text
    assert page.json()["error"]["code"] == "port_unserved"
    closed = await Viewer(api.app, mine, f"{PORT_HANDLE}={handle}").open()
    assert (closed["type"], closed["code"]) == ("websocket.close", 1008), closed
    assert asked == [] and workspace.seen == [], "the host is asked nothing"
    listening.cancel()


async def test_a_control_message_of_a_kind_the_host_does_not_read_is_skipped(
    api: Stack, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A kind a later release sends is logged and skipped: the host listens
    on, and the wake after it still reaches it."""
    host, _, _ = await a_host(api, tmp_path)
    lines = b'{"kind": "a_later_kind", "id": null}\n{"kind": "wake"}\n'

    def control(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1/hosts/me/control"
        return httpx.Response(200, content=lines)

    stream = httpx.MockTransport(control)
    monkeypatch.setattr(
        host,
        "client",
        lambda: ApiClient("http://test", app="api", app_version="host@test", transport=stream),
    )
    await asyncio.wait_for(host.listen(), 5)
    assert host.woken.is_set()


async def test_the_query_reaches_the_workspace_byte_for_byte_but_the_handle(
    api: Stack,
    tmp_path: Path,
    served: tuple[Workspace, int],
) -> None:
    """A dev server reads a bare flag apart from an empty value, and a slash
    apart from its escape: the gateway takes the handle's pair out of the
    query, and passes every other byte as the viewer sent it."""
    workspace, _ = served
    owner = api.owner
    host, provider, pool_id = await a_host(api, tmp_path)
    mine = await a_session(api, owner)
    await held_on(api, host, provider, pool_id, owner, mine)
    listening = asyncio.ensure_future(host.listen())
    handle = (await api.container.services.get_watch_service().open_port(owner, mine)).handle
    queries = (
        "vue&type=style&index=0&lang.css",
        "worker",
        "worker_file&type=module",
        "import&url=/src/main.ts&t=1&&",
    )

    async with httpx.AsyncClient(transport=api.transport) as viewer:
        first = await viewer.get(f"{origin_of(mine)}/App.vue?vue&{PORT_HANDLE}={handle}&lang.css")
        assert first.status_code == 303, first.text
        assert first.headers["location"] == "/App.vue?vue&lang.css"
        for query in queries:
            page = await viewer.get(f"{origin_of(mine)}/module.js?{query}")
            assert page.status_code == 200, page.text
            assert workspace.seen[-1]["query"] == query
    listening.cancel()


async def test_a_message_the_server_sends_with_its_handshake_reaches_the_viewer(
    api: Stack,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The frames that come in the same read as the server's 101 are the
    socket's first, never lost: a dev server's hot-reload state comes so."""
    owner = api.owner
    host, provider, pool_id = await a_host(api, tmp_path)
    mine = await a_session(api, owner)
    await held_on(api, host, provider, pool_id, owner, mine)
    server = OneWrite(b'{"type":"connected"}')

    async def dial(mode: ProviderMode, location: str, port: int) -> Conduit:
        return Conduit(server.reader, server)

    monkeypatch.setattr(host.ports, "_dial", dial)
    listening = asyncio.ensure_future(host.listen())
    handle = (await api.container.services.get_watch_service().open_port(owner, mine)).handle

    socket_ = Viewer(api.app, mine, f"{PORT_HANDLE}={handle}")
    opened = await socket_.open()
    assert opened["type"] == "websocket.accept", opened
    assert (await socket_.heard())["text"] == '{"type":"connected"}'
    await socket_.close()
    listening.cancel()


async def a_relayed_socket(
    api: Stack, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, balancer: Balancer
) -> tuple[HostAgent, Viewer, asyncio.Future[None]]:
    """A member's socket to the port, open through a host whose calls cross
    `balancer`, at a keepalive spacing well within its idle timeout, as in
    a deployment."""
    owner = api.owner
    host, provider, pool_id = await a_host(api, tmp_path)
    mine = await a_session(api, owner)
    await held_on(api, host, provider, pool_id, owner, mine)
    relays = api.container.services.get_exec_relay_service()
    monkeypatch.setattr(relays, "_poll", timedelta(seconds=0.1))
    monkeypatch.setattr(api, "transport", balancer)
    listening = asyncio.ensure_future(host.listen())
    handle = (await api.container.services.get_watch_service().open_port(owner, mine)).handle
    socket_ = Viewer(api.app, mine, f"{PORT_HANDLE}={handle}")
    opened = await socket_.open()
    assert opened["type"] == "websocket.accept", opened
    assert (await socket_.say("before"))["text"] == "heard before"
    return host, socket_, listening


async def test_a_quiet_relay_carries_its_next_message_both_ways_past_an_idle_timeout(
    api: Stack,
    tmp_path: Path,
    served: tuple[Workspace, int],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A balancer that closes a call idle for half a second closes neither of
    the host's calls while the socket is quiet three times as long: each
    carries a keepalive the other side discards."""
    balancer = Balancer(api.transport, idle=0.5)
    host, socket_, listening = await a_relayed_socket(api, tmp_path, monkeypatch, balancer)

    await asyncio.sleep(1.5)
    assert (await socket_.say("after"))["text"] == "heard after"
    assert (await socket_.say(data=b"\x02"))["bytes"] == b"heard \x02"
    assert balancer.closed == []
    await socket_.close()
    await asyncio.wait_for(host.ports.idle(), 5)
    listening.cancel()


async def test_an_answer_call_that_breaks_ends_its_relay_and_closes_the_viewers_socket(
    api: Stack,
    tmp_path: Path,
    served: tuple[Workspace, int],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Nothing the port sends waits for a call that is gone: the host ends the
    relay at once, not at its handle's end, and closes its connection to the
    port; the viewer's socket closes, so its page opens the next."""
    workspace, _ = served
    balancer = Balancer(api.transport)
    host, socket_, listening = await a_relayed_socket(api, tmp_path, monkeypatch, balancer)

    balancer.cut("answer")
    closed = await socket_.heard()
    assert (closed["type"], closed["code"]) == ("websocket.close", 1011), closed
    await asyncio.wait_for(host.ports.idle(), 5)
    for _ in range(500):
        if workspace.sockets_ended:
            break
        await asyncio.sleep(0.01)
    assert workspace.sockets_ended == 1, "the host closed its connection to the port"
    assert balancer.closed == ["answer: cut"]
    listening.cancel()
