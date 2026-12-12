"""The platform's root: every manager the platform adds, built over the
engine's graph through the root's hooks (`acme.om.root_hooks`), and handed
back as one frozen object, `PlatformManagers`: the engine's `Managers` with
the platform's beside them, and the product's namespaces' (`ProductManagers`).
What a process sets on the platform's managers is one options object,
`PlatformRootOptions`; what a product adds to the platform's kinds is
`ProductKinds`, declared once in `acme.om.product_kinds`, and to its
namespaces `ProductNamespaces`, in `acme.om.product_namespaces`. Every
process builds its managers with `build_platform_managers`."""

import re
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from types import MappingProxyType
from typing import Any, TypedDict, Unpack, cast
from uuid import UUID

from acme.infra.agent_workspaces import IsolationMode
from acme.infra.cache import CacheScope
from acme.infra.keys import KeyServiceInterface
from acme.infra.root import InfraInterface
from acme.infra.transports import TransportInterface
from acme.integrations.events import IntegrationAbsentImpl
from acme.integrations.root import IntegrationsInterface
from acme.om.agent_automations import AgentAutomationsManagerInterface
from acme.om.agent_automations.actions import AgentAutomationActionInterface
from acme.om.agent_billing.gate import MoneyGateInterface
from acme.om.agent_billing.impl.gate import MoneyCallGateImpl
from acme.om.agent_billing.impl.prices import PriceBookTableImpl
from acme.om.agent_knowledge import AgentKnowledgeManagerInterface
from acme.om.agent_projects import AgentProjectsManagerInterface
from acme.om.agent_projects.impl.manager import AgentProjectsManagerImpl, AgentProjectsOptions
from acme.om.agent_projects.impl.policies import SessionAgentProjectsBoundImpl
from acme.om.agent_projects.impl.retention import SessionAgentProjectBoundImpl
from acme.om.agent_projects.impl.sessions import AgentSessionsInAgentProjectImpl
from acme.om.agent_projects.policies import SessionAgentProjectsInterface
from acme.om.agent_root import LOCAL, AgentRootOptions, refuse_quiet_spend
from acme.om.agent_sessions import AgentSessionsManagerInterface
from acme.om.agent_steps import AgentStepsManagerInterface
from acme.om.agent_workspaces import AgentWorkspacesManagerInterface
from acme.om.agent_workspaces import rules as workspace_rules
from acme.om.agent_workspaces.agent_projects import (
    PullRequestsInterface,
    SourceControlInterface,
    WorkspaceAgentProjectsInterface,
)
from acme.om.agent_workspaces.git import RepositoryReaderInterface, WorkspaceGitInterface
from acme.om.agent_workspaces.impl.agent_projects import (
    PullRequestsNullImpl,
    WorkspaceAgentProjectsBoundImpl,
)
from acme.om.agent_workspaces.impl.executor import (
    APART,
    ExecutorAgentWorkspacesImpl,
    ExecutorOptions,
    Pin,
)
from acme.om.agent_workspaces.impl.forge import SourceControlAbsentImpl, SourceControlForgeImpl
from acme.om.agent_workspaces.impl.git import GitOptions, WorkspaceGitTransportImpl
from acme.om.agent_workspaces.impl.manager import AgentWorkspacesManagerImpl, AgentWorkspacesOptions
from acme.om.agent_workspaces.impl.reader import RepositoryReaderGitImpl
from acme.om.agent_workspaces.impl.sessions import AgentSessionsPinnedImpl
from acme.om.agent_workspaces.impl.tools import HeldWorkspaces, ToolsManagerAgentWorkspacesImpl
from acme.om.agent_workspaces.impl.work_product import WorkProductAgentWorkspacesImpl
from acme.om.agent_workspaces.pinned import PinnedWorkspacesInterface
from acme.om.agent_workspaces.types.host import HostOffer
from acme.om.agents import AgentsManagerInterface, ResultGateInterface
from acme.om.agents.hooks import LoopHooksInterface
from acme.om.agents.impl.hooks import LoopHooksNullImpl
from acme.om.agents.rules import start_refusal
from acme.om.agents.types.kind import AgentKind, AgentKindCatalog, Starter
from acme.om.base import utcnow
from acme.om.benchmarks import BenchmarksManagerInterface
from acme.om.benchmarks.impl.manager import BenchmarksManagerImpl
from acme.om.change_events import ChangeEventsManagerInterface
from acme.om.change_events.impl.manager import ChangeEventsOptions
from acme.om.cloud_pool import CloudPoolManagerInterface, CloudPoolOperatorManagerInterface
from acme.om.cloud_pool.impl.manager import CloudPoolManagerImpl, CloudPoolOptions
from acme.om.cloud_pool.impl.operator import CloudPoolOperatorManagerImpl
from acme.om.context import RequestContext, TenantContext
from acme.om.evidence import (
    EvidenceManagerInterface,
    ExecutorInterface,
    Executors,
    WorkProductInterface,
)
from acme.om.evidence.impl.gate import ResultGateEvidenceImpl
from acme.om.evidence.impl.manager import EvidenceManagerImpl, EvidenceOptions
from acme.om.evidence.impl.ports import ExecutorAbsentImpl
from acme.om.evidence.rules import PROTECTED_CEILING
from acme.om.exceptions import NotFound, Unavailable
from acme.om.exec_relay import ExecRelayManagerInterface
from acme.om.exec_relay.impl.instances import PlacedInstancesRelayedImpl
from acme.om.exec_relay.impl.manager import ExecRelayManagerImpl, ExecRelayOptions
from acme.om.exec_relay.impl.placement import ItemTreesSessionsImpl, PlacementClaimsRelayedImpl
from acme.om.exec_relay.impl.transport import TransportRelayImpl
from acme.om.exec_relay.impl.workspaces import PlacedWorkspacesRelayedImpl
from acme.om.hosts import HostsManagerInterface
from acme.om.hosts.impl.manager import HostsManagerImpl, HostsOptions
from acme.om.hosts.impl.placement import inside_wall
from acme.om.hosts.rules import ENROLLMENT_PREFIX
from acme.om.idempotency.impl.manager import IdempotencyOptions
from acme.om.intake import IntakeManagerInterface
from acme.om.language_models.layer import LanguageModelsLayer
from acme.om.leases.hooks import AskCheckInterface, LeasableResourceKindInterface
from acme.om.leases.impl.manager import LeasesOptions
from acme.om.leases.types.leasable_resource import LeasableResourceKind
from acme.om.media.impl.manager import MediaOptions
from acme.om.orchestrations.impl.manager import OrchestrationsOptions
from acme.om.orchestrations.kinds import OrchestrationKinds
from acme.om.outbox import OutboxRelayInterface
from acme.om.park_alerts.impl.manager import ParkAlertsOptions
from acme.om.placement import PlacementManagerInterface, PlacementOperatorManagerInterface
from acme.om.placement.impl.manager import PlacementManagerImpl, PlacementOptions
from acme.om.placement.impl.operator import (
    PlacementOperatorManagerImpl,
    PlacementOperatorOptions,
)
from acme.om.placement.kinds import (
    ClaimantKinds,
    ClaimantKindSpec,
    PlacedKindSpec,
    platform_claimant_kinds,
)
from acme.om.platform_agents import PlatformAgentsManagerInterface
from acme.om.platform_agents import rules as platform_agent_rules
from acme.om.platform_agents.catalog import (
    PlatformAgents,
    refuse_reach,
    with_assistant_tools,
    with_object_model,
    with_shipped,
)
from acme.om.platform_agents.folders import KindFolder
from acme.om.platform_agents.impl.gate import ResultGateReviewImpl
from acme.om.platform_agents.impl.manager import PlatformAgentsManagerImpl, PlatformAgentsOptions
from acme.om.platform_agents.impl.manuals import AgentsManagerOwnManualsImpl
from acme.om.platform_agents.kinds import (
    GRACES,
    PROMPT_CACHE_LIFE,
    TOOLSETS,
    WARM_GRACE,
    WORKSPACE_BASE_KINDS,
    hand_off_to,
    handoff_toolset,
)
from acme.om.platform_agents.shipped import FOLDERS, SHIPPED
from acme.om.platform_agents.tools.handoff import HandOffImpl
from acme.om.platform_loop_hooks import PlatformLoopHooksImpl
from acme.om.privacy import PrivacyManagerInterface
from acme.om.privacy.impl.keys import AgentSessionKeysImpl
from acme.om.privacy.impl.records import RecordSealKeysImpl
from acme.om.retention import RetentionManagerInterface
from acme.om.retention.agent_projects import SessionAgentProjectInterface
from acme.om.retention.impl.keys import (
    KeyServiceByTenantImpl,
    KeyServiceLocalImpl,
    TenantKeysImpl,
)
from acme.om.retention.impl.manager import RetentionManagerImpl, RetentionOptions
from acme.om.retention.impl.sessions import AgentSessionsRetainedImpl
from acme.om.retention.keys import TenantKeysInterface
from acme.om.root import KINDS, Managers, build_managers
from acme.om.root_hooks import RootHooksInterface, SessionPurge
from acme.om.spend_budgets import SpendBudgetGateInterface, SpendBudgetsManagerInterface
from acme.om.spend_budgets.pricing import PricingInterface
from acme.om.storage.root import StorageInterface
from acme.om.tenancy import TenancyManagerInterface
from acme.om.tenancy.impl.manager import TenancyOptions
from acme.om.tenancy.impl.operator import TenancyOperatorOptions
from acme.om.tenancy.rules import CREDENTIAL_PREFIXES
from acme.om.tools import ToolsManagerInterface
from acme.om.tools.impl.bases import AgentWorkspaceBases
from acme.om.tools.impl.manager import ForkPoints, ToolsOptions
from acme.om.tools.impl.snapshots import SnapshotStore
from acme.om.tools.tool import ToolInterface
from acme.om.tools.types.policy import Decision, ToolPolicyLayer, ToolPolicyRule
from acme.om.tools.types.tool import TOOL_NAME, ToolClass
from acme.om.tools.types.toolset import Toolset
from acme.om.trust.owners import SecretOwnerInterface
from acme.om.watch.kinds import StreamKind
from acme.om.watch.types.port import MAX_PORT, MIN_PORT
from acme.om.windows.gate import CallGateInterface
from acme.om.windows.impl.gate import CallGateSpendBudgetImpl
from acme.om.work.impl.manager import Lanes, WorkOptions
from acme.om.work.kinds import WorkKinds, WorkKindSpec


