"""Models are an agent fleet decision: the matrix answers every question with its
most specific row, a fill enters only priced and qualified, a tenant's
retention filters what it resolves to, a session keeps its version across a
publication and switches off a retired model at its next loop, and a tenant
on its own keys calls on them, alone."""

import itertools
import json
import logging
from collections.abc import AsyncIterator, Awaitable, Callable
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
from prometheus_client import REGISTRY
from pydantic import SecretStr

from acme.infra.base import SYSTEM_SCOPE
from acme.infra.observability import JsonFormatter
from acme.integrations.model_providers.calls import ModelCall, StreamPart
from acme.integrations.model_providers.scripted import ModelProviderScriptedImpl, ScriptedFailure
from acme.integrations.model_providers.types import Effort, ErrorKind, ProviderName, Usage
from acme.om.agent_billing.rules import LimitKind, notice_of
from acme.om.agent_billing.types.spend_account import FundingMode, SpendAccountRequest
from acme.om.agent_billing.types.spend_ledger import EntryKind, FundedHold
from acme.om.agent_sessions.types.agent_session import AgentSessionStatus
from acme.om.agent_steps.types.agent_step import AgentStepType
from acme.om.agent_steps.types.header import ControlCommand, LoopOutcome, ParkReason, SwitchedHeader
from acme.om.agents.types.kind import AgentKind, DoneRule
from acme.om.agents.types.request import Start
from acme.om.agents.types.run import RunEnd
from acme.om.attribution.types.authority import AuthorityMode
from acme.om.attribution.types.principal import Principal, PrincipalKind
from acme.om.base import new_id, utcnow
from acme.om.context import Role, TenantContext
from acme.om.exceptions import (
    NotFound,
    PreconditionFailed,
    SpenderUnknown,
    ValidationFailed,
)
from acme.om.language_models.types.fill import (
    MAIN,
    SUMMARIZER,
    Eligibility,
    Fill,
    FillSwitch,
    ModelAsk,
    ModelSize,
    RoleFill,
    SwitchReason,
)
from acme.om.matrix import rules
from acme.om.matrix.types.matrix import (
    KEYS,
    MatrixKey,
    MatrixQuery,
    MatrixRow,
    MatrixStatus,
)
from acme.om.matrix.types.record import ModelRef
from acme.om.matrix.types.tenant import FillOptions
from acme.om.placement.rules import DEFAULT_TIER
from acme.om.placement.types.share import FairShare
from acme.om.platform_agents import kinds
from acme.om.platform_agents.shipped import SHIPPED
from acme.om.platform_root import ProductKinds
from acme.om.privacy.types.agent_session_privacy import StorageMode
from acme.om.retention import rules as retention_rules
from acme.om.retention.types.policy import RetentionPolicy
from acme.om.tools.types.toolset import Toolset
from acme.om.trust.types.provider_key import KeyStatus, key_secret_name

from contracts.doubles import context
from contracts.factories import make_org
from contracts.histories import History
from contracts.loops import ASSISTANT, DELIVERY, reply, said
from contracts.matrix import (
    CATCH_ALL,
    EU,
    HAIKU,
    LUNA,
    OPUS,
    SIZED,
    SOL,
    SONNET,
    UNPRICED,
    AgentFleet,
    agent_fleet_over,
    kept_in,
)


def anywhere(_: Fill) -> bool:
    return True


def a_start() -> Start:
    return Start(id=new_id(), kind="assistant", title="a question")


async def loop_once(
    agent_fleet: AgentFleet, agent_session_id: UUID, text: str = "What is the total?"
) -> RunEnd:
    await agent_fleet.loop.say(agent_session_id, text)
    ran = await agent_fleet.loop.loops.run(agent_fleet.owner, agent_session_id)
    return ran.end


async def switches(agent_fleet: AgentFleet, agent_session_id: UUID) -> list[FillSwitch]:
    """The fill switches a session's history records; a toolset's load and
    a standing switch carry none."""
    return [
        step.header.fills
        for step in await agent_fleet.loop.history(agent_session_id)
        if isinstance(step.header, SwitchedHeader) and step.header.fills is not None
    ]


# A matrix without the row that matches everything is refused, and every
# question resolves.


async def test_a_matrix_without_the_row_that_matches_everything_is_refused_at_publish(
    tmp_path: Path,
) -> None:
    agent_fleet = await agent_fleet_over(tmp_path)
    operators = agent_fleet.matrix.matrix_operator
    rows = CATCH_ALL[:2]
    version = await operators.stage(agent_fleet.admin, (MAIN, SUMMARIZER), rows)
    for row in version.rows:
        for fill in row.fills:
            await agent_fleet.qualify(fill, *version.roles_of(row))

    with pytest.raises(ValidationFailed, match="no row matches every question"):
        await operators.publish(agent_fleet.admin, version.number)

    assert (await operators.get_version(agent_fleet.admin, version.number)).status is (
        MatrixStatus.PENDING
    )
    with pytest.raises(NotFound):
        await operators.get_version(agent_fleet.admin, None)
    agent_session_id = await agent_fleet.loop.start()
    assert await loop_once(agent_fleet, agent_session_id) is RunEnd.ENDED, (
        "no published matrix, no model"
    )
    assert agent_fleet.loop.anthropic.calls == [] and agent_fleet.loop.openai.calls == []


def test_every_question_resolves_to_its_most_specific_matching_row() -> None:
    """Over every question the rows' values and an unnamed value make, each
    resolves, to the row that names the most keys among those that match,
    the spec's order breaking a tie; for a question that asks a size the
    rows hold a row for, among the rows that name the kind if one matches,
    else among those that name the size. Rows that hold none for it answer
    it by the order alone."""
    rows = (
        MatrixRow(fills=(SONNET,)),
        MatrixRow(key=MatrixKey(role=MAIN), fills=(OPUS,)),
        MatrixRow(key=MatrixKey(environment="production"), fills=(SOL,)),
        MatrixRow(key=MatrixKey(kind="software_engineer", plan_tier="pro"), fills=(LUNA,)),
        MatrixRow(key=MatrixKey(role=MAIN, workload="batch"), fills=(HAIKU,)),
        MatrixRow(
            key=MatrixKey(environment="production", role=MAIN, kind="software_engineer"),
            fills=(kept_in(SONNET, EU),),
        ),
        MatrixRow(key=MatrixKey(size=ModelSize.L), fills=(OPUS, SOL)),
        MatrixRow(key=MatrixKey(role=MAIN, kind="analyst"), fills=(HAIKU, SOL)),
    )
    values: dict[str, tuple[Any, ...]] = {
        "environment": ("production", "staging"),
        "size": (ModelSize.L, None),
        "role": (MAIN, SUMMARIZER),
        "kind": ("software_engineer", "assistant"),
        "plan_tier": ("pro", "standard"),
        "workload": ("batch", "standard"),
    }
    unsized = tuple(row for row in rows if row.key.size is None)
    combinations = itertools.product(*(values[key] for key in KEYS))
    for held, combination in itertools.product((rows, unsized), combinations):
        query = MatrixQuery(**dict(zip(KEYS, combination, strict=True)))
        matching = [row for row in held if row.key.matches(query)]
        if any(row.key.size is not None and row.key.size == query.size for row in held):
            matching = (
                [row for row in matching if row.key.kind is not None]
                or [row for row in matching if row.key.size is not None]
                or matching
            )
        expected = max(matching, key=lambda row: row.key.specificity(query)[1:])
        assert rules.answer(held, query, anywhere) == expected.fills, (len(held), query)

    query = MatrixQuery(
        environment="production",
        role=MAIN,
        kind="software_engineer",
        plan_tier="pro",
        workload="batch",
    )
    assert rules.answer(rows, query, anywhere) == (kept_in(SONNET, EU),), "three keys beat two"
    tie = query.model_copy(update={"kind": "assistant", "workload": "standard"})
    assert rules.answer(rows, tie, anywhere) == (SOL,), "the environment comes first in a tie"
    asked = MatrixQuery(
        environment="staging",
        size=ModelSize.L,
        role=MAIN,
        kind="planner",
        plan_tier="standard",
        workload="standard",
    )
    assert rules.answer(rows, asked, anywhere) == (OPUS, SOL), "an asked size before its role"
    own = asked.model_copy(update={"kind": "analyst"})
    assert rules.answer(rows, own, anywhere) == (HAIKU, SOL), "a row for the kind's role first"
    unasked = asked.model_copy(update={"size": None})
    assert rules.answer(rows, unasked, anywhere) == (OPUS,), "a size row answers only its ask"


