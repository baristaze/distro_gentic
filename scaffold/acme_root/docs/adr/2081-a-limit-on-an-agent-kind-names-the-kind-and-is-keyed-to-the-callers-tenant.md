# ADR 2081: A limit on an agent kind names the kind, and is keyed to the caller's tenant

**Status**: accepted (2026-12-12)

## Context

A limit is a budget a person sets over a scope and a window. The limits
route took three scopes: a person, an agent project, and the tenant.
Each is a scope every model call is charged to, and each is keyed by an
id. The engine's gate also charges every call of a session to its agent
kind in the tenant
([ADR 1049](1049-a-budget-may-bind-one-agent-kinds-sessions-in-a-tenant.md)),
and the platform's call gate charges that scope beside the agent
project. No route set a limit on it.

A tenant that runs several kinds may want one kind bounded apart from
the rest: a kind that reads and answers, on a month's budget of its
own, beside kinds that do long work.

A kind's key is the tenant's id, a slash, and the kind's name. The route
could take that key as it takes a person's id. A caller would then
write a key that names any tenant, and a misspelt name would make a
budget that binds nothing, with no word said.

## Decision

**A limit's scope may be one agent kind's sessions.** `agent_kind` is a
settable scope, beside a person, an agent project, and the tenant.

**The request names the kind, never the key.** A kind's limit names the
kind by its name in `agent_kind`, and sends no `scope_key`. The service
builds the key from the caller's own tenant with the engine's
`agent_kind_scope`. No field of the request names a tenant, so a kind's
limit binds the caller's tenant's sessions alone.

**A kind no catalog holds is refused.** The name must be a kind a
session starts on: one the platform ships, or one the product declares
(`ProductKinds`). Any other name is refused with its reason, since a
budget on it would bind no call.

**A kind's limit is a limit like any other.** Its windows are every
limit's: a month follows the billing period, and a day or a week the
tenant's time zone. A one-time raise lifts its current window alone. A
session of the kind parks on it once it is spent, and the park's route
and its wake are any budget's
([ADR 2060](2060-every-park-on-the-tenants-money-has-a-route-and-a-fix-wakes-its-park.md)).

**A budget read back names its kind.** Its view carries `agent_kind`,
the name after the key's slash. A reader, the portal's usage page among
them, names the kind and never parses a key.

## Consequences

- A kind's limit binds every version of the kind, since its key holds
  the name alone. A kind renamed is another kind, and the limit does
  not follow it.
- A limit set on a kind that a later release no longer ships stays, and
  binds nothing until a kind of that name runs again.
- The catalog the route reads is the one its process builds: the
  platform's shipped kinds and the product's, as the session runner
  builds it.
