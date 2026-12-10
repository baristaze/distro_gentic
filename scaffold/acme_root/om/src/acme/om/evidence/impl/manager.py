from collections import Counter
from collections.abc import Callable, Sequence
from datetime import datetime
from uuid import UUID

from pydantic import Field

from acme.om.agent_projects.policies import SessionAgentProjectsInterface
from acme.om.base import OmBase, new_id, utcnow
from acme.om.context import Permission, Role, TenantContext
from acme.om.evidence.collector import collect, digest
from acme.om.evidence.executor import ExecutorInterface, Executors
from acme.om.evidence.manager import EvidenceManagerInterface
from acme.om.evidence.rules import (
    by_executor,
    compatibility_refusal,
    execution_request,
    policy_key,
    protection_target,
    stopping_rules,
    trials_of,
)
from acme.om.evidence.storage import EvidenceStorageInterface
from acme.om.evidence.types.inference import Inference, InferenceKind, InferencePage
from acme.om.evidence.types.policy import ValidationPolicy
from acme.om.evidence.types.record import ExecutionRecord, ExecutionRecordPage, RunPurpose
from acme.om.evidence.types.validation import ExecutionRequest, Validation
from acme.om.evidence.work_product import WorkProductInterface
from acme.om.exceptions import (
    NotAuthorized,
    NotFound,
    PreconditionFailed,
    UniqueKeyTaken,
    ValidationFailed,
)
from acme.om.outbox import OutboxRelayInterface
from acme.om.outbox.types.row import OutboxRow, versioned_row
from acme.om.tenancy import TenancyManagerInterface
from acme.om.tools.types.policy import Target

CREATED = "evidence.validation_policy.created"
UPDATED = "evidence.validation_policy.updated"


class EvidenceOptions(OmBase):
    max_limit: int = 200  # rows one page holds
    purge_batch: int = 1000  # rows of each table one purge statement deletes at most
    # The most of a results stream one validation reads; a longer one keeps nothing.
    max_results_bytes: int = Field(default=64 * 1024 * 1024, gt=0)