def test_a_row_that_names_the_kind_answers_its_ask_before_every_size_row() -> None:
    """For a question that asks a size, a row that names the kind answers
    first, whatever other keys it or a size row names; a size row answers
    before a row that names neither; and a question that asks no size
    resolves as it did before the matrix keyed a size."""
    own = MatrixRow(key=MatrixKey(role=MAIN, kind="analyst"), fills=(HAIKU,))
    by_role = MatrixRow(key=MatrixKey(size=ModelSize.L, role=MAIN), fills=(OPUS,))
    by_tier = MatrixRow(key=MatrixKey(size=ModelSize.L, plan_tier="standard"), fills=(SOL,))
    wide = MatrixRow(
        key=MatrixKey(role=MAIN, plan_tier="standard", workload="standard"), fills=(LUNA,)
    )
    everything = MatrixRow(fills=(SONNET,))
    asked = MatrixQuery(
        environment="staging",
        size=ModelSize.L,
        role=MAIN,
        kind="analyst",
        plan_tier="standard",
        workload="standard",
    )
    other = asked.model_copy(update={"kind": "planner"})
    for sized in (by_role, by_tier):
        rows = (everything, wide, sized, own)
        assert rules.answer(rows, asked, anywhere) == (HAIKU,), "the kind's row first"
        assert rules.answer(rows, other, anywhere) == sized.fills, "a size row before the rest"
        without = rules.answer(rows, asked, lambda fill: fill != HAIKU)
        assert without == sized.fills, "a kind's row left with no fill answers nothing"

    rows = (everything, wide, by_role, by_tier, own)
    unasked = asked.model_copy(update={"size": None})
    assert rules.answer(rows, unasked, anywhere) == (LUNA,), "as before: three keys beat two"


def test_a_version_with_no_row_for_the_asked_size_answers_as_if_none_were_asked() -> None:
    """A question asks its size only of a version that holds a row that
    names that size. Of one that holds none, it resolves as a question that
    asks no size, and a row that names the kind does not come first, so a
    version with no size row answers each kind by the keys' order. A row
    for the size puts the kind's row first."""
    everything = MatrixRow(fills=(SONNET,))
    asked = MatrixQuery(
        environment="local",
        size=ModelSize.L,
        role=MAIN,
        kind="analyst",
        plan_tier="standard",
        workload="standard",
    )
    summarized = asked.model_copy(update={"size": ModelSize.S, "role": SUMMARIZER})
    wide = MatrixKey(role=MAIN, plan_tier="standard", workload="standard")
    cases = (  # the question, the kind's row and its fill, the row that beats it and its fill
        (asked, MatrixKey(role=MAIN, kind="analyst"), OPUS, wide, HAIKU),
        (
            asked,
            MatrixKey(role=MAIN, kind="analyst"),
            HAIKU,
            MatrixKey(environment="local", role=MAIN),
            OPUS,
        ),
        (summarized, MatrixKey(kind="analyst"), OPUS, MatrixKey(role=SUMMARIZER), HAIKU),
    )
    for query, own, owns, beats, answers in cases:
        rows = (
            everything,
            MatrixRow(key=own, fills=(owns,)),
            MatrixRow(key=beats, fills=(answers,)),
        )
        unasked = query.model_copy(update={"size": None})
        assert rules.answer(rows, unasked, anywhere) == (answers,), "the order of no size"
        assert rules.answer(rows, query, anywhere) == (answers,), "no row for its size"
        other = ModelSize.S if query.size is ModelSize.L else ModelSize.L
        another = (*rows, MatrixRow(key=MatrixKey(size=other), fills=(SOL,)))
        assert rules.answer(another, query, anywhere) == (answers,), "a row for another size"
        sized = (*rows, MatrixRow(key=MatrixKey(size=query.size), fills=(SOL,)))
        assert rules.answer(sized, query, anywhere) == (owns,), "the kind's row first"


# A model enters a role's fills only priced, and only qualified for it.


async def test_a_version_that_serves_not_every_role_its_kinds_call_is_refused(
    tmp_path: Path,
) -> None:
    agent_fleet = await agent_fleet_over(tmp_path)
    rows = (CATCH_ALL[0], *CATCH_ALL[2:])

    with pytest.raises(ValidationFailed, match="serves no model role summarizer"):
        await agent_fleet.publish(rows, roles=(MAIN,))

    with pytest.raises(NotFound):
        await agent_fleet.matrix.matrix_operator.get_version(agent_fleet.admin, None)


async def test_a_model_without_a_price_row_of_its_own_enters_no_version(tmp_path: Path) -> None:
    agent_fleet = await agent_fleet_over(tmp_path)
    rows = (MatrixRow(key=MatrixKey(role=MAIN), fills=(SONNET, UNPRICED)), *CATCH_ALL[1:])

    with pytest.raises(ValidationFailed, match="a-model-the-list-does-not-hold has no price row"):
        await agent_fleet.publish(rows)

    with pytest.raises(NotFound):
        await agent_fleet.matrix.matrix_operator.get_version(agent_fleet.admin, None)


async def test_a_model_enters_only_the_roles_a_passing_benchmark_qualified_it_for(
    tmp_path: Path,
) -> None:
    agent_fleet = await agent_fleet_over(tmp_path)
    operators = agent_fleet.matrix.matrix_operator
    # Each size row names the one role it is asked of, so it serves that
    # role alone.
    rows = (
        *CATCH_ALL[:2],
        *(
            MatrixRow(key=row.key.model_copy(update={"role": role}), fills=row.fills)
            for row, role in zip(SIZED, (MAIN, SUMMARIZER, MAIN), strict=True)
        ),
        CATCH_ALL[-1],
    )
    version = await operators.stage(agent_fleet.admin, (MAIN, SUMMARIZER), rows)
    await agent_fleet.qualify(SONNET, MAIN)  # the row that matches everything serves both
    await agent_fleet.qualify(SOL, MAIN)
    await agent_fleet.qualify(OPUS, MAIN)
    await agent_fleet.qualify(HAIKU, SUMMARIZER)
    await agent_fleet.qualify(LUNA, SUMMARIZER, passed=False)

    with pytest.raises(ValidationFailed) as refused:
        await operators.publish(agent_fleet.admin, version.number)

    said_ = refused.value.message
    assert "openai/gpt-6-luna has no passing benchmark for the model role summarizer" in said_
    assert "anthropic/claude-sonnet-5-5 has no passing benchmark for the model role summarizer" in (
        said_
    )
    assert "gpt-6.1-sol" not in said_, "qualified for the one role its row serves"
    await agent_fleet.qualify(SONNET, SUMMARIZER)
    await agent_fleet.qualify(LUNA, SUMMARIZER)
    published = await operators.publish(agent_fleet.admin, version.number)
    assert published.status is MatrixStatus.PUBLISHED
    with pytest.raises(PreconditionFailed):
        await operators.publish(agent_fleet.admin, version.number)

    later = await operators.stage(agent_fleet.admin, (MAIN, SUMMARIZER), CATCH_ALL)
    await agent_fleet.qualify(SOL, MAIN, passed=False)
    with pytest.raises(ValidationFailed, match=r"gpt-6\.1-sol has no passing benchmark"):
        await operators.publish(agent_fleet.admin, later.number)


