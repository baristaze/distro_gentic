"""Composes one service impl per hosted namespace over the managers and
hands back the network-layer root the container holds."""

from datetime import timedelta

from acme.infra.root import InfraInterface
from acme.integrations.root import IntegrationsInterface
from acme.om.agent_projects import AgentProjectsManagerInterface
from acme.om.agents.types.kind import AgentKindCatalog
from acme.om.intake import IntakeManagerInterface
from acme.om.root import Managers
from acme.services.api.services import (
    AdminServiceInterface,
    AgentSessionsServiceInterface,
    ChangeEventsServiceInterface,
    FlagsServiceInterface,
    LeasesServiceInterface,
    MediaServiceInterface,
    RealtimeServiceInterface,
    ServicesInterface,
    TenancyServiceInterface,
    WebhooksServiceInterface,
)
from acme.services.api.services.impl.admin import AdminServiceImpl
from acme.services.api.services.impl.agent_sessions import AgentSessionsServiceImpl, PlaceLocally
from acme.services.api.services.impl.change_events import ChangeEventsServiceImpl
from acme.services.api.services.impl.flags import FlagsServiceImpl
from acme.services.api.services.impl.leases import LeasesServiceImpl
from acme.services.api.services.impl.media import MediaServiceImpl
from acme.services.api.services.impl.realtime import RealtimeServiceImpl
from acme.services.api.services.impl.tenancy import TenancyServiceImpl
from acme.services.api.services.impl.webhooks import WebhooksServiceImpl
from acme.services.api.services.questions import QuestionStreamsInterface
from acme.services.api.types.tenancy import RetentionView


class ServicesImpl(ServicesInterface):
    def __init__(
        self,
        admin: AdminServiceInterface,
        change_events: ChangeEventsServiceInterface,
        flags: FlagsServiceInterface,
        leases: LeasesServiceInterface,
        media: MediaServiceInterface,
        realtime: RealtimeServiceInterface,
        tenancy: TenancyServiceInterface,
        webhooks: WebhooksServiceInterface,
        # A copy adds its entries below this line.
        agent_sessions: AgentSessionsServiceInterface,
    ) -> None:
        self._admin = admin
        self._change_events = change_events
        self._flags = flags
        self._leases = leases
        self._media = media
        self._realtime = realtime
        self._tenancy = tenancy
        self._webhooks = webhooks
        # A copy adds its entries below this line.
        self._agent_sessions = agent_sessions

    def get_admin_service(self) -> AdminServiceInterface:
        return self._admin

    def get_change_events_service(self) -> ChangeEventsServiceInterface:
        return self._change_events

    def get_flags_service(self) -> FlagsServiceInterface:
        return self._flags

    def get_lease_service(self) -> LeasesServiceInterface:
        return self._leases

    def get_media_service(self) -> MediaServiceInterface:
        return self._media

    def get_realtime_service(self) -> RealtimeServiceInterface:
        return self._realtime

    def get_tenancy_service(self) -> TenancyServiceInterface:
        return self._tenancy

    def get_webhooks_service(self) -> WebhooksServiceInterface:
        return self._webhooks

    # A copy adds its entries below this line.

    def get_agent_sessions_service(self) -> AgentSessionsServiceInterface:
        return self._agent_sessions


def build_services(
    managers: Managers,
    infra: InfraInterface,
    integrations: IntegrationsInterface,
    head_max_age: timedelta,
    retention: RetentionView,
    streams: QuestionStreamsInterface,
    *,
    intake: IntakeManagerInterface,
    agent_projects: AgentProjectsManagerInterface,
    agent_project_required: bool,
    kinds: AgentKindCatalog,
    place_locally: PlaceLocally,
) -> ServicesInterface:
    """In-process impls only: a Python caller outside the process reaches the
    same services through the typed client under `clients/python`. `streams`
    is the process's stream sink, which the loops this process runs in a
    request emit to. A delivery from an integration reaches `intake`, a
    session starts in one of `agent_projects`, as `agent_project_required`
    says, and its kind's bounds are read from `kinds`. A session started
    local is pinned by `place_locally`."""
    return ServicesImpl(
        admin=AdminServiceImpl(managers.tenancy_operator, managers.work_operator),
        change_events=ChangeEventsServiceImpl(managers.change_events),
        flags=FlagsServiceImpl(infra.get_flags()),
        leases=LeasesServiceImpl(managers.leases),
        media=MediaServiceImpl(managers.media),
        realtime=RealtimeServiceImpl(
            managers.tenancy, managers.change_events, infra.get_topics(), head_max_age
        ),
        tenancy=TenancyServiceImpl(managers.tenancy, retention),
        webhooks=WebhooksServiceImpl(
            integrations.get_identity_provider(),
            integrations.get_operator_identity_provider(),
            infra.get_queues(),
            integrations.get_integration,
            intake,
        ),
        # A copy adds its entries below this line.
        agent_sessions=AgentSessionsServiceImpl(
            managers.agent_sessions,
            managers.agents,
            managers.agent_steps,
            managers.tools,
            managers.attribution,
            managers.loop,
            managers.windows,
            managers.spend_budgets_operator,
            streams,
            agent_projects,
            agent_project_required=agent_project_required,
            kinds=kinds,
            place_locally=place_locally,
        ),
    )
