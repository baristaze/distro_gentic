"""The evidence swimlane: what makes a result. Every execution is a record
of the version and the environment it ran in, with the provenance of each
dependency; hypotheses and findings are records linked to the runs that
show them. Each agent project declares a validation policy and the paths the
agent may not change. Validation runs on a fresh executor, never in the
agent's workspace, and the result gate (`impl/gate.py`) accepts a success
only on the runs that executor wrote at the head delivered."""

from abc import ABC, abstractmethod
from collections.abc import Sequence
from uuid import UUID

from acme.om.context import TenantContext, stageless
from acme.om.evidence.types.inference import Inference, InferencePage
from acme.om.evidence.types.policy import ValidationPolicy
from acme.om.evidence.types.record import ExecutionRecord, ExecutionRecordPage, RunPurpose
from acme.om.evidence.types.validation import Validation
from acme.om.tools.types.policy import Target


class EvidenceManagerInterface(ABC):
    # The policy.

    @abstractmethod
    async def get_policy(self, ctx: TenantContext, agent_project: str) -> ValidationPolicy:
        """The validation policy kept under `agent_project`, an agent project's id
        (`rules.policy_key`); `NotFound` when it declares none."""
        ...

    @abstractmethod
    async def write_policy(self, ctx: TenantContext, policy: ValidationPolicy) -> ValidationPolicy:
        """Declares or changes an agent project's policy, as a person who manages
        the tenant: a service, and so an agent, is `NotAuthorized`. A write
        after the create names the version it read (`PreconditionFailed`
        otherwise), and the version is the manager's."""
        ...

    @abstractmethod
    async def protection(
        self, ctx: TenantContext, agent_session_id: UUID, paths: Sequence[str]
    ) -> Target:
        """What a call of the session that changes `paths` acts on, for
        policy to read: whether the policy of the session's agent project, as the
        agent projects answer it, protects any of them. A session of no agent project,
        or of one with no policy, has nothing protected. A tool that changes
        files reports it as its target, and the platform's ceiling denies
        the call (`rules.PROTECTED_CEILING`), or refuses the call itself."""
        ...

    # The runs.

    @abstractmethod
    async def record_run(self, ctx: TenantContext, record: ExecutionRecord) -> ExecutionRecord:
        """Keeps one of the agent's own runs, written once. Only the executor
        writes a baseline or a validation: such a record here is
        `ValidationFailed`."""
        ...

    @abstractmethod
    async def get_runs(
        self, ctx: TenantContext, agent_session_id: UUID, after: UUID | None, limit: int
    ) -> ExecutionRecordPage:
        """One page of the session's runs, oldest first, strictly after
        `after`; `limit` is clamped."""
        ...

    @abstractmethod
    async def record_inference(self, ctx: TenantContext, inference: Inference) -> Inference:
        """Keeps a hypothesis or a finding, written once. Every run it cites
        is a run of its session, and the hypothesis a finding resolves is
        one of its session's hypotheses; otherwise `ValidationFailed`."""
        ...

    @abstractmethod
    async def get_inferences(
        self, ctx: TenantContext, agent_session_id: UUID, after: UUID | None, limit: int
    ) -> InferencePage:
        """One page of the session's hypotheses and findings, oldest first."""
        ...

    # Validation.

    @abstractmethod
    async def validate(
        self, ctx: TenantContext, agent_session_id: UUID, purpose: RunPurpose
    ) -> tuple[Validation, ...]:
        """Runs the session's checks on a fresh executor and keeps what it
        wrote: a `validation` at the committed head, of the checks the
        change asks for, or a `baseline` at the base, of every check the
        policy requires. Each executor the checks name runs its own
        validation, in name order, and each is answered.
        The checks, fixtures, and runner come from the base. The policy is
        the session's agent project's, as the agent projects answer it, never one the
        work product names. Refused before anything runs
        (`PreconditionFailed`) when the session holds no work product,
        belongs to no agent project, its agent project declares no policy, its
        tree is dirty, its change touches a protected path, nothing is asked
        for, or no executor here can run a check. Results that do not hash
        to what an executor wrote, or that do not read as the contract says,
        are `ValidationFailed`, and nothing of that validation is kept."""
        ...

    @abstractmethod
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
        """System-internal: one check the agent project's policy declares, run
        on a fresh executor at `version`, with the checks, fixtures, and
        runner from `source`, for `agent_session_id`, a session with no agent (a
        validation session). With `work_of`, the session whose work it
        validates, the executor runs it on that session's pin, its base and
        its side of its tenant's wall, as that session's own validation
        runs. It runs once, or, when a requirement rates it,
        its declared trials, stopping where the rate's rule stops them. What
        it wrote is kept as `validate` keeps it. A session runs its check
        once: asked again, it answers the validation it kept and runs
        nothing. Refused before anything runs
        (`PreconditionFailed`) when the agent project declares no policy, the
        policy declares no such check, the executor cannot run it, or
        `work_of` is no session of the agent project in the caller's tenant;
        its results are refused as `validate` refuses them."""
        ...

    @abstractmethod
    async def get_validations(
        self, ctx: TenantContext, agent_session_id: UUID, limit: int
    ) -> tuple[Validation, ...]:
        """The session's validations and baselines, oldest first; `limit` is
        clamped."""
        ...

    # The purges.

    @abstractmethod
    @stageless
    async def purge_agent_session(self, org_id: UUID, agent_session_id: UUID) -> int:
        """System-internal: a purged session's runs, validations, and
        hypotheses and findings, under the purge login, in the tenant
        named; for no principal. Returns how many went."""
        ...

    @abstractmethod
    async def purge_tenant(self, ctx: TenantContext) -> int:
        """The sweep, for one tenant past its own retention: its policies,
        then its runs, a batch at most a call. Any other tenant returns 0
        and reads nothing."""
        ...