# A tenant's retention filters resolution, fallbacks included.


async def test_a_tenant_that_keeps_nothing_in_one_region_resolves_only_to_fills_that_meet_it(
    tmp_path: Path,
) -> None:
    agent_fleet = await agent_fleet_over(tmp_path)
    sol_eu, sonnet_eu, haiku_eu = kept_in(SOL, EU), kept_in(SONNET, EU), kept_in(HAIKU, EU)
    elsewhere = kept_in(OPUS, Eligibility(zero_retention=True, region="us-east-1"))
    await agent_fleet.publish(
        (
            # The most specific row for the kind offers nothing the tenant
            # may run on, so a less specific one answers.
            MatrixRow(key=MatrixKey(role=MAIN, kind="assistant"), fills=(OPUS, elsewhere)),
            MatrixRow(key=MatrixKey(role=MAIN), fills=(SONNET, sol_eu, elsewhere, sonnet_eu)),
            MatrixRow(key=MatrixKey(role=SUMMARIZER), fills=(HAIKU, haiku_eu)),
            *SIZED,
            MatrixRow(fills=(SONNET,)),
        )
    )
    current = await agent_fleet.loop.platform.retention.get_policy(agent_fleet.owner)
    kept = RetentionPolicy(
        storage_mode=StorageMode.MEMORY_ONLY, zero_retention=True, region="eu-central-1"
    )
    await agent_fleet.loop.platform.retention.write_policy(
        agent_fleet.owner, current.model_copy(update={"policy": kept})
    )
    agent_session_id = await agent_fleet.loop.start()
    overloaded = ScriptedFailure(kind=ErrorKind.OVERLOADED, retry_after=2)
    agent_fleet.loop.openai.add(overloaded, overloaded, overloaded)
    agent_fleet.loop.anthropic.add(overloaded, overloaded, overloaded)

    parked = await loop_once(agent_fleet, agent_session_id)

    assert parked is RunEnd.PARKED, "its last eligible fallback failed too"
    (fell,) = await switches(agent_fleet, agent_session_id)
    assert (fell.from_fill, fell.to_fill) == (sol_eu, sonnet_eu)
    fills = await agent_fleet.loop.managers.language_models.get_fill_set(
        agent_fleet.owner, agent_session_id
    )
    assert fills.eligibility == EU, "the fill set holds what the tenant requires"
    assert (fills.roles[0].fill, fills.roles[0].fallbacks) == (sonnet_eu, ())
    assert (fills.roles[1].fill, fills.roles[1].fallbacks) == (haiku_eu, ())
    models = {
        call.model for call in (*agent_fleet.loop.openai.calls, *agent_fleet.loop.anthropic.calls)
    }
    assert models == {SOL.model, SONNET.model}, "no call reached a fill it forbade"

    other = context(Role.OWNER, make_org())
    await agent_fleet.money.agent_billing.open_spend_account(
        other, SpendAccountRequest(funding=FundingMode.PLATFORM, unit_plan_id="starter", zone="UTC")
    )
    unkept = await agent_fleet.loop.managers.agents.start_agent_session(other, a_start())
    await agent_fleet.loop.managers.language_models.resolve_fill_set(
        other, unkept.id, (MAIN, SUMMARIZER), Eligibility()
    )
    theirs = await agent_fleet.loop.managers.language_models.get_fill_set(other, unkept.id)
    assert theirs.roles[0].fill == OPUS, "a tenant that requires nothing takes the kind's row"


async def test_a_tightened_retention_reaches_a_running_sessions_fills_at_its_next_loop(
    tmp_path: Path,
) -> None:
    agent_fleet = await agent_fleet_over(tmp_path)
    sonnet_eu, haiku_eu = kept_in(SONNET, EU), kept_in(HAIKU, EU)
    await agent_fleet.publish(
        (
            MatrixRow(key=MatrixKey(role=MAIN), fills=(SONNET, SOL, sonnet_eu)),
            MatrixRow(key=MatrixKey(role=SUMMARIZER), fills=(HAIKU, haiku_eu)),
            *SIZED,
            MatrixRow(fills=(SONNET,)),
        )
    )
    agent_session_id = await agent_fleet.loop.start()
    agent_fleet.loop.anthropic.add(reply(said("The total is 12.")))
    assert await loop_once(agent_fleet, agent_session_id) is RunEnd.ENDED

    # The tenant now keeps nothing and stays in one region, and the sweep
    # folds it into the session's snapshot.
    retention = agent_fleet.loop.platform.retention
    current = await retention.get_policy(agent_fleet.owner)
    kept = RetentionPolicy(
        storage_mode=StorageMode.MEMORY_ONLY, zero_retention=True, region="eu-central-1"
    )
    written = await retention.write_policy(
        agent_fleet.owner, current.model_copy(update={"policy": kept})
    )
    snapshots = agent_fleet.loop.storage.get_retention_storage()
    snapshot = await snapshots.read_snapshot(agent_fleet.owner.org_id, agent_session_id)
    assert snapshot is not None
    tightened = retention_rules.folded(snapshot, kept, written.version, agent_fleet.loop.clock())
    assert await snapshots.write_snapshot(agent_fleet.owner.org_id, tightened, snapshot.version)
    overloaded = ScriptedFailure(kind=ErrorKind.OVERLOADED, retry_after=2)
    agent_fleet.loop.anthropic.add(overloaded, overloaded, overloaded)

    assert await loop_once(agent_fleet, agent_session_id, "And the average?") is RunEnd.PARKED

    moved = {
        (s.from_fill, s.to_fill, s.reason) for s in await switches(agent_fleet, agent_session_id)
    }
    assert moved == {
        (SONNET, sonnet_eu, SwitchReason.POLICY),
        (HAIKU, haiku_eu, SwitchReason.POLICY),
    }
    assert agent_fleet.loop.openai.calls == [], "the fallback it no longer admits is never taken"


# A running session keeps its version, and a retired model switches at the
# next loop.


async def test_a_session_that_resolves_nothing_is_pinned_to_nothing(tmp_path: Path) -> None:
    """A tenant that keeps nothing in one region finds no fill in the first
    version, and its loop ends; the next version answers it."""
    agent_fleet = await agent_fleet_over(tmp_path)
    await agent_fleet.publish()
    current = await agent_fleet.loop.platform.retention.get_policy(agent_fleet.owner)
    kept = RetentionPolicy(
        storage_mode=StorageMode.MEMORY_ONLY, zero_retention=True, region="eu-central-1"
    )
    await agent_fleet.loop.platform.retention.write_policy(
        agent_fleet.owner, current.model_copy(update={"policy": kept})
    )
    agent_session_id = await agent_fleet.loop.start()
    assert await loop_once(agent_fleet, agent_session_id) is RunEnd.ENDED, "no fill it may run on"
    with pytest.raises(NotFound):
        await agent_fleet.matrix.matrix.get_pin(agent_fleet.owner, agent_session_id)

    second = await agent_fleet.publish(
        (
            MatrixRow(key=MatrixKey(role=MAIN), fills=(kept_in(SONNET, EU),)),
            MatrixRow(key=MatrixKey(role=SUMMARIZER), fills=(kept_in(HAIKU, EU),)),
            *SIZED,
            MatrixRow(fills=(SONNET,)),
        )
    )
    agent_fleet.loop.anthropic.add(reply(said("The total is 12.")))
    assert await loop_once(agent_fleet, agent_session_id, "And now?") is RunEnd.ENDED

    pin = await agent_fleet.matrix.matrix.get_pin(agent_fleet.owner, agent_session_id)
    assert pin.matrix_version == second.number
    assert [call.model for call in agent_fleet.loop.anthropic.calls] == [SONNET.model]


