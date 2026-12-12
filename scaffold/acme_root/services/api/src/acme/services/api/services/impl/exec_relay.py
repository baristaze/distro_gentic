import asyncio
import base64
import binascii
import contextlib
import logging
import random
from collections.abc import AsyncIterator, Awaitable, Callable
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

from pydantic import ValidationError

from acme.infra.exceptions import InfraException
from acme.infra.topics import (
    EntityChangedPayload,
    StreamAppendedPayload,
    TopicPayload,
    Topics,
    TopicsInterface,
    WorkAvailablePayload,
)
from acme.om.base import utcnow
from acme.om.context import RequestContext
from acme.om.exceptions import OmException, ValidationFailed
from acme.om.exec_relay import ExecRelayManagerInterface
from acme.om.exec_relay.rules import CONTROL_KIND
from acme.om.exec_relay.types.exec import (
    REQUESTS,
    ObjectRef,
    PrepareAnswer,
    SentPart,
    SnapshotAnswer,
)
from acme.om.hosts.types.host import HostIdentity
from acme.om.placement.rules import host_lane, pool_lane
from acme.om.placement.types.work import ExecPayload
from acme.om.retention.crossing import Crossing
from acme.om.watch.relay import ASK_KIND, PortRelayInterface
from acme.om.work.types.work_item import WorkItem
from acme.services.api.services.exec_relay import ExecRelayServiceInterface
from acme.services.api.types.exec_relay import (
    ControlKind,
    ControlView,
    CrossingBody,
    ExecDetailView,
    ExecLeaseView,
    InlineObjectView,
    IssuedObjectPartView,
    IssuedObjectSlotView,
    IssuedObjectUploadView,
    IssuedObjectView,
    PartRequest,
    PartsRequest,
    PreparedView,
    PrepareRequest,
    RelayAskView,
    RelayMode,
    ResultRequest,
    SnapshotRequest,
    UploadRequest,
)

log = logging.getLogger(__name__)

STREAM_SPAN = timedelta(seconds=60)
"""The longest one control stream lives. It ends then, and its host opens
the next with the credential it holds at that moment."""

SPAN_JITTER = 0.25
"""The share of `STREAM_SPAN` a stream may end early by, drawn as it opens,
so streams opened together do not all end, and open again, together."""


def decoded(data: str) -> bytes:
    """The bytes a body carries in base64, exactly as they crossed."""
    try:
        return base64.b64decode(data, validate=True)
    except binascii.Error:
        raise ValidationFailed("data is base64") from None


def crossing_of(body: CrossingBody) -> Crossing:
    return Crossing(kind=body.kind, sha256=body.sha256, size=body.size)


