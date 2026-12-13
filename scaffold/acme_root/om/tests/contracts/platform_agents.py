"""The platform's agents over a storage: the managers with the shipped kinds
and tools, the scripted model of each provider, what the suites read back,
and the cases the suite over memory and the suite over Postgres both run.
Nothing here reaches a network, and no case waits on the wall clock."""

import json
from collections import deque
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from uuid import UUID

from pydantic import SecretStr

from acme.infra.agent_workspaces import EgressMode, EgressPolicy, IsolationMode, IsolationSpec
from acme.infra.impl.local import InfraLocalImpl
from acme.integrations.events import IntegrationInterface
from acme.integrations.identity.absent import IdentityProviderAbsentImpl
from acme.integrations.impl.configured import IntegrationsOverImpl
from acme.integrations.model_providers.calls import ModelCall, ModelReply, StreamPart
from acme.integrations.model_providers.registry import ModelProvidersOverImpl
from acme.integrations.model_providers.scripted import ModelProviderScriptedImpl, ScriptedFailure
from acme.integrations.model_providers.types import ProviderName
from acme.om.agent_automations import AgentAutomationsManagerInterface
from acme.om.agent_automations.root import build_agent_automations
from acme.om.agent_root import AgentRootOptions
from acme.om.agent_sessions.types.agent_session import AgentSession, AgentSessionStatus
from acme.om.agent_steps.types.agent_step import AgentStep, AgentStepType
from acme.om.agent_steps.types.content import TextBlock, ToolResultBlock, ToolUseBlock
from acme.om.agent_steps.types.header import LoopOutcome, ToolFailure, ToolResponseHeader
from acme.om.agents.impl.loop import LoopOptions
from acme.om.agents.rules import CHILDREN_PARK
from acme.om.agents.types.kind import NO_AGENT_WORKSPACE, AgentKind
from acme.om.agents.types.request import Question, Start
from acme.om.agents.types.result import Claim
from acme.om.agents.types.run import RunEnd
from acme.om.attribution.types.principal import Principal, PrincipalKind
from acme.om.base import new_id, utcnow
from acme.om.context import Role, TenantContext
from acme.om.evidence import ExecutorInterface, WorkProductInterface
from acme.om.evidence.impl.ports import WorkProductMemoryImpl
from acme.om.evidence.rules import policy_key
from acme.om.evidence.types.validation import WorkProduct
from acme.om.intake import IntakeManagerInterface
from acme.om.intake.root import build_intake
from acme.om.intake.tools import FORGE
from acme.om.intake.types.link import Installation
from acme.om.platform_agents import kinds
from acme.om.platform_agents.catalog import PlatformAgents
from acme.om.platform_agents.impl.manager import PlatformAgentsOptions
from acme.om.platform_agents.kinds.analysis.kind import ANALYSIS_KIND, ANALYSIS_SHARE
from acme.om.platform_agents.kinds.software_engineer.kind import SOFTWARE_ENGINEER_KIND
from acme.om.platform_agents.rules import TENANT_USERS
from acme.om.platform_agents.types.corpus import Corpus, Document
from acme.om.platform_root import (
    PlatformManagers,
    PlatformRootOptions,
    ProductKinds,
    build_platform_managers,
)
from acme.om.spend_budgets.types.spend_budget import (
    SpendBudgetScope,
    SpendBudgetScopeKind,
    WindowKind,
)
from acme.om.storage.impl.memory import StorageMemoryImpl
from acme.om.storage.root import StorageInterface
from acme.om.tools.native.spawn_sub_agent import SPAWN_SUB_AGENT
from acme.om.tools.native.wait_for_sub_agents import WAIT_FOR_SUB_AGENTS

from contracts.agent_project_storage import in_agent_project, make_binding
from contracts.agent_step_storage import make_message
from contracts.doubles import context
from contracts.evidence import ScriptedExecutor
from contracts.evidence_storage import make_policy
from contracts.factories import make_org
from contracts.loops import live, reply, said
from contracts.spend_budget_storage import make_spend_budget

