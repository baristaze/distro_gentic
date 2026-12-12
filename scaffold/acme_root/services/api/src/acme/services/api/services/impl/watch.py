import base64
from collections.abc import Sequence
from uuid import UUID

from acme.om.agent_sessions import AgentSessionsManagerInterface
from acme.om.agent_sessions.types.agent_session import AgentSession
from acme.om.agent_steps.types.stream import StreamPart, TextPart, ThinkingPart, ToolInputPart
from acme.om.context import RequestContext, TenantContext
from acme.om.exceptions import Unavailable, ValidationFailed
from acme.om.hosts.types.host import ClaimantIdentity
from acme.om.watch import WatchManagerInterface
from acme.om.watch.relay import PortRelayInterface
from acme.om.watch.types.control import HandCommand
from acme.om.watch.types.live import MAX_SEEN, ItemPage, ItemSeen, Seen
from acme.om.watch.types.port import PortAdmission
from acme.services.api.services.impl.agent_sessions import agent_session_view
from acme.services.api.services.watch import WatchServiceInterface
from acme.services.api.types.agent_sessions import AgentSessionView
from acme.services.api.types.hosts import ClaimantAppendRequest
from acme.services.api.types.watch import (
    CommandPartView,
    CommandProgressView,
    CommandRequest,
    ControlGiveBackRequest,
    EntryView,
    HandRunView,
    ItemPageView,
    ItemReadView,
    ItemStreamView,
    LivePageView,
    LivePartView,
    LiveReadView,
    LiveStreamView,
    PartKind,
    PortReadView,
)


def seen_of(after: Sequence[str]) -> tuple[Seen, ...]:
    """Each `<agent_step_id>:<last>` a reader names, read; anything else is refused."""
    if len(after) > MAX_SEEN:
        raise ValidationFailed(f"a read names at most {MAX_SEEN} streams")
    seen: list[Seen] = []
    for mark in after:
        step, _, n = mark.partition(":")
        try:
            seen.append(Seen(agent_step_id=UUID(step), n=int(n)))
        except ValueError:
            raise ValidationFailed(f"{mark[:80]!r} is not <agent_step_id>:<last>") from None
    return tuple(seen)


def item_seen_of(after: Sequence[str]) -> tuple[ItemSeen, ...]:
    """Each `<stream>:<last>` a reader names, read; anything else is refused."""
    if len(after) > MAX_SEEN:
        raise ValidationFailed(f"a read names at most {MAX_SEEN} streams")
    seen: list[ItemSeen] = []
    for mark in after:
        stream, _, n = mark.partition(":")
        try:
            seen.append(ItemSeen(stream=UUID(stream), n=int(n)))
        except ValueError:
            raise ValidationFailed(f"{mark[:80]!r} is not <stream>:<last>") from None
    return tuple(seen)


def item_page_view(page: ItemPage) -> ItemPageView:
    """An item's open streams of one kind, each entry's bytes in base64."""
    return ItemPageView(
        item_id=page.item_id,
        kind=page.kind,
        streams=[
            ItemStreamView(
                stream=stream.stream,
                first=stream.first,
                dropped=stream.dropped,
                entries=[
                    EntryView(n=entry.n, data=base64.b64encode(entry.data).decode())
                    for entry in stream.entries
                ],
            )
            for stream in page.streams
        ],
    )


def part_view(part: StreamPart) -> LivePartView:
    view = LivePartView(kind=PartKind(part.kind), n=part.n, last=part.end, text=part.text)
    if isinstance(part, TextPart | ThinkingPart):
        return view.model_copy(update={"index": part.index})
    if isinstance(part, ToolInputPart):
        return view.model_copy(
            update={"index": part.index, "tool_use_id": part.tool_use_id, "tool": part.tool}
        )
    return view.model_copy(update={"channel": part.channel})