@dataclass(frozen=True)
class PlatformManagers(Managers):
    """The engine's managers, and the platform's beside them."""

    retention: RetentionManagerInterface
    evidence: EvidenceManagerInterface
    placement: PlacementManagerInterface
    placement_operator: PlacementOperatorManagerInterface
    agent_workspaces: AgentWorkspacesManagerInterface
    pinned_workspaces: PinnedWorkspacesInterface
    """Whether a session's pin can ever be held where the session runs: the
    tools manager that makes each workspace, which the loop's hooks ask
    before a loop's first model call."""
    hosts: HostsManagerInterface
    exec_relay: ExecRelayManagerInterface
    cloud_pool: CloudPoolManagerInterface
    cloud_pool_operator: CloudPoolOperatorManagerInterface
    platform_agents: PlatformAgentsManagerInterface
    agent_projects: AgentProjectsManagerInterface
    benchmarks: BenchmarksManagerInterface
    kinds: AgentKindCatalog
    """The kinds every session starts on, each version they run: what a
    text a person writes for them, such as an agent playbook, reaches."""
    folders: Mapping[str, KindFolder]
    """Every kind that is a folder, the platform's and the product's, by its
    name: the manuals and the wiki its sessions reach as the kind's own."""
    products: ProductManagers
    """The managers of each namespace the product declares, built once in
    this process over the same storage and these managers: what the
    product's tools, its services, and its purges read (`of`)."""


ProductTools = Callable[[Callable[[], PlatformManagers]], tuple[ToolInterface, ...]]
"""A product's tools, built over the managers as the root answers them once
it has built them: a tool keeps the callable and reads a manager through it
when it is called, as the platform's own tools do. The product's own
namespaces' managers are among them (`products.of`)."""


def no_tools(managers: Callable[[], PlatformManagers]) -> tuple[ToolInterface, ...]:
    """A product with no tools of its own."""
    return ()


ProductActions = Callable[
    [Callable[[], PlatformManagers]], tuple[AgentAutomationActionInterface, ...]
]
"""A product's own kinds of agent automation action, built over the managers as
the root answers them, as a product's tools are."""


def no_actions(
    managers: Callable[[], PlatformManagers],
) -> tuple[AgentAutomationActionInterface, ...]:
    """A product with no agent automation action of its own."""
    return ()


@dataclass(frozen=True)
class ProductResourceKind:
    """One of a product's leasable resource kinds: its name, its hooks, whose
    `ASK` is the shape of its ask, and, when it refuses some asks, its check
    of one. The root registers it beside the mechanism's own."""

    name: str
    hooks: LeasableResourceKindInterface
    check: AskCheckInterface | None = None


ProductResources = Callable[[Callable[[], PlatformManagers]], tuple[ProductResourceKind, ...]]
"""A product's own leasable resource kinds, built over the managers as the
root answers them, as a product's tools are."""


def no_resources(managers: Callable[[], PlatformManagers]) -> tuple[ProductResourceKind, ...]:
    """A product with no resource kind of its own."""
    return ()