async def test_a_running_session_keeps_its_matrix_version_across_a_publish(
    tmp_path: Path,
) -> None:
    agent_fleet = await agent_fleet_over(tmp_path)
    first = await agent_fleet.publish()
    agent_session_id = await agent_fleet.loop.start()
    agent_fleet.loop.anthropic.add(reply(said("The total is 12.")))
    assert await loop_once(agent_fleet, agent_session_id) is RunEnd.ENDED

    second = await agent_fleet.publish(
        (MatrixRow(key=MatrixKey(role=MAIN), fills=(SOL,)), *CATCH_ALL[1:])
    )
    agent_fleet.loop.anthropic.add(reply(said("The average is 3.")))
    assert await loop_once(agent_fleet, agent_session_id, "And the average?") is RunEnd.ENDED

    assert agent_fleet.loop.openai.calls == [], "the session kept the version it started with"
    assert [call.model for call in agent_fleet.loop.anthropic.calls] == [SONNET.model] * 2
    assert await switches(agent_fleet, agent_session_id) == []
    pin = await agent_fleet.matrix.matrix.get_pin(agent_fleet.owner, agent_session_id)
    assert (pin.matrix_version, pin.fill_set_version) == (first.number, 1)
    fresh = await agent_fleet.loop.start()
    agent_fleet.loop.openai.add(reply(said("The total is 12."), model=SOL.model))
    assert await loop_once(agent_fleet, fresh) is RunEnd.ENDED
    assert (await agent_fleet.matrix.matrix.get_pin(agent_fleet.owner, fresh)).matrix_version == (
        second.number
    )


STANDARD = DEFAULT_TIER
"""The plan tier of a tenant no operator gave a share."""


def counted(name: str, **labels: str) -> float:
    return REGISTRY.get_sample_value(name, labels) or 0.0


async def test_a_calls_tokens_and_spend_count_under_its_sessions_pinned_version(
    tmp_path: Path,
) -> None:
    """A session's calls count under the matrix version it is pinned to, not
    the newest: a publish moves a fresh session's calls, never a running
    one's."""
    agent_fleet = await agent_fleet_over(tmp_path)
    first = await agent_fleet.publish()
    agent_session_id = await agent_fleet.loop.start()
    agent_fleet.loop.anthropic.add(reply(said("The total is 12.")))
    assert await loop_once(agent_fleet, agent_session_id) is RunEnd.ENDED
    second = await agent_fleet.publish()
    old, new = str(first.number), str(second.number)
    before = {
        label: (
            counted(
                "acme_model_tokens_total", matrix_version=label, plan_tier=STANDARD, kind="input"
            ),
            counted("acme_model_spend_micros_total", matrix_version=label, plan_tier=STANDARD),
        )
        for label in (old, new)
    }

    agent_fleet.loop.anthropic.add(reply(said("The average is 3.")))
    assert await loop_once(agent_fleet, agent_session_id, "And the average?") is RunEnd.ENDED

    tokens, spend = before[old]
    assert (
        counted("acme_model_tokens_total", matrix_version=old, plan_tier=STANDARD, kind="input")
        == tokens + 120
    )
    assert counted("acme_model_spend_micros_total", matrix_version=old, plan_tier=STANDARD) > spend
    assert (
        counted("acme_model_tokens_total", matrix_version=new, plan_tier=STANDARD, kind="input"),
        counted("acme_model_spend_micros_total", matrix_version=new, plan_tier=STANDARD),
    ) == before[new], "the running session kept its version"

    fresh = await agent_fleet.loop.start()
    agent_fleet.loop.anthropic.add(reply(said("The total is 12.")))
    assert await loop_once(agent_fleet, fresh) is RunEnd.ENDED
    tokens, spend = before[new]
    assert (
        counted("acme_model_tokens_total", matrix_version=new, plan_tier=STANDARD, kind="input")
        == tokens + 120
    )
    assert counted("acme_model_spend_micros_total", matrix_version=new, plan_tier=STANDARD) > spend


async def test_a_call_counts_under_its_tenants_plan_tier_beside_its_version(
    tmp_path: Path,
) -> None:
    """A call through a published version counts under that version and the
    plan tier its tenant's share names, never under `none`."""
    agent_fleet = await agent_fleet_over(tmp_path)
    version = str((await agent_fleet.publish()).number)
    org_id = agent_fleet.owner.org_id
    now, by = utcnow(), agent_fleet.owner.user_id
    share = FairShare(
        id=new_id(),
        created_at=now,
        updated_at=now,
        created_by=by,
        updated_by=by,
        plan_tier="pro",
    )
    assert await agent_fleet.loop.storage.get_placement_storage().create_share(org_id, share)
    labelled = {"matrix_version": version, "plan_tier": "pro"}
    tokens = counted("acme_model_tokens_total", **labelled, kind="input")
    spend = counted("acme_model_spend_micros_total", **labelled)
    unlabelled = counted(
        "acme_model_tokens_total", matrix_version="none", plan_tier="none", kind="input"
    )

    agent_session_id = await agent_fleet.loop.start()
    agent_fleet.loop.anthropic.add(reply(said("The total is 12.")))
    assert await loop_once(agent_fleet, agent_session_id) is RunEnd.ENDED

    assert counted("acme_model_tokens_total", **labelled, kind="input") == tokens + 120
    assert counted("acme_model_spend_micros_total", **labelled) > spend
    assert (
        counted("acme_model_tokens_total", matrix_version="none", plan_tier="none", kind="input")
        == unlabelled
    ), "nothing counted under none"


