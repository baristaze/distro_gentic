"""The `validation_sessions` toolset's tools, over memory: a lead whose
software engineer delivered a commit starts a validation session at it, and
reads its verdict once the platform's worker has run it, waiting for the
worker in its read. Its check runs on the pin of the session that delivered
the commit. It validates nothing its own change did not carry: a
commit another session delivered, another tenant's delivery, a base, or a
check its policy does not declare is refused, and nothing is written."""

import asyncio
import json
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from uuid import UUID

from acme.integrations.model_providers.calls import ModelCall, ModelReply
from acme.om.agent_steps.types.content import TextBlock, ToolResultBlock
from acme.om.agent_steps.types.header import ToolFailure
from acme.om.agents.types.kind import NO_AGENT_WORKSPACE, AgentKind, DoneRule, TreeLimits
from acme.om.agents.types.request import Spawn
from acme.om.attribution.types.authority import AuthorityMode
from acme.om.base import new_id
from acme.om.context import AppContext, AppType, RequestContext
from acme.om.evidence.impl.ports import WorkProductMemoryImpl
from acme.om.evidence.rules import policy_key
from acme.om.evidence.types.record import RunPurpose
from acme.om.evidence.types.validation import WorkProduct
from acme.om.platform_agents import kinds
from acme.om.platform_agents.kinds import ValidationWorkKind
from acme.om.platform_agents.types.validation import ValidationStatus
from acme.om.tools.types.tool import ToolClass
from acme.om.work.storage.impl.memory import WorkStorageMemoryImpl

from contracts.agent_project_storage import in_agent_project, make_binding
from contracts.evidence import ScriptedExecutor
from contracts.evidence_storage import make_policy
from contracts.loops import reply, said
from contracts.platform_agents import Later, Platform, calls, platform_over

HEAD = "c" * 40
"""The head the lead's software engineer delivered."""
BASE = "b" * 40
"""Where its work started, which its baseline ran at."""
ELSEWHERE = "e" * 40
"""The head another session of the tenant delivered, outside the lead's tree."""
CROSSING = "f" * 40
"""The head a session of another tenant delivered."""

WORKER = AppContext(type=AppType.WORKER, version="worker@test")
APP = AppContext(type=AppType.PORTAL, version="portal@test")

LEAD = AgentKind(
    name="validating_lead",
    version=1,
    tools=(kinds.SUBMIT_RESULT,),
    toolsets=(kinds.SUB_AGENTS_TOOLSET, kinds.VALIDATION_SESSIONS_TOOLSET),
    done_rule=DoneRule.ANSWER,
    authority=AuthorityMode.STEADY,
    policy=kinds.allowing(ToolClass.READ, ToolClass.SPAWN, ToolClass.EXECUTE),
    tree=TreeLimits(height=2, count=1),
    isolation=NO_AGENT_WORKSPACE,
)
"""A product's lead: it starts a software engineer on a change, which it can
grant its result tool, and validates what the engineer delivered."""


@dataclass
class Lead:
    platform: Platform
    executor: ScriptedExecutor
    work: WorkProductMemoryImpl
    agent_session_id: UUID
    agent_project_id: UUID
    engineer_id: UUID


async def delivered(platform: Platform, work: WorkProductMemoryImpl, at: UUID, head: str) -> None:
    """The session's change, its head validated by the platform as its
    software engineer's `validate` asks: a baseline at the base, then the
    change at `head`."""
    product = WorkProduct(agent_project="reports", base=BASE, head=head, changed=("src/report.py",))
    work.deliver(platform.owner.org_id, at, product)
    for purpose in (RunPurpose.BASELINE, RunPurpose.VALIDATION):
        await platform.managers.evidence.validate(platform.owner, at, purpose)


async def a_lead_whose_engineer_delivered(tmp_path: Path) -> Lead:
    """A lead in an agent project whose policy declares the unit check, and
    the software engineer it started, which delivered `HEAD`."""
    executor = ScriptedExecutor(capabilities=frozenset())
    work = WorkProductMemoryImpl()
    platform = platform_over(tmp_path, kinds=(LEAD,), executor=executor, work_product=work)
    # The worker runs a check on its starter's live context: a member.
    platform.owner, _ = await platform.managers.tenancy.bootstrap(
        RequestContext(request_id=new_id(), app=APP), "Ajax", "ajax", "ann@ajax.test", "Ann"
    )
    lead_id = await platform.start(LEAD.name)
    agent_project_id = await in_agent_project(
        platform.storage.get_agent_project_storage(), platform.owner.org_id, lead_id
    )
    await platform.managers.evidence.write_policy(
        platform.owner, make_policy(policy_key(agent_project_id))
    )
    asked = Spawn(
        id=new_id(),
        kind=kinds.SOFTWARE_ENGINEER,
        title="the total",
        objective="Fix the report's total.",
    )
    engineer = await platform.managers.agents.spawn(platform.owner, lead_id, asked)
    await delivered(platform, work, engineer.id, HEAD)
    return Lead(platform, executor, work, lead_id, agent_project_id, engineer.id)


def reading(use_id: str) -> Later:
    """The lead's turn that reads the validation session its start answered."""

    def turn(call: ModelCall) -> ModelReply:
        started = ""
        for message in call.messages:
            for block in message.blocks:
                if isinstance(block, ToolResultBlock):
                    for part in block.parts:
                        if isinstance(part, TextBlock) and '"check"' in part.text:
                            started = json.loads(part.text)["id"]
        return reply(calls(kinds.READ_VALIDATION_SESSION, use_id, id=started))

    return turn


