"""A viewer's request to the port a workspace's kind declares, carried by
the host that holds the workspace (ADR 2080). The platform asks on the
control stream. The host fetches the request's frames, and sends the
workspace's answer back, over calls it opens outward, as it opens every
other, and passes the request to that one port of that one workspace: a
VM's or a directory's at its own loopback, a container's through a bridge
that `docker exec` runs inside it, since a container may have no network
the host reaches. The host never listens: no socket of a relay takes a
connection. A host whose owner's ceilings serve no port answers each ask
with that refusal, and dials nothing.

An HTTP request is one exchange, on a connection of its own that closes
with it. A WebSocket lasts until a side closes it or its ask's end comes,
whichever is first. Every relay ends by its ask's end, and the host
carries at most `RELAYS_AT_ONCE` at a time; the rest wait for a slot. An
ask the host has carried is never carried again, whichever stream told it
of it.

Each of the two calls carries a keepalive while it carries nothing else,
at the spacing the ask names, and the host discards the fetch's: a quiet
socket keeps both open past every idle timeout on their way. An answer
call that ends before its relay does ends the relay, and the connection
to the port with it, so nothing the port sends waits for a call that is
gone."""

import asyncio
import contextlib
import logging
from abc import ABC, abstractmethod
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping
from datetime import UTC, datetime
from typing import Protocol
from uuid import UUID

import h11
from websockets.client import ClientProtocol
from websockets.exceptions import InvalidState, ProtocolError
from websockets.frames import Frame, Opcode
from websockets.http11 import Response
from websockets.protocol import Event, State
from websockets.typing import Subprotocol
from websockets.uri import parse_uri

from acme.client.client import ApiClient
from acme.client.types.exec_relay import RelayAskView, RelayMode
from acme.infra.agent_workspaces import AgentWorkspaceProviderInterface, IsolationMode
from acme.infra.docker import docker_environment
from acme.infra.port_relay import (
    BODY_PART,
    MAX_FRAME,
    AnswerHead,
    Closed,
    FrameKind,
    RelayBroken,
    RequestHead,
    Unframer,
    frame,
    head,
    parsed,
    passed_on,
)

log = logging.getLogger(__name__)

RELAYS_AT_ONCE = 64
"""The most viewers' requests a host carries at a time."""

MAX_BODY = 8 * 1024 * 1024
"""The most bytes of a request body the host passes to a port, as the
gateway carries."""

LOOPBACK = "127.0.0.1"
"""Where a VM's or a directory's workspace serves its port: the loopback
of the machine it runs on."""

AT_LOOPBACK = frozenset({IsolationMode.VM, IsolationMode.HOST, IsolationMode.ACCOUNT})
"""The modes whose workspace serves its port at the host's own loopback. A
VM of the cloud pool is the session's own wall, so its loopback is the
workspace's."""

DROPPED = frozenset({"host", "content-length", "expect"})
"""The request headers the host never passes on: it frames each request
itself, to the port it dials."""

HANDSHAKE = frozenset(
    {
        "sec-websocket-key",
        "sec-websocket-version",
        "sec-websocket-extensions",
        "sec-websocket-protocol",
        "sec-websocket-accept",
    }
)
"""A WebSocket's handshake headers, which the host writes for its own."""

UNSENDABLE = frozenset({1005, 1006, 1015})
"""Close codes a side reports and never sends: passed on as a plain close."""

BRIDGE = """
import socket, sys, threading
connection = socket.create_connection(("127.0.0.1", int(sys.argv[1])))
def up():
    while True:
        data = sys.stdin.buffer.read1(65536)
        if not data:
            break
        connection.sendall(data)
    try:
        connection.shutdown(socket.SHUT_WR)
    except OSError:
        pass
threading.Thread(target=up, daemon=True).start()
while True:
    data = connection.recv(65536)
    if not data:
        break
    sys.stdout.buffer.write(data)
    sys.stdout.buffer.flush()
"""
"""What runs inside a container to reach its port: it dials the
container's own loopback and passes bytes between it and the host's
`docker exec`. It listens on nothing."""

