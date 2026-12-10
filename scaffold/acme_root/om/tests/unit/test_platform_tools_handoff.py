"""The hand-off tools, over memory: a kind hands an objective only to a kind
its toolsets name a hand-off to, and only in its own org; the session the
hand-off makes holds the objective and names the session it came from; and
a kind that reads gains no tool but the hand-off by it. A product declares
the kinds of its own a hand-off may start, and a name that is none of them,
or one a person may not start, is refused. The example is a product's
`triage`, which reads the tenant's records, and its `change_lead`, which
carries a change through the sub-agents it starts."""

import json
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import cast
from uuid import UUID

import pytest
from unit.platform_tools import unbound
from unit.test_platform_agents import shipped_catalog

from acme.om.agent_sessions.types.agent_session import AgentSessionStatus
from acme.om.agent_steps.types.header import LoopOutcome, ToolFailure
from acme.om.agents.types.kind import NO_AGENT_WORKSPACE, AgentKind, DoneRule, Starter
from acme.om.attribution.types.authority import AuthorityMode
from acme.om.base import new_id
from acme.om.context import Role
from acme.om.exceptions import NotFound
from acme.om.platform_agents import kinds, rules
from acme.om.platform_agents.kinds import hand_off_to, handoff_toolset
from acme.om.platform_agents.kinds.ops_analyst.kind import OPS_ANALYST_KIND
from acme.om.platform_agents.tools.handoff import HandOffImpl, HandOffInput
from acme.om.platform_root import ProductKinds
from acme.om.tools.tool import ToolRuntime
from acme.om.tools.types.tool import ToolClass

from contracts.doubles import context
from contracts.factories import make_org
from contracts.loops import reply, said
from contracts.platform_agents import Platform, calls, platform_over

LEAD = "change_lead"
OTHER_LEAD = "release_lead"
TRIAGE = "triage"


def a_lead(name: str) -> AgentKind:
    """A product's lead: it starts sub-agents on a change, and a person
    starts it, or confirms a hand-off to it."""
    return AgentKind(
        name=name,
        version=1,
        toolsets=(kinds.SUB_AGENTS_TOOLSET, kinds.TOOL_OUTPUTS_TOOLSET),
        asks=kinds.ASKS,
        done_rule=DoneRule.ANSWER,
        authority=AuthorityMode.STEADY,
        prompts=("You carry a change through the sub-agents you start.",),
        policy=kinds.allowing(ToolClass.READ, ToolClass.SPAWN),
        started_by=kinds.BY_A_PERSON,
    )


TRIAGE_KIND = AgentKind(
    name=TRIAGE,
    version=1,
    toolsets=(kinds.RECORDS_TOOLSET, kinds.TOOL_OUTPUTS_TOOLSET, handoff_toolset(LEAD)),
    asks=kinds.ASKS,
    done_rule=DoneRule.ANSWER,
    authority=AuthorityMode.DELEGATED,
    prompts=("You read the tenant's records, and hand a fix you find to the change lead.",),
    policy=kinds.allowing(ToolClass.READ, ToolClass.SPAWN),
    isolation=NO_AGENT_WORKSPACE,
    started_by=kinds.BY_A_PERSON,
)
"""A product's kind that only reads, and hands an objective to its change
lead: its toolsets name that hand-off and no other."""

PRODUCT = ProductKinds(
    agents=(TRIAGE_KIND, a_lead(LEAD), a_lead(OTHER_LEAD)), handoffs=(LEAD, OTHER_LEAD)
)

OBJECTIVE = (
    "The nightly runs wait on one host while the pool's others sit idle. Spread them over the "
    "pool, and show that no nightly run waits past ten minutes."
)