async def the_worker_runs(platform: Platform) -> None:
    """The platform's worker: it claims the `VALIDATION` item once one is on
    its lane, and runs it."""
    for _ in range(5000):
        claimed = await platform.managers.work.claim(
            RequestContext(request_id=new_id(), app=WORKER),
            "default",
            (ValidationWorkKind.VALIDATION,),
            "maintenance-1",
            timedelta(seconds=30),
        )
        if claimed is not None:
            ctx, item = claimed
            await platform.managers.platform_agents.run_validation(ctx, item.target_id)
            await platform.managers.work.complete(ctx, item)
            return
        await asyncio.sleep(0.001)
    raise AssertionError("no validation session was started")


def validations_queued(platform: Platform) -> list[UUID]:
    work = platform.storage.get_work_storage()
    assert isinstance(work, WorkStorageMemoryImpl)
    items = [item for _, item in work._items.values()]  # pyright: ignore[reportPrivateUsage]
    return [item.target_id for item in items if item.kind == ValidationWorkKind.VALIDATION]


async def test_a_lead_validates_the_commit_its_engineer_delivered_and_reads_the_verdict(
    tmp_path: Path,
) -> None:
    lead = await a_lead_whose_engineer_delivered(tmp_path)
    platform = lead.platform
    before = len(lead.executor.requests)
    await platform.say(lead.agent_session_id, "Validate the change the engineer delivered.")
    platform.anthropic.add(
        reply(calls(kinds.START_VALIDATION_SESSION, "use_start", commit=HEAD, check="unit")),
        reading("use_read"),
        reply(said("The unit check passed at the engineer's head.")),
    )

    # The platform's worker runs the check beside the lead, whose read waits
    # for it.
    await asyncio.gather(
        platform.managers.loop.run(platform.owner, lead.agent_session_id),
        the_worker_runs(platform),
    )

    failure, text = await platform.answer(lead.agent_session_id, "use_start")
    assert failure is None, text
    started = json.loads(text)
    assert (started["check"], started["commit"], started["status"]) == ("unit", HEAD, "queued")
    assert started["base"] == BASE, "the base the engineer's validation read, never the model's"
    failure, text = await platform.answer(lead.agent_session_id, "use_read")
    assert failure is None, text
    read = json.loads(text)
    assert (read["id"], read["status"], read["passed"]) == (started["id"], "finished", True)
    # The same session a member's start makes, run on a fresh executor at the
    # delivered commit with its checks from the base.
    session = await platform.managers.platform_agents.get_validation(
        platform.owner, UUID(started["id"])
    )
    assert (session.agent_project_id, session.check_name) == (lead.agent_project_id, "unit")
    assert (session.status, session.run_id) == (ValidationStatus.FINISHED, UUID(read["run"]))
    (asked,) = lead.executor.requests[before:]
    assert (asked.agent_session_id, asked.version, asked.source) == (session.id, HEAD, BASE)
    # Its check runs on the pin of the session that delivered the commit: the
    # engineer's base, on the engineer's side of the wall.
    assert session.work_of == asked.work_of == lead.engineer_id
    assert validations_queued(platform) == [session.id]


async def test_a_lead_validates_nothing_its_own_change_did_not_deliver(tmp_path: Path) -> None:
    lead = await a_lead_whose_engineer_delivered(tmp_path)
    platform = lead.platform
    # Another session of the tenant, in the same agent project but outside
    # the lead's tree, delivered its own head.
    elsewhere = await platform.start(kinds.SOFTWARE_ENGINEER)
    await platform.storage.get_agent_project_storage().bind_session(
        platform.owner.org_id, make_binding(elsewhere, lead.agent_project_id)
    )
    await delivered(platform, lead.work, elsewhere, ELSEWHERE)
    # A session of another tenant delivered a head in that tenant's agent
    # project.
    other = platform_over(
        tmp_path / "other", storage=platform.storage, executor=lead.executor, work_product=lead.work
    )
    crossing = await other.start(kinds.SOFTWARE_ENGINEER)
    theirs = await in_agent_project(
        other.storage.get_agent_project_storage(), other.owner.org_id, crossing
    )
    await other.managers.evidence.write_policy(other.owner, make_policy(policy_key(theirs)))
    await delivered(other, lead.work, crossing, CROSSING)
    before = len(lead.executor.requests)
    await platform.say(lead.agent_session_id, "Validate what was delivered.")
    start = kinds.START_VALIDATION_SESSION
    platform.anthropic.add(
        reply(
            calls(start, "use_elsewhere", commit=ELSEWHERE, check="unit"),
            calls(start, "use_crossing", commit=CROSSING, check="unit"),
            calls(start, "use_base", commit=BASE, check="unit"),
            calls(start, "use_undeclared", commit=HEAD, check="lint"),
            calls(start, "use_named", commit=HEAD, check="unit", agent_project_id=str(theirs)),
            calls(start, "use_short", commit=HEAD[:12], check="unit"),
        ),
        reply(said("None of that is mine to validate.")),
    )

    await platform.managers.loop.run(platform.owner, lead.agent_session_id)

    for refused, why in (
        ("use_elsewhere", f"{ELSEWHERE} is no commit your change delivered"),
        ("use_crossing", f"{CROSSING} is no commit your change delivered"),
        ("use_base", f"{BASE} is no commit your change delivered"),
        ("use_undeclared", "declares no check lint"),
    ):
        failure, text = await platform.answer(lead.agent_session_id, refused)
        assert failure is ToolFailure.PERMANENT and why in text, (refused, text)
    # The model names no agent project, and a commit only by its full id.
    for malformed in ("use_named", "use_short"):
        failure, _ = await platform.answer(lead.agent_session_id, malformed)
        assert failure is ToolFailure.INVALID_INPUT, malformed
    assert validations_queued(platform) == [], "no session and no work was written"
    assert lead.executor.requests[before:] == [], "and no check ran"
