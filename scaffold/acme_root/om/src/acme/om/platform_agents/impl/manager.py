from collections.abc import Callable
from datetime import datetime, timedelta
from uuid import UUID

from acme.om.attribution.rules import principal_of
from acme.om.base import OmBase, utcnow
from acme.om.context import Permission, TenantContext
from acme.om.evidence import EvidenceManagerInterface
from acme.om.evidence.rules import policy_key, session_refusal
from acme.om.evidence.types.record import ExecutionRecord
from acme.om.exceptions import NotAuthorized, NotFound, PreconditionFailed, ValidationFailed
from acme.om.outbox import OutboxRelayInterface
from acme.om.outbox.types.row import OutboxRow, outbox_row, versioned_row
from acme.om.platform_agents.kinds import VALIDATION_POLL, ValidationPayload, ValidationWorkKind
from acme.om.platform_agents.manager import PlatformAgentsManagerInterface
from acme.om.platform_agents.storage import PlatformAgentsStorageInterface
from acme.om.platform_agents.types.validation import (
    REFUSAL_MAX,
    ValidationSession,
    ValidationStart,
    ValidationStatus,
    ValidationVerdict,
)
from acme.om.tenancy import TenancyManagerInterface
from acme.om.work.types.work_item import work_row_kind

RUNS_PAGE = 200  # a validation session's runs one read of the evidence asks for

CREATED = "platform_agents.validation_session.created"
UPDATED = "platform_agents.validation_session.updated"


class PlatformAgentsOptions(OmBase):
    purge_batch: int = 1000  # validation sessions one purge statement deletes at most
    # How often a lead's read of a validation session looks again while its
    # check waits or runs (`tools.validation_sessions`).
    validation_poll: timedelta = VALIDATION_POLL


