"""The `validation_sessions` toolset: a lead starts a validation session at
a commit its change delivered, and reads its verdict. A validation session
is the check the agent that wrote a change does not run itself, so a lead
that carries a change through its software engineer answers on the
platform's evidence, never on the writer's word.

The model names a commit and a check, and nothing else. The agent project
is the lead's session's. The commit counts only when the platform validated
it at the head of the lead's session or of a session below it: that
validation read the head, and the base the work started from, out of the
bound repository, outside every workspace. The base comes from it, never
from the model, so the checks, fixtures, and runner are the protected
source's. The session it validated is the one whose work the new session
validates: its check runs on that session's pin, on the base it pinned and
on its side of its tenant's wall (ADR 2062). The start is the one a
member's is, through the same manager call and its refusals (ADR 2079)."""

import asyncio
from collections import deque
from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta
from uuid import UUID

from pydantic import Field, ValidationError

from acme.om.agent_projects import AgentProjectsManagerInterface
from acme.om.agent_sessions import AgentSessionsManagerInterface
from acme.om.agent_steps.types.header import ToolFailure
from acme.om.base import OmBase, utcnow
from acme.om.context import TenantContext
from acme.om.evidence import EvidenceManagerInterface
from acme.om.evidence.types.record import RunPurpose
from acme.om.evidence.types.validation import Validation
from acme.om.exceptions import NotAuthorized, NotFound, ToolFailed, Unavailable, ValidationFailed
from acme.om.platform_agents import kinds
from acme.om.platform_agents.kinds import VALIDATION_POLL
from acme.om.platform_agents.manager import PlatformAgentsManagerInterface
from acme.om.platform_agents.tools.base import NativeToolImpl
from acme.om.platform_agents.types.validation import (
    CHECK,
    COMMIT,
    ValidationStart,
    ValidationStatus,
    ValidationVerdict,
)
from acme.om.tools.tool import ToolRuntime
from acme.om.tools.types.tool import Effect, ToolClass, ToolInput, ToolMode, ToolSpec

VALIDATIONS_READ = 200
"""A session's kept validations one look reads: the evidence's page."""
CHILDREN_PAGE = 50
"""A session's sub-agents one page of its children holds."""


class StartValidationSessionInput(ToolInput):
    commit: str = Field(pattern=COMMIT)
    check: str = Field(pattern=CHECK)


class ValidationSessionInput(ToolInput):
    id: UUID


class ValidationSessionRead(OmBase):
    """A validation session as a lead reads it: the check, the commit it
    runs at and the base its checks come from, where it stands, and its
    verdict once its run is recorded. `passed` and `run` are null while it
    waits; `reason` says why it did not pass."""

    id: UUID
    check: str
    commit: str
    base: str
    status: ValidationStatus
    passed: bool | None
    reason: str | None
    run: UUID | None


def read_of(verdict: ValidationVerdict) -> ValidationSessionRead:
    session = verdict.session
    return ValidationSessionRead(
        id=session.id,
        check=session.check_name,
        commit=session.head,
        base=session.base,
        status=session.status,
        passed=verdict.passed,
        reason=verdict.reason,
        run=None if verdict.record is None else verdict.record.id,
    )