async def triage_hands_off(platform: Platform) -> tuple[UUID, UUID]:
    """A triage session the owner starts hands `OBJECTIVE` to the change
    lead: the triage session's id, and the lead's."""
    triage_id = await platform.start(TRIAGE)
    await platform.say(triage_id, "Why do the nightly runs wait so long?")
    platform.anthropic.add(
        reply(
            said("A change carries this."),
            calls(
                hand_off_to(LEAD), "use_hand", title="Spread the nightly runs", objective=OBJECTIVE
            ),
        ),
        reply(said("A change lead session holds it; confirm it to start.")),
    )
    run = await platform.managers.loop.run(platform.owner, triage_id)
    assert run.outcome is LoopOutcome.SUCCEEDED
    failure, text = await platform.answer(triage_id, "use_hand")
    assert failure is None
    return triage_id, UUID(json.loads(text)["agent_session_id"])


# Check 1: a kind hands an objective to a lead its toolsets name, which
# starts in its org, holding the objective and where it came from.


async def test_a_kind_hands_an_objective_to_a_lead_its_toolsets_name(tmp_path: Path) -> None:
    platform = platform_over(tmp_path, product_kinds=PRODUCT)

    triage_id, lead_id = await triage_hands_off(platform)

    # A root session of its own in the owner's org, which names where it came
    # from and waits for its person: it holds the objective and nothing of
    # the triage session's conversation.
    lead = await platform.managers.agent_sessions.get_agent_session(platform.owner, lead_id)
    assert (lead.kind, lead.handed_off_from, lead.parent_id) == (LEAD, triage_id, None)
    assert lead.status is AgentSessionStatus.IDLE
    assert [step.as_text() for step in await platform.history(lead_id)] == [OBJECTIVE]


# Check 2: a hand-off to a kind the handing kind does not name, or into
# another org, is refused, and a malformed one with it.


async def test_a_hand_off_to_a_kind_it_does_not_name_or_into_another_org_is_refused(
    tmp_path: Path,
) -> None:
    platform = platform_over(tmp_path, product_kinds=PRODUCT)
    triage_id = await platform.start(TRIAGE)
    await platform.say(triage_id, "Fix the nightly runs.")
    platform.anthropic.add(
        reply(
            calls(kinds.HAND_OFF, "use_engineer", title="Spread them", objective=OBJECTIVE),
            calls(hand_off_to(OTHER_LEAD), "use_other", title="Spread them", objective=OBJECTIVE),
        ),
        reply(said("I cannot hand that on.")),
    )
    run = await platform.managers.loop.run(platform.owner, triage_id)
    assert run.outcome is LoopOutcome.SUCCEEDED
    # A hand-off its toolsets do not name is no tool of its own, the
    # software engineer's and another of the product's leads' alike.
    for use_id, tool in (("use_engineer", kinds.HAND_OFF), ("use_other", hand_off_to(OTHER_LEAD))):
        failure, text = await platform.answer(triage_id, use_id)
        assert failure is ToolFailure.INVALID_INPUT
        assert f"there is no tool named {tool!r}" in text

    await platform.say(triage_id, "Hand it on, then.")
    platform.anthropic.add(
        reply(
            calls(
                hand_off_to(LEAD),
                "use_org",
                title="Spread them",
                objective=OBJECTIVE,
                org_id=str(new_id()),
            ),
            calls(
                hand_off_to(LEAD),
                "use_kind",
                title="Spread them",
                objective=OBJECTIVE,
                kind=OTHER_LEAD,
            ),
            calls(hand_off_to(LEAD), "use_empty", title="Spread them", objective=""),
        ),
        reply(said("It was refused.")),
    )
    run = await platform.managers.loop.run(platform.owner, triage_id)
    assert run.outcome is LoopOutcome.SUCCEEDED
    # The model names neither an org nor a kind, and its objective is held to
    # its shape: each is refused before anything is made.
    for use_id in ("use_org", "use_kind", "use_empty"):
        failure, _ = await platform.answer(triage_id, use_id)
        assert failure is ToolFailure.INVALID_INPUT
    page = await platform.managers.agent_sessions.get_agent_sessions(platform.owner, None, None, 50)
    assert [session.id for session in page.items] == [triage_id]

    # The session a hand-off makes is its own org's, and another tenant's
    # person never finds it; the hand-off, run under another tenant's
    # context, finds no session there to hand from and makes nothing.
    _, lead_id = await triage_hands_off(platform)
    stranger = context(Role.OWNER, make_org())
    with pytest.raises(NotFound):
        await platform.managers.agent_sessions.get_agent_session(stranger, lead_id)
    tool = HandOffImpl(lambda: platform.managers.agents, LEAD)
    runtime = cast(ToolRuntime, SimpleNamespace(key=new_id(), agent_session_id=triage_id))
    with pytest.raises(NotFound):
        await tool.run(stranger, HandOffInput(title="Spread them", objective=OBJECTIVE), runtime)
    theirs = await platform.managers.agent_sessions.get_agent_sessions(stranger, None, None, 50)
    assert theirs.items == ()


