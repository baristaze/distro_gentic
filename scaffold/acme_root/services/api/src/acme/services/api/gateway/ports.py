"""The gateway's side of a workspace's port: every request whose host name
is a session's own origin, its session's id one label before the origin
the deployment sets for ports, reaches this route and no other, ahead of
every route of the API, inside every middleware: so the API answers no
call on a session's origin, and a session's origin serves only its port.

A request carries its handle in the query at first, and the gateway trades
it for a cookie on that origin alone, for no longer than the handle lasts,
and sends the viewer on without it. Every later request carries the
cookie. The watch admits it (`admit_port`): the handle's signature, its
expiry, its session, the port its kind still declares, and a host that
holds the workspace; anything else is refused here, and no byte of it
reaches a host. An admitted request is asked of that host on its control
stream, its frames go to the host's fetch, and the workspace's answer
comes back from the host's answer, over the shared cache, whichever of the
gateway's processes each call reaches (`realtime/port_relay.py`). An HTTP
request is one exchange; a WebSocket lasts until either side closes it,
or its handle lapses. The handle never reaches the workspace: its cookie
is taken out of what the gateway passes on, and a cookie of its name the
workspace sets is never passed back."""

import asyncio
import contextlib
import logging
from collections.abc import Iterable
from datetime import timedelta
from http.cookies import CookieError, SimpleCookie
from typing import Any
from urllib.parse import parse_qsl, unquote_plus
from uuid import UUID

from fastapi import FastAPI
from starlette.requests import HTTPConnection, Request
from starlette.responses import Response
from starlette.routing import BaseRoute, Match, NoMatchFound
from starlette.types import Receive, Scope, Send
from starlette.websockets import WebSocket, WebSocketDisconnect

from acme.infra.port_relay import (
    BODY_PART,
    MAX_FRAME,
    AnswerHead,
    Closed,
    FrameKind,
    RelayBroken,
    RequestHead,
    frame,
    head,
    parsed,
    passed_on,
    split,
)
from acme.om.base import new_id, utcnow
from acme.om.exceptions import OmException
from acme.om.watch.exceptions import PortRefused
from acme.om.watch.relay import RelayLegInterface, Side
from acme.om.watch.rules import PORT_HANDLE, port_host, session_of
from acme.om.watch.types.port import PortAdmission, RelayAsk, RelayMode
from acme.services.api.gateway.auth import request_context
from acme.services.api.gateway.errors import presented
from acme.services.api.gateway.platform_resolve import watch_service
from acme.services.api.services.watch import WatchServiceInterface

log = logging.getLogger(__name__)

SESSION_KEY = "acme.port_session"
"""Where the session a request's host name names rides in its scope."""

ANSWER_WAIT = timedelta(seconds=30)
"""How long the gateway waits for the workspace's answer to start: a host
that does not answer by then fails the request, 504."""

MAX_BODY = 8 * 1024 * 1024
"""The most bytes of a request body the gateway carries to a port."""

LAPSED = 1008
"""The code a WebSocket closes with when its handle lapses, or a request to
open one is refused: a policy the viewer can meet again with a new
handle."""

DROPPED = frozenset({"host", "content-length", "authorization"})
"""The request headers the gateway never passes on: the host sends its own
`host` and framing, and a viewer's credential never reaches a workspace."""