SESSIONS_GUIDE = Document(
    title="Sessions",
    path="om/README.md",
    text=(
        "# Sessions\n\nA session is a series of loops over one history.\n\n"
        "## Why a session waits\n\nA pending session waits in its lane while its "
        "tenant's loops are at their fair share, and runs when one of them ends.\n"
    ),
)
CORPUS = Corpus(audience=TENANT_USERS, documents=(SESSIONS_GUIDE,))


Later = Callable[[ModelCall], ModelReply]
"""A turn made when its call comes, from what the model reads in it."""


class ModelProviderReadingImpl(ModelProviderScriptedImpl):
    """The scripted twin, whose turns may also be made when their call
    comes: a turn that cites what a tool answered, which no script knows
    before the tool runs."""

    def __init__(self, provider: ProviderName) -> None:
        super().__init__(provider)
        self._turns: deque[ModelReply | ScriptedFailure | Later] = deque()

    def add(self, *turns: ModelReply | ScriptedFailure | Later) -> None:
        self._turns.extend(turns)

    async def stream(
        self, call: ModelCall, *, credential: SecretStr | None = None
    ) -> AsyncIterator[StreamPart]:
        if self._turns:
            turn = self._turns.popleft()
            ModelProviderScriptedImpl.add(
                self, turn if isinstance(turn, ModelReply | ScriptedFailure) else turn(call)
            )
        async for part in super().stream(call, credential=credential):
            yield part


@dataclass
class Platform:
    storage: StorageInterface
    managers: PlatformManagers
    anthropic: ModelProviderReadingImpl
    openai: ModelProviderScriptedImpl
    owner: TenantContext
    agent_automations: AgentAutomationsManagerInterface
    intake: IntakeManagerInterface | None = None

    async def connect(self, integration: str, installation: str) -> None:
        """The owner's tenant connects `installation` of `integration`, as
        its person would through the grant."""
        await self.storage.get_intake_storage().create_installation(
            self.owner.org_id,
            Installation(
                id=new_id(),
                created_at=utcnow(),
                integration=integration,
                installation=installation,
                created_by=self.owner.user_id,
            ),
        )

    async def start(self, kind: str) -> UUID:
        session = await self.managers.agents.start_agent_session(
            self.owner, Start(id=new_id(), kind=kind, title="a question")
        )
        return session.id

    async def ask(self, kind: str, text: str) -> UUID:
        """A session of `kind`, a request kind, started by the owner's
        question, its loop not yet run."""
        agent_session_id = new_id()
        start = Start(id=agent_session_id, kind=kind, title="a question")
        question = Question(id=new_id(), agent_session_id=agent_session_id, text=text, start=start)
        await self.managers.agents.ask(self.owner, question)
        return agent_session_id

    async def say(self, agent_session_id: UUID, text: str) -> None:
        person = Principal(kind=PrincipalKind.PERSON, id=self.owner.user_id)
        message = make_message(agent_session_id, text, principal=person)
        await self.managers.agent_steps.append_inputs(self.owner, agent_session_id, [message])

    async def history(self, agent_session_id: UUID) -> list[AgentStep]:
        steps: list[AgentStep] = []
        while True:
            after = steps[-1].seq if steps else 0
            page = await self.managers.agent_steps.get_agent_steps(
                self.owner, agent_session_id, after, 200
            )
            steps.extend(page.items)
            if not page.has_more or not page.items:
                return steps

    async def answer(self, agent_session_id: UUID, use_id: str) -> tuple[ToolFailure | None, str]:
        """What the call `use_id` was answered: its failure, if any, and its
        text."""
        for step in await self.history(agent_session_id):
            if step.type is not AgentStepType.TOOL_RESPONSE:
                continue
            for block in step.content.blocks:
                if isinstance(block, ToolResultBlock) and block.tool_use_id == use_id:
                    header = step.header
                    assert isinstance(header, ToolResponseHeader)
                    texts = [p.text for p in block.parts if isinstance(p, TextBlock)]
                    return header.failure, "\n".join(texts)
        raise AssertionError(f"no answer to {use_id}")

    def model_calls(self) -> int:
        return len(self.anthropic.calls) + len(self.openai.calls)


