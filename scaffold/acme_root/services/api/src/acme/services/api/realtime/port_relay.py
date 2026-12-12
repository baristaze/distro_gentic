"""The host's two calls for a viewer's request to the port of a workspace it
holds, both opened from the host, outward, with its own credential: a
fetch of the request's frames, and an answer that sends the workspace's
back. A relay is the host's only while its ask sits in the host's own
group, so no host fetches or answers another's. Either call lasts as long
as its relay does, so admission lets both through uncounted, as it does
the control stream, and neither spends the host's budget: each carries a
request the gateway admitted from a viewer (`gateway/ports.py`). The fetch
carries a keepalive each time it has carried nothing for the control
stream's spacing, and the host's answer does the same, which this side
discards: a quiet socket keeps both calls open past every idle timeout on
their way."""

from collections.abc import AsyncIterator
from uuid import UUID

from fastapi import APIRouter, Request, Response
from fastapi.responses import StreamingResponse

from acme.infra.port_relay import Closed, FrameKind, RelayBroken, Unframer, frame, head
from acme.om.base import utcnow
from acme.om.exceptions import NotFound, ValidationFailed
from acme.om.watch.relay import PortRelayInterface, Side
from acme.om.watch.types.port import RelayAsk, RelayMode
from acme.services.api.gateway.hosts import RelayingHost
from acme.services.api.gateway.platform_resolve import ExecRelayService, WatchService

router = APIRouter(tags=["watch"])

MEDIA_TYPE = "application/octet-stream"

RELAYS = "/hosts/me/relays/"
"""Where the host's calls for a relay sit, before the relay's id."""


async def _ask(relay: PortRelayInterface, host_id: UUID, relay_id: UUID) -> RelayAsk:
    ask = await relay.ask_of(host_id, relay_id)
    if ask is None:
        raise NotFound(f"relay {relay_id} is not one asked of this host, or it ended")
    return ask


@router.get(
    RELAYS + "{relay_id}",
    response_class=StreamingResponse,
    responses={200: {"content": {MEDIA_TYPE: {}}}},
)
async def fetch_relay(
    host: RelayingHost, watch: WatchService, exec_relay: ExecRelayService, relay_id: UUID
) -> StreamingResponse:
    """The viewer's request's frames, as they land: an HTTP request's head,
    body, and end; a WebSocket's head, then its messages, until a close. A
    keepalive goes between them whenever none lands for the spacing."""
    relay = watch.port_relay()
    ask = await _ask(relay, host.host_id, relay_id)
    leg = relay.leg(host.org_id, relay_id, Side.TO_HOST)
    keepalive = exec_relay.keepalive

    async def frames() -> AsyncIterator[bytes]:
        while True:
            try:
                data = await leg.receive(min(ask.expires_at, utcnow() + keepalive))
            except TimeoutError:
                if utcnow() >= ask.expires_at:
                    return
                yield frame(FrameKind.PING)
                continue
            except RelayBroken:
                return
            yield data
            kind = data[:1]
            if kind == FrameKind.CLOSE.value or (
                ask.mode is RelayMode.HTTP and kind == FrameKind.END.value
            ):
                return

    return StreamingResponse(frames(), media_type=MEDIA_TYPE)


@router.post(RELAYS + "{relay_id}", status_code=204)
async def answer_relay(
    request: Request, host: RelayingHost, watch: WatchService, relay_id: UUID
) -> Response:
    """The workspace's answer, in frames, as the host reads them from the
    port: sent on to the viewer as each lands, every keepalive dropped. An
    answer that stops before its last frame, its call broken or cut short,
    closes the viewer's side at once, never at its handle's lapse."""
    relay = watch.port_relay()
    ask = await _ask(relay, host.host_id, relay_id)
    leg = relay.leg(host.org_id, relay_id, Side.TO_VIEWER)
    unframer = Unframer()
    ended = False
    try:
        async for chunk in request.stream():
            for kind, payload in unframer.feed(chunk):
                if kind is FrameKind.PING:
                    continue
                await leg.send(frame(kind, payload))
                ended = ended or kind is FrameKind.CLOSE
                ended = ended or (ask.mode is RelayMode.HTTP and kind is FrameKind.END)
        if unframer.pending:
            raise RelayBroken("the answer ended inside a frame")
    except RelayBroken as broken:
        raise ValidationFailed(str(broken)) from broken
    finally:
        if not ended:
            await leg.send(head(Closed(code=1011, reason="the workspace's host stopped answering")))
    return Response(status_code=204)