class ExecRelayServiceImpl(ExecRelayServiceInterface):
    """`poll` is how long the control stream waits for a wake before it
    reads the host's control messages again and pings, and how long either
    of a relay's two calls carries nothing before it carries a keepalive:
    well within the load balancer's idle timeout
    (`deployment/realtime-timeouts.json`). `spacing` is the
    least time between two of its reads, however many wakes come: the wakes
    within it are answered by one read."""

    def __init__(
        self,
        relay: ExecRelayManagerInterface,
        topics: TopicsInterface,
        *,
        ports: PortRelayInterface | None = None,
        poll: timedelta = timedelta(seconds=5),
        spacing: timedelta = timedelta(seconds=1),
        clock: Callable[[], datetime] = utcnow,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        jitter: Callable[[], float] = random.random,
    ) -> None:
        self._relay = relay
        self._topics = topics
        self._ports = ports
        self._poll = poll
        self._spacing = spacing
        self._clock = clock
        self._sleep = sleep
        self._jitter = jitter

    @property
    def keepalive(self) -> timedelta:
        return self._poll

    async def _asks(self, host: HostIdentity, told: set[UUID]) -> list[RelayAskView]:
        """The viewer's requests asked of the host that this stream has not
        told it of yet; the host carries each once, whichever stream told
        it."""
        if self._ports is None:
            return []
        fresh: list[RelayAskView] = []
        for ask in await self._ports.asks(host.host_id):
            if ask.relay_id in told or ask.expires_at <= self._clock():
                continue
            told.add(ask.relay_id)
            fresh.append(
                RelayAskView(
                    relay_id=ask.relay_id,
                    agent_session_id=ask.agent_session_id,
                    port=ask.port,
                    mode=RelayMode(ask.mode.value),
                    expires_at=ask.expires_at,
                    keepalive_seconds=self._poll.total_seconds(),
                )
            )
        return fresh

    async def detail(
        self, rctx: RequestContext, host: HostIdentity, item_id: UUID
    ) -> ExecDetailView:
        detail = await self._relay.detail(rctx, host, item_id)
        return ExecDetailView(
            item_id=detail.item_id,
            call_id=detail.key,
            org_id=detail.org_id,
            agent_session_id=detail.agent_session_id,
            effect=detail.effect,
            deadline=detail.deadline,
            epoch=detail.epoch,
            spec=detail.spec.model_dump(mode="json"),
            location=detail.location,
            request=REQUESTS.dump_python(detail.request, mode="json"),
            output=None
            if detail.output is None
            else IssuedObjectSlotView(reference=detail.output.reference, key=detail.output.key),
            file_in=None
            if detail.file_in is None
            else IssuedObjectView.model_validate(detail.file_in.model_dump())
            if isinstance(detail.file_in, ObjectRef)
            else InlineObjectView(
                size=detail.file_in.size,
                digest=detail.file_in.digest,
                data=base64.b64encode(detail.file_in.data or b"").decode(),
            ),
            file_out=None
            if detail.file_out is None
            else IssuedObjectSlotView(reference=detail.file_out.reference, key=detail.file_out.key),
            url=detail.url,
            url_expires_at=detail.url_expires_at,
            # This platform keeps a host's times (`ExecResult.times`), and
            # the item says how long an output or a file its runner reads in
            # a result is.
            times=True,
            inline=detail.inline,
        )

    async def claimed(
        self, rctx: RequestContext, host: HostIdentity, row: WorkItem
    ) -> dict[str, Any] | None:
        """The detail of the `exec` item a claim just handed `host`, as its
        own route answers it, for the claim to carry. None when it cannot be
        read now: the claim stands, and the host reads it by that route."""
        try:
            item_id = ExecPayload.model_validate(row.payload).item_id
            detail = await self.detail(rctx, host, item_id)
        except (OmException, InfraException, ValidationError) as error:
            log.warning("exec row %s: its detail was not read with its claim: %s", row.id, error)
            return None
        return detail.model_dump(mode="json")

    async def issue_upload(
        self, rctx: RequestContext, host: HostIdentity, item_id: UUID, body: UploadRequest
    ) -> IssuedObjectUploadView:
        issued = await self._relay.issue_upload(rctx, host, item_id, body.object, body.size_bytes)
        return IssuedObjectUploadView(
            parts=[IssuedObjectPartView.model_validate(part.model_dump()) for part in issued.parts],
            remaining=issued.remaining,
            expires_at=issued.expires_at,
        )

    async def push_parts(
        self,
        rctx: RequestContext,
        host: HostIdentity,
        item_id: UUID,
        body: PartsRequest | PartRequest,
    ) -> None:
        pushed = body.parts if isinstance(body, PartsRequest) else [body]
        parts = [
            SentPart(
                seq=part.seq,
                stream=part.stream.value,
                crossing=crossing_of(part.crossing),
                data=decoded(part.data),
            )
            for part in pushed
        ]
        await self._relay.push_parts(rctx, host, item_id, parts)

    async def push_result(
        self, rctx: RequestContext, host: HostIdentity, item_id: UUID, body: ResultRequest
    ) -> None:
        await self._relay.push_result(
            rctx, host, item_id, crossing_of(body.crossing), decoded(body.data)
        )

    async def prepared(
        self, rctx: RequestContext, host: HostIdentity, item_id: UUID, body: PrepareRequest
    ) -> PreparedView:
        try:
            answer = PrepareAnswer(
                location=body.location,
                refused=body.refused,
                lost=body.lost,
                unbuilt=body.unbuilt,
            )
        except ValueError as error:
            raise ValidationFailed(
                "a prepare is answered with its location or its refusal, and only a refusal is "
                "lost or unbuilt, never both"
            ) from error
        binding = await self._relay.prepared(rctx, host, item_id, answer)
        return PreparedView(held=binding is not None and binding.host_id == host.host_id)

    async def released(self, rctx: RequestContext, host: HostIdentity, item_id: UUID) -> None:
        await self._relay.released(rctx, host, item_id)

    async def snapshotted(
        self, rctx: RequestContext, host: HostIdentity, item_id: UUID, body: SnapshotRequest
    ) -> None:
        try:
            answer = SnapshotAnswer(
                reference=body.reference, digest=body.digest, size=body.size, refused=body.refused
            )
        except ValueError as error:
            raise ValidationFailed(
                "a snapshot is answered as kept, with its reference, digest, and size, or as "
                "refused"
            ) from error
        await self._relay.snapshotted(rctx, host, item_id, answer)

    async def extend(
        self, rctx: RequestContext, host: HostIdentity, item_id: UUID
    ) -> ExecLeaseView:
        return ExecLeaseView(lease_expires_at=await self._relay.extend(rctx, host, item_id))

    async def control(
        self, rctx: RequestContext, host: HostIdentity, after: UUID | None
    ) -> AsyncIterator[ControlView]:
        woken = asyncio.Event()
        work: list[bool] = []
        lanes = {host_lane(host.host_id), pool_lane(host.pool_id)}

        async def on_work(payload: TopicPayload) -> None:
            if isinstance(payload, WorkAvailablePayload) and payload.lane in lanes:
                work.append(True)
                woken.set()

        async def on_change(payload: TopicPayload) -> None:
            if (
                isinstance(payload, EntityChangedPayload)
                and payload.org_id == host.org_id
                and payload.kind == CONTROL_KIND
            ):
                woken.set()

        # A viewer's request waits on the host at once: its ask wakes the
        # stream past the spacing that holds the reads of its controls.
        asked = asyncio.Event()
        told: set[UUID] = set()

        async def on_ask(payload: TopicPayload) -> None:
            if (
                isinstance(payload, StreamAppendedPayload)
                and payload.kind == ASK_KIND
                and payload.group == host.host_id
            ):
                asked.set()
                woken.set()

        consumer = f"host-control:{host.host_id}"
        unsubscribes = [
            self._topics.subscribe(Topics.WORK_AVAILABLE, consumer, on_work),
            self._topics.subscribe(Topics.ENTITY_CHANGED, consumer, on_change),
        ]
        if self._ports is not None:
            unsubscribes.append(self._topics.subscribe(Topics.STREAM_APPENDED, consumer, on_ask))
        try:
            # A host that opens its stream claims at once: a wake it missed
            # while it was away is not lost.
            yield ControlView(kind=ControlKind.WAKE)
            last = after
            opened = self._clock()
            span = STREAM_SPAN * (1 - SPAN_JITTER * self._jitter())
            while True:
                read = self._clock()
                asked.clear()
                for ask in await self._asks(host, told):
                    yield ControlView(kind=ControlKind.RELAY, relay=ask)
                for control in await self._relay.controls(rctx, host, last):
                    last = control.id
                    yield ControlView(
                        kind=ControlKind(control.kind.value), id=control.id, item_id=control.item_id
                    )
                if work:
                    work.clear()
                    yield ControlView(kind=ControlKind.WAKE)
                now = self._clock()
                if now >= host.expires_at or now - opened >= span:
                    # It ends, and the host opens the next with the credential
                    # it holds then, which the gateway checks as it checks
                    # every call. Nothing here shows a credential again: one
                    # the host rotated meanwhile is never presented as reused.
                    return
                wait = min(self._poll, opened + span - now)
                try:
                    await asyncio.wait_for(woken.wait(), wait.total_seconds())
                except TimeoutError:
                    yield ControlView(kind=ControlKind.PING)
                # A burst of wakes is one read, not a read each; a viewer's
                # request that lands meanwhile cuts the spacing short.
                rest = read + self._spacing - self._clock()
                if rest > timedelta(0) and self._ports is None:
                    await self._sleep(rest.total_seconds())
                elif rest > timedelta(0) and not asked.is_set():
                    with contextlib.suppress(TimeoutError):
                        await asyncio.wait_for(asked.wait(), rest.total_seconds())
                woken.clear()
        finally:
            for unsubscribe in unsubscribes:
                unsubscribe()
