"""Wire types of a tenant's budgets: a budget a person sets, one budget as
stored, the new amount a person sets on it, and the tenant's usage, each
budget with what its current window spent."""

from datetime import datetime
from enum import StrEnum
from typing import Self
from uuid import UUID

from pydantic import Field, computed_field, model_validator

from acme.om.attribution.types.principal import MAX_KIND
from acme.om.spend_budgets.types.spend_budget import SpendBudgetScopeKind, WindowKind
from acme.services.api.types.common import RequestBody, View


class SettableScope(StrEnum):
    """The scopes a person sets a budget over: the ones every model call is
    charged to and that outlive a session. A session's and a tree's budgets
    are its own bounds, and no call is charged to a team."""

    PERSON = SpendBudgetScopeKind.PERSON.value
    PROJECT = SpendBudgetScopeKind.AGENT_PROJECT.value
    AGENT_KIND = SpendBudgetScopeKind.AGENT_KIND.value
    TENANT = SpendBudgetScopeKind.TENANT.value


class CreateBudgetRequest(RequestBody):
    """A budget over a scope and a window, in reference cost (millionths),
    native tokens, or both. A person's and an agent project's scope is keyed by its
    id; a tenant's is the tenant itself, so its key is left out or names the
    tenant. An agent kind's scope names the kind by its name in `agent_kind`
    and no key: the budget binds that kind's sessions in the caller's tenant
    alone (ADR 2081). A span window has a length in seconds, and no other
    window has."""

    scope_kind: SettableScope
    scope_key: UUID | None = None
    agent_kind: str | None = Field(default=None, min_length=1, max_length=MAX_KIND)
    window_kind: WindowKind
    window_seconds: int | None = Field(default=None, ge=1)
    cost_micros: int | None = Field(default=None, ge=0)
    tokens: int | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def _a_keyed_scope_names_its_key(self) -> Self:
        if self.scope_kind is SettableScope.AGENT_KIND:
            if self.agent_kind is None:
                raise ValueError("an agent kind's budget names its kind in agent_kind")
            if self.scope_key is not None:
                # The key is the caller's tenant and the kind's name, built
                # by the service: a key a caller sends could name another
                # tenant's sessions, or none.
                raise ValueError("an agent kind's budget names no scope_key")
            return self
        if self.agent_kind is not None:
            raise ValueError("only an agent kind's budget names agent_kind")
        if self.scope_kind is not SettableScope.TENANT and self.scope_key is None:
            raise ValueError("a person's or an agent project's budget names its id in scope_key")
        return self


class BudgetView(View):
    """A budget: its scope, its window, its amount, and the version a change
    of the amount names in `If-Match`. A budget on an agent kind's sessions
    names the kind in `agent_kind`, and every other budget names none."""

    id: UUID
    scope_kind: SpendBudgetScopeKind
    scope_key: str
    window_kind: WindowKind
    window_seconds: int | None
    cost_micros: int | None
    tokens: int | None
    version: int

    @computed_field
    @property
    def agent_kind(self) -> str | None:
        """The agent kind's name, for a budget on one kind's sessions."""
        # A kind's key is its tenant's id, a slash, then the kind's name
        # (`spend_budgets.rules.agent_kind_scope`); an id holds no slash.
        if self.scope_kind is not SpendBudgetScopeKind.AGENT_KIND:
            return None
        return self.scope_key.partition("/")[2]


class AmountRequest(RequestBody):
    """A budget's new amount: reference cost in millionths, native tokens, or
    both. A unit left out is not bounded, and an amount bounds one at least."""

    cost_micros: int | None = Field(default=None, ge=0)
    tokens: int | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def _bounds_something(self) -> Self:
        if self.cost_micros is None and self.tokens is None:
            raise ValueError("an amount bounds reference cost, native tokens, or both")
        return self


class BudgetUsageView(View):
    """A budget and its current window: what open holds reserve and what
    settled calls spent, in reference cost (millionths) and native tokens,
    against the budget's amount."""

    budget: BudgetView
    window_start: datetime
    held_cost_micros: int
    held_tokens: int
    spent_cost_micros: int
    spent_tokens: int


class UsagePageView(View):
    """One page of the tenant's budgets with their usage, by budget id.
    `next_cursor` fetches the next page and is null on the last one."""

    items: list[BudgetUsageView]
    next_cursor: str | None
