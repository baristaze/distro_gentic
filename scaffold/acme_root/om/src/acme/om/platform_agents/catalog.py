"""The shipped agents as a root wires them: the kinds, the tools they call
beside the adopter's, the forge's comment among them, a product's own
readers joined to the platform assistant and its section of the object
model named in the assistant's prompt, and the refusal, at boot, of a
catalog that would let the assistant, the ops analyst, or the reviewer
reach past what it may. A process hands its root a `PlatformAgents`,
which carries the assistant's corpus, read once at boot from the
knowledge map (`read_corpus`)."""

from collections.abc import Callable, Iterable
from datetime import timedelta
from pathlib import Path

from acme.integrations.events import IntegrationInterface
from acme.om.agent_automations import AgentAutomationsManagerInterface
from acme.om.agent_knowledge import AgentKnowledgeManagerInterface
from acme.om.agent_projects import AgentProjectsManagerInterface
from acme.om.agent_sessions import AgentSessionsManagerInterface
from acme.om.agent_steps import AgentStepsManagerInterface
from acme.om.agent_workspaces import AgentWorkspacesManagerInterface
from acme.om.agents import AgentsManagerInterface
from acme.om.agents.types.kind import AgentKind
from acme.om.base import OmBase
from acme.om.evidence import EvidenceManagerInterface
from acme.om.exceptions import UnsafeConfiguration
from acme.om.exec_relay import ExecRelayManagerInterface
from acme.om.hosts import HostsManagerInterface
from acme.om.intake import IntakeManagerInterface
from acme.om.intake.tools import COMMENT, CommentImpl
from acme.om.platform_agents import rules
from acme.om.platform_agents.kinds import VALIDATION_POLL
from acme.om.platform_agents.kinds.platform_assistant.kind import (
    PLATFORM_ASSISTANT_KIND,
    PRODUCT_OBJECT_MODEL,
)
from acme.om.platform_agents.kinds.support_assistant.kind import SUPPORT_ASSISTANT_KIND
from acme.om.platform_agents.manager import PlatformAgentsManagerInterface
from acme.om.platform_agents.tools.agent_knowledge import (
    ReadAgentKnowledgeImpl,
    SearchAgentKnowledgeImpl,
    SearchCorpusImpl,
    SuggestAgentKnowledgeImpl,
)
from acme.om.platform_agents.tools.code import EditFileImpl, RunCommandImpl, WriteFileImpl
from acme.om.platform_agents.tools.files import ListFilesImpl, ReadFileImpl, SearchCodeImpl
from acme.om.platform_agents.tools.handoff import HandOffToSoftwareEngineerImpl
from acme.om.platform_agents.tools.operations import ListHostsImpl, ReadSpendImpl
from acme.om.platform_agents.tools.records import (
    DraftToolPolicyImpl,
    ListAgentAutomationsImpl,
    ListAgentProjectsImpl,
    ListSessionsImpl,
    ReadAgentAutomationImpl,
    ReadAgentProjectImpl,
    ReadSessionImpl,
    ReadWaitImpl,
)
from acme.om.platform_agents.tools.review import (
    NoteFindingImpl,
    ReadPullRequestFileImpl,
    ReadPullRequestImpl,
    SubmitReviewImpl,
)
from acme.om.platform_agents.tools.validation_sessions import (
    ReadValidationSessionImpl,
    StartValidationSessionImpl,
)
from acme.om.platform_agents.tools.work_product import (
    OpenPullRequestImpl,
    SubmitResultImpl,
    ValidateImpl,
)
from acme.om.platform_agents.types.corpus import Corpus, Document
from acme.om.spend_budgets import SpendBudgetsManagerInterface
from acme.om.tools import ToolsManagerInterface
from acme.om.tools.tool import ToolInterface
from acme.om.tools.types.tool import ToolClass
from acme.om.work import WorkManagerInterface

KNOWLEDGE_MAP = "llms.txt"


class PlatformAgents(OmBase):
    """What a process hands its root to ship the platform's agents: the
    corpus the assistant answers from."""

    corpus: Corpus


def read_corpus(root: Path, audience: str = rules.TENANT_USERS) -> Corpus:
    """The documents the knowledge map at `root` lists for `audience`, read
    whole, once, at boot. A map or a listed document that is missing is an
    error, and so is a listed path that resolves outside `root`, a link
    included: a corpus is never quietly other than its map."""
    knowledge_map = (root / KNOWLEDGE_MAP).read_text()
    inside = root.resolve()
    documents: list[Document] = []
    for entry in rules.listed(knowledge_map, audience):
        path = (root / entry.path).resolve()
        if not path.is_relative_to(inside):
            raise ValueError(f"{entry.path} resolves outside {root}")
        documents.append(Document(title=entry.title, path=entry.path, text=path.read_text()))
    return Corpus(audience=audience, documents=tuple(documents))