class EvidenceManagerImpl(EvidenceManagerInterface):
    def __init__(
        self,
        storage: EvidenceStorageInterface,
        tenancy: TenancyManagerInterface,
        relay: OutboxRelayInterface,
        executors: Executors,
        work_product: WorkProductInterface,
        agent_projects: SessionAgentProjectsInterface,
        options: EvidenceOptions,
        clock: Callable[[], datetime] = utcnow,
    ) -> None:
        self._storage = storage
        self._tenancy = tenancy
        self._relay = relay
        self._executors = executors
        self._work_product = work_product
        self._agent_projects = agent_projects
        self._options = options
        self._clock = clock

    # The policy.

    async def get_policy(self, ctx: TenantContext, agent_project: str) -> ValidationPolicy:
        ctx.require(Permission.READ)
        stored = await self._storage.read_policy(ctx.org_id, agent_project)
        if stored is None:
            raise NotFound(f"the agent project {agent_project} declares no validation policy")
        return stored

    async def write_policy(self, ctx: TenantContext, policy: ValidationPolicy) -> ValidationPolicy:
        ctx.require(Permission.MANAGE_MEMBERS)
        if ctx.role is Role.SERVICE:
            raise NotAuthorized("a person declares a validation policy, never a service")
        stored = await self._storage.read_policy(ctx.org_id, policy.agent_project)
        now = self._clock()
        if stored is None:
            created = ValidationPolicy.model_validate(
                {
                    **policy.model_dump(),
                    "created_at": now,
                    "updated_at": now,
                    "created_by": ctx.user_id,
                    "updated_by": ctx.user_id,
                    "version": 1,
                }
            )
            rows = (versioned_row(ctx, CREATED, created.id, created.version),)
            try:
                landed = await self._storage.create_policy(ctx.org_id, created, rows)
            except UniqueKeyTaken as error:
                raise PreconditionFailed(
                    f"the policy of {policy.agent_project} was written meanwhile"
                ) from error
            if not landed:
                raise PreconditionFailed(f"validation policy {created.id} is written already")
            await self._relay_all(ctx, rows)
            return created
        if policy.version != stored.version:
            raise PreconditionFailed(
                f"validation policy {stored.id} is at version {stored.version}"
            )
        # The copy starts from the stored row: its id, its agent project, and its
        # provenance stay.
        updated = stored.model_copy(
            update={
                "checks": policy.checks,
                "requirements": policy.requirements,
                "protected": policy.protected,
                "version": stored.version + 1,
                "updated_at": now,
                "updated_by": ctx.user_id,
            }
        )
        rows = (versioned_row(ctx, UPDATED, updated.id, updated.version),)
        await self._storage.write_policy(ctx.org_id, updated, stored.version, rows)
        await self._relay_all(ctx, rows)
        return updated

    async def protection(
        self, ctx: TenantContext, agent_session_id: UUID, paths: Sequence[str]
    ) -> Target:
        ctx.require(Permission.READ)
        agent_project_id = await self._agent_projects.agent_project_of(ctx, agent_session_id)
        policy = (
            None
            if agent_project_id is None
            else await self._storage.read_policy(ctx.org_id, policy_key(agent_project_id))
        )
        return protection_target(policy, paths)

    # The runs.

    async def record_run(self, ctx: TenantContext, record: ExecutionRecord) -> ExecutionRecord:
        ctx.require(Permission.WRITE)
        if record.purpose is not RunPurpose.WORK:
            raise ValidationFailed("only the executor writes a baseline or a validation run")
        await self._storage.create_record(ctx.org_id, record)
        return record

    async def get_runs(
        self, ctx: TenantContext, agent_session_id: UUID, after: UUID | None, limit: int
    ) -> ExecutionRecordPage:
        ctx.require(Permission.READ)
        limit = self._clamp(limit)
        rows = await self._storage.read_records(ctx.org_id, agent_session_id, after, limit + 1)
        return ExecutionRecordPage(items=tuple(rows[:limit]), has_more=len(rows) > limit)

    async def record_inference(self, ctx: TenantContext, inference: Inference) -> Inference:
        ctx.require(Permission.WRITE)
        runs = set(inference.runs)
        found = await self._storage.read_cited(
            ctx.org_id, inference.agent_session_id, sorted(runs), len(runs) + 1
        )
        missing = runs - {record.id for record in found}
        if missing:
            raise ValidationFailed(
                f"an inference cites runs its session does not hold: {sorted(map(str, missing))}"
            )
        if inference.resolves is not None:
            hypothesis = await self._storage.read_inference(ctx.org_id, inference.resolves)
            if (
                hypothesis is None
                or hypothesis.agent_session_id != inference.agent_session_id
                or hypothesis.kind is not InferenceKind.HYPOTHESIS
            ):
                raise ValidationFailed(
                    f"{inference.resolves} is no hypothesis of session {inference.agent_session_id}"
                )
        await self._storage.create_inference(ctx.org_id, inference)
        return inference

    async def get_inferences(
        self, ctx: TenantContext, agent_session_id: UUID, after: UUID | None, limit: int
    ) -> InferencePage:
        ctx.require(Permission.READ)
        limit = self._clamp(limit)
        rows = await self._storage.read_inferences(ctx.org_id, agent_session_id, after, limit + 1)
        return InferencePage(items=tuple(rows[:limit]), has_more=len(rows) > limit)

    # Validation.

    async def validate(
        self, ctx: TenantContext, agent_session_id: UUID, purpose: RunPurpose
    ) -> tuple[Validation, ...]:
        ctx.require(Permission.WRITE)
        delivery = await self._work_product.delivered(ctx, agent_session_id)
        if delivery is None:
            raise PreconditionFailed(
                f"session {agent_session_id} holds no work product to validate"
            )
        agent_project_id = await self._agent_projects.agent_project_of(ctx, agent_session_id)
        if agent_project_id is None:
            raise PreconditionFailed(
                f"session {agent_session_id} belongs to no agent project, so no validation policy applies"
            )
        policy = await self._storage.read_policy(ctx.org_id, policy_key(agent_project_id))
        if policy is None:
            raise PreconditionFailed(
                f"the agent project {agent_project_id} declares no validation policy"
            )
        request = execution_request(agent_session_id, policy, delivery, purpose)
        if isinstance(request, str):
            raise PreconditionFailed(request)
        planned = await self._planned(ctx, request)
        return tuple([await self._run(ctx, executor, part) for executor, part in planned])

    async def run_check(
        self,
        ctx: TenantContext,
        agent_session_id: UUID,
        agent_project_id: UUID,
        check: str,
        version: str,
        source: str,
        *,
        work_of: UUID | None = None,
    ) -> Validation:
        ctx.require(Permission.WRITE)
        kept = await self._storage.read_validations(ctx.org_id, agent_session_id, None, 1)
        if kept:
            return kept[0]
        policy = await self._storage.read_policy(ctx.org_id, policy_key(agent_project_id))
        if policy is None:
            raise PreconditionFailed(
                f"the agent project {agent_project_id} declares no validation policy"
            )
        declared = next((each for each in policy.checks if each.name == check), None)
        if declared is None:
            raise PreconditionFailed(
                f"the agent project {agent_project_id} declares no check {check}"
            )
        # The executor takes the pin of the session whose work this is, its
        # base and its side of the wall, only from a session of the agent
        # project, read in the caller's tenant. One that is gone, or another's,
        # refuses the check: it never runs bare, or in the cloud, instead.
        if (
            work_of is not None
            and await self._agent_projects.agent_project_of(ctx, work_of) != agent_project_id
        ):
            raise PreconditionFailed(
                f"session {work_of}, whose work this validates, is no session of the "
                f"agent project {agent_project_id}"
            )
        # A check a requirement rates runs its declared trials, stopping
        # where its rule stops them, so its verdict reads a batch and never
        # one lucky run.
        naming = [each for each in policy.requirements if each.check == check]
        rule = stopping_rules(naming).get(check)
        request = ExecutionRequest(
            agent_session_id=agent_session_id,
            agent_project=policy.agent_project,
            purpose=RunPurpose.VALIDATION,
            version=version,
            source=source,
            checks=(declared,),
            trials=(trials_of(naming).get(check, 1),),
            rates=() if rule is None else (rule,),
            protected=policy.protected,
            work_of=work_of,
        )
        ((executor, part),) = await self._planned(ctx, request)
        return await self._run(ctx, executor, part)

    async def _planned(
        self, ctx: TenantContext, request: ExecutionRequest
    ) -> list[tuple[ExecutorInterface, ExecutionRequest]]:
        """Each executor the request's checks name, with its part of the
        request, once every executor offers what its checks need. An
        executor this process does not hold, or a check
        its executor cannot run, refuses the whole request before anything
        runs."""
        planned: list[tuple[ExecutorInterface, ExecutionRequest]] = []
        for name, part in by_executor(request).items():
            executor = self._executors.get(name)
            if executor is None:
                raise PreconditionFailed(f"no executor here is named {name}")
            offer = await executor.offer(ctx)
            for check in part.checks:
                refusal = compatibility_refusal(check, offer)
                if refusal is not None:
                    raise PreconditionFailed(refusal)
            planned.append((executor, part))
        return planned

    async def _run(
        self, ctx: TenantContext, executor: ExecutorInterface, request: ExecutionRequest
    ) -> Validation:
        """Runs `request` on `executor` and keeps what it wrote, every run
        with its validation or none: results past the bound, that do not hash
        to what the executor wrote, or that hold anything not asked for are
        `ValidationFailed`, and nothing is kept. Every executor's report is
        held to these alike, the platform's and a product's."""
        report = await executor.run(ctx, request)
        if len(report.results) > self._options.max_results_bytes:
            raise ValidationFailed(
                f"the results are {len(report.results)} bytes, past the "
                f"{self._options.max_results_bytes} one validation reads"
            )
        if digest(report.results) != report.sha256:
            raise ValidationFailed("the results do not hash to what the executor wrote")
        validation_id = new_id()
        now = self._clock()
        records = collect(
            report.results,
            executor=report.executor,
            agent_session_id=request.agent_session_id,
            agent_project=request.agent_project,
            purpose=request.purpose,
            validation_id=validation_id,
            now=now,
            prepared=report.prepared,
        )
        _refuse_unasked(request, records)
        validation = Validation(
            id=validation_id,
            created_at=now,
            agent_session_id=request.agent_session_id,
            agent_project=request.agent_project,
            purpose=request.purpose,
            version=request.version,
            source=request.source,
            executor=report.executor,
            results_sha256=report.sha256,
            records=tuple(record.id for record in records),
        )
        await self._storage.create_validation(ctx.org_id, validation, records)
        return validation

    async def get_validations(
        self, ctx: TenantContext, agent_session_id: UUID, limit: int
    ) -> tuple[Validation, ...]:
        ctx.require(Permission.READ)
        found = await self._storage.read_validations(
            ctx.org_id, agent_session_id, None, self._clamp(limit)
        )
        return tuple(found)

    # The purges.

    async def purge_agent_session(self, org_id: UUID, agent_session_id: UUID) -> int:
        purged = 0
        while True:
            gone = await self._storage.purge_agent_session(
                org_id, agent_session_id, self._options.purge_batch
            )
            purged += gone
            if gone == 0:
                return purged

    async def purge_tenant(self, ctx: TenantContext) -> int:
        ctx.require(Permission.WRITE)
        if not await self._tenancy.tenant_expired(ctx):
            return 0
        return await self._storage.purge_tenant(ctx.org_id, self._options.purge_batch)

    def _clamp(self, limit: int) -> int:
        return max(1, min(limit, self._options.max_limit))

    async def _relay_all(self, ctx: TenantContext, rows: tuple[OutboxRow, ...]) -> None:
        """The write has committed; a relay that fails is left to the sweep."""
        if rows:
            await self._relay.relay_all(ctx.org_id, rows)


def _refuse_unasked(request: ExecutionRequest, records: Sequence[ExecutionRecord]) -> None:
    """The executor's results hold the checks it was asked for, at the version
    it was asked for, each in no more runs than its trials, and nothing
    else: a run past them would count toward a rate the trials asked never
    earned."""
    asked = {check.name: check.version for check in request.checks}
    trials = {
        check.name: count for check, count in zip(request.checks, request.trials, strict=True)
    }
    for check, runs in Counter(record.check for record in records).items():
        if check in trials and runs > trials[check]:
            raise ValidationFailed(
                f"the results hold {runs} runs of {check}, past the {trials[check]} asked for"
            )
    for record in records:
        if asked.get(record.check) != record.check_version:
            raise ValidationFailed(
                f"the results hold {record.check} {record.check_version}, which was not asked for"
            )
        if record.version != request.version:
            raise ValidationFailed(
                f"the results ran at {record.version}, not the {request.version} asked for"
            )
