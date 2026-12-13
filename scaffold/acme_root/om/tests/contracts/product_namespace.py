"""A product's namespace as a suite declares it beside its kinds: `parcels`,
a tenant's parcels held in this process, and its purge of a deleted tenant,
which runs before the purge of the tenant's change events and records how
many of them it found still there. Beside it, the product's kinds: a kind
of its own and a tool that keeps a parcel through the namespace's managers,
as the root answers them when the tool is called."""

import builtins
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import timedelta
from uuid import UUID

from acme.om.agents.types.kind import NO_AGENT_WORKSPACE, AgentKind, DoneRule, TreeLimits
from acme.om.attribution.types.authority import AuthorityMode
from acme.om.base import OmBase
from acme.om.change_events.storage import ChangeEventStorageInterface
from acme.om.context import TenantContext
from acme.om.platform_agents.tools.base import NativeToolImpl
from acme.om.platform_root import (
    PlatformManagers,
    ProductKinds,
    ProductNamespace,
    ProductNamespaces,
    ProductPurge,
)
from acme.om.storage.root import StorageInterface
from acme.om.tools.tool import ToolInterface, ToolRuntime
from acme.om.tools.types.policy import Decision, Target, ToolPolicyLayer, ToolPolicyRule
from acme.om.tools.types.tool import Effect, ToolInput, ToolMode, ToolSpec

PARCELS = "parcels"
"""The namespace's name: its routes' tag, its service's key, and its purge's
name in the sweep."""


@dataclass
class Parcels:
    """The namespace's managers: each tenant's parcels, by name, and what
    each purge of a tenant found of the tenant's change events."""

    events: ChangeEventStorageInterface
    held: dict[UUID, builtins.list[str]] = field(default_factory=lambda: {})
    found: builtins.list[tuple[UUID, int]] = field(default_factory=lambda: [])

    async def add(self, ctx: TenantContext, name: str) -> builtins.list[str]:
        self.held.setdefault(ctx.org_id, []).append(name)
        return self.held[ctx.org_id]

    async def list(self, ctx: TenantContext) -> builtins.list[str]:
        return self.held.get(ctx.org_id, [])

    async def get(self, ctx: TenantContext, name: str) -> str | None:
        """The caller's tenant's parcel of that name; another tenant's is
        never found."""
        return name if name in self.held.get(ctx.org_id, []) else None

    async def purge_tenant(self, ctx: TenantContext) -> int:
        events = await self.events.read_after(ctx.org_id, 0, 100)
        self.found.append((ctx.org_id, len(events)))
        return len(self.held.pop(ctx.org_id, []))


built: list[Parcels] = []
"""Each `Parcels` a process built, the latest last, for a case to read."""


def build_parcels(storage: StorageInterface, managers: PlatformManagers) -> Parcels:
    parcels = Parcels(storage.get_change_event_storage())
    built.append(parcels)
    return parcels


NAMESPACE = ProductNamespace(
    PARCELS,
    build_parcels,
    purges=(ProductPurge(PARCELS, lambda parcels: parcels.purge_tenant, before="change_events"),),
)

NAMESPACES = ProductNamespaces((NAMESPACE,))
"""What a product that adds `parcels` declares in `product_namespaces.py`."""


PARCEL_CLASS = "parcel"
"""The class the product's tool declares, which no class of the platform's
names."""


class KeepParcel(ToolInput):
    parcel: str
    """The parcel to keep in the tenant of the session the call runs in."""
    look_for: str
    """A parcel to read back by its name."""


class Kept(OmBase):
    held: list[str]
    """The tenant's parcels once this one is kept."""
    found: str | None
    """The parcel `look_for` names, as the tenant holds it; None when it
    holds none."""


class KeepParcelImpl(NativeToolImpl):
    """Keeps a parcel, then reads the tenant's parcels and one by its name,
    through the namespace's managers, which the root answers when the tool
    is called. It keeps each call's managers and its answer in `calls`."""

    SPEC = ToolSpec(
        name="keep_parcel",
        description="Keeps a parcel, then reads the parcels and one by its name.",
        input_model=KeepParcel,
        output_model=Kept,
        timeout=timedelta(seconds=10),
        authorization_class=PARCEL_CLASS,
        effect=Effect.UNSAFE,
        interruptible=False,
        mode=ToolMode.SYNC,
    )

    def __init__(
        self, managers: Callable[[], PlatformManagers], calls: list[tuple[Parcels, Kept]]
    ) -> None:
        self._managers = managers
        self._calls = calls

    async def target(self, ctx: TenantContext, call_input: ToolInput) -> Target:
        # It writes the product's own rows of the session's tenant, so its
        # call stays in the session's own work.
        return Target(attributes={"outward": False})

    async def run(self, ctx: TenantContext, call_input: ToolInput, runtime: ToolRuntime) -> OmBase:
        assert isinstance(call_input, KeepParcel)
        parcels = self._managers().products.of(NAMESPACE)
        held = await parcels.add(ctx, call_input.parcel)
        kept = Kept(held=list(held), found=await parcels.get(ctx, call_input.look_for))
        self._calls.append((parcels, kept))
        return kept


CLERK = AgentKind(
    name="clerk",
    version=1,
    tools=(KeepParcelImpl.SPEC.name,),
    done_rule=DoneRule.ANSWER,
    authority=AuthorityMode.DELEGATED,
    tree=TreeLimits(height=1, count=0),
    prompts=("Keep the parcels you are given.",),
    policy=ToolPolicyLayer(
        rules=(ToolPolicyRule(authorization_class=PARCEL_CLASS, decision=Decision.ALLOW),)
    ),
    isolation=NO_AGENT_WORKSPACE,
)
"""The product's own kind: it keeps parcels through its tool and answers."""


def parcels_product(calls: list[tuple[Parcels, Kept]]) -> ProductKinds:
    """The product's kinds beside `parcels`: its clerk, and the tool that
    keeps a parcel, keeping each call's managers and answer in `calls`."""

    def tools(managers: Callable[[], PlatformManagers]) -> tuple[ToolInterface, ...]:
        return (KeepParcelImpl(managers, calls),)

    return ProductKinds(agents=(CLERK,), tools=tools, classes=(PARCEL_CLASS,))
