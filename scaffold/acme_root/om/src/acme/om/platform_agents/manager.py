"""The platform's agents swimlane: the validation session, a delivery's
check run with no agent at all. Its kinds and their tools are profiles over
the engine's loop (`kinds.py`, `tools/`), which a root wires; this
manager holds what has a record of its own.

A validation session is platform work on the same queue an agent's takes,
run on a fresh executor through the evidence namespace, and its run is the
same execution record. Nothing in its path asks for a loop or calls a
model."""

from abc import ABC, abstractmethod
from uuid import UUID

from acme.om.context import TenantContext
from acme.om.platform_agents.types.validation import (
    ValidationSession,
    ValidationStart,
    ValidationVerdict,
)


class PlatformAgentsManagerInterface(ABC):
    @abstractmethod
    async def start_validation(
        self, ctx: TenantContext, start: ValidationStart
    ) -> ValidationSession:
        """A validation session, and its work on the queue, in one write:
        the platform's worker claims it and runs the check
        (`run_validation`). Requires the write permission. Refused before
        anything is written when the tenant holds no validation policy for
        its agent project (`NotFound`, as another tenant's agent project is), or the
        policy declares no such check (`ValidationFailed`). A start asked
        again under the same id, of a check still declared, answers the
        session as stored. A start on an API key records the key, so its
        run acts no higher than the key's role. A start that names the
        session whose work it validates records that session, so its check
        runs where that session's own validation runs."""
        ...

    @abstractmethod
    async def get_validation(self, ctx: TenantContext, agent_session_id: UUID) -> ValidationSession:
        """A validation session of the tenant; `NotFound` when another tenant
        holds it, or none does."""
        ...

    @abstractmethod
    async def get_verdict(self, ctx: TenantContext, agent_session_id: UUID) -> ValidationVerdict:
        """A validation session of the tenant, as `get_validation` reads it,
        with its verdict once its run is recorded: its runs read from the
        evidence, at the grade its agent project's policy asks of the check
        now. Every reader of a verdict reads it here, the API and a lead's
        tool alike."""
        ...

    @abstractmethod
    async def run_validation(self, ctx: TenantContext, agent_session_id: UUID) -> ValidationSession:
        """System-internal, the work its start asked for: the session's
        check run on a fresh executor, through the evidence namespace, at
        its head with the checks, fixtures, and runner from its base (once,
        or its declared trials when a requirement rates it), and the session
        finished with the execution record its last run wrote. The check
        runs under its starter's live context, at the role they hold now
        capped by the API key they started it on, never the service role,
        and on the pin of the session whose work it validates, if it names
        one. A finished session runs nothing. Asked again after the run was
        kept, it runs nothing more and finishes with that run. A check that
        cannot run here, for good (its agent project's policy no longer
        declares it, no executor offers what it needs, its starter may no
        longer write, the key no longer holds, or the session whose work it
        validates is no longer the agent project's), refuses the session
        with that reason (`refuse_validation`) and raises
        `PreconditionFailed`; a refused session runs nothing and raises it
        again. Any other error is raised as it is, for the queue to retry;
        its handler refuses the session on the work's last attempt."""
        ...

    @abstractmethod
    async def finish_validation(
        self, ctx: TenantContext, agent_session_id: UUID, run_id: UUID
    ) -> ValidationSession:
        """System-internal: the session's run is recorded as `run_id`, the
        execution record every run is, and the session is finished. Asked
        again with the same run, it answers the session as stored; with
        another, or once the session is refused, `PreconditionFailed`, since
        a session runs its check once."""
        ...

    @abstractmethod
    async def refuse_validation(
        self, ctx: TenantContext, agent_session_id: UUID, reason: str
    ) -> ValidationSession:
        """System-internal: the session's check cannot run here, for good,
        or its work failed on its last attempt, and the session is refused
        with `reason`, its first characters kept, so its read ends rather
        than waiting for ever. A session refused already answers as stored;
        a finished one, `PreconditionFailed`, since its run is recorded."""
        ...

    @abstractmethod
    async def purge_tenant(self, ctx: TenantContext) -> int:
        """The sweep, for one tenant past its own retention: its validation
        sessions, a batch at most a call. Any other tenant returns 0 and
        reads nothing."""
        ...
