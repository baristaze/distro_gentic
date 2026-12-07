# Changelog

The latest release is listed here; every release's notes, older ones
included, stay on its GitHub release. Releases are tagged
`vMAJOR.MINOR.PATCH`; see `CONTRIBUTING.md` for what bumps which
number.

## 0.34.0 (2026-12-06)

The platform's base is the engine at v0.30.0, on the guideline's
v0.66.0: operators sign in through an identity-provider project that
holds operators alone, and the app keeps no second factor of its own.
The forge's App key is held by a service of its own, and a deployed
process refuses it. Minor, with two reversals named below.

To move, each environment adds the operators' identity-provider
application (the scaffold's `docs/runbooks/providers/workos.md`): its
client id (`workos_operators_client_id`), its API key and its webhook
signing secret in the secret store, and its session bounds, an hour of
length and an hour of inactivity, set by hand. After the deploy, every
operator is granted again, once (`acme-api grant-operator`). A deployed
process that sets the forge's App key (`ACME_GITHUB_PRIVATE_KEY`) fails
at boot, naming it, so each environment drops the key from every
process. The environment then opens no pull request and reads no
repository until the forge's service runs.

### Added

- A credential that reaches into every tenant's own systems, unfenced
  at the provider, is held by an internal service of its own (Secrets
  by Placement). The forge's App key is one: no runner or gateway
  process holds it, and its service holds no outside credential but the
  App's and checks the caller's tenant. A model key and the identity
  provider's key stay where they are used. ADR 2077, lens WAL-14
  (#244).
- From the base, the operators' identity-provider project (ADR 0109).
  An operator signs in by its device sign-in
  (`/v1/auth/operator/device`, `/v1/auth/operator/device/token`), with
  its second factor at every sign-in, and is found by issuer and
  subject, never by email. `acme-api grant-operator` creates the
  operator's user there. `/webhooks/identity/operators` checks the
  project's signing secret, and the worker ends the tokens a revoked
  session or a deleted user held (#245).

### Changed

- The platform's base moves to the engine's v0.30.0, on the guideline's
  v0.66.0; the move's render is on the `scaffold` branch. The operator
  plane admits an operator token alone, minted from the operators'
  project. The integrations root takes
  `(identity, operator_identity, model_providers, integrations)`, and
  the platform's operator tests sign in through the operators' project.
  The spec and the lens index cite the guideline at v0.66.0. A local
  database migrated before the move skips the core migration
  `202612061200`, so it is made anew (ADR 0102) (#245).
- `refuse_unsafe` refuses `ACME_GITHUB_PRIVATE_KEY` at boot outside
  `local` and `test`, naming the setting, and a deployed process
  without it serves the forge as absent. A local process keeps the key
  and its twin forge (#244).

### Removed

- From the base, the app's own second factor for operators, a reversal:
  TOTP enrolment and its check, the minting of a token from a sign-in
  (`POST /v1/admin/me/tokens`), the sealed TOTP secrets, and their key
  (`ACME_TOTP_ENCRYPTION_KEY`). The core migration `202612061200`
  clears the secrets; their columns drop a release later (#245).
- From the base, the wrong-code delay, a reversal, with
  `ACME_SIGN_IN_FREE_FAILURES` and `ACME_SIGN_IN_DELAY_*`. The
  migration empties its table, which drops a release later (#245).
