# Changelog

The latest release is listed here; every release's notes, older ones
included, stay on its GitHub release. Releases are tagged
`vMAJOR.MINOR.PATCH`; see `CONTRIBUTING.md` for what bumps which
number.

## 0.40.0 (2026-12-12)

The platform's base moves to the engine's v0.32.0, and a limit may bind
one agent kind's sessions in a tenant. Minor: the engine's spec gains a
budget scope, and the platform's Metering and Limits and lens MNY-02
give it a limit's rules.

To move, a product whose own code calls `scopes_of` passes the session
in place of its parts. A limit on a kind names the kind by its name;
the platform keys it to the caller's tenant.

### Added

- From the base, a budget's scope may be one agent kind's sessions in a
  tenant (`agent_kind`, keyed by `spend_budgets.rules.agent_kind_scope`,
  the engine's ADR 1049). The platform's call gate charges a model call
  and a spending job to its session's kind beside its agent project,
  once each (#267).
- The limits route takes `agent_kind` as a settable scope, naming the
  kind in a field of its own; the service keys it to the caller's own
  tenant and refuses a kind the catalog does not hold. A kind's spent
  limit parks that kind's sessions alone, resets with the billing
  period, and lifts for the current window with a one-time raise.
  ADR 2081; lens MNY-02 (#268).

### Changed

- `scopes_of` takes the session in place of its parts; ADR 2064's line
  for the call gate names the kind's scope (#267).
- The portal's usage row names a kind's limit by its kind (#268).