def platform_over(
    tmp_path: Path,
    *,
    storage: StorageInterface | None = None,
    owner: TenantContext | None = None,
    corpus: Corpus = CORPUS,
    kinds: tuple[AgentKind, ...] = (),
    executor: ExecutorInterface | None = None,
    work_product: WorkProductInterface | None = None,
    product_kinds: ProductKinds | None = None,
    forge: IntegrationInterface | None = None,
) -> Platform:
    """The managers with the platform's agents shipped over `corpus`, each
    principal a member of the tenant at every call, and the agent automations the
    assistant reads, built over them. `storage` None is the memory storage,
    and `owner` None a fresh tenant's owner; a suite over Postgres hands in
    both. `kinds` are the adopter's beside the shipped ones, `executor` and
    `work_product` the evidence's ports, None the root's own, and
    `product_kinds` what a product adds, None nothing. `forge`, when given,
    is the forge the platform's tools reach, with the intake built over the
    managers, which knows the installations a tenant connected."""
    anthropic = ModelProviderReadingImpl(ProviderName.ANTHROPIC)
    openai = ModelProviderScriptedImpl(ProviderName.OPENAI)
    providers = ModelProvidersOverImpl(
        {ProviderName.ANTHROPIC: anthropic, ProviderName.OPENAI: openai}
    )
    storage = storage or StorageMemoryImpl()
    agent_automations: list[AgentAutomationsManagerInterface] = []
    intakes: list[IntakeManagerInterface] = []
    integrations = IntegrationsOverImpl(
        IdentityProviderAbsentImpl(),
        IdentityProviderAbsentImpl(),
        providers,
        {} if forge is None else {FORGE: forge},
    )
    managers = build_platform_managers(
        storage,
        InfraLocalImpl(tmp_path),
        integrations=integrations,
        platform_root_options=PlatformRootOptions(
            platform_agents=PlatformAgents(corpus=corpus),
            executor=executor,
            work_product=work_product,
            product_kinds=product_kinds,
            agent_automations=lambda: agent_automations[0],
            intake=None if forge is None else lambda: intakes[0],
            # A suite's worker runs beside a lead's read of a validation
            # session, so the read looks again at once.
            platform_agents_options=PlatformAgentsOptions(
                validation_poll=timedelta(milliseconds=1)
            ),
        ),
        agent_root_options=AgentRootOptions(
            principal_context=live,
            loop_options=LoopOptions(control_poll=timedelta(milliseconds=1)),
            agent_kinds=kinds,
        ),
    )
    agent_automations.append(
        build_agent_automations(storage, managers, agent_project_required=False)
    )
    if forge is not None:
        intakes.append(build_intake(storage, managers, integrations=integrations))
    owner = owner or context(Role.OWNER, make_org())
    intake = intakes[0] if intakes else None
    return Platform(storage, managers, anthropic, openai, owner, agent_automations[0], intake)


def calls(name: str, use_id: str, **tool_input: object) -> ToolUseBlock:
    return ToolUseBlock(id=use_id, name=name, input=tool_input)


# The shipped kinds in the workspace a suite prepares.

TWIN = IsolationSpec(mode=IsolationMode.TWIN, egress=EgressPolicy(mode=EgressMode.NONE))
"""The workspace the suites prepare, in place of a container."""


def on_the_twin(kind: AgentKind) -> AgentKind:
    """The shipped profile, whole, in the workspace a suite can prepare."""
    return kind.model_copy(update={"version": kind.version + 1, "isolation": TWIN})


def citing(claim: Claim) -> Later:
    """The software engineer's turn that submits `claim`, citing the runs the last
    validation it read answered."""

    def turn(call: ModelCall) -> ModelReply:
        runs: list[str] = []
        for message in call.messages:
            for block in message.blocks:
                if isinstance(block, ToolResultBlock):
                    for part in block.parts:
                        if isinstance(part, TextBlock) and '"runs"' in part.text:
                            runs = json.loads(part.text)["runs"]
        return reply(
            calls(kinds.SUBMIT_RESULT, f"use_{claim.value}", claim=claim.value, evidence=runs)
        )

    return turn


