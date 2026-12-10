from uuid import UUID

from acme.om.context import TenantContext
from acme.om.platform_agents import PlatformAgentsManagerInterface
from acme.om.platform_agents.types.validation import (
    ValidationStart,
    ValidationStatus,
    ValidationVerdict,
)
from acme.services.api.services.impl.evidence import execution_view
from acme.services.api.services.validations import ValidationsServiceInterface
from acme.services.api.types.platform_agents import StartValidationRequest, ValidationSessionView


class ValidationsServiceImpl(ValidationsServiceInterface):
    def __init__(self, platform_agents: PlatformAgentsManagerInterface) -> None:
        self._platform_agents = platform_agents

    async def start_validation(
        self, ctx: TenantContext, body: StartValidationRequest, agent_session_id: UUID
    ) -> ValidationSessionView:
        start = ValidationStart(
            id=agent_session_id,
            agent_project_id=body.agent_project_id,
            check_name=body.check,
            head=body.head,
            base=body.base,
        )
        session = await self._platform_agents.start_validation(ctx, start)
        if session.status is ValidationStatus.QUEUED:
            # Nothing has run yet, so there is no verdict to read.
            return _view(ValidationVerdict(session=session))
        # A start asked again answers the session as stored, which may have run.
        return _view(await self._platform_agents.get_verdict(ctx, session.id))

    async def get_validation(
        self, ctx: TenantContext, agent_session_id: UUID
    ) -> ValidationSessionView:
        return _view(await self._platform_agents.get_verdict(ctx, agent_session_id))


def _view(verdict: ValidationVerdict) -> ValidationSessionView:
    session = verdict.session
    return ValidationSessionView(
        id=session.id,
        created_at=session.created_at,
        created_by=session.created_by,
        agent_project_id=session.agent_project_id,
        check=session.check_name,
        head=session.head,
        base=session.base,
        status=session.status,
        finished_at=session.finished_at,
        passed=verdict.passed,
        reason=verdict.reason,
        run=None if verdict.record is None else execution_view(verdict.record),
    )