async def test_a_settled_calls_line_carries_its_prompt_tokens_and_no_text_of_it(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """The runner writes a line for each settled call whose fields are its
    prompt's token counts, which the prompt cache's alarm reads, and which
    holds nothing the call was told or said."""
    agent_fleet = await agent_fleet_over(tmp_path)
    await agent_fleet.publish()
    agent_session_id = await agent_fleet.loop.start()
    usage = Usage(input=40, cache_read=900, cache_write=60, output=30)
    agent_fleet.loop.anthropic.add(
        reply(said("The average is 3.")).model_copy(update={"usage": usage})
    )
    with caplog.at_level(logging.INFO, logger="acme.om.windows.impl.gate"):
        ended = await loop_once(agent_fleet, agent_session_id, "And the average?")
    assert ended is RunEnd.ENDED

    lines = [
        JsonFormatter().format(record)
        for record in caplog.records
        if record.getMessage() == "model call settled"
    ]
    fields = [json.loads(line)["model_call"] for line in lines]
    assert {"input_tokens": 40, "cache_read_tokens": 900, "cache_write_tokens": 60} in fields
    assert all(
        set(field) == {"input_tokens", "cache_read_tokens", "cache_write_tokens"}
        for field in fields
    ), "the prompt's counts, and no other field"
    for line in lines:
        assert "average" not in line, "no text the call was told or said"


async def test_a_retired_model_switches_at_the_next_loop_with_a_switched_step(
    tmp_path: Path,
) -> None:
    agent_fleet = await agent_fleet_over(tmp_path)
    await agent_fleet.publish(
        (MatrixRow(key=MatrixKey(role=MAIN), fills=(SONNET,)), *CATCH_ALL[1:])
    )
    agent_session_id = await agent_fleet.loop.start()
    overloaded = ScriptedFailure(kind=ErrorKind.OVERLOADED, retry_after=2)
    agent_fleet.loop.anthropic.add(overloaded, overloaded, overloaded)
    assert await loop_once(agent_fleet, agent_session_id) is RunEnd.PARKED, "no fallback: it waits"

    # The provider retires the model while the loop waits, and the matrix
    # names another. The loop resumes on the model it began with.
    second = await agent_fleet.publish(
        (MatrixRow(key=MatrixKey(role=MAIN), fills=(OPUS,)), *CATCH_ALL[1:])
    )
    await agent_fleet.matrix.matrix_operator.retire_model(agent_fleet.admin, ModelRef.of(SONNET))
    session = await agent_fleet.loop.managers.agent_sessions.get_agent_session(
        agent_fleet.owner, agent_session_id
    )
    assert session.park is not None and session.park.retry_at is not None
    agent_fleet.loop.clock.now = session.park.retry_at
    await agent_fleet.loop.managers.agent_sessions.wake_agent_session(
        agent_fleet.owner, agent_session_id, session.park
    )
    agent_fleet.loop.anthropic.add(reply(said("The total is 12.")))
    resumed = await agent_fleet.loop.loops.run(agent_fleet.owner, agent_session_id)
    assert resumed.outcome is LoopOutcome.SUCCEEDED
    assert await switches(agent_fleet, agent_session_id) == [], "never inside a loop"

    agent_fleet.loop.anthropic.add(reply(said("The average is 3."), model=OPUS.model))
    assert await loop_once(agent_fleet, agent_session_id, "And the average?") is RunEnd.ENDED

    (switched,) = await switches(agent_fleet, agent_session_id)
    assert (switched.from_fill, switched.to_fill) == (SONNET, OPUS)
    assert switched.reason is SwitchReason.RETIRED
    at = [step.type for step in await agent_fleet.loop.history(agent_session_id)]
    last_request = max(i for i, kind in enumerate(at) if kind is AgentStepType.MODEL_REQUEST)
    assert at.index(AgentStepType.SWITCHED) < last_request, "switched before the loop's first call"
    assert [call.model for call in agent_fleet.loop.anthropic.calls][-1] == OPUS.model
    pin = await agent_fleet.matrix.matrix.get_pin(agent_fleet.owner, agent_session_id)
    assert (pin.fill_set_version, pin.matrix_version) == (2, second.number)
    fresh = await agent_fleet.loop.start()
    await agent_fleet.loop.managers.language_models.resolve_fill_set(
        agent_fleet.owner, fresh, (MAIN, SUMMARIZER), Eligibility()
    )
    assert (
        await agent_fleet.loop.managers.language_models.get_fill_set(agent_fleet.owner, fresh)
    ).fill_for(MAIN) == OPUS


def resized(size: ModelSize, *fills: Fill) -> tuple[MatrixRow, ...]:
    """`CATCH_ALL` with its row of `size` answering `fills`."""
    return tuple(
        MatrixRow(key=row.key, fills=fills) if row.key.size is size else row for row in CATCH_ALL
    )


async def test_a_kinds_ask_is_answered_by_its_sizes_row_at_the_effort_a_fill_lists(
    tmp_path: Path,
) -> None:
    ask = ModelAsk(role=MAIN, size=ModelSize.L, effort=Effort.XHIGH)
    asking = ASSISTANT.model_copy(update={"name": "asking", "asks": (ask,)})
    agent_fleet = await agent_fleet_over(tmp_path, kinds=(ASSISTANT, DELIVERY, asking))
    sonnet = SONNET.model_copy(update={"efforts": (Effort.HIGH, Effort.XHIGH)})
    await agent_fleet.publish(resized(ModelSize.L, sonnet, SOL))
    agent_session_id = await agent_fleet.loop.start("asking")
    agent_fleet.loop.anthropic.add(reply(said("The total is 12.")))
    assert await loop_once(agent_fleet, agent_session_id) is RunEnd.ENDED

    fills = await agent_fleet.loop.managers.language_models.get_fill_set(
        agent_fleet.owner, agent_session_id
    )
    main, summarizer = fills.roles
    assert served(main) == [(SONNET.name, Effort.XHIGH), (SOL.name, SOL.effort)], (
        "the size's row, each fill at the effort asked where it lists it"
    )
    assert (main.ask, summarizer.ask) == (ask, None), "the ask kept beside its fill"
    assert summarizer.fill == HAIKU, "a role asked nothing takes its row as it is"
    assert [call.effort for call in agent_fleet.loop.anthropic.calls] == [Effort.XHIGH]

    # A switch at the start of a loop keeps the ask's size and effort.
    opus = OPUS.model_copy(update={"efforts": (Effort.HIGH, Effort.XHIGH)})
    main_row = MatrixRow(key=MatrixKey(role=MAIN), fills=(opus,))
    await agent_fleet.publish((main_row, *resized(ModelSize.L, opus)[1:]))
    await agent_fleet.matrix.matrix_operator.retire_model(agent_fleet.admin, ModelRef.of(SONNET))
    agent_fleet.loop.anthropic.add(reply(said("The average is 3."), model=OPUS.model))
    assert await loop_once(agent_fleet, agent_session_id, "And the average?") is RunEnd.ENDED
    (switched,) = await switches(agent_fleet, agent_session_id)
    assert switched.to_fill == opus.at(Effort.XHIGH)
    assert agent_fleet.loop.anthropic.calls[-1].effort is Effort.XHIGH

    # A kind that asks nothing runs each fill at its own effort.
    plain = await agent_fleet.loop.start()
    agent_fleet.loop.anthropic.add(reply(said("The total is 12."), model=OPUS.model))
    assert await loop_once(agent_fleet, plain) is RunEnd.ENDED
    assert agent_fleet.loop.anthropic.calls[-1].effort is OPUS.effort


LOOKUPS = Toolset(
    name="lookups", version=1, summary="Look a record up, and note it.", tools=("lookup", "note")
)

TRIAGE = AgentKind(
    name="triage",
    version=1,
    toolsets=(LOOKUPS, kinds.TOOL_OUTPUTS_TOOLSET),
    asks=(ModelAsk(role=MAIN, size=ModelSize.L),),
    done_rule=DoneRule.ANSWER,
    authority=AuthorityMode.STEADY,
)
"""A product's kind declared as data: a toolset of the product's and one of
the platform's, and how much model its own turns need, never a model."""


async def test_a_products_kind_takes_the_row_of_the_size_it_asks_until_a_row_names_it(
    tmp_path: Path,
) -> None:
    """A product adds a kind built from toolsets that asks L of its main
    role. With no row that names it, the matrix answers its ask with the L
    row, ahead of the main role's row: no operator edits the matrix for it.
    Once the operator publishes a row for the kind's main role, that row
    answers its next session, beside L rows narrowed by the role and by the
    plan tier; the first keeps its version."""
    ProductKinds(agents=(TRIAGE,), toolsets=(LOOKUPS,))
    agent_fleet = await agent_fleet_over(tmp_path, kinds=(ASSISTANT, DELIVERY, TRIAGE))
    await agent_fleet.publish(resized(ModelSize.L, OPUS, SOL))
    first = await agent_fleet.loop.start(TRIAGE.name)
    agent_fleet.loop.anthropic.add(reply(said("Two of them."), model=OPUS.model))
    assert await loop_once(agent_fleet, first) is RunEnd.ENDED
    assert agent_fleet.loop.anthropic.calls[-1].model == OPUS.model, "the L row"
    plain = await agent_fleet.loop.start()
    agent_fleet.loop.anthropic.add(reply(said("The total is 12.")))
    assert await loop_once(agent_fleet, plain) is RunEnd.ENDED
    assert agent_fleet.loop.anthropic.calls[-1].model == SONNET.model, "the main role's row"

    own = MatrixRow(key=MatrixKey(role=MAIN, kind=TRIAGE.name), fills=(HAIKU,))
    narrowed = (
        MatrixRow(key=MatrixKey(size=ModelSize.L, role=MAIN), fills=(OPUS,)),
        MatrixRow(key=MatrixKey(size=ModelSize.L, plan_tier=DEFAULT_TIER), fills=(SOL,)),
    )
    await agent_fleet.publish((*resized(ModelSize.L, OPUS, SOL), *narrowed, own))
    second = await agent_fleet.loop.start(TRIAGE.name)
    agent_fleet.loop.anthropic.add(reply(said("Three of them."), model=HAIKU.model))
    assert await loop_once(agent_fleet, second) is RunEnd.ENDED
    assert agent_fleet.loop.anthropic.calls[-1].model == HAIKU.model, "its own row"
    kept = await agent_fleet.loop.managers.language_models.get_fill_set(agent_fleet.owner, first)
    assert kept.fill_for(MAIN) == OPUS, "a running session keeps its version"


async def test_a_version_without_a_row_for_a_size_a_shipped_kind_asks_is_refused(
    tmp_path: Path,
) -> None:
    """Every shipped kind asks L or XL of its own turns and S of its
    compaction, so a version names a row for each: one that names no row
    for S is not published, though its role rows and its catch-all row
    would answer."""
    assert {(ask.role, ask.size) for kind in SHIPPED for ask in kind.asks} == {
        (MAIN, ModelSize.L),
        (MAIN, ModelSize.XL),
        (SUMMARIZER, ModelSize.S),
    }
    agent_fleet = await agent_fleet_over(tmp_path)
    rows = tuple(row for row in CATCH_ALL if row.key.size is not ModelSize.S)

    with pytest.raises(ValidationFailed, match="no row names the model size s, which a kind"):
        await agent_fleet.publish(rows)

    with pytest.raises(NotFound):
        await agent_fleet.matrix.matrix_operator.get_version(agent_fleet.admin, None)
    assert (await agent_fleet.publish()).status is MatrixStatus.PUBLISHED


def served(role: RoleFill) -> list[tuple[str, Effort | None]]:
    """Each fill of a role, its fallbacks after it: the model and its effort."""
    return [(f.name, f.effort) for f in (role.fill, *role.fallbacks)]


async def test_a_version_naming_a_retired_model_is_never_published(tmp_path: Path) -> None:
    agent_fleet = await agent_fleet_over(tmp_path)
    await agent_fleet.matrix.matrix_operator.retire_model(agent_fleet.admin, ModelRef.of(SOL))
    again = await agent_fleet.matrix.matrix_operator.retire_model(
        agent_fleet.admin, ModelRef.of(SOL)
    )
    assert again.model == SOL.model
    with pytest.raises(ValidationFailed, match=r"gpt-6\.1-sol is retired"):
        await agent_fleet.publish()


# A tenant on its own keys calls on them, and on nothing else.


async def own_keys(tmp_path: Path, *providers: ProviderName) -> tuple[AgentFleet, dict[str, UUID]]:
    agent_fleet = await agent_fleet_over(tmp_path, funding=FundingMode.OWN_KEY)
    saved = {}
    for provider in providers:
        value = f"sk-{provider.value}"
        key = await agent_fleet.trust.trust.save_provider_key(agent_fleet.owner, provider, value)
        saved[value] = key.id
    return agent_fleet, saved


async def test_an_own_key_tenants_calls_go_out_on_its_key_reference(tmp_path: Path) -> None:
    agent_fleet, saved = await own_keys(tmp_path, ProviderName.ANTHROPIC)
    await agent_fleet.publish()
    agent_session_id = await agent_fleet.loop.start()
    agent_fleet.on_key("sk-anthropic", ProviderName.ANTHROPIC).add(reply(said("The total is 12.")))

    assert await loop_once(agent_fleet, agent_session_id) is RunEnd.ENDED

    fills = await agent_fleet.loop.managers.language_models.get_fill_set(
        agent_fleet.owner, agent_session_id
    )
    assert fills.roles[0].fallbacks == (), "no fallback on a provider it holds no key for"
    assert len(agent_fleet.on_key("sk-anthropic", ProviderName.ANTHROPIC).calls) == 1
    assert agent_fleet.loop.anthropic.calls == [] and agent_fleet.loop.openai.calls == [], (
        "never the platform's"
    )
    (hold,) = await agent_fleet.money.ledger.read_entries(
        agent_fleet.owner.org_id, kind=EntryKind.HOLD, limit=10
    )
    assert isinstance(hold, FundedHold)
    assert hold.funding.mode is FundingMode.OWN_KEY
    assert hold.funding.credential == str(saved["sk-anthropic"])


async def test_billing_holds_an_own_key_call_only_when_it_carries_the_tenants_key(
    tmp_path: Path,
) -> None:
    agent_fleet, saved = await own_keys(tmp_path, ProviderName.ANTHROPIC)
    await agent_fleet.publish()
    agent_session_id = await agent_fleet.loop.start()
    call = ModelCall(model=SONNET.model, messages=(), max_output_tokens=4_000)
    payer = Principal(kind=PrincipalKind.PERSON, id=agent_fleet.owner.user_id)
    with pytest.raises(SpenderUnknown, match="does not carry the tenant's own key"):
        await agent_fleet.money.calls.authorize(
            agent_fleet.owner, agent_session_id, payer, MAIN, SONNET, call, credential="platform"
        )
    assert await agent_fleet.money.ledger.read_entries(agent_fleet.owner.org_id, limit=10) == []
    held = await agent_fleet.money.calls.authorize(
        agent_fleet.owner,
        agent_session_id,
        payer,
        MAIN,
        SONNET,
        call,
        credential=str(saved["sk-anthropic"]),
    )
    assert (await agent_fleet.money.gate.read_hold(agent_fleet.owner, held)).funding.mode is (
        FundingMode.OWN_KEY
    )

    platform, _ = await platform_tenant(agent_fleet)
    other = await agent_fleet.loop.managers.agents.start_agent_session(platform, a_start())
    with pytest.raises(SpenderUnknown, match="carries a tenant's key"):
        await agent_fleet.money.calls.authorize(
            platform, other.id, payer, MAIN, SONNET, call, credential=str(saved["sk-anthropic"])
        )


async def platform_tenant(agent_fleet: AgentFleet) -> tuple[TenantContext, UUID]:
    """A second tenant, on the platform's key, with a session of its own."""
    other = context(Role.OWNER, make_org())
    await agent_fleet.money.agent_billing.open_spend_account(
        other, SpendAccountRequest(funding=FundingMode.PLATFORM, unit_plan_id="starter", zone="UTC")
    )
    session = await agent_fleet.loop.managers.agents.start_agent_session(other, a_start())
    return other, session.id


async def test_a_session_needing_a_key_its_tenant_lacks_parks_and_spends_nothing(
    tmp_path: Path,
) -> None:
    agent_fleet, _ = await own_keys(tmp_path)
    await agent_fleet.publish()
    agent_session_id = await agent_fleet.loop.start()

    assert await loop_once(agent_fleet, agent_session_id) is RunEnd.PARKED

    session = await agent_fleet.loop.managers.agent_sessions.get_agent_session(
        agent_fleet.owner, agent_session_id
    )
    assert session.park is not None and session.park.reason is ParkReason.PROVIDER
    assert session.park.unlock == "anthropic:key" and session.park.retry_at is None
    assert agent_fleet.loop.anthropic.calls == [] and agent_fleet.loop.openai.calls == []
    assert await agent_fleet.money.ledger.read_entries(agent_fleet.owner.org_id, limit=10) == []


async def test_a_refused_key_parks_only_the_sessions_that_need_it(tmp_path: Path) -> None:
    batch: set[UUID] = set()
    agent_fleet = await agent_fleet_over(
        tmp_path,
        funding=FundingMode.OWN_KEY,
        workload=lambda session: "batch" if session.id in batch else "standard",
    )
    a = await agent_fleet.trust.trust.save_provider_key(
        agent_fleet.owner, ProviderName.ANTHROPIC, "sk-a"
    )
    await agent_fleet.trust.trust.save_provider_key(agent_fleet.owner, ProviderName.OPENAI, "sk-o")
    await agent_fleet.publish(
        (
            MatrixRow(key=MatrixKey(role=MAIN, workload="batch"), fills=(SOL,)),
            MatrixRow(key=MatrixKey(role=MAIN), fills=(SONNET,)),
            *CATCH_ALL[1:],
        )
    )
    first = await agent_fleet.loop.start()
    second = await agent_fleet.loop.start()
    on_openai = await agent_fleet.loop.start()
    batch.add(on_openai)
    agent_fleet.on_key("sk-a", ProviderName.ANTHROPIC).add(
        ScriptedFailure(kind=ErrorKind.CREDENTIAL, status=401)
    )
    agent_fleet.on_key("sk-o", ProviderName.OPENAI).add(
        reply(said("The total is 12."), model=SOL.model)
    )
    platform, theirs = await platform_tenant(agent_fleet)
    agent_fleet.loop.anthropic.add(reply(said("The total is 12.")))

    assert await loop_once(agent_fleet, first) is RunEnd.PARKED
    assert await loop_once(agent_fleet, second) is RunEnd.PARKED
    assert await loop_once(agent_fleet, on_openai) is RunEnd.ENDED
    await agent_fleet.loop.say(theirs, "What is the total?", platform)
    assert (await agent_fleet.loop.loops.run(platform, theirs)).end is RunEnd.ENDED

    parks = [
        (
            await agent_fleet.loop.managers.agent_sessions.get_agent_session(agent_fleet.owner, s)
        ).park
        for s in (first, second)
    ]
    assert [p.unlock if p else None for p in parks] == ["anthropic:credential", "anthropic:key"]
    assert len(agent_fleet.on_key("sk-a", ProviderName.ANTHROPIC).calls) == 1, (
        "the second parked before it called"
    )
    keys = {k.id: k for k in await agent_fleet.trust.trust.get_provider_keys(agent_fleet.owner, 10)}
    assert keys[a.id].status is KeyStatus.REFUSED
    secrets = agent_fleet.trust_infra.get_secrets()
    assert await secrets.has(agent_fleet.owner.org_id, key_secret_name(a.id)), "its value is kept"
    assert len(agent_fleet.loop.anthropic.calls) == 1, (
        "the other tenant's call ran on the platform's"
    )


async def test_a_key_saved_wakes_the_sessions_that_wait_for_one_and_each_names_who_saves_it(
    tmp_path: Path,
) -> None:
    """The provider refuses the org's key at one session's call, which parks
    and tries again by itself; the next session finds no live key, and waits
    with no clock. Each is told by its cause that an admin of the org acts,
    never as the provider's pace. A key saved wakes both, before either
    clock, and their next calls go out on it."""
    agent_fleet = await agent_fleet_over(tmp_path, funding=FundingMode.OWN_KEY)
    await agent_fleet.trust.trust.save_provider_key(
        agent_fleet.owner, ProviderName.ANTHROPIC, "sk-a"
    )
    await agent_fleet.publish()
    refused, keyless = await agent_fleet.loop.start(), await agent_fleet.loop.start()
    agent_fleet.on_key("sk-a", ProviderName.ANTHROPIC).add(
        ScriptedFailure(kind=ErrorKind.CREDENTIAL, status=401)
    )
    assert await loop_once(agent_fleet, refused) is RunEnd.PARKED
    assert await loop_once(agent_fleet, keyless) is RunEnd.PARKED
    sessions = agent_fleet.loop.managers.agent_sessions
    parks = [
        (await sessions.get_agent_session(agent_fleet.owner, s)).park for s in (refused, keyless)
    ]
    assert all(park is not None for park in parks)
    waiting, missing = (park for park in parks if park is not None)
    assert (waiting.unlock, missing.unlock) == ("anthropic:credential", "anthropic:key")
    assert waiting.retry_at is not None and missing.retry_at is None
    for park, does in ((waiting, "replaces it"), (missing, "saves one")):
        told = notice_of(park)
        assert told.limit is LimitKind.PERSON, "a key is not the provider's pace"
        assert f"an admin of the org {does}" in told.text
    assert "tries again on its own" in notice_of(waiting).text
    assert "waits until then" in notice_of(missing).text

    await agent_fleet.trust.trust.save_provider_key(
        agent_fleet.owner, ProviderName.ANTHROPIC, "sk-b"
    )

    for agent_session_id in (refused, keyless):
        session = await sessions.get_agent_session(agent_fleet.owner, agent_session_id)
        assert (session.status, session.park) == (AgentSessionStatus.PENDING, None)
    on_b = agent_fleet.on_key("sk-b", ProviderName.ANTHROPIC)
    on_b.add(reply(said("The total is 12.")), reply(said("The total is 12.")))
    for agent_session_id in (refused, keyless):
        resumed = await agent_fleet.loop.loops.run(agent_fleet.owner, agent_session_id)
        assert (resumed.end, resumed.outcome) == (RunEnd.ENDED, LoopOutcome.SUCCEEDED), resumed
    assert len(on_b.calls) == 2


async def test_a_permission_the_key_lacks_parks_only_the_session_that_met_it(
    tmp_path: Path,
) -> None:
    """A 403 is the call's: a permission, a region, a model the key cannot
    reach. The key stays live, and its other sessions run on it."""
    agent_fleet, saved = await own_keys(tmp_path, ProviderName.ANTHROPIC)
    await agent_fleet.publish()
    met, other = await agent_fleet.loop.start(), await agent_fleet.loop.start()
    client = agent_fleet.on_key("sk-anthropic", ProviderName.ANTHROPIC)
    client.add(
        ScriptedFailure(kind=ErrorKind.CREDENTIAL, status=403, message="permission_error"),
        reply(said("The total is 12.")),
    )

    assert await loop_once(agent_fleet, met) is RunEnd.PARKED
    assert await loop_once(agent_fleet, other) is RunEnd.ENDED

    session = await agent_fleet.loop.managers.agent_sessions.get_agent_session(
        agent_fleet.owner, met
    )
    assert session.park is not None and session.park.unlock == "anthropic:permission"
    (key,) = await agent_fleet.trust.trust.get_provider_keys(agent_fleet.owner, 10)
    assert key.id == saved["sk-anthropic"] and key.status is KeyStatus.LIVE
    secrets = agent_fleet.trust_infra.get_secrets()
    assert await secrets.has(agent_fleet.owner.org_id, key_secret_name(key.id))
    assert len(client.calls) == 2, "the other session called on the same key"


class RotatingClient(ModelProviderScriptedImpl):
    """A tenant's client whose summarizer call sees the key rotated before it
    fails: what a rotation between a call and its failure looks like."""

    def __init__(self, provider: ProviderName, rotate: Callable[[], Awaitable[object]]) -> None:
        super().__init__(provider)
        self._rotate = rotate

    async def stream(
        self, call: ModelCall, *, credential: SecretStr | None = None
    ) -> AsyncIterator[StreamPart]:
        if call.model == HAIKU.model:
            await self._rotate()
        async for part in super().stream(call, credential=credential):
            yield part


async def test_a_compactions_failure_refuses_the_key_its_call_carried_and_no_other(
    tmp_path: Path,
) -> None:
    agent_fleet, _ = await own_keys(tmp_path)
    trust = agent_fleet.trust.trust

    async def rotate() -> object:
        return await trust.save_provider_key(agent_fleet.owner, ProviderName.ANTHROPIC, "sk-second")

    first = await trust.save_provider_key(agent_fleet.owner, ProviderName.ANTHROPIC, "sk-first")
    client = RotatingClient(ProviderName.ANTHROPIC, rotate)
    agent_fleet.keyed["sk-first"] = client
    await agent_fleet.publish()
    agent_session_id = await agent_fleet.loop.start()
    client.add(reply(said("The total is 12.")), reply(said("The average is 3.")))
    assert await loop_once(agent_fleet, agent_session_id) is RunEnd.ENDED
    assert await loop_once(agent_fleet, agent_session_id, "And the average?") is RunEnd.ENDED
    client.add(ScriptedFailure(kind=ErrorKind.CREDENTIAL, status=401))
    compact = History(agent_session_id).control(ControlCommand.COMPACT)
    await agent_fleet.loop.managers.agent_steps.append_inputs(
        agent_fleet.owner, agent_session_id, [compact]
    )

    assert await loop_once(agent_fleet, agent_session_id, "And the median?") is RunEnd.PARKED

    assert [call.model for call in client.calls][-1] == HAIKU.model, "the summarizer's call"
    keys = {k.id: k for k in await trust.get_provider_keys(agent_fleet.owner, 10)}
    assert keys[first.id].status is KeyStatus.ROTATED
    (live,) = [k for k in keys.values() if k.id != first.id]
    assert live.status is KeyStatus.LIVE, "the key saved after the call stays valid"


async def test_an_own_key_tenants_outage_signal_is_its_own(tmp_path: Path) -> None:
    agent_fleet, saved = await own_keys(tmp_path, ProviderName.ANTHROPIC)
    await agent_fleet.publish()
    first = await agent_fleet.loop.start()
    overloaded = ScriptedFailure(kind=ErrorKind.OVERLOADED, retry_after=2)
    agent_fleet.on_key("sk-anthropic", ProviderName.ANTHROPIC).add(
        overloaded, overloaded, overloaded
    )
    platform, theirs = await platform_tenant(agent_fleet)
    agent_fleet.loop.anthropic.add(reply(said("The total is 12.")))

    assert await loop_once(agent_fleet, first) is RunEnd.PARKED
    second = await agent_fleet.loop.start()
    assert await loop_once(agent_fleet, second) is RunEnd.PARKED
    await agent_fleet.loop.say(theirs, "What is the total?", platform)
    assert (await agent_fleet.loop.loops.run(platform, theirs)).end is RunEnd.ENDED

    outages = agent_fleet.loop.outages
    key = str(saved["sk-anthropic"])
    assert await outages.current(agent_fleet.owner.org_id, "anthropic", key) is not None
    assert await outages.current(SYSTEM_SCOPE, "anthropic", "platform") is None
    assert len(agent_fleet.on_key("sk-anthropic", ProviderName.ANTHROPIC).calls) == 3, (
        "the second parked on the signal"
    )
    assert len(agent_fleet.loop.anthropic.calls) == 1


# A tenant chooses only among qualified fills, on its own keys.


async def test_a_tenant_on_its_own_keys_chooses_only_among_qualified_fills_it_holds_keys_for(
    tmp_path: Path,
) -> None:
    agent_fleet, _ = await own_keys(tmp_path, ProviderName.ANTHROPIC)
    choose = agent_fleet.matrix.matrix.choose_fill
    await agent_fleet.publish(
        (
            MatrixRow(key=MatrixKey(role=MAIN, plan_tier="pro"), fills=(OPUS,)),
            *CATCH_ALL,
        )
    )
    # What it may choose from is what choose takes: the qualified fills of
    # each role, its rows' order, from the one provider it holds a key for.
    # A size's row serves every role, as the row that matches everything
    # does.
    assert await agent_fleet.matrix.matrix.get_options(agent_fleet.owner) == (
        FillOptions(role=MAIN, fills=(OPUS, SONNET, HAIKU)),
        FillOptions(role=SUMMARIZER, fills=(HAIKU, SONNET)),
    )
    with pytest.raises(ValidationFailed, match="no live openai key"):
        await choose(agent_fleet.owner, MAIN, SOL)
    with pytest.raises(ValidationFailed, match="qualified"):
        await choose(agent_fleet.owner, SUMMARIZER, OPUS)
    chosen = await choose(agent_fleet.owner, MAIN, OPUS)
    assert await agent_fleet.matrix.matrix.get_choices(agent_fleet.owner) == (chosen,)

    agent_session_id = await agent_fleet.loop.start()
    agent_fleet.on_key("sk-anthropic", ProviderName.ANTHROPIC).add(
        reply(said("The total is 12."), model=OPUS.model)
    )
    assert await loop_once(agent_fleet, agent_session_id) is RunEnd.ENDED
    fills = await agent_fleet.loop.managers.language_models.get_fill_set(
        agent_fleet.owner, agent_session_id
    )
    assert (fills.roles[0].fill, fills.roles[0].fallbacks) == (OPUS, (SONNET,))

    platform, _ = await platform_tenant(agent_fleet)
    with pytest.raises(ValidationFailed, match="own keys"):
        await choose(platform, MAIN, OPUS)
    assert await agent_fleet.matrix.matrix.get_options(platform) == ()
    assert await agent_fleet.matrix.matrix.drop_choice(agent_fleet.owner, MAIN)
    assert await agent_fleet.matrix.matrix.get_choices(agent_fleet.owner) == ()


async def test_a_purged_tenants_pins_and_choices_go_with_its_fill_sets(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    agent_fleet, _ = await own_keys(tmp_path, ProviderName.ANTHROPIC)
    await agent_fleet.publish()
    await agent_fleet.matrix.matrix.choose_fill(agent_fleet.owner, MAIN, SONNET)
    agent_session_id = await agent_fleet.loop.start()
    agent_fleet.on_key("sk-anthropic", ProviderName.ANTHROPIC).add(reply(said("The total is 12.")))
    assert await loop_once(agent_fleet, agent_session_id) is RunEnd.ENDED
    models = agent_fleet.loop.managers.language_models
    assert await models.purge_tenant(agent_fleet.owner) == 0, "a living tenant keeps everything"

    async def expired(ctx: object) -> bool:
        return True

    monkeypatch.setattr(agent_fleet.loop.managers.tenancy, "tenant_expired", expired)
    assert await models.purge_tenant(agent_fleet.owner) == 3, "a pin, a choice, and a fill set"
    assert await models.purge_tenant(agent_fleet.owner) == 0
    with pytest.raises(NotFound):
        await agent_fleet.matrix.matrix.get_pin(agent_fleet.owner, agent_session_id)
    assert await agent_fleet.matrix.matrix.get_choices(agent_fleet.owner) == ()