# Check 3: a kind that reads and hands off classes as reading for every
# tool but the hand-off.


def test_a_kind_that_reads_and_hands_off_classes_as_reading_for_every_other_tool() -> None:
    catalog = (*shipped_catalog(), *PRODUCT.handoff_tools(unbound))  # pyright: ignore[reportArgumentType]
    classes = {tool.spec.name: tool.spec.authorization_class for tool in catalog}
    triage = next(kind for kind in PRODUCT.agent_kinds if kind.name == TRIAGE)

    held = {tool: classes[tool] for tool in triage.tools}

    # The hand-off's toolset gives it that one tool, of the spawn class, and
    # every other tool it holds reads.
    assert handoff_toolset(LEAD).tools == (hand_off_to(LEAD),)
    assert held.pop(hand_off_to(LEAD)) == ToolClass.SPAWN
    assert set(held.values()) == {ToolClass.READ}
    assert set(held) == {*kinds.RECORDS_TOOLSET.tools, *kinds.TOOL_OUTPUTS_TOOLSET.tools}
    # A kind the platform holds to reading alone refuses it all the same: the
    # hand-off is the one tool of the ops analyst's that does not read.
    handing = OPS_ANALYST_KIND.model_copy(
        update={"version": 2, "tools": (*OPS_ANALYST_KIND.tools, hand_off_to(LEAD))}
    )
    assert rules.reach_refusal(OPS_ANALYST_KIND, classes) is None
    assert rules.reach_refusal(handing, classes) == (
        f"ops_analyst v2: {hand_off_to(LEAD)} is a spawn tool, and the ops_analyst only reads"
    )


@pytest.mark.parametrize(
    ("declare", "cause"),
    [
        (
            lambda: ProductKinds(handoffs=(kinds.SOFTWARE_ENGINEER,)),
            "no agent kind of the product's",
        ),
        (lambda: ProductKinds(agents=(a_lead(LEAD),), handoffs=(LEAD, LEAD)), "twice"),
        (
            lambda: ProductKinds(
                agents=(
                    a_lead(LEAD).model_copy(update={"started_by": frozenset({Starter.AGENT})}),
                ),
                handoffs=(LEAD,),
            ),
            "waits for its person",
        ),
        (
            lambda: ProductKinds(agents=(TRIAGE_KIND, a_lead(LEAD))),
            "neither the platform nor the product declares",
        ),
        (
            lambda: ProductKinds(
                agents=(a_lead(LEAD),), toolsets=(handoff_toolset(LEAD),), handoffs=(LEAD,)
            ),
            "is the hand-off to change_lead",
        ),
        (lambda: ProductKinds(agents=(a_lead("x" * 53),), handoffs=("x" * 53,)), "no tool's name"),
    ],
)
def test_a_product_hands_off_only_to_a_kind_of_its_own_a_person_starts(
    declare: Callable[[], ProductKinds], cause: str
) -> None:
    """The slot names each kind a hand-off may start: one of the product's
    own, once, which a person may start, since a person confirms the
    session a hand-off makes. A kind names a hand-off's toolset only when
    the slot declares it, and no toolset of the product's takes its name."""
    with pytest.raises(ValueError, match=cause):
        declare()