@dataclass(frozen=True)
class ProductKinds:
    """What a product adds to the platform's kinds: its agent kinds, every
    version it still runs, each kind of its own a folder (`folders`, from
    `platform_agents.folders.folder_of`) whose manuals and wiki reach its
    sessions as the kind's own; its tools, and the authorization classes they
    declare beside the platform's, with the ceiling any of those classes
    holds whatever a tenant's layer says; its work kinds, each with its payload,
    its permission, its lane, and the claimant kind that takes it through
    the gateway; its claimant kinds; its secret owner kinds (`TrustLayer`);
    its stream kinds, each with its bounds (`watch.root.build_stream`) and the
    claimant kinds of its own that write and read it, if any; its executors, each by
    the name a check's `executor` gives; and its kinds of agent automation
    action, each acting in a firing, saying when the run it started
    ended, and checking the person who writes one (`agent_automations.actions`);
    and its leasable resource kinds, each with its hooks, whose `ASK` is
    the shape of its ask, and its check of an ask if it has one.
    Its toolsets join the platform's (`platform_agents.kinds.TOOLSETS`),
    and each toolset its kinds name is one of the two; a name the
    platform's toolsets hold is refused. Each of its agent kinds may name
    its warm grace, how long its workspace stays held after a loop, at
    most the prompt cache's life; one it names none for takes the
    default (`warm_grace`). It names, by name and version, the agent kinds
    of its own whose workspace starts from the workspace base its session's
    agent project names (`workspace_bases`), as the platform names its software engineer
    (`platform_agents.kinds.WORKSPACE_BASE_KINDS`); a pair that is no agent
    kind of its own is refused. It names the document that holds its own
    section of the object model (`object_model`), by its path in the
    knowledge map, which lists it for the tenant's users: the platform
    assistant's current version reads it beside the platform's
    (`docs/object-model.md`), which a product never edits, and a document
    the assistant's corpus does not hold is refused at boot.
    It names the kinds of its own a hand-off may start (`handoffs`), as
    the platform's `handoff` toolset starts its software engineer: each
    is a toolset (`platform_agents.kinds.handoff_toolset`) holding the one
    tool that hands work to that kind, which the root builds, and a kind
    of its own that names the toolset may hand an objective to that kind.
    A name that is no agent kind of its own, or whose latest version a
    person may not start, is refused, since its person confirms the
    session a hand-off makes; so is a toolset of its own under a
    hand-off's name.
    Its agent kinds, those it names alone (`agents`) and its folders'
    versions, join the platform's catalog, which refuses a version
    declared twice; a kind it declares as two folders, or as a folder and
    alone, is refused, so a kind's texts are one folder's. Its tools join the
    platform's, where a registry refuses two of one name. Every other kind
    registers beside the platform's own, which go through the same registries,
    and a name the platform holds is refused, so a product adds kinds and
    never changes one of the platform's. A product's ceiling names a class
    of its own, and the platform holds none for it, so it never loosens or
    doubles one of the platform's (`product_ceilings`). A product's work
    kind names its claimant kind, since no worker of the platform's runs
    it."""

    agents: tuple[AgentKind, ...] = ()
    folders: tuple[KindFolder, ...] = ()
    tools: ProductTools = no_tools
    classes: tuple[str, ...] = ()
    ceilings: Mapping[str, Decision] = field(default_factory=lambda: {})
    work: tuple[WorkKindSpec, ...] = ()
    claimants: tuple[ClaimantKindSpec, ...] = ()
    secret_owners: tuple[SecretOwnerInterface, ...] = ()
    streams: tuple[StreamKind, ...] = ()
    executors: Mapping[str, ExecutorInterface] = field(default_factory=lambda: {})
    actions: ProductActions = no_actions
    assistant_tools: tuple[str, ...] = ()
    object_model: str | None = None
    resources: ProductResources = no_resources
    toolsets: tuple[Toolset, ...] = ()
    graces: Mapping[str, timedelta] = field(default_factory=lambda: {})
    ports: Mapping[str, int] = field(default_factory=lambda: {})
    workspace_bases: frozenset[tuple[str, int]] = frozenset()
    handoffs: tuple[str, ...] = ()

    @property
    def agent_kinds(self) -> tuple[AgentKind, ...]:
        """Every version of every kind of the product's: those it names
        alone, then its folders'."""
        return (*self.agents, *(version for folder in self.folders for version in folder.versions))

    def handoff_tools(
        self, agents: Callable[[], AgentsManagerInterface]
    ) -> tuple[ToolInterface, ...]:
        """The tool of each hand-off the product declares, which hands work to
        a new session of its kind through `agents`, read when it is called."""
        return tuple(HandOffImpl(agents, kind) for kind in self.handoffs)

    def __post_init__(self) -> None:
        platform = {toolset.name for toolset in TOOLSETS}
        declared = {(toolset.name, toolset.version): toolset for toolset in self.toolsets}
        if len(declared) != len(self.toolsets):
            raise ValueError("the product declares a version of a toolset twice")
        for toolset in self.toolsets:
            if toolset.name in platform:
                raise ValueError(
                    f"toolset {toolset.name} is the platform's, which no product changes"
                )
        declared.update({(toolset.name, toolset.version): toolset for toolset in TOOLSETS})
        named = [folder.name for folder in self.folders]
        twice = sorted({name for name in named if named.count(name) > 1})
        if twice:
            raise ValueError(f"the product declares {twice[0]} as two folders")
        for kind in self.agents:
            if kind.name in named:
                raise ValueError(f"the product declares {kind.name} as a folder and alone")
        own = {kind.name for kind in self.agent_kinds}
        self._check_handoffs(own, {toolset.name for toolset in self.toolsets})
        declared.update(
            {
                (toolset.name, toolset.version): toolset
                for toolset in map(handoff_toolset, self.handoffs)
            }
        )
        for kind in self.agent_kinds:
            for toolset in (*kind.toolsets, *kind.deferred):
                if declared.get((toolset.name, toolset.version)) != toolset:
                    raise ValueError(
                        f"{kind.name} v{kind.version} names toolset {toolset.name} at version "
                        f"{toolset.version}, which neither the platform nor the product declares"
                    )
        for name, grace in self.graces.items():
            if name not in own:
                raise ValueError(
                    f"a warm grace names {name}, which is no agent kind of the product's"
                )
            if not timedelta(0) <= grace <= PROMPT_CACHE_LIFE:
                raise ValueError(
                    f"{name}'s warm grace of {grace} runs outside the prompt cache's life "
                    f"of {PROMPT_CACHE_LIFE}"
                )
        self._check_ports(own)
        versions = {(kind.name, kind.version) for kind in self.agent_kinds}
        for name, version in sorted(self.workspace_bases):
            if (name, version) not in versions:
                raise ValueError(
                    f"the kinds that take their agent project's workspace base name {name} v{version}, "
                    "which is no agent kind of the product's"
                )
        for spec in self.work:
            if not isinstance(spec, PlacedKindSpec):
                raise ValueError(f"{spec.name} names no claimant kind, so nothing would claim it")
        # A stream a claimant writes or reads is bound to an item it holds,
        # and only a product's claimant holds one: the host's items are the
        # exec relay's.
        own = {claimant.name for claimant in self.claimants}
        for stream in self.streams:
            for role, kind in (("written", stream.claimant), ("read", stream.reader)):
                if kind is not None and kind not in own:
                    raise ValueError(
                        f"stream kind {stream.name} is {role} by {kind}, "
                        "which is no claimant kind of the product's"
                    )

    def _check_handoffs(self, own: set[str], toolsets: set[str]) -> None:
        """A hand-off names a kind of the product's own, once, whose tool's
        name is a tool name and whose latest version a person may start; no
        toolset of the product's takes its toolset's name."""
        twice = sorted({kind for kind in self.handoffs if self.handoffs.count(kind) > 1})
        if twice:
            raise ValueError(f"the product names the hand-off to {twice[0]} twice")
        for name in self.handoffs:
            if name not in own:
                raise ValueError(
                    f"a hand-off names {name}, which is no agent kind of the product's"
                )
            if re.fullmatch(TOOL_NAME, hand_off_to(name)) is None:
                raise ValueError(
                    f"a hand-off to {name} would be a tool named {hand_off_to(name)}, which is no "
                    "tool's name: a kind a hand-off starts is named in at most 52 lowercase "
                    "letters, digits, and underscores"
                )
            if handoff_toolset(name).name in toolsets:
                raise ValueError(
                    f"toolset {handoff_toolset(name).name} is the hand-off to {name}, which the "
                    "platform builds"
                )
            latest = max(
                (kind for kind in self.agent_kinds if kind.name == name),
                key=lambda kind: kind.version,
            )
            refusal = start_refusal(latest, Starter.PERSON)
            if refusal is not None:
                raise ValueError(
                    f"a hand-off to {name} waits for its person to confirm it, and {refusal}"
                )

    def _check_ports(self, own: set[str]) -> None:
        """A port names a kind of the product's own whose every version runs
        in a workspace, and is one a server can take."""
        for name, port in self.ports.items():
            if name not in own:
                raise ValueError(f"a port names {name}, which is no agent kind of the product's")
            if isinstance(port, bool) or not MIN_PORT <= port <= MAX_PORT:
                raise ValueError(
                    f"{name} declares port {port}, which no server takes: a port is from "
                    f"{MIN_PORT} to {MAX_PORT}"
                )
            for kind in self.agent_kinds:
                if kind.name == name and kind.isolation.mode is IsolationMode.NONE:
                    raise ValueError(
                        f"{name} declares port {port}, but its v{kind.version} runs in no "
                        "workspace to serve it"
                    )

    def port(self, kind: str) -> int | None:
        """The one port a session of `kind` serves from its workspace to a
        viewer who holds a handle to it; None for a kind that declares none,
        as every kind the platform ships."""
        return self.ports.get(kind)

    def warm_grace(self, kind: str) -> timedelta:
        """How long a session of `kind` keeps its workspace held after a
        loop, for a follow-up to find it warm: the grace the product names
        for one of its kinds, the platform's for one it ships, and the
        default for any other."""
        if kind in self.graces:
            return self.graces[kind]
        return GRACES.get(kind, WARM_GRACE)


TenantPurge = Callable[[TenantContext], Awaitable[int]]
"""A namespace's purge of a tenant deleted past its retention: a batch per
statement, answering how many rows went."""

SystemPurge = Callable[[RequestContext], Awaitable[int]]
"""A namespace's purge of its rows past their retention across tenants,
under the sweep's request stage, answering how many rows went."""


@dataclass(frozen=True)
class ProductPurge[M]:
    """A purge of a tenant a product's namespace runs, built over the
    namespace's managers: its name in the sweep, its step, and the purge it
    runs before (`before`), so its rows go before the rows they name. None
    runs it after every other."""

    name: str
    step: Callable[[M], TenantPurge]
    before: str | None = None


@dataclass(frozen=True)
class ProductSweep[M]:
    """A purge across tenants a product's namespace runs, built over the
    namespace's managers: its name in the sweep, its step, and the batch a
    whole one of says there may be more, None the sweep's own."""

    name: str
    step: Callable[[M], SystemPurge]
    batch: int | None = None


@dataclass(frozen=True)
class SweptNamespace:
    """A product's namespace as one process built it: its managers, and its
    purges bound to them, each with the purge it runs before."""

    name: str
    managers: object
    purges: tuple[tuple[str, TenantPurge, str | None], ...]
    sweeps: tuple[tuple[str, SystemPurge, int | None], ...]


@dataclass(frozen=True)
class ProductNamespace[M]:
    """A namespace a product adds: its name, how its managers are built over
    the storage and the platform's managers, once in each process, by its
    root (`ProductManagers`), and the purges the maintenance worker runs of
    it."""

    name: str
    build: Callable[[StorageInterface, PlatformManagers], M]
    purges: tuple[ProductPurge[M], ...] = ()
    sweeps: tuple[ProductSweep[M], ...] = ()

    def swept(self, own: M) -> SweptNamespace:
        """The namespace's managers, as the root built them, and its purges
        over them."""
        return SweptNamespace(
            self.name,
            own,
            tuple((purge.name, purge.step(own), purge.before) for purge in self.purges),
            tuple((sweep.name, sweep.step(own), sweep.batch) for sweep in self.sweeps),
        )