BRIDGED = (
    'if command -v python3 >/dev/null 2>&1; then exec python3 -c "$0" "$1"; fi; '
    'exec bash -c \'exec 3<>"/dev/tcp/127.0.0.1/$0" && { cat <&3 & cat >&3; wait; }\' "$1"'
)
"""The bridge, by Python where the image holds it, else by bash's own
socket; an image with neither answers nothing, and the viewer reads why."""


class Unserved(Exception):
    """A request the host does not pass to the workspace: its reason is what
    the viewer reads."""


class PortsInterface(ABC):
    @abstractmethod
    def carry(self, ask: RelayAskView) -> None:
        """Starts carrying a viewer's request the control stream named,
        beside everything else the host runs."""
        ...

    @abstractmethod
    async def idle(self) -> None:
        """Waits until no request is carried."""
        ...


class _Writer(Protocol):
    def write(self, data: bytes) -> None: ...

    async def drain(self) -> None: ...

    def close(self) -> None: ...


class Conduit:
    """Bytes to and from a workspace's port: a connection the host dialed,
    or a bridge `docker exec` runs."""

    def __init__(
        self,
        reader: asyncio.StreamReader,
        writer: _Writer,
        process: asyncio.subprocess.Process | None = None,
    ) -> None:
        self._reader = reader
        self._writer = writer
        self._process = process

    async def send(self, data: bytes) -> None:
        if data:
            self._writer.write(data)
            await self._writer.drain()

    async def read(self) -> bytes:
        """The next bytes the port sends; none once it closed."""
        return await self._reader.read(BODY_PART)

    async def close(self) -> None:
        with contextlib.suppress(OSError, RuntimeError):
            self._writer.close()
        if self._process is not None and self._process.returncode is None:
            with contextlib.suppress(ProcessLookupError):
                self._process.kill()
            await self._process.wait()


async def dialed(mode: IsolationMode, location: str, port: int) -> Conduit:
    """A conduit to `port` of the workspace at `location`, opened outward;
    `Unserved` for a mode whose port the host cannot reach."""
    if mode in AT_LOOPBACK:
        try:
            reader, writer = await asyncio.open_connection(LOOPBACK, port)
        except OSError as error:
            raise Unserved(f"nothing in the workspace answers on port {port}") from error
        return Conduit(reader, writer)
    if mode is IsolationMode.CONTAINER:
        process = await asyncio.create_subprocess_exec(
            "docker",
            "exec",
            "-i",
            location,
            "sh",
            "-c",
            BRIDGED,
            BRIDGE,
            str(port),
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
            env=docker_environment(),
        )
        assert process.stdin is not None and process.stdout is not None
        return Conduit(process.stdout, process.stdin, process)
    raise Unserved(f"a {mode.value} workspace serves no port")


class Incoming:
    """The frames of a viewer's request, as the host's fetch reads them."""

    def __init__(self, chunks: AsyncIterator[bytes]) -> None:
        self._chunks = chunks
        self._frames = Unframer()
        self._ready: list[tuple[FrameKind, bytes]] = []

    async def next(self) -> tuple[FrameKind, bytes]:
        """The next frame, every keepalive skipped; `RelayBroken` when the
        fetch ends without it."""
        while not self._ready:
            try:
                chunk = await anext(self._chunks)
            except StopAsyncIteration:
                raise RelayBroken("the request ended before its end") from None
            found = self._frames.feed(chunk)
            self._ready.extend(each for each in found if each[0] is not FrameKind.PING)
        return self._ready.pop(0)


class Answer:
    """The frames of the workspace's answer, sent on as they are put, and a
    keepalive each `keepalive` seconds none is."""

    def __init__(self, keepalive: float) -> None:
        self._queue: asyncio.Queue[bytes | None] = asyncio.Queue()
        self._keepalive = keepalive
        self.ended = False

    async def put(self, data: bytes) -> None:
        if not self.ended:
            await self._queue.put(data)

    async def end(self, closed: Closed | None = None) -> None:
        """Ends the answer, with `closed` as its last frame."""
        if self.ended:
            return
        if closed is not None:
            await self._queue.put(head(closed))
        self.ended = True
        await self._queue.put(None)

    async def frames(self) -> AsyncIterator[bytes]:
        while True:
            try:
                data = await asyncio.wait_for(self._queue.get(), self._keepalive)
            except TimeoutError:
                yield frame(FrameKind.PING)
                continue
            if data is None:
                return
            yield data


