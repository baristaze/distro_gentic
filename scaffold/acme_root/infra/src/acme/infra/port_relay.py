"""The wire a viewer's request to a workspace's port crosses between the
gateway and the host that holds the workspace: frames, each a kind, a
length, and its bytes, on the host's fetch and answer and on the shared
cache between the gateway's processes.

A relayed HTTP request is its head, its body in parts, and its end; its
answer is the same. A relayed WebSocket is its head, then its messages
each way, and a close from either side; the host's answer to its head says
whether the workspace's server took it. A head is JSON; every other frame
is bytes. A frame of a kind no side knows, or past its bound, breaks the
relay, never a reader.

Each of the host's two calls carries a keepalive while it carries nothing
else, which the side it reaches discards: a quiet relay is never closed by
an idle timeout on its way."""

import json
import struct
from enum import Enum

from pydantic import BaseModel, ConfigDict, Field, ValidationError


class FrameKind(bytes, Enum):
    HEAD = b"H"  # a request's or an answer's head, as JSON
    BODY = b"B"  # a part of an HTTP body
    END = b"E"  # an HTTP body is whole
    TEXT = b"T"  # a WebSocket's text message
    BINARY = b"Y"  # a WebSocket's binary message
    CLOSE = b"C"  # a WebSocket closed, or a relay broke, as JSON
    PING = b"P"  # a keepalive on a host's call, which the side it reaches discards


MAX_FRAME = 1024 * 1024
"""The most bytes one frame carries: an HTTP body goes in parts of
`BODY_PART`, and a WebSocket message past this is refused."""

BODY_PART = 64 * 1024
"""The most bytes of an HTTP body one frame carries."""

_SIZE = struct.Struct(">I")
_KINDS = {kind.value: kind for kind in FrameKind}


class RelayBroken(Exception):
    """A frame no side sent as the wire says: the relay ends, and its
    viewer's request with it."""


class RequestHead(BaseModel):
    """What the viewer asked, as the workspace's server reads it: the
    method, the path and its query, and the headers the gateway passes on.
    A WebSocket names the subprotocols the viewer offers."""

    model_config = ConfigDict(frozen=True, extra="ignore")

    method: str = Field(min_length=1, max_length=16)
    target: str = Field(min_length=1, max_length=8192)
    headers: list[tuple[str, str]] = []
    subprotocols: list[str] = []


class AnswerHead(BaseModel):
    """What the workspace's server answered: its status and headers, and for
    a WebSocket the subprotocol it chose. A WebSocket the server took is
    answered 101; any other status is its refusal."""

    model_config = ConfigDict(frozen=True, extra="ignore")

    status: int = Field(ge=100, le=599)
    headers: list[tuple[str, str]] = []
    subprotocol: str | None = None


class Closed(BaseModel):
    """A WebSocket's close, or why a relay broke: its code and a reason."""

    model_config = ConfigDict(frozen=True, extra="ignore")

    code: int = Field(ge=1000, le=4999)
    reason: str = Field(default="", max_length=123)


HOP_BY_HOP = frozenset(
    {
        "connection",
        "keep-alive",
        "proxy-authenticate",
        "proxy-authorization",
        "te",
        "trailer",
        "transfer-encoding",
        "upgrade",
    }
)
"""The headers that hold for one connection, which no side passes on: each
side frames its own."""


def frame(kind: FrameKind, payload: bytes = b"") -> bytes:
    """One frame: its kind, its length, and its bytes."""
    if len(payload) > MAX_FRAME:
        raise RelayBroken(f"a frame carries at most {MAX_FRAME} bytes")
    return kind.value + _SIZE.pack(len(payload)) + payload


def head(model: RequestHead | AnswerHead | Closed) -> bytes:
    """A head, or a close, as its frame."""
    kind = FrameKind.CLOSE if isinstance(model, Closed) else FrameKind.HEAD
    return frame(kind, model.model_dump_json().encode())


def split(data: bytes) -> tuple[FrameKind, bytes]:
    """One whole frame's kind and bytes."""
    frames = Unframer()
    found = frames.feed(data)
    if len(found) != 1 or frames.pending:
        raise RelayBroken("an entry holds one whole frame")
    return found[0]


def parsed[M: BaseModel](payload: bytes, model: type[M]) -> M:
    """A head's JSON as `model`; `RelayBroken` for anything else."""
    try:
        return model.model_validate(json.loads(payload))
    except (ValueError, ValidationError) as error:
        raise RelayBroken(f"a frame is no {model.__name__}") from error


class Unframer:
    """Reads frames out of bytes as they come, in any cut."""

    def __init__(self) -> None:
        self._buffer = bytearray()

    @property
    def pending(self) -> bool:
        """Whether bytes of a frame not yet whole are held."""
        return bool(self._buffer)

    def feed(self, data: bytes) -> list[tuple[FrameKind, bytes]]:
        self._buffer += data
        found: list[tuple[FrameKind, bytes]] = []
        while len(self._buffer) >= 1 + _SIZE.size:
            kind = _KINDS.get(bytes(self._buffer[:1]))
            if kind is None:
                raise RelayBroken("a frame of no kind the wire knows")
            (size,) = _SIZE.unpack_from(self._buffer, 1)
            if size > MAX_FRAME:
                raise RelayBroken(f"a frame carries at most {MAX_FRAME} bytes")
            end = 1 + _SIZE.size + size
            if len(self._buffer) < end:
                break
            found.append((kind, bytes(self._buffer[1 + _SIZE.size : end])))
            del self._buffer[:end]
        return found


def passed_on(
    headers: list[tuple[str, str]], dropped: frozenset[str] = frozenset()
) -> list[tuple[str, str]]:
    """The headers a side passes on: none that holds for one connection, and
    none `dropped` names."""
    return [
        (name, value)
        for name, value in headers
        if name.lower() not in HOP_BY_HOP and name.lower() not in dropped
    ]