class PlatformAgentsManagerImpl(PlatformAgentsManagerInterface):
    def __init__(
        self,
        storage: PlatformAgentsStorageInterface,
        tenancy: TenancyManagerInterface,
        relay: OutboxRelayInterface,
        evidence: EvidenceManagerInterface,
        options: PlatformAgentsOptions,
        clock: Callable[[], datetime] = utcnow,
    ) -> None:
        self._storage = storage
        self._tenancy = tenancy
        self._relay = relay
        self._evidence = evidence
        self._options = options
        self._clock = clock

    async def start_validation(
        self, ctx: TenantContext, start: ValidationStart
    ) -> ValidationSession:
        ctx.require(Permission.WRITE)
        # Refused before anything is written: a check its agent project does not
        # declare would only fail for good on the worker. The policy is read
        # in the caller's tenant, so another tenant's agent project has none.
        policy = await self._evidence.get_policy(ctx, policy_key(start.agent_project_id))
        if all(each.name != start.check_name for each in policy.checks):
            raise ValidationFailed(
                f"the agent project {start.agent_project_id} declares no check {start.check_name}"
            )
        now = self._clock()
        session = ValidationSession(
            id=start.id,
            created_at=now,
            updated_at=now,
            created_by=ctx.user_id,
            updated_by=ctx.user_id,
            agent_project_id=start.agent_project_id,
            check_name=start.check_name,
            head=start.head,
            base=start.base,
            work_of=start.work_of,
            key_id=principal_of(ctx).key_id,
        )
        # Its work lands with the session, on the platform's own lane: the
        # platform's worker runs it on a fresh executor. No loop is asked
        # for, so no runner claims it and no model is called.
        rows = (
            versioned_row(ctx, CREATED, session.id, session.version),
            outbox_row(
                ctx,
                work_row_kind(ValidationWorkKind.VALIDATION),
                session.id,
                ValidationPayload().model_dump(mode="json"),
            ),
        )
        if not await self._storage.create_validation(ctx.org_id, session, rows):
            return await self.get_validation(ctx, start.id)
        await self._relay_all(ctx, rows)
        return session

    async def get_validation(self, ctx: TenantContext, agent_session_id: UUID) -> ValidationSession:
        ctx.require(Permission.READ)
        found = await self._storage.read_validation(ctx.org_id, agent_session_id)
        if found is None:
            raise NotFound(f"validation session {agent_session_id} not found")
        return found

    async def get_verdict(self, ctx: TenantContext, agent_session_id: UUID) -> ValidationVerdict:
        session = await self.get_validation(ctx, agent_session_id)
        if session.refusal is not None:
            # A refused session never ran: it did not pass, and says why.
            return ValidationVerdict(session=session, passed=False, reason=session.refusal)
        if session.run_id is None:
            return ValidationVerdict(session=session)
        # The session was read in its tenant first: the evidence reads its
        # runs by the session's id alone.
        runs = await self._runs(ctx, session.id)
        record = next((each for each in runs if each.id == session.run_id), None)
        if record is None:
            return ValidationVerdict(session=session)
        # The run passes at the grade its agent project's policy asks of the
        # check, never on a double or a dependency that was not there; a
        # rated check passes only as its requirements judge its trials.
        policy = await self._evidence.get_policy(ctx, policy_key(session.agent_project_id))
        kept = await self._evidence.get_validations(ctx, session.id, 1)
        order = {run: at for at, run in enumerate(kept[0].records)} if kept else {}
        batch = [each for each in runs if each.validation_id == record.validation_id]
        reason = session_refusal(policy, record, batch, session.head, order)
        return ValidationVerdict(
            session=session, passed=reason is None, reason=reason, record=record
        )

    async def run_validation(self, ctx: TenantContext, agent_session_id: UUID) -> ValidationSession:
        ctx.require(Permission.WRITE)
        stored = await self.get_validation(ctx, agent_session_id)
        if stored.status is ValidationStatus.FINISHED:
            return stored
        if stored.refusal is not None:
            raise PreconditionFailed(stored.refusal)
        # The evidence keeps the run with the session's id: a retry after the
        # run was kept runs nothing more, and finishes with it whoever its
        # starter is now. A run not kept yet runs on its starter's authority,
        # as an agent's validation runs on its principal's, and on the pin of
        # the session whose work it validates, if one. What is refused
        # before anything runs, the check, its starter's authority, or that
        # session, no retry changes, so the session is refused with the
        # reason, and its read ends there.
        kept = await self._evidence.get_validations(ctx, stored.id, 1)
        if kept:
            validation = kept[0]
        else:
            try:
                starter = await self._starter(ctx, stored)
                validation = await self._evidence.run_check(
                    starter,
                    stored.id,
                    stored.agent_project_id,
                    stored.check_name,
                    stored.head,
                    stored.base,
                    work_of=stored.work_of,
                )
            except PreconditionFailed as refused:
                await self.refuse_validation(ctx, agent_session_id, refused.message)
                raise
        if not validation.records:
            raise ValidationFailed(
                f"validation session {agent_session_id} kept no run of its check"
            )
        # A rated check's trials are one batch; the session names the last,
        # and its verdict reads the whole batch by that run's validation.
        return await self.finish_validation(ctx, agent_session_id, validation.records[-1])

    async def finish_validation(
        self, ctx: TenantContext, agent_session_id: UUID, run_id: UUID
    ) -> ValidationSession:
        ctx.require(Permission.WRITE)
        stored = await self.get_validation(ctx, agent_session_id)
        if stored.status is ValidationStatus.FINISHED:
            if stored.run_id == run_id:
                return stored
            raise PreconditionFailed(
                f"validation session {agent_session_id} finished already, with run {stored.run_id}"
            )
        if stored.refusal is not None:
            raise PreconditionFailed(
                f"validation session {agent_session_id} is refused: {stored.refusal}"
            )
        now = self._clock()
        finished = stored.model_copy(
            update={
                "status": ValidationStatus.FINISHED,
                "run_id": run_id,
                "finished_at": now,
                "version": stored.version + 1,
                "updated_at": now,
                "updated_by": ctx.user_id,
            }
        )
        rows = (versioned_row(ctx, UPDATED, finished.id, finished.version),)
        await self._storage.write_validation(ctx.org_id, finished, stored.version, rows)
        await self._relay_all(ctx, rows)
        return finished

    async def refuse_validation(
        self, ctx: TenantContext, agent_session_id: UUID, reason: str
    ) -> ValidationSession:
        ctx.require(Permission.WRITE)
        stored = await self.get_validation(ctx, agent_session_id)
        if stored.status is ValidationStatus.REFUSED:
            return stored
        if stored.status is ValidationStatus.FINISHED:
            raise PreconditionFailed(
                f"validation session {agent_session_id} finished already, with run {stored.run_id}"
            )
        now = self._clock()
        refused = stored.model_copy(
            update={
                "status": ValidationStatus.REFUSED,
                "refusal": reason[:REFUSAL_MAX],
                "version": stored.version + 1,
                "updated_at": now,
                "updated_by": ctx.user_id,
            }
        )
        rows = (versioned_row(ctx, UPDATED, refused.id, refused.version),)
        await self._storage.write_validation(ctx.org_id, refused, stored.version, rows)
        await self._relay_all(ctx, rows)
        return refused

    async def purge_tenant(self, ctx: TenantContext) -> int:
        ctx.require(Permission.WRITE)
        if not await self._tenancy.tenant_expired(ctx):
            return 0
        return await self._storage.purge_tenant(ctx.org_id, self._options.purge_batch)

    async def _starter(self, ctx: TenantContext, session: ValidationSession) -> TenantContext:
        """The live context of the session's starter, read now, at a role no
        higher than the API key they started it on: a key never runs a check
        at its creator's role. `PreconditionFailed` when the starter holds no
        place in the tenant, the key no longer holds, or the role left them
        no write: such a run never would (ADR 2039)."""
        try:
            starter = await self._tenancy.delegated_context(
                ctx, ctx.org_id, session.created_by, session.key_id
            )
            starter.require(Permission.WRITE)
        except NotAuthorized as refused:
            raise PreconditionFailed(
                f"validation session {session.id} runs on its starter's authority: "
                f"{refused.message}"
            ) from None
        return starter

    async def _runs(self, ctx: TenantContext, agent_session_id: UUID) -> list[ExecutionRecord]:
        """Every run of the session, oldest first: a rated check's trials
        may fill more than one page."""
        runs: list[ExecutionRecord] = []
        after = None
        while True:
            page = await self._evidence.get_runs(ctx, agent_session_id, after, RUNS_PAGE)
            runs.extend(page.items)
            if not page.has_more or not page.items:
                return runs
            after = page.items[-1].id

    async def _relay_all(self, ctx: TenantContext, rows: tuple[OutboxRow, ...]) -> None:
        """The write has committed; a relay that fails is left to the sweep."""
        await self._relay.relay_all(ctx.org_id, rows)