class PortsRelayImpl(PortsInterface):
    """Carries each ask to the workspace it names, among those `workspaces`
    hold, through `client`'s calls, when `serves` lets it."""

    def __init__(
        self,
        client: Callable[[], ApiClient],
        workspaces: Mapping[IsolationMode, AgentWorkspaceProviderInterface],
        *,
        serves: bool,
        dial: Callable[[IsolationMode, str, int], Awaitable[Conduit]] = dialed,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._client = client
        self._workspaces = dict(workspaces)
        self._serves = serves
        self._dial = dial
        self._now = now
        self._slots = asyncio.Semaphore(RELAYS_AT_ONCE)
        self._carried: dict[UUID, datetime] = {}
        self._running: set[asyncio.Task[None]] = set()

    def carry(self, ask: RelayAskView) -> None:
        now = self._now()
        self._carried = {relay: end for relay, end in self._carried.items() if end > now}
        if ask.relay_id in self._carried or ask.expires_at <= now:
            return
        self._carried[ask.relay_id] = ask.expires_at
        task = asyncio.ensure_future(self._carry(ask))
        self._running.add(task)
        task.add_done_callback(self._running.discard)

    async def idle(self) -> None:
        while self._running:
            await asyncio.wait(set(self._running))

    async def _carry(self, ask: RelayAskView) -> None:
        try:
            async with self._slots:
                left = (ask.expires_at - self._now()).total_seconds()
                async with asyncio.timeout(max(left, 0)):
                    await self._relay(ask)
        except TimeoutError:
            log.info("relay %s ended with its handle", ask.relay_id)
        except Exception:
            log.exception("relay %s to session %s failed", ask.relay_id, ask.agent_session_id)

    async def _relay(self, ask: RelayAskView) -> None:
        answer = Answer(ask.keepalive_seconds)
        async with self._client() as client:
            sending = asyncio.ensure_future(client.answer_relay(ask.relay_id, answer.frames()))
            serving = asyncio.ensure_future(self._serve(ask, client, answer))
            try:
                await asyncio.wait((sending, serving), return_when=asyncio.FIRST_COMPLETED)
                if serving.done():
                    serving.result()
            finally:
                if not serving.done():
                    # The answer call ended first, as when it broke: what the
                    # port sends would reach no one, so the relay ends here,
                    # and its connection to the port with it.
                    serving.cancel()
                    await asyncio.gather(serving, return_exceptions=True)
                await answer.end()
                await sending

    async def _serve(self, ask: RelayAskView, client: ApiClient, answer: Answer) -> None:
        """Carries the request to the port and its answer back, ending the
        answer with why it could not."""
        try:
            if not self._serves:
                raise Unserved("this host's owner lets it serve no port")
            # The fetch closes with the relay, however it ends.
            async with contextlib.aclosing(client.relay_request(ask.relay_id)) as fetched:
                incoming = Incoming(fetched)
                if ask.mode is RelayMode.websocket:
                    await self._websocket(ask, incoming, answer)
                else:
                    await self._http(ask, incoming, answer)
        except (Unserved, RelayBroken) as failed:
            await answer.end(Closed(code=1011, reason=_reason(str(failed))))
        except Exception:
            await answer.end(Closed(code=1011, reason="the host failed to carry the request"))
            raise

    async def _workspace(self, ask: RelayAskView) -> tuple[IsolationMode, str]:
        """Where the session's workspace is, among the instances this host
        holds."""
        for mode, provider in self._workspaces.items():
            for instance in await provider.held_instances():
                if instance.id == ask.agent_session_id:
                    return mode, instance.location
        raise Unserved(f"this host holds no live instance of session {ask.agent_session_id}")

    async def _http(self, ask: RelayAskView, incoming: Incoming, answer: Answer) -> None:
        kind, payload = await incoming.next()
        if kind is not FrameKind.HEAD:
            raise RelayBroken("a request starts with its head")
        request = parsed(payload, RequestHead)
        body = bytearray()
        while True:
            kind, payload = await incoming.next()
            if kind is FrameKind.END:
                break
            if kind is not FrameKind.BODY:
                raise RelayBroken("a request's body ends with its end")
            body += payload
            if len(body) > MAX_BODY:
                raise RelayBroken(f"a request to a port carries at most {MAX_BODY} bytes")
        mode, location = await self._workspace(ask)
        conduit = await self._dial(mode, location, ask.port)
        try:
            await _exchanged(conduit, ask.port, request, bytes(body), answer)
        finally:
            await conduit.close()

    async def _websocket(self, ask: RelayAskView, incoming: Incoming, answer: Answer) -> None:
        kind, payload = await incoming.next()
        if kind is not FrameKind.HEAD:
            raise RelayBroken("a socket starts with its head")
        request = parsed(payload, RequestHead)
        mode, location = await self._workspace(ask)
        conduit = await self._dial(mode, location, ask.port)
        try:
            socket = ClientProtocol(
                parse_uri(f"ws://localhost:{ask.port}{request.target}"),
                subprotocols=[Subprotocol(name) for name in request.subprotocols] or None,
                max_size=MAX_FRAME,
            )
            handshake = socket.connect()
            for name, value in passed_on(request.headers, DROPPED | HANDSHAKE):
                handshake.headers[name] = value
            socket.send_request(handshake)
            await _flushed(socket, conduit)
            status, early = await _opened(socket, conduit)
            if socket.state is not State.OPEN:
                await answer.put(head(AnswerHead(status=status)))
                await answer.end()
                return
            await answer.put(head(AnswerHead(status=101, subprotocol=socket.subprotocol)))
            await _carried(socket, conduit, incoming, answer, early)
        finally:
            await conduit.close()


async def _exchanged(
    conduit: Conduit, port: int, request: RequestHead, body: bytes, answer: Answer
) -> None:
    """One HTTP exchange with the port, its answer put as it is read."""
    connection = h11.Connection(h11.CLIENT, max_incomplete_event_size=64 * 1024)
    headers = [("host", f"localhost:{port}"), *passed_on(request.headers, DROPPED)]
    headers.append(("connection", "close"))
    if body or request.method not in ("GET", "HEAD", "DELETE", "OPTIONS"):
        headers.append(("content-length", str(len(body))))
    try:
        sent = connection.send(
            h11.Request(method=request.method, target=request.target, headers=headers)
        )
        if body:
            sent = (sent or b"") + (connection.send(h11.Data(data=body)) or b"")
        await conduit.send((sent or b"") + (connection.send(h11.EndOfMessage()) or b""))
    except h11.LocalProtocolError as error:
        raise RelayBroken(f"the request cannot be framed: {error}") from error
    except OSError as error:
        raise Unserved(f"nothing in the workspace answers on port {port}") from error
    started = False
    while True:
        try:
            event = connection.next_event()
            if event is h11.NEED_DATA:
                connection.receive_data(await conduit.read())
                continue
        except h11.RemoteProtocolError as error:
            if started:
                raise RelayBroken("the workspace's server broke its answer") from error
            raise Unserved(f"nothing in the workspace answers on port {port}") from error
        if isinstance(event, h11.Response):
            headers_back = [
                (name.decode("latin-1"), value.decode("latin-1")) for name, value in event.headers
            ]
            await answer.put(
                head(AnswerHead(status=event.status_code, headers=passed_on(headers_back)))
            )
            started = True
        elif isinstance(event, h11.Data):
            data = bytes(event.data)
            for start in range(0, len(data), BODY_PART):
                await answer.put(frame(FrameKind.BODY, data[start : start + BODY_PART]))
        elif isinstance(event, h11.EndOfMessage):
            await answer.put(frame(FrameKind.END))
            await answer.end()
            return
        elif isinstance(event, h11.ConnectionClosed):
            raise RelayBroken("the workspace's server closed before its answer ended")


async def _flushed(socket: ClientProtocol, conduit: Conduit) -> None:
    await conduit.send(b"".join(socket.data_to_send()))


async def _opened(socket: ClientProtocol, conduit: Conduit) -> tuple[int, list[Event]]:
    """Reads the server's answer to the handshake: its status, 101 when it
    took the socket, and what the server sent after it in the same read,
    such as its first message, which the socket carries first."""
    while True:
        data = await conduit.read()
        if data:
            socket.receive_data(data)
        else:
            socket.receive_eof()
        events = socket.events_received()
        for at, event in enumerate(events):
            if isinstance(event, Response):
                return event.status_code, events[at + 1 :]
        if not data:
            raise Unserved("the workspace's server closed before it answered the socket")


async def _carried(
    socket: ClientProtocol,
    conduit: Conduit,
    incoming: Incoming,
    answer: Answer,
    early: list[Event],
) -> None:
    """Messages each way, until a side closes: the other side is told. The
    server's `early` frames go to the viewer first."""
    up = asyncio.ensure_future(_up(socket, conduit, incoming))
    down = asyncio.ensure_future(_down(socket, conduit, answer, early))
    try:
        done, _ = await asyncio.wait((up, down), return_when=asyncio.FIRST_COMPLETED)
        if up in done and not down.done():
            # The viewer closed: the server's close, or its end, follows.
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(asyncio.shield(down), 5)
        for task in done:
            task.result()
    finally:
        for task in (up, down):
            task.cancel()
        await asyncio.gather(up, down, return_exceptions=True)
        await answer.end(Closed(code=1001, reason="the relay ended"))


async def _up(socket: ClientProtocol, conduit: Conduit, incoming: Incoming) -> None:
    while True:
        kind, payload = await incoming.next()
        if kind is FrameKind.TEXT:
            socket.send_text(payload)
        elif kind is FrameKind.BINARY:
            socket.send_binary(payload)
        elif kind is FrameKind.CLOSE:
            closed = parsed(payload, Closed)
            try:
                if closed.code in UNSENDABLE:
                    socket.send_close()
                else:
                    socket.send_close(closed.code, closed.reason)
            except InvalidState, ProtocolError:
                socket.send_close()
            await _flushed(socket, conduit)
            return
        else:
            raise RelayBroken("a socket carries messages and its close")
        await _flushed(socket, conduit)


async def _down(
    socket: ClientProtocol, conduit: Conduit, answer: Answer, events: list[Event]
) -> None:
    """The server's messages to the viewer: `events`, read already, then
    each as it comes, until the server closes."""
    message: list[bytes] = []
    text = False
    ended = False
    while True:
        for event in events:
            if not isinstance(event, Frame):
                continue
            if event.opcode in (Opcode.TEXT, Opcode.BINARY):
                text, message = event.opcode is Opcode.TEXT, [bytes(event.data)]
            elif event.opcode is Opcode.CONT:
                message.append(bytes(event.data))
            else:
                continue
            if event.fin:
                kind = FrameKind.TEXT if text else FrameKind.BINARY
                await answer.put(frame(kind, b"".join(message)))
                message = []
        # A ping's pong, and the close that answers the server's.
        await _flushed(socket, conduit)
        if socket.state is State.CLOSED or socket.close_rcvd is not None or ended:
            received = socket.close_rcvd
            code = 1000 if received is None or received.code in UNSENDABLE else received.code
            reason = "" if received is None else received.reason
            await answer.end(Closed(code=code, reason=_reason(reason)))
            return
        data = await conduit.read()
        if data:
            socket.receive_data(data)
        else:
            socket.receive_eof()
            ended = True
        events = socket.events_received()


def _reason(text: str) -> str:
    """A close's reason, within the bytes a close carries."""
    return text.encode()[:123].decode(errors="ignore")