class WatchServiceImpl(WatchServiceInterface):
    def __init__(
        self,
        watch: WatchManagerInterface,
        sessions: AgentSessionsManagerInterface,
        relay: PortRelayInterface | None = None,
    ) -> None:
        self._watch = watch
        self._sessions = sessions
        self._relay = relay

    async def _viewed(self, ctx: TenantContext, session: AgentSession) -> AgentSessionView:
        """The session the hand took or gave back, its title opened."""
        (opened,) = await self._sessions.open_titles(ctx, [session])
        return agent_session_view(opened)

    async def open_live(self, ctx: TenantContext, agent_session_id: UUID) -> LiveReadView:
        live = await self._watch.open_live(ctx, agent_session_id)
        return LiveReadView(
            agent_session_id=live.agent_session_id, handle=live.handle, expires_at=live.expires_at
        )

    async def open_port(self, ctx: TenantContext, agent_session_id: UUID) -> PortReadView:
        read = await self._watch.open_port(ctx, agent_session_id)
        return PortReadView(
            agent_session_id=read.agent_session_id,
            port=read.port,
            handle=read.handle,
            url=read.url,
            expires_at=read.expires_at,
        )

    async def admit_port(
        self, rctx: RequestContext, handle: str, agent_session_id: UUID
    ) -> PortAdmission:
        return await self._watch.admit_port(rctx, handle, agent_session_id)

    def port_relay(self) -> PortRelayInterface:
        if self._relay is None:
            raise Unavailable("no port relay is wired: no port is served")
        return self._relay

    async def read_live(
        self, rctx: RequestContext, handle: str, after: Sequence[str]
    ) -> LivePageView:
        page = await self._watch.read_live(rctx, handle, seen_of(after))
        return LivePageView(
            agent_session_id=page.agent_session_id,
            streams=[
                LiveStreamView(
                    agent_step_id=stream.agent_step_id,
                    first=stream.first,
                    dropped=stream.dropped,
                    parts=[part_view(part) for part in stream.parts],
                )
                for stream in page.streams
            ],
        )

    async def append_as(
        self,
        rctx: RequestContext,
        claimant: ClaimantIdentity,
        item_id: UUID,
        kind: str,
        body: ClaimantAppendRequest,
    ) -> None:
        await self._watch.append_as(rctx, claimant, item_id, kind, body.appended())

    async def read_as(
        self,
        rctx: RequestContext,
        claimant: ClaimantIdentity,
        item_id: UUID,
        kind: str,
        claim_token: UUID,
        after: Sequence[str],
    ) -> ItemPageView:
        seen = item_seen_of(after)
        return item_page_view(
            await self._watch.read_as(rctx, claimant, item_id, kind, claim_token, seen)
        )

    async def open_item_live(self, ctx: TenantContext, item_id: UUID, kind: str) -> ItemReadView:
        live = await self._watch.open_item_live(ctx, item_id, kind)
        return ItemReadView(
            item_id=live.item_id, kind=live.kind, handle=live.handle, expires_at=live.expires_at
        )

    async def read_item_live(
        self, rctx: RequestContext, handle: str, after: Sequence[str]
    ) -> ItemPageView:
        return item_page_view(await self._watch.read_item_live(rctx, handle, item_seen_of(after)))

    async def take_control(self, ctx: TenantContext, agent_session_id: UUID) -> AgentSessionView:
        return await self._viewed(ctx, await self._watch.take_control(ctx, agent_session_id))

    async def run_command(
        self, ctx: TenantContext, agent_session_id: UUID, body: CommandRequest, key: UUID
    ) -> HandRunView:
        command = HandCommand(
            key=key, argv=tuple(body.argv), cwd=body.cwd, timeout_seconds=body.timeout_seconds
        )
        run = await self._watch.run_command(ctx, agent_session_id, command)
        return HandRunView(
            item_id=run.item_id,
            agent_session_id=run.agent_session_id,
            command_key=run.key,
            user_id=run.user_id,
            epoch=run.epoch,
            state=run.state,
        )

    async def command(
        self, ctx: TenantContext, agent_session_id: UUID, key: UUID, after_seq: int
    ) -> CommandProgressView:
        progress = await self._watch.command(ctx, agent_session_id, key, after_seq)
        view = CommandProgressView(
            state=progress.state,
            parts=[
                CommandPartView(seq=part.seq, stream=part.stream, text=part.text)
                for part in progress.parts
            ],
        )
        if progress.outcome is not None:
            outcome = progress.outcome
            view = view.model_copy(
                update={
                    "exit_code": outcome.exit_code,
                    "timed_out": outcome.timed_out,
                    "truncated": outcome.truncated,
                    "stopped": outcome.stopped,
                    "refused": outcome.refused,
                }
            )
        if progress.output is not None:
            view = view.model_copy(
                update={"stdout": progress.output.stdout, "stderr": progress.output.stderr}
            )
        return view

    async def give_back(
        self, ctx: TenantContext, agent_session_id: UUID, body: ControlGiveBackRequest
    ) -> AgentSessionView:
        return await self._viewed(
            ctx, await self._watch.give_back(ctx, agent_session_id, body.summary, body.stop)
        )
