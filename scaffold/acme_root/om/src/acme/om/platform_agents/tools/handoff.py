"""The hand-off tools: each hands work to a new session of one kind, which
starts when its person confirms it. The `handoff` toolset holds the one to a
software engineer; a product's kind names the toolset of each kind of the
product's own it hands work to (`kinds.handoff_toolset`)."""

from collections.abc import Callable
from datetime import timedelta
from uuid import UUID

from pydantic import Field

from acme.om.agents import AgentsManagerInterface
from acme.om.agents.types.request import MAX_TITLE, Handoff
from acme.om.base import OmBase
from acme.om.context import TenantContext
from acme.om.platform_agents import kinds
from acme.om.platform_agents.tools.base import NativeToolImpl
from acme.om.tools.tool import ToolRuntime
from acme.om.tools.types.tool import Effect, ToolClass, ToolInput, ToolMode, ToolSpec


class HandOffInput(ToolInput):
    title: str = Field(min_length=1, max_length=MAX_TITLE)
    objective: str = Field(min_length=1, max_length=20_000)


class HandedOff(OmBase):
    agent_session_id: UUID
    note: str


def hand_off_spec(kind: str) -> ToolSpec:
    """The spec of the hand-off to `kind`, named `kinds.hand_off_to(kind)`. Its
    input is a title and an objective, never a kind or an org: the tool
    starts the one kind its name says, in the org of the session that calls
    it."""
    return ToolSpec(
        name=kinds.hand_off_to(kind),
        description=(
            f"Hands work to a new {kind} session, with a title and an objective that stands on "
            "its own: what to change, why, and how to know it is done. The session starts when "
            "its person confirms it; you cannot steer it after."
        ),
        input_model=HandOffInput,
        output_model=HandedOff,
        timeout=timedelta(seconds=30),
        authorization_class=ToolClass.SPAWN,
        effect=Effect.IDEMPOTENT,
        interruptible=False,
        mode=ToolMode.SYNC,
    )


class HandOffImpl(NativeToolImpl):
    """Hands work to a new session of `kind`, the one kind its spec names. Its
    objective is data there, it waits for its person to confirm it, and the
    session that handed it over cannot steer it. The new session's id is the
    call's own, so a call asked again finds the session it made. It runs in
    the org of the calling session, under the principal that session's calls
    run under, and names that session as where it came from."""

    def __init__(
        self,
        agents: Callable[[], AgentsManagerInterface],
        kind: str,
        spec: ToolSpec | None = None,
    ) -> None:
        self._agents = agents
        self._kind = kind
        self._spec = hand_off_spec(kind) if spec is None else spec

    @property
    def spec(self) -> ToolSpec:
        return self._spec

    async def run(self, ctx: TenantContext, call_input: ToolInput, runtime: ToolRuntime) -> OmBase:
        assert isinstance(call_input, HandOffInput)
        handoff = Handoff(
            id=runtime.key,
            kind=self._kind,
            title=call_input.title,
            objective=call_input.objective,
        )
        session = await self._agents().hand_off(ctx, runtime.agent_session_id, handoff)
        return HandedOff(
            agent_session_id=session.id, note="It starts when its person confirms the objective."
        )


class HandOffToSoftwareEngineerImpl(HandOffImpl):
    """Hands engineering work to a new software engineer session: the
    `handoff` toolset's tool, whose definition the kinds that hold it pin."""

    SPEC = ToolSpec(
        name=kinds.HAND_OFF,
        description=(
            "Hands engineering work to a new software engineer session, with a title and an objective "
            "that stands on its own: what to change, why, and how to know it is done. The "
            "session starts when its person confirms it; you cannot steer it after."
        ),
        input_model=HandOffInput,
        output_model=HandedOff,
        timeout=timedelta(seconds=30),
        authorization_class=ToolClass.SPAWN,
        effect=Effect.IDEMPOTENT,
        interruptible=False,
        mode=ToolMode.SYNC,
    )

    def __init__(self, agents: Callable[[], AgentsManagerInterface]) -> None:
        super().__init__(agents, kinds.SOFTWARE_ENGINEER, self.SPEC)
