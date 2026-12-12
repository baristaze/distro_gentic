"""The evidence's ports when a root wires nothing of its own: an executor
that refuses every run and a work product that cannot be read, both loud;
and the work product a process keeps in memory, a test's and a single
process's."""

from uuid import UUID

from acme.om.context import TenantContext
from acme.om.evidence.executor import ExecutorInterface
from acme.om.evidence.types.contract import Offer
from acme.om.evidence.types.validation import ExecutionRequest, ExecutorReport, WorkProduct
from acme.om.evidence.work_product import WorkProductInterface
from acme.om.exceptions import Unavailable


class ExecutorAbsentImpl(ExecutorInterface):
    """Loud: no executor is wired, so nothing is validated, and nothing
    pretends it was. Every refusal says `why` none is."""

    def __init__(self, why: str = "this platform has no executor to validate on") -> None:
        self._why = why

    async def offer(self, ctx: TenantContext) -> Offer:
        raise Unavailable(self._why)

    async def run(self, ctx: TenantContext, request: ExecutionRequest) -> ExecutorReport:
        raise Unavailable(self._why)


class WorkProductAbsentImpl(WorkProductInterface):
    """Loud: no work product is wired, so none is read, and the gate counts
    no success on what it cannot see."""

    async def delivered(self, ctx: TenantContext, agent_session_id: UUID) -> WorkProduct | None:
        raise Unavailable("this platform reads no work product")


class WorkProductMemoryImpl(WorkProductInterface):
    """Each session's work product as this process was told it."""

    def __init__(self) -> None:
        self._work_products: dict[tuple[UUID, UUID], WorkProduct] = {}

    def deliver(self, org_id: UUID, agent_session_id: UUID, work_product: WorkProduct) -> None:
        self._work_products[(org_id, agent_session_id)] = work_product

    async def delivered(self, ctx: TenantContext, agent_session_id: UUID) -> WorkProduct | None:
        return self._work_products.get((ctx.org_id, agent_session_id))