class PortOrigins(BaseRoute):
    """Matches every request, HTTP or WebSocket, whose host name is a
    session's own origin under `under`, and nothing else."""

    def __init__(self, under: str) -> None:
        self._under = under

    def matches(self, scope: Scope) -> tuple[Match, Scope]:
        if scope["type"] not in ("http", "websocket"):
            return Match.NONE, {}
        host = _header(scope, b"host")
        agent_session_id = None if host is None else session_of(host, self._under)
        if agent_session_id is None:
            return Match.NONE, {}
        return Match.FULL, {SESSION_KEY: agent_session_id}

    def url_path_for(self, name: str, /, **path_params: Any) -> Any:
        raise NoMatchFound(name, path_params)

    async def handle(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http":
            await _http(scope, receive, send)
        else:
            await _websocket(scope, receive, send)


def with_ports(app: FastAPI) -> FastAPI:
    """The API with a session's origin served ahead of every route, when its
    settings name an origin for ports; as it is when they name none."""
    origin = app.state.container.settings.port_origin
    if origin is not None:
        app.router.routes.insert(0, PortOrigins(port_host(origin)))
    return app


def _header(scope: Scope, name: bytes) -> str | None:
    for key, value in scope["headers"]:
        if key == name:
            return str(value.decode("latin-1"))
    return None


def _query(scope: Scope) -> list[tuple[str, str]]:
    return parse_qsl(scope["query_string"].decode("latin-1"), keep_blank_values=True)


def _target(scope: Scope) -> str:
    """The path and the query the workspace's server reads, byte for byte as
    the viewer sent them, with only the handle's pairs taken out: a dev
    server reads a bare flag, such as `?worker`, apart from `?worker=`."""
    query = scope["query_string"].decode("latin-1")
    kept = [pair for pair in query.split("&") if _name(pair) != PORT_HANDLE] if query else []
    path = scope.get("raw_path", scope["path"].encode()).decode("latin-1") or "/"
    return path + ("?" + "&".join(kept) if kept else "")


def _name(pair: str) -> str:
    """A query pair's name, decoded as `parse_qsl` reads it, so the pair the
    handle is read from is the pair taken out."""
    return unquote_plus(pair.partition("=")[0])


def _cookies(scope: Scope) -> tuple[list[str], str | None]:
    """The handles the request's cookies carry, each one a cookie of the
    handle's name, and the cookie header with them taken out, or None when
    it holds nothing else."""
    handles: list[str] = []
    kept: list[str] = []
    for key, value in scope["headers"]:
        if key != b"cookie":
            continue
        for pair in value.decode("latin-1").split(";"):
            name, _, rest = pair.strip().partition("=")
            if name == PORT_HANDLE:
                handles.append(rest)
            elif name:
                kept.append(pair.strip())
    return handles, "; ".join(kept) or None


def _passed(scope: Scope) -> list[tuple[str, str]]:
    """The viewer's headers the workspace's server reads: none of one
    connection, no credential, and no handle."""
    headers = [
        (key.decode("latin-1"), value.decode("latin-1"))
        for key, value in scope["headers"]
        if key != b"cookie"
    ]
    _, cookie = _cookies(scope)
    if cookie is not None:
        headers.append(("cookie", cookie))
    return passed_on(headers, DROPPED)


def _answered(headers: Iterable[tuple[str, str]]) -> list[tuple[bytes, bytes]]:
    """The workspace's headers the viewer reads: none of one connection, and
    no cookie of the handle's name, which would put another handle in the
    viewer's."""
    kept: list[tuple[bytes, bytes]] = []
    for name, value in passed_on(list(headers)):
        if name.lower() == "set-cookie" and _sets_handle(value):
            continue
        kept.append((name.lower().encode("latin-1"), value.encode("latin-1")))
    return kept


def _sets_handle(value: str) -> bool:
    try:
        cookie = SimpleCookie(value)
    except CookieError:
        return True
    return PORT_HANDLE in cookie or not cookie


async def _admitted(
    watch: WatchServiceInterface, scope: Scope, handles: list[str], agent_session_id: UUID
) -> tuple[PortAdmission, str]:
    """The first handle the watch admits, and the handle itself. A request
    may carry several cookies of the name, as when another origin under the
    same domain set one: each is tried, and none admits more than its own."""
    if not handles:
        raise PortRefused("a request to a port carries its handle")
    rctx = request_context(HTTPConnection(scope), None, None)
    refused: PortRefused | None = None
    for handle in handles:
        try:
            return await watch.admit_port(rctx, handle, agent_session_id), handle
        except PortRefused as refusal:
            refused = refusal
    assert refused is not None
    raise refused


def _refusal(scope: Scope, error: OmException) -> Response:
    """The refusal in the API's envelope, its request id with it."""
    return presented(Request(scope), error, {"cache-control": "no-store"})


def _handle_cookie(response: Response, scope: Scope, handle: str, seconds: int) -> None:
    """The handle as a cookie on the session's origin alone: no domain, so no
    other origin reads it; for no longer than the handle lasts; and never
    read by the page's own scripts."""
    secure = scope.get("scheme") in ("https", "wss")
    response.set_cookie(
        PORT_HANDLE,
        handle,
        max_age=max(seconds, 0),
        path="/",
        httponly=True,
        secure=secure,
        samesite="none" if secure else "lax",
        partitioned=secure,
    )


async def _http(scope: Scope, receive: Receive, send: Send) -> None:
    request = Request(scope, receive)
    watch = watch_service(request)
    agent_session_id: UUID = scope[SESSION_KEY]
    given = [value for key, value in _query(scope) if key == PORT_HANDLE]
    cookies, _ = _cookies(scope)
    try:
        admission, handle = await _admitted(watch, scope, given[-1:] or cookies, agent_session_id)
        relay = watch.port_relay()
    except OmException as error:
        await _refusal(scope, error)(scope, receive, send)
        return
    grant = admission.grant
    if given:
        # The first request: its handle becomes the origin's cookie, and the
        # viewer is sent on without it, so it leaves no trace in a history.
        moved = Response(status_code=303, headers={"location": _target(scope)})
        moved.headers["cache-control"] = "no-store"
        left = (grant.expires_at - utcnow()).total_seconds()
        _handle_cookie(moved, scope, handle, int(left))
        await moved(scope, receive, send)
        return
    body = bytearray()
    async for chunk in request.stream():
        body += chunk
        if len(body) > MAX_BODY:
            await Response(
                f"a request to a port carries at most {MAX_BODY} bytes", status_code=413
            )(scope, receive, send)
            return
    relay_id = new_id()
    org_id = grant.org_id
    to_host = relay.leg(org_id, relay_id, Side.TO_HOST)
    back = relay.leg(org_id, relay_id, Side.TO_VIEWER)
    started = False
    try:
        await to_host.send(
            head(RequestHead(method=scope["method"], target=_target(scope), headers=_passed(scope)))
        )
        for start in range(0, len(body), BODY_PART):
            await to_host.send(frame(FrameKind.BODY, bytes(body[start : start + BODY_PART])))
        await to_host.send(frame(FrameKind.END))
        await relay.ask(org_id, admission.host_id, _ask(relay_id, admission, RelayMode.HTTP))
        kind, payload = split(await back.receive(min(utcnow() + ANSWER_WAIT, grant.expires_at)))
        if kind is FrameKind.CLOSE:
            closed = parsed(payload, Closed)
            await Response(closed.reason, status_code=502)(scope, receive, send)
            return
        if kind is not FrameKind.HEAD:
            raise RelayBroken("an answer starts with its head")
        answer = parsed(payload, AnswerHead)
        await send(
            {
                "type": "http.response.start",
                "status": answer.status,
                "headers": _answered(answer.headers),
            }
        )
        started = True
        while True:
            kind, payload = split(await back.receive(grant.expires_at))
            if kind is FrameKind.BODY:
                await send({"type": "http.response.body", "body": payload, "more_body": True})
            elif kind is FrameKind.END:
                await send({"type": "http.response.body", "body": b"", "more_body": False})
                return
            else:
                raise RelayBroken("an answer's body ends with its end")
    except TimeoutError:
        if started:
            raise
        await Response("the workspace's host did not answer", status_code=504)(scope, receive, send)
    except RelayBroken as broken:
        if started:
            raise
        await Response(str(broken), status_code=502)(scope, receive, send)
    finally:
        await relay.end(admission.host_id, relay_id)


def _ask(relay_id: UUID, admission: PortAdmission, mode: RelayMode) -> RelayAsk:
    grant = admission.grant
    return RelayAsk(
        relay_id=relay_id,
        agent_session_id=grant.agent_session_id,
        port=grant.port,
        mode=mode,
        expires_at=grant.expires_at,
    )


async def _websocket(scope: Scope, receive: Receive, send: Send) -> None:
    socket = WebSocket(scope, receive, send)
    watch = watch_service(socket)
    agent_session_id: UUID = scope[SESSION_KEY]
    given = [value for key, value in _query(scope) if key == PORT_HANDLE]
    cookies, _ = _cookies(scope)
    try:
        admission, _ = await _admitted(watch, scope, given[-1:] or cookies, agent_session_id)
        relay = watch.port_relay()
    except OmException as error:
        await socket.close(LAPSED, str(error)[:123])
        return
    grant = admission.grant
    relay_id = new_id()
    to_host = relay.leg(grant.org_id, relay_id, Side.TO_HOST)
    back = relay.leg(grant.org_id, relay_id, Side.TO_VIEWER)
    try:
        await to_host.send(
            head(
                RequestHead(
                    method="GET",
                    target=_target(scope),
                    headers=_passed(scope),
                    subprotocols=list(scope.get("subprotocols", [])),
                )
            )
        )
        await relay.ask(
            grant.org_id, admission.host_id, _ask(relay_id, admission, RelayMode.WEBSOCKET)
        )
        kind, payload = split(await back.receive(min(utcnow() + ANSWER_WAIT, grant.expires_at)))
        answer = parsed(payload, AnswerHead) if kind is FrameKind.HEAD else None
        if answer is None or answer.status != 101:
            await socket.close(1011, "the workspace's server did not take the socket")
            return
        await socket.accept(subprotocol=answer.subprotocol)
        await _carry(socket, to_host, back, (grant.expires_at - utcnow()).total_seconds())
    except (TimeoutError, RelayBroken) as failed:
        log.info("a relayed socket to session %s ended: %s", agent_session_id, failed)
        with contextlib.suppress(RuntimeError):
            await socket.close(1011, "the workspace's host did not answer")
    finally:
        await relay.end(admission.host_id, relay_id)


async def _carry(
    socket: WebSocket, to_host: RelayLegInterface, back: RelayLegInterface, left: float
) -> None:
    """Carries messages each way until a side closes, or the handle lapses:
    then the socket closes, and the host is told."""
    up = asyncio.ensure_future(_up(socket, to_host))
    down = asyncio.ensure_future(_down(socket, back))
    try:
        done, _ = await asyncio.wait(
            (up, down), timeout=max(left, 0), return_when=asyncio.FIRST_COMPLETED
        )
        if not done:
            await to_host.send(head(Closed(code=LAPSED, reason="the handle lapsed")))
            await socket.close(LAPSED, "the handle lapsed; open the next with a new one")
        for task in done:
            task.result()
    finally:
        for task in (up, down):
            task.cancel()
        await asyncio.gather(up, down, return_exceptions=True)


async def _up(socket: WebSocket, to_host: RelayLegInterface) -> None:
    while True:
        try:
            message = await socket.receive()
        except WebSocketDisconnect as gone:
            await to_host.send(head(Closed(code=gone.code)))
            return
        if message["type"] == "websocket.disconnect":
            await to_host.send(head(Closed(code=message.get("code", 1000))))
            return
        text, data = message.get("text"), message.get("bytes")
        payload = text.encode() if text is not None else (data or b"")
        if len(payload) > MAX_FRAME:
            await to_host.send(head(Closed(code=1009, reason="a message too large")))
            await socket.close(1009, "a message to a port carries at most 1 MiB")
            return
        await to_host.send(frame(FrameKind.TEXT if text is not None else FrameKind.BINARY, payload))


async def _down(socket: WebSocket, back: RelayLegInterface) -> None:
    while True:
        # The handle's lapse ends the carry above; a quiet socket waits.
        kind, payload = split(await back.receive(utcnow() + timedelta(days=1)))
        if kind is FrameKind.TEXT:
            await socket.send_text(payload.decode())
        elif kind is FrameKind.BINARY:
            await socket.send_bytes(payload)
        elif kind is FrameKind.CLOSE:
            closed = parsed(payload, Closed)
            await socket.close(closed.code, closed.reason)
            return
        else:
            raise RelayBroken("a socket carries messages and its close")