@dataclass(frozen=True)
class ProductNamespaces:
    """What a product adds to the platform's namespaces, each once
    (`acme.om.product_namespaces`): every process's root builds each one's
    managers, the API serves its routes beside the platform's, and the
    maintenance worker runs its purges in order. A name declared twice is
    refused."""

    namespaces: tuple[ProductNamespace[Any], ...] = ()

    def __post_init__(self) -> None:
        names = [namespace.name for namespace in self.namespaces]
        if len(set(names)) != len(names):
            raise ValueError("the product declares a namespace twice")


class ProductManagers:
    """The managers of each namespace a product declares (`declared`), as
    one process's root built them: once, over the storage and the platform's
    managers, right after it builds those. The product's tools read them at
    call time, as they read the platform's, and its services and its purges
    are bound to the same ones. Each manager takes the caller's context, so
    a tool's call reaches the rows of its session's tenant alone."""

    def __init__(self, declared: ProductNamespaces) -> None:
        self.declared = declared
        self._built: Mapping[str, object] | None = None

    def build(self, storage: StorageInterface, managers: PlatformManagers) -> None:
        """Each declared namespace's managers, once; a second build is
        refused, so every reader holds the same ones."""
        if self._built is not None:
            raise RuntimeError("the product's managers are built once in a process")
        self._built = MappingProxyType(
            {
                namespace.name: namespace.build(storage, managers)
                for namespace in self.declared.namespaces
            }
        )

    def of[M](self, namespace: ProductNamespace[M]) -> M:
        """The managers this process built for `namespace`. A namespace the
        product does not declare is refused, and so is a read before the
        root builds them."""
        if self._built is None:
            raise RuntimeError("the product's managers are read before they are built")
        if namespace not in self.declared.namespaces:
            raise LookupError(f"namespace {namespace.name} is not declared by the product")
        return cast(M, self._built[namespace.name])

    def swept(self) -> tuple[SweptNamespace, ...]:
        """Every declared namespace's managers, with its purges bound to
        them."""
        return tuple(namespace.swept(self.of(namespace)) for namespace in self.declared.namespaces)


@dataclass(frozen=True)
class PlatformPorts:
    """The platform's ports a product hands each of its roots, each None for
    the platform's own: agent billing's money gate as the budget gate, the
    evidence's result gate over the work product, the platform's executor
    (the loud null in `local`), the workspaces' work product, and the
    agent projects' rows for a session's agent project, which its workspace binds and
    its retention narrows by. Outside `local`, a root refuses a quiet null
    for any of them. `kinds` is what the product adds to the platform's
    kinds, so every root reads the one registry: none adds nothing. Each
    process's entry point hands its root `PRODUCT_KINDS`
    (`acme.om.product_kinds`), where a product declares them once."""

    spend_budget_gate: SpendBudgetGateInterface | None = None
    result_gate: ResultGateInterface | None = None
    executor: ExecutorInterface | None = None
    work_product: WorkProductInterface | None = None
    agent_session_projects: SessionAgentProjectInterface | None = None
    workspace_agent_projects: WorkspaceAgentProjectsInterface | None = None
    kinds: ProductKinds = field(default_factory=ProductKinds)


PLATFORM_PREFIXES = (*CREDENTIAL_PREFIXES, ENROLLMENT_PREFIX, workspace_rules.PUSH_TOKEN_PREFIX)
"""The prefixes of the platform's credentials that are no claimant's: a
person's and an operator's, an enrollment token's, and a push token's. A
claimant kind's prefix is none of them, so a prefix names one kind."""


def refuse_quiet_nulls(environment: str, *capabilities: object) -> None:
    """Outside `local`, the platform's root refuses a quiet null result gate
    or platform port at boot, as the engine's refuses a quiet null budget
    gate or ledger: every success would end unverified, and a policy keyed
    by a session's agent project would never apply. A loud null is no such
    risk: it refuses each call itself."""
    refuse_quiet_spend(environment, *capabilities)


def product_ceilings(platform: ToolPolicyLayer, product: ProductKinds) -> ToolPolicyLayer:
    """The platform's ceilings with the product's beside them, one rule per
    class the product declares a ceiling for. A ceiling of a class the
    platform's engine knows, of a class the product does not declare, or of
    a class a platform ceiling already names is refused at boot, so a
    product caps its own classes and never touches the platform's."""
    platform_classes = {rule.authorization_class for rule in platform.rules}
    rules: list[ToolPolicyRule] = []
    for name, decision in product.ceilings.items():
        if name in {known.value for known in ToolClass}:
            raise ValueError(f"{name} is a platform class, and its ceiling is the platform's")
        if name not in product.classes:
            raise ValueError(f"a ceiling names {name}, which is no class of the product's")
        if name in platform_classes:
            raise ValueError(f"the platform already holds a ceiling for {name}")
        rules.append(ToolPolicyRule(authorization_class=name, decision=decision))
    return ToolPolicyLayer(rules=(*platform.rules, *rules))


def intake_absent() -> IntakeManagerInterface:
    """No intake in this process: a loud null, so a tool that binds its
    session's work refuses rather than act where no event can find it."""
    raise Unavailable("no intake binds a session's work in this process")


def agent_automations_absent() -> AgentAutomationsManagerInterface:
    """No agent automations in this process: a loud null, so a tool that reads
    the tenant's agent automations refuses rather than answer that it has none."""
    raise Unavailable("no agent automations are read in this process")


def agent_knowledge_absent() -> AgentKnowledgeManagerInterface:
    """No agent knowledge in this process: a loud null, so a tool that searches,
    reads, or suggests agent knowledge refuses rather than answer that none is
    kept."""
    raise Unavailable("no agent knowledge is kept in this process")