async def a_software_engineer(
    platform: Platform, work: WorkProductMemoryImpl, agent_project_id: UUID
) -> UUID:
    """A software engineer session of the agent project, whose work product changed `src/`
    and is committed, and whose policy requires its unit check there."""
    agent_session_id = await platform.start(kinds.SOFTWARE_ENGINEER)
    binding = make_binding(agent_session_id, agent_project_id)
    await platform.storage.get_agent_project_storage().bind_session(platform.owner.org_id, binding)
    work_product = WorkProduct(
        agent_project="reports", base="b1", head="c2", changed=("src/report.py",)
    )
    work.deliver(platform.owner.org_id, agent_session_id, work_product)
    await platform.say(agent_session_id, "The weekly report misses its total. Fix it.")
    return agent_session_id


# The software engineer starts sub-agents.


def sub_agents_over(
    tmp_path: Path, *, storage: StorageInterface | None = None
) -> tuple[Platform, ScriptedExecutor, WorkProductMemoryImpl]:
    """The platform with the shipped software engineer on the twin, and analysis with
    no workspace, so none prepared early: a sub-agent belongs to its parent's
    agent project, whose repository no suite can fetch, and the case's
    sub-agents read none."""
    executor = ScriptedExecutor(capabilities=frozenset())
    work = WorkProductMemoryImpl()
    reader = ANALYSIS_KIND.model_copy(
        update={
            "version": ANALYSIS_KIND.version + 1,
            "isolation": NO_AGENT_WORKSPACE,
            "prepares_early": False,
        }
    )
    platform = platform_over(
        tmp_path,
        storage=storage,
        kinds=(on_the_twin(SOFTWARE_ENGINEER_KIND), reader),
        executor=executor,
        work_product=work,
    )
    return platform, executor, work


TREE_CAP = 5_000_000
"""The root's budget: far below what its two sub-agents' shares add up to,
so the tree's budget, not a share, is what bounds the tree."""


def read_by(call: ModelCall) -> str:
    """Every text a model call reads."""
    return "\n".join(
        block.text
        for message in call.messages
        for block in message.blocks
        if isinstance(block, TextBlock)
    )


async def a_parked_root(platform: Platform, root: UUID) -> AgentSession:
    session = await platform.managers.agent_sessions.get_agent_session(platform.owner, root)
    assert (session.status, session.park) == (AgentSessionStatus.PARKED, CHILDREN_PARK)
    return session


async def a_woken_root(platform: Platform, root: UUID) -> None:
    session = await platform.managers.agent_sessions.get_agent_session(platform.owner, root)
    assert (session.status, session.park) == (AgentSessionStatus.PENDING, None), "a report wakes it"