def with_shipped(
    shipped: PlatformAgents,
    adopter: Iterable[ToolInterface],
    domain_classes: Iterable[str],
    *,
    sessions: Callable[[], AgentSessionsManagerInterface],
    steps: Callable[[], AgentStepsManagerInterface],
    agent_projects: Callable[[], AgentProjectsManagerInterface],
    work: Callable[[], WorkManagerInterface],
    hosts: Callable[[], HostsManagerInterface],
    exec_relay: Callable[[], ExecRelayManagerInterface],
    agent_automations: Callable[[], AgentAutomationsManagerInterface],
    policies: Callable[[], ToolsManagerInterface],
    agents: Callable[[], AgentsManagerInterface],
    evidence: Callable[[], EvidenceManagerInterface],
    agent_workspaces: Callable[[], AgentWorkspacesManagerInterface],
    intake: Callable[[], IntakeManagerInterface],
    agent_knowledge: Callable[[], AgentKnowledgeManagerInterface],
    integrations: Callable[[str], IntegrationInterface],
    budgets: Callable[[], SpendBudgetsManagerInterface],
    platform_agents: Callable[[], PlatformAgentsManagerInterface],
    validation_poll: timedelta = VALIDATION_POLL,
) -> tuple[ToolInterface, ...]:
    """The platform's tools, then the adopter's. The managers come late, as
    callables the root answers once it has built them; `intake`,
    `agent_knowledge`, and `agent_automations` are built over the managers, so the
    process that builds them answers them. `integrations` answers the
    integration of a name, the forge's among them, which the reviewer's
    reads reach, and the forge's comment when the process wires none of its
    own. A lead's read of a validation session looks again at each
    `validation_poll` while its check waits or runs."""
    own_specs = (
        ListFilesImpl.SPEC,
        ReadFileImpl.SPEC,
        SearchCodeImpl.SPEC,
        EditFileImpl.SPEC,
        WriteFileImpl.SPEC,
        RunCommandImpl.SPEC,
        SearchAgentKnowledgeImpl.SPEC,
        ReadAgentKnowledgeImpl.SPEC,
        SuggestAgentKnowledgeImpl.SPEC,
        ValidateImpl.SPEC,
        OpenPullRequestImpl.SPEC,
        SubmitResultImpl.SPEC,
        SearchCorpusImpl.SPEC,
        ReadSessionImpl.SPEC,
        ListSessionsImpl.SPEC,
        ReadWaitImpl.SPEC,
        ListAgentProjectsImpl.SPEC,
        ReadAgentProjectImpl.SPEC,
        ListAgentAutomationsImpl.SPEC,
        ReadAgentAutomationImpl.SPEC,
        DraftToolPolicyImpl.SPEC,
        HandOffToSoftwareEngineerImpl.SPEC,
        ReadPullRequestImpl.SPEC,
        ReadPullRequestFileImpl.SPEC,
        NoteFindingImpl.SPEC,
        SubmitReviewImpl.SPEC,
        ListHostsImpl.SPEC,
        ReadSpendImpl.SPEC,
        StartValidationSessionImpl.SPEC,
        ReadValidationSessionImpl.SPEC,
    )
    theirs = tuple(adopter)
    names = frozenset({spec.name for spec in own_specs} | {COMMENT} | {t.spec.name for t in theirs})
    classes = frozenset({*(c.value for c in ToolClass), *domain_classes})
    own: tuple[ToolInterface, ...] = (
        ListFilesImpl(),
        ReadFileImpl(),
        SearchCodeImpl(),
        EditFileImpl(evidence),
        WriteFileImpl(evidence),
        RunCommandImpl(),
        SearchAgentKnowledgeImpl(shipped.corpus, agent_knowledge),
        ReadAgentKnowledgeImpl(shipped.corpus, agent_knowledge),
        SuggestAgentKnowledgeImpl(agent_knowledge),
        ValidateImpl(evidence),
        OpenPullRequestImpl(agent_workspaces, intake),
        SubmitResultImpl(),
        SearchCorpusImpl(shipped.corpus),
        ReadSessionImpl(sessions, steps, policies, agent_projects),
        ListSessionsImpl(sessions, agent_projects),
        ReadWaitImpl(sessions, work, hosts, exec_relay),
        ListAgentProjectsImpl(agent_projects),
        ReadAgentProjectImpl(agent_projects),
        ListAgentAutomationsImpl(agent_automations),
        ReadAgentAutomationImpl(agent_automations),
        DraftToolPolicyImpl(policies, names, classes),
        HandOffToSoftwareEngineerImpl(agents),
        ReadPullRequestImpl(intake, integrations),
        ReadPullRequestFileImpl(intake, integrations),
        NoteFindingImpl(intake, integrations),
        SubmitReviewImpl(),
        ListHostsImpl(hosts),
        ReadSpendImpl(budgets),
        StartValidationSessionImpl(platform_agents, agent_projects, sessions, evidence),
        ReadValidationSessionImpl(platform_agents, validation_poll),
    )
    # The forge's comment, which the reviewer names, joins them unless the
    # process wires its own over the intake it builds.
    wired = any(tool.spec.name == COMMENT for tool in theirs)
    comment = () if wired else (CommentImpl(intake, integrations),)
    return (*own, *comment, *theirs)