class StartValidationSessionImpl(NativeToolImpl):
    """Starts a validation session at a commit the lead's change delivered,
    with a check its agent project's policy declares. The session's id is
    the call's own, so a call asked again answers the session it began, and
    each new call starts another beside it, as a second start does."""

    SPEC = ToolSpec(
        name=kinds.START_VALIDATION_SESSION,
        description=(
            "Starts a validation session: one check your agent project's policy declares, run on "
            "a fresh executor with no agent, at a commit your change delivered. Name the commit by "
            "its full id, and the check by its name in the policy. The commit must be one the "
            "platform validated at the head of your session or of a sub-agent below it, such as "
            "the head your software engineer validated; its checks, fixtures, and runner come "
            "from the base that validation read. Answers the session, queued for the platform's "
            "worker: read its verdict with read_validation_session."
        ),
        input_model=StartValidationSessionInput,
        output_model=ValidationSessionRead,
        timeout=timedelta(seconds=30),
        authorization_class=ToolClass.EXECUTE,
        effect=Effect.IDEMPOTENT,
        interruptible=False,
        mode=ToolMode.SYNC,
        workspace=False,
    )

    def __init__(
        self,
        platform_agents: Callable[[], PlatformAgentsManagerInterface],
        agent_projects: Callable[[], AgentProjectsManagerInterface],
        sessions: Callable[[], AgentSessionsManagerInterface],
        evidence: Callable[[], EvidenceManagerInterface],
    ) -> None:
        self._platform_agents = platform_agents
        self._agent_projects = agent_projects
        self._sessions = sessions
        self._evidence = evidence

    async def run(self, ctx: TenantContext, call_input: ToolInput, runtime: ToolRuntime) -> OmBase:
        assert isinstance(call_input, StartValidationSessionInput)
        platform_agents = self._platform_agents()
        try:
            agent_project = await self._agent_projects().agent_project_of(
                ctx, runtime.agent_session_id
            )
            if agent_project is None:
                raise ToolFailed(
                    ToolFailure.PERMANENT,
                    "your session belongs to no agent project, so no validation policy applies",
                )
            delivered = await self._delivered(ctx, runtime.agent_session_id, call_input.commit)
            if delivered is None:
                raise ToolFailed(
                    ToolFailure.PERMANENT,
                    f"{call_input.commit} is no commit your change delivered: only a head the "
                    "platform validated for your session, or for a sub-agent below it, is "
                    "validated here",
                )
            start = ValidationStart(
                id=runtime.key,
                agent_project_id=agent_project.id,
                check_name=call_input.check,
                head=call_input.commit,
                base=delivered.source,
                work_of=delivered.agent_session_id,
            )
            session = await platform_agents.start_validation(ctx, start)
            if session.status is ValidationStatus.QUEUED:
                return read_of(ValidationVerdict(session=session))
            # A call asked again answers its session as stored, which may have run.
            return read_of(await platform_agents.get_verdict(ctx, session.id))
        except ToolFailed:
            raise
        except ValidationError:
            raise ToolFailed(
                ToolFailure.PERMANENT,
                f"the base {call_input.commit} was validated from is no commit's full id",
            ) from None
        except Unavailable as failed:
            raise ToolFailed(ToolFailure.TRANSIENT, failed.message) from None
        except (NotFound, NotAuthorized, ValidationFailed) as failed:
            raise ToolFailed(ToolFailure.PERMANENT, failed.message) from None

    async def _delivered(
        self, ctx: TenantContext, agent_session_id: UUID, commit: str
    ) -> Validation | None:
        """The latest validation the platform kept at `commit` as the head of
        the session or of a session below it, its own sub-agents and theirs,
        a baseline never; None when no session of its tree delivered it.
        Each session is read in the caller's tenant, so another tenant's
        delivery is none of its tree's."""
        sessions, evidence = self._sessions(), self._evidence()
        tree = deque([agent_session_id])
        while tree:
            at = tree.popleft()
            kept = await evidence.get_validations(ctx, at, VALIDATIONS_READ)
            heads = [
                each
                for each in kept
                if each.purpose is RunPurpose.VALIDATION and each.version == commit
            ]
            if heads:
                return heads[-1]
            after = None
            while True:
                page = await sessions.get_children(ctx, at, after, CHILDREN_PAGE)
                tree.extend(child.id for child in page.items)
                if not page.has_more or not page.items:
                    break
                after = page.items[-1].id
        return None


class ReadValidationSessionImpl(NativeToolImpl):
    """Reads a validation session of the tenant with its verdict, as the API
    reads it. While its check waits or runs, the read waits for it, looking
    again at each poll, and answers where it stands before the call's own
    deadline, so a lead spends no turn asking again."""

    SPEC = ToolSpec(
        name=kinds.READ_VALIDATION_SESSION,
        description=(
            "Reads a validation session by the id start_validation_session answered, with its "
            "verdict once the platform's worker has run its check. While the check waits or runs, "
            "the read waits for it as long as the call may last, then answers where it stands: "
            "`queued` means read it again. `passed` is the verdict, and `reason` says why it did "
            "not pass. A `refused` session's check cannot run here, and it never passes."
        ),
        input_model=ValidationSessionInput,
        output_model=ValidationSessionRead,
        timeout=timedelta(minutes=30),
        authorization_class=ToolClass.READ,
        effect=Effect.READ_ONLY,
        interruptible=True,
        mode=ToolMode.SYNC,
        workspace=False,
    )

    def __init__(
        self,
        platform_agents: Callable[[], PlatformAgentsManagerInterface],
        poll: timedelta = VALIDATION_POLL,
        clock: Callable[[], datetime] = utcnow,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self._platform_agents = platform_agents
        self._poll = poll
        self._clock = clock
        self._sleep = sleep

    async def run(self, ctx: TenantContext, call_input: ToolInput, runtime: ToolRuntime) -> OmBase:
        assert isinstance(call_input, ValidationSessionInput)
        platform_agents = self._platform_agents()
        try:
            verdict = await platform_agents.get_verdict(ctx, call_input.id)
            # A poll's wait and the read after it both end before the call's
            # deadline, so a check still running answers `queued`, never a
            # call that timed out.
            while (
                verdict.session.status is ValidationStatus.QUEUED
                and self._clock() + 2 * self._poll < runtime.deadline
            ):
                await self._sleep(self._poll.total_seconds())
                verdict = await platform_agents.get_verdict(ctx, call_input.id)
        except Unavailable as failed:
            raise ToolFailed(ToolFailure.TRANSIENT, failed.message) from None
        except (NotFound, NotAuthorized) as failed:
            raise ToolFailed(ToolFailure.PERMANENT, failed.message) from None
        return read_of(verdict)
