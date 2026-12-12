"""The port relay over infra's streams, the shared cache's, and its topic
bus. An ask is a stream of one entry in the host's group, so asks from
every process of the gateway land apart, with no number to agree on; a
leg is a stream in the relay's group, which its one sender numbers. Each
landing wakes its reader on the bus, and a reader that missed the wake
reads again on its own short timer."""

import asyncio
import contextlib
import logging
from collections.abc import Callable
from datetime import datetime, timedelta
from uuid import UUID

from pydantic import ValidationError

from acme.infra.port_relay import MAX_FRAME, RelayBroken
from acme.infra.streams import StreamBounds, StreamsInterface
from acme.infra.topics import StreamAppendedPayload, TopicPayload, Topics, TopicsInterface
from acme.om.base import new_id, utcnow
from acme.om.watch.relay import ASK_KIND, LEG_KIND, PortRelayInterface, RelayLegInterface, Side
from acme.om.watch.types.port import RelayAsk

log = logging.getLogger(__name__)

LEG_FRAMES = 1024
"""The most frames one leg holds that its reader has not read."""

LEG_BYTES = 8 * MAX_FRAME
"""The most bytes one leg holds that its reader has not read: an answer
sent faster than its viewer reads past it breaks its relay."""

HOST_ASKS = 256
"""The most asks one host has open at once: past it, the oldest goes."""

ASK_BYTES = 4096
"""The most bytes one ask takes."""

REREAD = timedelta(seconds=1)
"""How long a reader waits for a wake before it reads again anyway."""


LEG_STREAMS = {Side.TO_HOST: UUID(int=1), Side.TO_VIEWER: UUID(int=2)}
"""Each leg's stream in its relay's group: the group is the relay's own, so
a side names one stream there."""


class PortRelayImpl(PortRelayInterface):
    """`open` and `idle` are the cache's bounds every stream kind shares: an
    append closes streams past them, whatever their kind, so the relay's
    are the step's (`StreamOptions`)."""

    def __init__(
        self,
        streams: StreamsInterface,
        topics: TopicsInterface,
        *,
        open: int,
        idle: timedelta,
        clock: Callable[[], datetime] = utcnow,
    ) -> None:
        self._streams = streams
        self._topics = topics
        self._clock = clock
        self._leg_bounds = StreamBounds(
            entries=LEG_FRAMES, bytes=LEG_BYTES, streams=len(Side), open=open, idle=idle
        )
        self._ask_bounds = StreamBounds(
            entries=1, bytes=ASK_BYTES, streams=HOST_ASKS, open=open, idle=idle
        )
        # Who waits in this process on a leg: by its relay and the kind of
        # its wake. Every process hears every landing on one subscription of
        # its own, and wakes only who waits on that leg.
        self._waits: dict[tuple[UUID, str], set[asyncio.Event]] = {}
        topics.subscribe(Topics.STREAM_APPENDED, "watch-port-relay", self._landed)

    async def ask(self, org_id: UUID, host_id: UUID, ask: RelayAsk) -> None:
        entry = ask.model_dump_json().encode()
        await self._streams.append(host_id, ask.relay_id, [(0, entry)], self._ask_bounds)
        await self._wake(org_id, ASK_KIND, host_id)

    async def asks(self, host_id: UUID) -> list[RelayAsk]:
        found: list[RelayAsk] = []
        for held in await self._streams.read(host_id, {}, self._ask_bounds):
            for _, entry in held.entries[:1]:
                try:
                    ask = RelayAsk.model_validate_json(entry)
                except ValidationError:
                    log.warning("an ask of host %s is no relay's ask", host_id)
                    continue
                if ask.relay_id == held.stream:
                    found.append(ask)
        return found

    async def ask_of(self, host_id: UUID, relay_id: UUID) -> RelayAsk | None:
        for ask in await self.asks(host_id):
            if ask.relay_id == relay_id:
                return ask
        return None

    def leg(self, org_id: UUID, relay_id: UUID, side: Side) -> RelayLegInterface:
        return RelayLegImpl(self, org_id, relay_id, side)

    async def end(self, host_id: UUID, relay_id: UUID) -> None:
        for side in Side:
            await self._streams.end(relay_id, LEG_STREAMS[side])
        await self._streams.end(host_id, relay_id)

    async def _append(self, org_id: UUID, relay_id: UUID, side: Side, n: int, frame: bytes) -> None:
        await self._streams.append(
            relay_id, LEG_STREAMS[side], [(n, frame)], self._leg_bounds
        )
        await self._wake(org_id, f"{LEG_KIND}.{side.value}", relay_id)

    async def _read(self, relay_id: UUID, side: Side, after: int) -> tuple[int, list[bytes]]:
        """The leg's frames after `after`, and the number of the oldest it
        still holds; none when the leg has not opened."""
        stream = LEG_STREAMS[side]
        for held in await self._streams.read(relay_id, {stream: after}, self._leg_bounds):
            if held.stream == stream:
                return held.first, [entry for _, entry in held.entries]
        return after + 1, []

    def _watch(self, relay_id: UUID, side: Side) -> tuple[tuple[UUID, str], asyncio.Event]:
        """Registers a wait on the leg before its read, so a frame that lands
        between the read and the wait still wakes it."""
        key = (relay_id, f"{LEG_KIND}.{side.value}")
        woken = asyncio.Event()
        self._waits.setdefault(key, set()).add(woken)
        return key, woken

    def _unwatch(self, key: tuple[UUID, str], woken: asyncio.Event) -> None:
        waits = self._waits.get(key, set())
        waits.discard(woken)
        if not waits:
            self._waits.pop(key, None)

    async def _wake(self, org_id: UUID, kind: str, group: UUID) -> None:
        """Best effort: a wake the bus drops leaves its reader to its own
        timer."""
        await self._topics.publish(
            Topics.STREAM_APPENDED,
            StreamAppendedPayload(
                idempotency_key=new_id(),
                produced_at=self._clock(),
                org_id=org_id,
                kind=kind,
                group=group,
            ),
        )

    async def _landed(self, payload: TopicPayload) -> None:
        if isinstance(payload, StreamAppendedPayload) and payload.kind.startswith(LEG_KIND):
            for woken in self._waits.get((payload.group, payload.kind), ()):
                woken.set()


class RelayLegImpl(RelayLegInterface):
    def __init__(self, relay: PortRelayImpl, org_id: UUID, relay_id: UUID, side: Side) -> None:
        self._relay = relay
        self._org_id = org_id
        self._relay_id = relay_id
        self._side = side
        self._sent = 0
        self._next = 0
        self._held: list[bytes] = []

    async def send(self, frame: bytes) -> None:
        await self._relay._append(self._org_id, self._relay_id, self._side, self._sent, frame)
        self._sent += 1

    async def receive(self, deadline: datetime) -> bytes:
        while not self._held:
            key, woken = self._relay._watch(self._relay_id, self._side)
            try:
                first, frames = await self._relay._read(self._relay_id, self._side, self._next - 1)
                if frames and first > self._next:
                    raise RelayBroken("the cache let a frame of the relay go before it was read")
                if frames:
                    self._held = frames
                    break
                left = (deadline - self._relay._clock()).total_seconds()
                if left <= 0:
                    raise TimeoutError("no frame of the relay landed by its deadline")
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(woken.wait(), min(left, REREAD.total_seconds()))
            finally:
                self._relay._unwatch(key, woken)
        self._next += 1
        return self._held.pop(0)