@dataclass(frozen=True)
class PlatformRootOptions:
    """What a process sets on the platform's managers. None keeps a manager's
    defaults, or wires the platform's own impl.

    `product_kinds` is what a product adds to the platform's kinds
    (`PlatformPorts.kinds`): its agent kinds, tools, classes, and their
    ceilings, which join the engine's `agent_kinds`, `tool_catalog`,
    `domain_classes`, and the tools' ceilings, each tool reading the
    managers built here at call time; its work kinds and claimant kinds,
    which the work queue and placement read beside the platform's; its
    executors, which run a check that names them; its kinds whose workspace
    starts from their agent project's workspace base, which the workspaces
    read beside the platform's (`WORKSPACE_BASE_KINDS`); and its resource
    kinds, which the leases manager reads beside `noop`. A name the
    platform holds is refused at boot, and so is a kind kept by snapshots
    that prepares its workspace early, whoever declares it
    (`platform_agents.rules.early_refusal`). None adds nothing.

    `product_namespaces` is what a product adds to the platform's
    namespaces (`acme.om.product_namespaces`). The root builds each one's
    managers once, over the storage and the managers built here, and
    answers them as `PlatformManagers.products`, so the product's tools
    reach them at call time, and its services and purges read the same
    ones. None adds none.

    `platform_agents` ships the platform's agents, with the corpus its
    assistant answers from: their kinds join `agent_kinds` and their tools
    join `tool_catalog`, ahead of the adopter's, the product's
    `assistant_tools` join the assistant's, and its `object_model` is named
    in the assistant's prompt. A catalog that holds two tools of one name,
    or lets the assistant reach past reading and handing work on, a slot
    that names a tool the catalog does not hold, or one that names an
    object model the corpus does not hold, is refused at boot
    (`UnsafeConfiguration`). None ships none. `intake` answers the
    intake the process builds over these managers, where the software
    engineer's pull request is bound to its session; None binds nothing,
    so that tool opens none. `agent_knowledge` answers the agent knowledge
    the process builds over them, which the agents search, read, and
    suggest to; None keeps none, so those tools refuse. `agent_automations`
    answers the agent automations the process builds over them, which the
    assistant reads; None reads none, so those readers refuse.

    `tools_layer` wraps the tools manager before the loop and the root take
    it: a layer above the platform holds its own rules around every call,
    and sees each call the engine runs. `agents_layer` wraps the agents
    manager before anything that makes a session takes it: the agent
    projects, the platform's agents, the spawn tool, and the root's own.
    None takes each manager as it is. `loop_hooks` answers the toolsets a
    session holds beyond its kind, a tenant's own, which the loop folds
    into the session's kind at each run, and the steps a layer above the
    platform appends before a run's first call and once its workspace is
    prepared; the platform's own hooks renew a new loop's fill set and tell
    what changed under the model around them (`platform_loop_hooks`). None
    attaches and appends nothing.

    The evidence takes the platform's two ports: `executor`, the fresh
    executor validation runs on, and `work_product`, which reads what a
    session delivered, and which the result gate reads too. None wires the
    platform's executor, a fresh instance of the cloud's for each run, made
    and recorded as `executor_options` say: the process's workspace backend,
    and the image its workspaces run, among them. In `local`, a backend that
    holds no instance apart from this machine (`none`, `host`, `account`)
    wires the loud null instead, which refuses every validation and names
    the backend. None also wires the workspaces' work product, the session's
    branch as its repository holds it, with the workspace this process
    holds for the session telling what was not delivered; one it does not
    hold, or one of no bound repository, is refused, so no success counts
    on a guess. The engine's `result_gate` None is the evidence's gate over
    the work product; outside `local`, a quiet null result gate or work
    product is refused at boot (`UnsafeConfiguration`). Whatever the
    engine's `tools_options` names, the tools take the platform's ceiling
    on a protected path beside its ceilings, and the product's on its own
    classes. The engine's `spend_budget_gate` as agent billing's money gate puts
    agent billing's call gate behind every model call, priced from the
    price book by version.

    `placement_options` is the plan tier of a tenant no operator gave one,
    and each tier's share, the cap its lane passes to the claim; None keeps
    the defaults. `hosts_options` is the lives of a host's credentials, the
    window a host counts as online, and its claim's lease; None keeps the
    defaults. `relay_options` is the lease a host renews on an `exec` item
    and the bounds of its output; None keeps the defaults.
    `transport_layer` wraps the transport infra chose before the tools and
    the checkout take it: the session runner puts the exec relay behind it
    for a session inside its tenant's wall, whose workspace is then the one
    a host of its pool prepared and holds. None takes infra's transport as
    it is, and makes every workspace on this VM. `cloud_pool_options`
    and `cloud_pool_stage` are the cloud pool's VMs and the request
    stage its purge runs under.

    The platform's retention takes three. `tenant_keys` says whose key
    service holds each tenant's keys; None is infra's for every tenant, and
    in `local` the local key service over it, which destroys a session's
    key and reports it as a tenant's own service does. Elsewhere infra's
    holds the tenant's key alone, and the engine's revocation is the
    destruction. `agent_session_projects` names a new session's agent
    project; None reads the row the agent projects' start wrote, and a
    session with no row takes its tenant's policy unnarrowed (a quiet null
    one is refused outside `local`); and `retention_options` the sweep's
    batches.

    The platform's agent projects take `agent_projects_options`, the
    purges' batch. `session_policies` answers a session's agent project to
    the gate's budgets and to the evidence's policy; None reads the agent
    projects' rows, and a session with no row is charged to no agent
    project and judged by no policy.

    The workspaces take six. `workspace_host` is what this process, the
    host its tools run on, offers beyond its provider; None offers nothing
    more, as a host of the platform's cloud. `workspace_agent_projects`
    answers a session's agent project and the repository it binds (a quiet
    null one is refused outside `local`), and `pull_requests` why a
    session's branch is gone; None reads the agent projects' rows for the
    one, and knows no pull request, so a branch gone for any reason fails
    loudly. `source_control` opens a session's branch and pull request;
    None writes through the forge integration, and with no integrations,
    nowhere. `workspace_git` runs the checkout; None runs it in the
    workspace through the transport the tools take, so a workspace inside
    a tenant's wall is checked out there, from bundles the reader brings
    and source control pushes. `workspace_reader` reads what a session
    delivered from its repository; None fetches it into a fresh repository
    of this process's own, with the agent project's fetch credential, never
    from a network no workspace reaches, and from disk in `local` alone.
    `agent_workspaces_options` names those networks, and the sweep's
    batch. The other options are each manager's batch, as the process that
    sweeps sets them."""

    product_kinds: ProductKinds | None = None
    product_namespaces: ProductNamespaces | None = None
    platform_agents: PlatformAgents | None = None
    platform_agents_options: PlatformAgentsOptions | None = None
    intake: Callable[[], IntakeManagerInterface] | None = None
    agent_knowledge: Callable[[], AgentKnowledgeManagerInterface] | None = None
    agent_automations: Callable[[], AgentAutomationsManagerInterface] | None = None
    tools_layer: Callable[[ToolsManagerInterface], ToolsManagerInterface] | None = None
    agents_layer: Callable[[AgentsManagerInterface], AgentsManagerInterface] | None = None
    loop_hooks: LoopHooksInterface | None = None
    executor: ExecutorInterface | None = None
    executor_options: ExecutorOptions | None = None
    work_product: WorkProductInterface | None = None
    evidence_options: EvidenceOptions | None = None
    placement_options: PlacementOptions | None = None
    hosts_options: HostsOptions | None = None
    relay_options: ExecRelayOptions | None = None
    transport_layer: Callable[[TransportInterface], TransportInterface] | None = None
    cloud_pool_options: CloudPoolOptions | None = None
    cloud_pool_stage: Callable[[], RequestContext] | None = None
    tenant_keys: TenantKeysInterface | None = None
    agent_session_projects: SessionAgentProjectInterface | None = None
    retention_options: RetentionOptions | None = None
    agent_projects_options: AgentProjectsOptions | None = None
    session_policies: SessionAgentProjectsInterface | None = None
    workspace_host: HostOffer | None = None
    workspace_agent_projects: WorkspaceAgentProjectsInterface | None = None
    pull_requests: PullRequestsInterface | None = None
    source_control: SourceControlInterface | None = None
    workspace_git: WorkspaceGitInterface | None = None
    workspace_reader: RepositoryReaderInterface | None = None
    agent_workspaces_options: AgentWorkspacesOptions | None = None


class EngineOptions(TypedDict, total=False):
    """The roots' keywords (`acme.om.root.build_managers`), which the
    platform's root hands on: the business root's own, and the engine's
    options, with the platform's kinds, tools, classes, ceilings, record
    seal, and loop hooks joined to theirs."""

    change_events_options: ChangeEventsOptions | None
    idempotency_options: IdempotencyOptions | None
    leases_options: LeasesOptions | None
    media_options: MediaOptions | None
    orchestration_kinds: OrchestrationKinds
    orchestrations_options: OrchestrationsOptions | None
    work_kinds: WorkKinds
    work_options: WorkOptions | None
    agent_root_options: AgentRootOptions | None