READERS: tuple[AgentKind, ...] = (PLATFORM_ASSISTANT_KIND, SUPPORT_ASSISTANT_KIND)
"""The current version of each assistant: the platform assistant, and the
support assistant that answers in the dock. A product's readers and its
section of the object model join both, so the dock reads what the assistant
reads."""


def with_assistant_tools(
    agent_kinds: Iterable[AgentKind], extra: Iterable[str]
) -> tuple[AgentKind, ...]:
    """The kinds with a product's own tools added to the current version of
    each assistant (`READERS`), the one a new session starts on; the
    versions before it keep what they named. A name the assistant already
    holds, or one named twice, is `UnsafeConfiguration`. A name no tool has,
    or a tool past what an assistant may call, is refused with the rest of
    its reach (`refuse_reach`), and one a request may not hold with the rest
    of what the engine refuses of a request kind."""
    added = tuple(extra)
    if len(set(added)) != len(added):
        raise UnsafeConfiguration("the slot names one of the assistant's tools twice")
    for current in READERS:
        taken = set(added) & set(current.tools)
        if taken:
            raise UnsafeConfiguration(
                f"the slot names {', '.join(sorted(taken))}, which the {current.name} already holds"
            )
    if not added:
        return tuple(agent_kinds)
    widened = {
        (current.name, current.version): current.model_copy(
            update={"tools": (*current.tools, *added)}
        )
        for current in READERS
    }
    return tuple(
        widened[(kind.name, kind.version)] if kind in READERS else kind for kind in agent_kinds
    )


def with_object_model(
    agent_kinds: Iterable[AgentKind], path: str | None, corpus: Corpus
) -> tuple[AgentKind, ...]:
    """The kinds with the current version of each assistant (`READERS`) told
    where a product's own section of the object model is: one more prompt after the
    platform's (`PRODUCT_OBJECT_MODEL`), so it explains the product's
    things from that document as it explains the platform's from
    `docs/object-model.md`. The versions before it keep their prompts, and a
    product that names none changes no kind. A document the corpus does not
    hold is `UnsafeConfiguration`: the corpus is what the knowledge map lists
    for the tenant's users and nothing else, so a product lists its document
    there."""
    if path is None:
        return tuple(agent_kinds)
    if path not in {document.path for document in corpus.documents}:
        raise UnsafeConfiguration(
            f"the slot names {path} as the product's object model, which the assistant's "
            "corpus does not hold: the knowledge map lists no such document for the tenant's users"
        )
    current = {(kind.name, kind.version) for kind in READERS}
    prompt = PRODUCT_OBJECT_MODEL.format(path=path)
    return tuple(
        kind.model_copy(update={"prompts": (*kind.prompts, prompt)})
        if (kind.name, kind.version) in current
        else kind
        for kind in agent_kinds
    )


def refuse_reach(agent_kinds: Iterable[AgentKind], catalog: Iterable[ToolInterface]) -> None:
    """At boot, `UnsafeConfiguration` for a catalog that holds two tools of
    one name, since a registry could then hold either, or for a version of
    the platform assistant, the ops analyst, or the reviewer whose profile
    reaches past what it may, whoever declares it (`rules.reach_refusal`)."""
    classes: dict[str, str] = {}
    for tool in catalog:
        if tool.spec.name in classes:
            raise UnsafeConfiguration(f"the catalog holds two tools named {tool.spec.name}")
        classes[tool.spec.name] = tool.spec.authorization_class
    for kind in agent_kinds:
        refusal = rules.reach_refusal(kind, classes)
        if refusal is not None:
            raise UnsafeConfiguration(refusal)
