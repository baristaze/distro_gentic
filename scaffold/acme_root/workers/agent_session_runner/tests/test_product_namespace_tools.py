"""A product's tool reaches the managers of a namespace the product
declares, as it reaches the platform's: the runner's root builds them once,
over the same storage and the platform's managers, and the tool reads them
when it is called. A call keeps and reads the rows of its session's tenant
alone. The roots are memory and the local infra, and the model is
scripted."""

import asyncio
from pathlib import Path
from uuid import UUID

import pytest
from runner_support import answers, calls

from acme.infra.impl.local import InfraLocalImpl
from acme.integrations.identity.absent import IdentityProviderAbsentImpl
from acme.integrations.impl.configured import IntegrationsOverImpl
from acme.integrations.model_providers.registry import scripted_model_providers
from acme.integrations.model_providers.types import ProviderName
from acme.om import product_namespaces
from acme.om.agent_sessions.types.agent_session import AgentSessionStatus
from acme.om.agent_steps.rules import message_step
from acme.om.agents.types.request import Start
from acme.om.base import new_id, utcnow
from acme.om.context import AppContext, AppType, RequestContext, TenantContext
from acme.om.platform_root import PlatformPorts
from acme.om.storage.impl.memory import StorageMemoryImpl
from acme.services.api.seed import seed_platform
from acme.workers.agent_session_runner.container import RunnerContainer
from acme.workers.agent_session_runner.main import build_runner
from acme.workers.agent_session_runner.settings import AgentSessionRunnerSettings

from contracts import product_namespace
from contracts.product_namespace import (
    CLERK,
    NAMESPACE,
    NAMESPACES,
    KeepParcelImpl,
    Kept,
    Parcels,
    parcels_product,
)

APP = AppContext(type=AppType.PORTAL, version="portal@test")


@pytest.fixture(autouse=True)
def declared(monkeypatch: pytest.MonkeyPatch) -> None:
    """The product's declaration beside its kinds holds `parcels`."""
    monkeypatch.setattr(product_namespaces, "PRODUCT_NAMESPACES", NAMESPACES)


def runner_over(tmp_path: Path, called: list[tuple[Parcels, Kept]]) -> RunnerContainer:
    """The runner's container over memory, with the product's kinds: its
    clerk and the tool that keeps a parcel."""
    return RunnerContainer.over(
        AgentSessionRunnerSettings.model_validate(
            {"_env_file": None, "environment": "test", "runner_id": "runner-test"}
        ),
        StorageMemoryImpl(),
        InfraLocalImpl(tmp_path),
        IntegrationsOverImpl(
            IdentityProviderAbsentImpl(), IdentityProviderAbsentImpl(), scripted_model_providers()
        ),
        ports=PlatformPorts(kinds=parcels_product(called)),
    )


async def settled(container: RunnerContainer, ctx: TenantContext, agent_session_id: UUID) -> None:
    """Once the session's status stops moving: idle or parked."""
    for _ in range(500):
        session = await container.managers.agent_sessions.get_agent_session(ctx, agent_session_id)
        if session.status in (AgentSessionStatus.IDLE, AgentSessionStatus.PARKED):
            return
        await asyncio.sleep(0.01)
    raise AssertionError(f"session {agent_session_id} never settled")


async def test_a_products_tool_keeps_and_reads_the_rows_of_its_sessions_tenant_alone(
    tmp_path: Path,
) -> None:
    called: list[tuple[Parcels, Kept]] = []
    before = len(product_namespace.built)
    container = runner_over(tmp_path, called)
    managers = container.managers
    assert len(product_namespace.built) == before + 1, "the root built the namespace once"
    parcels = managers.products.of(NAMESPACE)
    assert parcels is product_namespace.built[-1]

    rctx = RequestContext(request_id=new_id(), app=APP)
    ann, org_a = await managers.tenancy.bootstrap(rctx, "Ajax", "ajax", "ann@example.test", "Ann")
    bob, org_b = await managers.tenancy.bootstrap(rctx, "Brio", "brio", "bob@example.test", "Bob")
    await parcels.add(bob, "crate")
    await seed_platform(container.storage, managers, ann, (CLERK,))

    # Tenant A's session calls the tool twice: it keeps a drum and looks
    # for tenant B's crate, then keeps a box and looks for its own drum.
    twin = container.integrations.get_model_providers().get(ProviderName.ANTHROPIC)
    for reply in (
        calls(KeepParcelImpl.SPEC.name, parcel="drum", look_for="crate"),
        calls(KeepParcelImpl.SPEC.name, parcel="box", look_for="drum"),
        answers("Kept."),
    ):
        twin.add(reply)  # pyright: ignore[reportAttributeAccessIssue]
    session = await managers.agents.start_agent_session(
        ann, Start(id=new_id(), kind=CLERK.name, title="the parcels")
    )
    said = message_step(new_id(), utcnow(), session.id, ann, "Keep a drum, then a box.")
    await managers.agent_sessions.receive(ann, session.id, [said])

    runner = build_runner(container)
    running = asyncio.create_task(runner.run())
    try:
        await settled(container, ann, session.id)
    finally:
        runner.stop()
        await running

    assert [kept for _, kept in called] == [
        Kept(held=["drum"], found=None),
        Kept(held=["drum", "box"], found="drum"),
    ], "each call kept and read tenant A's rows, and tenant B's crate was not found"
    assert all(reached is parcels for reached, _ in called), "the managers the root built"
    assert len(product_namespace.built) == before + 1, "never built again for a call"
    assert parcels.held == {org_a.id: ["drum", "box"], org_b.id: ["crate"]}
    assert await parcels.list(bob) == ["crate"], "tenant B's rows are as it left them"