class RootHooksPlatformImpl(RootHooksInterface):
    """The platform's hooks into the engine's root for one build, and the
    managers it builds once the engine's are: hand it to `build_managers`
    as its hooks, with `engine_options()` as its keywords, then `build` the
    managers it answers. `build_platform_managers` does both."""

    def __init__(
        self,
        storage: StorageInterface,
        infra: InfraInterface,
        integrations: IntegrationsInterface | None,
        options: PlatformRootOptions,
        engine: EngineOptions,
    ) -> None:
        self._storage = storage
        self._infra = infra
        self._integrations = integrations
        self._options = options
        self._engine = engine
        agent = engine.get("agent_root_options") or AgentRootOptions()
        self._agent = agent
        self._environment = agent.environment
        self._built: PlatformManagers | None = None
        # The kinds every manager reads through: the platform's own, and the
        # product's beside them. A product's tools read the managers built
        # below, its own namespaces' among them, as the platform's own do, so
        # each edge is bound at call time.
        product = options.product_kinds or ProductKinds()
        self._product = product
        self._product_managers = ProductManagers(options.product_namespaces or ProductNamespaces())
        self._product_resources: tuple[ProductResourceKind, ...] | None = None
        agent_kinds = (*agent.agent_kinds, *product.agent_kinds)
        folders = product.folders
        tool_catalog = (
            *agent.tool_catalog,
            *product.tools(lambda: self.managers),
            *product.handoff_tools(lambda: self.managers.agents),
        )
        domain_classes = (*agent.domain_classes, *product.classes)
        if options.platform_agents is not None:
            # Their tools read the managers built below, so each edge is bound
            # at call time.
            shipped = with_assistant_tools(SHIPPED, product.assistant_tools)
            shipped = with_object_model(
                shipped, product.object_model, options.platform_agents.corpus
            )
            agent_kinds = (*shipped, *agent_kinds)
            folders = (*FOLDERS, *folders)
            tool_catalog = with_shipped(
                options.platform_agents,
                tool_catalog,
                domain_classes,
                sessions=lambda: self.managers.agent_sessions,
                steps=lambda: self.managers.agent_steps,
                agent_projects=lambda: self.managers.agent_projects,
                work=lambda: self.managers.work,
                hosts=lambda: self.managers.hosts,
                exec_relay=lambda: self.managers.exec_relay,
                agent_automations=options.agent_automations or agent_automations_absent,
                policies=lambda: self.managers.tools,
                agents=lambda: self.managers.agents,
                evidence=lambda: self.managers.evidence,
                agent_workspaces=lambda: self.managers.agent_workspaces,
                intake=options.intake or intake_absent,
                agent_knowledge=options.agent_knowledge or agent_knowledge_absent,
                integrations=IntegrationAbsentImpl
                if integrations is None
                else integrations.get_integration,
                budgets=lambda: self.managers.spend_budgets,
                platform_agents=lambda: self.managers.platform_agents,
                validation_poll=(
                    options.platform_agents_options or PlatformAgentsOptions()
                ).validation_poll,
            )
        for kind in agent_kinds:
            # Every kind the platform runs, the product's beside its own.
            refused = platform_agent_rules.early_refusal(kind)
            if refused is not None:
                raise ValueError(refused)
        self._agent_kinds = agent_kinds
        self._tool_catalog = tool_catalog
        self._domain_classes = domain_classes
        self._kinds = AgentKindCatalog(kinds=agent_kinds)
        self._folders: Mapping[str, KindFolder] = MappingProxyType(
            {folder.name: folder for folder in folders}
        )
        self._work_kinds = engine.get("work_kinds", KINDS).extended(product.work)
        self._claimant_kinds = ClaimantKinds(
            (*platform_claimant_kinds(), *product.claimants), reserved=PLATFORM_PREFIXES
        )
        # The ceilings: the options' own, the platform's on a protected path,
        # and the product's on its own classes.
        tool_options = agent.tools_options or ToolsOptions()
        ceilings = tool_options.ceilings
        if PROTECTED_CEILING not in ceilings.rules:
            ceilings = ToolPolicyLayer(rules=(*ceilings.rules, PROTECTED_CEILING))
        ceilings = product_ceilings(ceilings, product)
        self._tool_options = tool_options.model_copy(update={"ceilings": ceilings})
        # Each tenant's keys in its own key service: the platform's, or the one
        # the tenant brought. In `local`, the platform's is the local key service
        # over infra's, which holds each session's key in this process.
        self._keys = options.tenant_keys or TenantKeysImpl(
            KeyServiceLocalImpl(infra.get_keys())
            if self._environment == LOCAL
            else infra.get_keys()
        )
        self._records = agent.record_seal or RecordSealKeysImpl(
            AgentSessionKeysImpl(storage.get_privacy_storage(), KeyServiceByTenantImpl(self._keys)),
            storage.get_privacy_storage(),
        )
        # The transport infra chose, and the one the tools and the checkout
        # take: for a session inside its tenant's wall, the exec relay to its host.
        transport = infra.get_transport()
        self._placed = (
            transport if options.transport_layer is None else options.transport_layer(transport)
        )
        # A budget and a validation policy set per agent project are read through
        # the session's agent project.
        self._session_policies = options.session_policies or SessionAgentProjectsBoundImpl(
            storage.get_agent_project_storage()
        )
        self._book: PriceBookTableImpl | None = None

    @property
    def managers(self) -> PlatformManagers:
        """The managers `build` answered; a tool or an edge reads them at call
        time, after the build."""
        if self._built is None:
            raise RuntimeError("the platform's managers are read before they are built")
        return self._built

    def engine_options(self) -> EngineOptions:
        """The roots' keywords as the caller set them, with the platform's
        work kinds beside theirs, and the platform's agent kinds, tools,
        classes, ceilings, record seal, and loop hooks joined to the
        engine's options. The platform's loop hooks run around the ones the
        process wires, and read the models' face at call time."""
        engine = EngineOptions(**self._engine)
        engine["work_kinds"] = self._work_kinds
        engine["agent_root_options"] = replace(
            self._agent,
            agent_kinds=self._agent_kinds,
            tool_catalog=self._tool_catalog,
            domain_classes=self._domain_classes,
            tools_options=self._tool_options,
            record_seal=self._records,
            loop_hooks=PlatformLoopHooksImpl(
                self._options.loop_hooks or LoopHooksNullImpl(),
                lambda: self.managers.language_models,
                lambda: self.managers.pinned_workspaces,
            ),
        )
        return engine

    @property
    def lanes(self) -> Lanes | None:
        # Every item goes to the lane where its environment is, which
        # placement answers. Placement claims through the work manager, so it
        # is built after it and the edge is bound at call time.
        return lambda org_id, item: self.managers.placement.lane_for(org_id, item)

    def resource_kinds(self) -> Mapping[str, LeasableResourceKindInterface]:
        # The product's beside the mechanism's own, each by its name with its
        # hooks; a name registered twice is refused. A product's kinds read
        # the managers built here, so each edge is bound at call time.
        found: dict[str, LeasableResourceKindInterface] = {}
        for kind in self._resources():
            if kind.name in found or kind.name in set(LeasableResourceKind):
                raise ValueError(f"leasable resource kind {kind.name} is registered twice")
            found[kind.name] = kind.hooks
        return found

    def resource_checks(self) -> Mapping[str, AskCheckInterface]:
        return {kind.name: kind.check for kind in self._resources() if kind.check is not None}

    def _resources(self) -> tuple[ProductResourceKind, ...]:
        if self._product_resources is None:
            self._product_resources = self._product.resources(lambda: self.managers)
        return self._product_resources

    def key_service(self, keys: KeyServiceInterface) -> KeyServiceInterface:
        return KeyServiceByTenantImpl(self._keys)

    def purged(self, purge: SessionPurge) -> SessionPurge:
        park_alerts = self._storage.get_park_alert_storage()

        async def purged(org_id: UUID, agent_session_id: UUID, tree_id: UUID | None) -> None:
            # What the windows, the tools, attribution, and the agents hold of
            # the session, then what the exec relay, the evidence, the agent
            # projects, and the park alerts hold: its relayed exec items with
            # their output, its runs, its agent project's row, and who was
            # told it waits. The park alerts are built over these managers by
            # the processes that tell, so their rows are reached through
            # their storage.
            await purge(org_id, agent_session_id, tree_id)
            await self.managers.exec_relay.purge_agent_session(org_id, agent_session_id)
            await self.managers.evidence.purge_agent_session(org_id, agent_session_id)
            await self.managers.agent_projects.purge_agent_session(org_id, agent_session_id)
            batch = ParkAlertsOptions().purge_batch
            while await park_alerts.purge_agent_session(org_id, agent_session_id, batch):
                pass

        return purged

    def agent_sessions(
        self,
        sessions: AgentSessionsManagerInterface,
        *,
        steps: AgentStepsManagerInterface,
        privacy: PrivacyManagerInterface,
        tenancy: TenancyManagerInterface,
        events: ChangeEventsManagerInterface,
        outbox: OutboxRelayInterface,
    ) -> AgentSessionsManagerInterface:
        storage = self._storage
        options = self._options
        self._steps = steps
        self._privacy = privacy
        self._tenancy = tenancy
        self._outbox = outbox
        # A session's agent project, which its workspace binds and its
        # retention narrows by: outside `local`, a port that answers none for
        # every session is refused, so no per-agent-project policy silently
        # never applies.
        bound = options.workspace_agent_projects or WorkspaceAgentProjectsBoundImpl(
            storage.get_agent_project_storage()
        )
        narrowed = options.agent_session_projects or SessionAgentProjectBoundImpl(
            storage.get_agent_project_storage()
        )
        refuse_quiet_nulls(self._environment, bound, narrowed)
        # Each session's workspace, pinned as the session is created: a
        # decorator below pins it before the session is written. Its checkout
        # runs in the workspace through the transport the tools take, under
        # the session's epoch. Source control writes only through an
        # installation of the forge the session's tenant connected, read from
        # intake's rows.
        integrations = self._integrations
        writes = options.source_control or (
            SourceControlAbsentImpl()
            if integrations is None
            else SourceControlForgeImpl(
                integrations.get_integration, storage.get_intake_storage().read_installation_org
            )
        )
        # What a session delivered is read from its repository, and what it
        # has not from the workspace this process holds for it.
        self._held = HeldWorkspaces()
        workspaces_options = options.agent_workspaces_options or AgentWorkspacesOptions()
        self._agent_workspaces = AgentWorkspacesManagerImpl(
            storage.get_agent_workspace_storage(),
            tenancy,
            outbox,
            self._kinds,
            bound,
            options.pull_requests or PullRequestsNullImpl(),
            options.workspace_git
            or WorkspaceGitTransportImpl(self._placed, self._records, GitOptions(), writes),
            options.workspace_reader
            or RepositoryReaderGitImpl(
                walled=workspace_rules.NEVER_REACHED
                + workspace_rules.networks(workspaces_options.internal_networks),
                on_disk=self._environment == LOCAL,
            ),
            workspaces_options,
            self._infra.get_secrets(),
            writes,
            self._held,
            workspace_bases=WORKSPACE_BASE_KINDS | self._product.workspace_bases,
        )
        self._products = options.work_product or WorkProductAgentWorkspacesImpl(
            self._agent_workspaces, self._held
        )
        # Each session's retention: the snapshot it takes as it is created,
        # and the sweep that destroys its key when its content expires and
        # marks it when its shape does, through the engine's own sessions.
        # Every other namespace reaches the sessions through the decorator, so
        # no session is created without its snapshot.
        self._retention = RetentionManagerImpl(
            storage.get_retention_storage(),
            self._keys,
            privacy,
            sessions,
            tenancy,
            events,
            outbox,
            narrowed,
            options.retention_options or RetentionOptions(),
        )
        retained = AgentSessionsRetainedImpl(sessions, self._retention, privacy)
        # Each session's agent project: a session spawned or handed over
        # belongs to the agent project of the session it came from. And each
        # session's workspace pinned once its agent project row stands,
        # before its snapshot. Every other namespace reaches the sessions
        # through the decorators, so no such session stands outside its
        # origin's agent project, or unpinned.
        self._sessions = AgentSessionsInAgentProjectImpl(
            AgentSessionsPinnedImpl(
                retained, self._agent_workspaces, self._retention.keeps_at_rest
            ),
            storage.get_agent_project_storage(),
        )
        return self._sessions

    def pricing(self, gate: SpendBudgetGateInterface) -> PricingInterface | None:
        refuse_quiet_nulls(self._environment, self._storage.get_spend_ledger_storage())
        # Behind agent billing's gate, the one source of prices is the price
        # book, read by version, so a call held at one is billed at it.
        if isinstance(gate, MoneyGateInterface):
            self._book = PriceBookTableImpl()
        return self._book

    def call_gate(
        self,
        gate: SpendBudgetGateInterface,
        pricing: PricingInterface,
        sessions: AgentSessionsManagerInterface,
        budgets: SpendBudgetsManagerInterface,
        language_models_layer: LanguageModelsLayer | None,
    ) -> CallGateInterface:
        # The place each call's tokens and spend are counted and its usage
        # recorded, by the version and the tier the layer reads.
        version = None if language_models_layer is None else language_models_layer.version
        tier = None if language_models_layer is None else language_models_layer.tier
        if self._book is None or not isinstance(gate, MoneyGateInterface):
            return CallGateSpendBudgetImpl(
                gate,
                pricing,
                sessions,
                budgets,
                agent_projects=self._session_policies,
                version=version,
                tier=tier,
            )
        return MoneyCallGateImpl(
            gate,
            self._book,
            sessions,
            budgets,
            agent_projects=self._session_policies,
            version=version,
            tier=tier,
        )

    def catalog(self, catalog: tuple[ToolInterface, ...]) -> None:
        if self._options.platform_agents is not None:
            # The kinds that may only read are held to it over the whole
            # catalog, the engine's tools included.
            refuse_reach(self._agent_kinds, catalog)

    def transport(self, transport: TransportInterface) -> TransportInterface:
        return self._placed

    @property
    def fork_points(self) -> ForkPoints | None:
        # A fork of a workspace a host holds is taken by that host; the pins
        # are built over the engine's tools, so the edge is bound at call time.
        return lambda ctx, request, workspace, epoch: self._held_to_pins.fork_point(
            ctx, request, workspace, epoch
        )

    def tools(
        self, tools: ToolsManagerInterface, *, snapshots: SnapshotStore
    ) -> ToolsManagerInterface:
        storage = self._storage
        infra = self._infra
        options = self._options
        environment = self._environment
        tenancy = self._tenancy
        agent_workspaces = self._agent_workspaces
        # A session inside its tenant's wall finds its workspace on its host,
        # where only the relayed transport reaches. The exec relay and the
        # hosts are built after, so the edges are bound at call time.
        placed_workspaces = PlacedWorkspacesRelayedImpl(
            lambda: self.managers.exec_relay, lambda: self.managers.hosts
        )
        # The cloud pool: a VM per session of the cloud whose workspace
        # is a VM, its host reached through the exec relay as any host is.
        # Every process builds it: the gateway trades a VM's key, the
        # sweep lets its VMs go, and the runner starts them, on the
        # VMs infra chose.
        sessions_rows = storage.get_agent_session_storage()
        orgs_rows = storage.get_tenancy_storage()

        async def session_gone(org_id: UUID, agent_session_id: UUID) -> bool:
            # A deleted tenant's VMs go at the next sweep, never at its
            # purge alone: a VM bills while it runs.
            org = await orgs_rows.read_org(org_id)
            if org is None or org.deleted_at is not None:
                return True
            session = await sessions_rows.read_agent_session(org_id, agent_session_id)
            return session is None or session.deleted_at is not None

        async def active_at(org_id: UUID, agent_session_id: UUID) -> datetime | None:
            # A session's last activity is its row's last write: each loop's
            # progress moves it.
            org = await orgs_rows.read_org(org_id)
            if org is None:
                return None
            session = await sessions_rows.read_agent_session(org_id, agent_session_id)
            return None if session is None else session.updated_at

        async def drop_archives(org_id: UUID, agent_session_id: UUID) -> None:
            # Every archive of an idle session of the pool leaves the bucket,
            # then the records that name them.
            await snapshots.purge(org_id, agent_session_id)
            await agent_workspaces.forget_snapshots(org_id, agent_session_id)

        self._pooling = options.cloud_pool_options or CloudPoolOptions()
        self._cloud_pool = CloudPoolManagerImpl(
            storage.get_cloud_pool_storage(),
            infra.get_vms(),
            infra.get_seeds(),
            lambda: self.managers.hosts,
            lambda: placed_workspaces,
            lambda: self.managers.exec_relay,
            self._pooling,
            session_gone=session_gone,
            expired=tenancy.tenant_expired,
            active_at=active_at,
            drop_archives=drop_archives,
            stage=options.cloud_pool_stage,
        )
        # Each workspace is held to its session's pin, refused by this host
        # where it cannot give it, brought up to the session's branch, kept
        # before it goes, and let go by the run that holds it alone.
        self._held_to_pins = ToolsManagerAgentWorkspacesImpl(
            tools,
            agent_workspaces,
            self._steps,
            options.workspace_host or HostOffer(),
            local=environment == LOCAL,
            held=self._held,
            placed=None if options.transport_layer is None else placed_workspaces,
            snapshots=snapshots,
            # A snapshot a host keeps is named by the digest it declared, keyed
            # by the session; its revoked key asks the host to let it go.
            keyed_hash=self._privacy.keyed_hash,
            erase_on_host=lambda ctx, agent_session_id, host_id: self.managers.exec_relay.ask_erase(
                ctx, agent_session_id, host_id
            ),
            # So does the session's purge, which runs for no principal.
            erase_purged=lambda org_id, agent_session_id, host_id: (
                self.managers.exec_relay.erase_purged(org_id, agent_session_id, host_id)
            ),
            cloud=self._cloud_pool,
            # A VM of the pool keeps its directory through the transport
            # that reaches its host, each command's record sealed as any is.
            transport=self._placed,
            record_seal=self._records,
        )
        # What makes a result: the runs, the policies, and validation on the
        # executor, apart from every agent's workspace. It is the platform's
        # own: an instance made for each run. For a session of the cloud, it
        # is the cloud's, on the provider and the transport infra chose. For
        # a session inside its tenant's wall, a host of its pool makes it to
        # the session's pinned isolation, and the exec relay reaches it; the
        # exec relay is built after, so the edge is bound at call time. Either
        # way, a session pinned to a base has its checks run on that base, the
        # tenant's workspace base the engine's tools build. In `local`, the
        # cloud's instance is made on this machine, so it is the executor's
        # only where the workspace backend holds it apart: a container or a
        # VM. A local stack's VMs (Lima, the null VMs) cannot close a VM's
        # egress, so on a VM the cloud's instance is refused, and only a
        # session inside its wall validates, on its pool's host. With any
        # other backend, the loud null refuses every run, a walled session's
        # included, and names the backend, so no check of a delivered change
        # runs as a process here.
        executor = options.executor
        executor_options = options.executor_options or ExecutorOptions()
        if executor is None and environment == LOCAL and executor_options.isolation not in APART:
            executor = ExecutorAbsentImpl(
                f"this process's workspace backend is {executor_options.isolation.value}, "
                "which holds no instance apart from this machine, so no check runs here; "
                "on the container backend a session validates in a new container, and on "
                "the vm backend only a session inside its wall does, on a host of its pool"
            )
        if executor is None:
            hosts_storage = storage.get_hosts_storage()
            bases = AgentWorkspaceBases(
                infra.get_buckets(),
                infra.get_agent_workspaces(),
                infra.get_transport(),
                infra.get_cache(CacheScope.AGENT_WORKSPACE_BASE),
                snapshots.scan,
                self._tool_options.base_build_limit,
                self._tool_options.purge_batch,
                utcnow,
            )

            async def pinned(ctx: TenantContext, agent_session_id: UUID) -> Pin | None:
                if await inside_wall(hosts_storage, sessions_rows, ctx.org_id, agent_session_id):
                    return Pin(
                        (await agent_workspaces.get_workspace(ctx, agent_session_id)).spec(),
                        walled=True,
                    )
                try:
                    kept = await agent_workspaces.get_workspace(ctx, agent_session_id)
                except NotFound:
                    return None
                return Pin(kept.spec(), walled=False)

            executor = ExecutorAgentWorkspacesImpl(
                infra.get_agent_workspaces(),
                infra.get_transport(),
                agent_workspaces.checks_tree,
                pinned,
                PlacedInstancesRelayedImpl(
                    lambda: self.managers.exec_relay,
                    lambda stage: TransportRelayImpl(lambda: self.managers.exec_relay, stage),
                ),
                executor_options,
                bases=bases.archive,
            )
        self._evidence = EvidenceManagerImpl(
            storage.get_evidence_storage(),
            tenancy,
            self._outbox,
            Executors(executor, self._product.executors),
            self._products,
            self._session_policies,
            options.evidence_options or EvidenceOptions(),
        )
        held: ToolsManagerInterface = self._held_to_pins
        return held if options.tools_layer is None else options.tools_layer(held)

    def result_gate(self, gate: ResultGateInterface | None) -> ResultGateInterface | None:
        results = gate or ResultGateEvidenceImpl(
            self._storage.get_evidence_storage(), self._products, self._session_policies
        )
        refuse_quiet_nulls(self._environment, results, self._products)
        if self._options.platform_agents is None:
            return results
        # A reviewer's result is judged by the reads and findings it cites;
        # every other result passes the gate above, unchanged.
        return ResultGateReviewImpl(results, self._sessions, self._steps)

    def agents(self, agents: AgentsManagerInterface) -> AgentsManagerInterface:
        # Each kind's own manuals sit first in a new session's standing text,
        # beneath any layer a root adds, so no root makes a session without
        # them.
        manuals = {name: folder.manual for name, folder in self._folders.items() if folder.manual}
        own = AgentsManagerOwnManualsImpl(agents, manuals) if manuals else agents
        layer = self._options.agents_layer
        return own if layer is None else layer(own)

    def build(self, managers: Managers) -> PlatformManagers:
        """The platform's managers over the engine's, which `build_managers`
        built with these hooks, handed back beside them."""
        storage = self._storage
        infra = self._infra
        options = self._options
        tenancy = managers.tenancy
        outbox = managers.outbox
        placing = options.placement_options or PlacementOptions()
        hosting = options.hosts_options or HostsOptions()
        # A person's own client serves its session's tree: a claim reads an
        # item's session, or an instance's, up to its tree's root.
        placement = PlacementManagerImpl(
            storage.get_placement_storage(),
            managers.work,
            tenancy,
            placing,
            self._work_kinds,
            self._claimant_kinds,
            trees=ItemTreesSessionsImpl(
                storage.get_agent_session_storage(), storage.get_exec_relay_storage()
            ),
        )
        # A host's credential, its claims through placement, and where each
        # session runs. An exec item a claim takes is started by the exec
        # relay before it reaches a host, and the work that waits on a revoked
        # host is ended by it; the exec relay is built below, so both edges are
        # bound at call time.
        hosts = HostsManagerImpl(
            storage.get_hosts_storage(),
            PlacementClaimsRelayedImpl(placement, lambda: self.managers.exec_relay),
            managers.agent_sessions,
            tenancy,
            outbox,
            hosting,
            self._claimant_kinds,
            revoked=lambda rctx, org_id, host_id: self.managers.exec_relay.end_host(
                rctx, org_id, host_id
            ),
        )
        # The agent projects start a root session through the agents, under
        # an agent project of the caller's tenant, and answer each session's
        # agent project to the namespaces that key a policy by it.
        agent_projects = AgentProjectsManagerImpl(
            storage.get_agent_project_storage(),
            managers.agent_sessions,
            managers.agents,
            tenancy,
            outbox,
            options.agent_projects_options or AgentProjectsOptions(),
        )
        self._built = PlatformManagers(
            **vars(managers),
            retention=self._retention,
            evidence=self._evidence,
            placement=placement,
            # The work queue's operator plane writes a tenant's own cap on a
            # lane, and placement's writes it for a share too.
            placement_operator=PlacementOperatorManagerImpl(
                storage.get_placement_storage(),
                storage.get_tenancy_storage(),
                storage.get_change_event_storage(),
                infra.get_topics(),
                storage.get_agent_session_storage(),
                storage.get_work_storage(),
                storage.get_hosts_storage(),
                managers.work_operator,
                PlacementOperatorOptions(
                    default_tier=placing.default_tier,
                    tier_shares=placing.tier_shares,
                    default_share=placing.default_share,
                    online_window=hosting.online_window,
                ),
            ),
            agent_workspaces=self._agent_workspaces,
            pinned_workspaces=self._held_to_pins,
            hosts=hosts,
            # A tool call into a customer's wall as keyed exec work: its items,
            # their output sealed under the session's key as its commands'
            # records are, live on the shared cache's streams while it runs,
            # the wakes that tell its runner each part and result as it
            # lands, and the control messages that stop them.
            exec_relay=ExecRelayManagerImpl(
                storage.get_exec_relay_storage(),
                managers.work,
                managers.agent_steps,
                tenancy,
                hosts,
                agent_projects,
                outbox,
                self._records,
                infra.get_streams(),
                infra.get_topics(),
                # The files and the output its items move, each sealed under
                # a key of its own that the item keeps under the session's.
                infra.get_buckets(),
                options.relay_options or ExecRelayOptions(),
                # A snapshot a host answers is recorded where it lives.
                kept=self._held_to_pins.keep_on_host,
                # A VM of the cloud pool follows links to the same objects
                # at the address it reaches the store at.
                vm_buckets=infra.get_vm_buckets(),
            ),
            cloud_pool=self._cloud_pool,
            # The pool's limits, and a tenant's own maximum, which every claim
            # reads, as its operators write them.
            cloud_pool_operator=CloudPoolOperatorManagerImpl(
                storage.get_cloud_pool_storage(),
                storage.get_tenancy_storage(),
                storage.get_change_event_storage(),
                self._pooling,
            ),
            # The validation sessions: platform work on the queue, with no
            # agent.
            platform_agents=PlatformAgentsManagerImpl(
                storage.get_platform_agents_storage(),
                tenancy,
                outbox,
                self._evidence,
                options.platform_agents_options or PlatformAgentsOptions(),
            ),
            agent_projects=agent_projects,
            benchmarks=BenchmarksManagerImpl(storage.get_benchmark_storage()),
            kinds=self._kinds,
            folders=self._folders,
            products=self._product_managers,
        )
        # The product's namespaces, each built once here over the managers
        # above, which they hold, before any tool, service, or purge reads them.
        self._product_managers.build(storage, self._built)
        return self._built


def build_platform_managers(
    storage: StorageInterface,
    infra: InfraInterface,
    tenancy_options: TenancyOptions | None = None,
    operator_options: TenancyOperatorOptions | None = None,
    integrations: IntegrationsInterface | None = None,
    *,
    platform_root_options: PlatformRootOptions | None = None,
    **engine: Unpack[EngineOptions],
) -> PlatformManagers:
    """Every manager of the engine and the platform, in dependency order: the
    roots build their graph with the platform's hooks, and the platform's
    managers are built over it. The roots' keywords are as `build_managers`
    takes them, the engine's in `agent_root_options`;
    `platform_root_options` is what the process sets on the platform's
    managers, None the defaults."""
    root = RootHooksPlatformImpl(
        storage, infra, integrations, platform_root_options or PlatformRootOptions(), engine
    )
    return root.build(
        build_managers(
            storage,
            infra,
            tenancy_options,
            operator_options,
            integrations,
            hooks=root,
            **root.engine_options(),
        )
    )