async def a_software_engineer_starts_two_sub_agents_and_wakes_on_each_report(
    platform: Platform, executor: ScriptedExecutor, work: WorkProductMemoryImpl
) -> None:
    """The shipped software engineer takes its baseline, then starts two analysis
    sub-agents in one turn and parks on them. Each report wakes it: it reads
    the first and waits on the second, reads the second, validates its
    head, and ends through its result gate. Each sub-agent runs under its share in the root's agent project,
    and what the whole tree spent and holds stays within the root's budget,
    which is far below the shares added up."""
    agent_projects = platform.storage.get_agent_project_storage()
    agent_project_id = await in_agent_project(agent_projects, platform.owner.org_id)
    await platform.managers.evidence.write_policy(
        platform.owner, make_policy(policy_key(agent_project_id))
    )
    executor.outcome = lambda check, trial: "passed"
    root = await a_software_engineer(platform, work, agent_project_id)
    budget = await platform.managers.spend_budgets.create_spend_budget(
        platform.owner,
        make_spend_budget(
            SpendBudgetScopeKind.TREE, str(root), window=WindowKind.LIFE, cost_micros=TREE_CAP
        ),
    )
    assert TREE_CAP < 2 * (ANALYSIS_SHARE.cost_micros or 0)
    split = (
        ("the empty week", "Read report.log and say whether a week with no rows drops the total."),
        (
            "the callers",
            "Find every caller of total() under src/ and say which skip an empty week.",
        ),
    )
    platform.anthropic.add(
        reply(calls(kinds.VALIDATE, "use_baseline", baseline=True)),
        reply(
            said("Two things decide this; a sub-agent looks at each."),
            *(
                calls(
                    SPAWN_SUB_AGENT,
                    f"use_spawn_{n}",
                    title=title,
                    objective=objective,
                    kind=kinds.ANALYSIS,
                )
                for n, (title, objective) in enumerate(split, 1)
            ),
            calls(WAIT_FOR_SUB_AGENTS, "use_wait_1"),
        ),
    )

    parked = await platform.managers.loop.run(platform.owner, root)

    assert parked.end is RunEnd.PARKED and parked.park == CHILDREN_PARK
    await a_parked_root(platform, root)
    page = await platform.managers.agent_sessions.get_children(platform.owner, root, None, 50)
    opened = await platform.managers.agent_sessions.open_titles(platform.owner, page.items)
    titles = [t for t, _ in split]
    first, second = sorted(opened, key=lambda child: titles.index(child.title.said()))
    assert [(child.kind, child.depth) for child in (first, second)] == [(kinds.ANALYSIS, 2)] * 2
    failure, text = await platform.answer(root, "use_wait_1")
    assert failure is None and str(first.id) in text and str(second.id) in text
    budgets = await platform.managers.spend_budgets.get_spend_budgets(platform.owner, None, 50)
    for child in (first, second):
        scope = SpendBudgetScope(kind=SpendBudgetScopeKind.AGENT_SESSION, key=str(child.id))
        assert [b.amount for b in budgets.items if b.scope == scope] == [ANALYSIS_SHARE]
        agent_project = await platform.managers.agent_projects.agent_project_of(
            platform.owner, child.id
        )
        assert agent_project is not None and agent_project.id == agent_project_id, (
            "in its root's agent project"
        )

    # The first reports: the root wakes, reads it, and waits on the second.
    platform.anthropic.add(reply(said("A week with no rows drops the total (report.log:12).")))
    assert (
        await platform.managers.loop.run(platform.owner, first.id)
    ).outcome is LoopOutcome.SUCCEEDED
    await a_woken_root(platform, root)
    before = len(platform.anthropic.calls)
    platform.anthropic.add(reply(calls(WAIT_FOR_SUB_AGENTS, "use_wait_2")))

    waits = await platform.managers.loop.run(platform.owner, root)

    assert waits.end is RunEnd.PARKED and waits.park == CHILDREN_PARK
    await a_parked_root(platform, root)
    assert "drops the total (report.log:12)" in read_by(platform.anthropic.calls[before])
    failure, text = await platform.answer(root, "use_wait_2")
    assert failure is None and str(second.id) in text and str(first.id) not in text

    # The second reports: the root wakes, reads it, validates, and ends.
    platform.anthropic.add(reply(said("Only src/report.py calls total(), and it skips none.")))
    assert (
        await platform.managers.loop.run(platform.owner, second.id)
    ).outcome is LoopOutcome.SUCCEEDED
    await a_woken_root(platform, root)
    before = len(platform.anthropic.calls)
    platform.anthropic.add(reply(calls(kinds.VALIDATE, "use_validate")), citing(Claim.SUCCEEDED))

    ended = await platform.managers.loop.run(platform.owner, root)

    assert ended.outcome is LoopOutcome.SUCCEEDED
    assert "it skips none" in read_by(platform.anthropic.calls[before])
    failure, text = await platform.answer(root, "use_succeeded")
    assert failure is None and "verified" in text and "unverified" not in text

    # What the tree spent: each sub-agent's calls and the root's, together
    # within the root's budget.
    tally = await platform.managers.spend_budgets.get_spend(platform.owner, budget.id)
    assert tally.held_cost_micros == 0
    assert 0 < tally.spent_cost_micros <= TREE_CAP
    spent = []
    for child in (first, second):
        scope = SpendBudgetScope(kind=SpendBudgetScopeKind.AGENT_SESSION, key=str(child.id))
        (share,) = [b for b in budgets.items if b.scope == scope]
        spent.append(
            (
                await platform.managers.spend_budgets.get_spend(platform.owner, share.id)
            ).spent_cost_micros
        )
    assert all(child > 0 for child in spent), "each sub-agent spent from the tree"
    assert sum(spent) < tally.spent_cost_micros, "and the root spent from it too"
