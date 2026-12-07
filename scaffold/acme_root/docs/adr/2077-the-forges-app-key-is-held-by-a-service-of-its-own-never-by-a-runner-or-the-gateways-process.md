# ADR 2077: The forge's App key is held by a service of its own, never by a runner or the gateway's process

**Status**: accepted (2026-12-06)

## Context

One GitHub App serves every tenant
([ADR 2027](2027-the-forge-is-a-github-app-and-the-chat-a-slack-app.md)).
Its private key signs the JWT the App trades for any installation's
token, so the key reaches every tenant's repositories. GitHub cannot
tell the platform's tenants apart. The one check that keeps a session out of
another tenant's repository is the platform's own: the session's tenant
must have connected the installation that holds the repository
([ADR 2020](2020-an-installation-maps-to-one-tenant.md),
`om/src/acme/om/agent_workspaces/impl/forge.py`). No fence at GitHub
stands behind that check, as row-level security stands behind every
query of the platform's own
([ADR 0016](0016-row-level-security-is-the-second-fence.md)).

Every process that boots the integrations root builds the forge from
its own settings: the API, the agent session runner, and the maintenance
worker. So wherever a deployment sets the key, the process that holds
it reads what the internet sends, and the tenant check runs inside it.
A runner reads what tenants and the internet send and calls connectors
on the internet. The gateway's process answers the internet. A flaw in
either would hand over the key, and with it every tenant's repositories.

## Decision

**A service of its own holds the key.** It is internal, with no route at
the gateway. It exposes only the forge's operations the platform uses:
an installation's grant checked, a session's branch pushed, a pull
request opened or read, a file read, and a review posted. It holds the
App's own credentials, its private key and its OAuth client, whose
secret the grant's check sends, and no other outside credential. Like
every process, it also holds the platform's own: its database
credential, through which it reads intake's mapping of installations to
tenants, and the verifier of the internal credential it is called under.
It checks there, never in its caller, that the installation an operation
reaches belongs to the caller's tenant. A runner and the gateway's
process reach the forge through it, behind the integration interface
they call today, and never hold the key. A flawed caller then reaches
what the service exposes, while the flaw lasts, and never the key
itself.

**Until it runs, a deployed process refuses the key.** `refuse_unsafe`
refuses `ACME_GITHUB_PRIVATE_KEY` at boot outside `local` and `test`,
naming the setting and this decision. A deployed process without the
key serves the forge as absent, and says what it lacks. A local process
keeps the key, so a developer's own App still serves the local stack,
and the twin forge is as it was.

**Not a proxy for every credential.** A credential moves to a service
of its own only when it reaches into every tenant's own systems, where
nothing at the provider fences one tenant from another, and would give
its holder reach it lacks. Every other stays in the process that uses
it. A tenant's secret, a host's credential, and the chat's bot token
each reach one tenant: the bot token reaches the one workspace it was
made in. A model key stays in the runner. It reaches spend, never a
tenant's data. Every call it signs is on a path a person waits on,
where a hop would slow each step, and the budget gate bounds that
spend before the call. The database credential stays where it is used,
since row-level security fences each tenant at the database. The
identity provider's key stays in the API and the maintenance worker,
though it acts on every tenant's sign-in records at the provider. The
API, the gateway's process, already issues every tenant's sign-in, so
the key adds no reach it lacks. The maintenance worker, which deletes
a person at the provider, answers no one on the internet.

## Consequences

- A deployed environment opens no pull request and reads no repository
  until the service runs. A deployment that sets the key fails at boot,
  naming the setting. No environment is deployed today.
- The scaffold's deployment hands no process the App's id, its key, or
  its OAuth client's secret.
- The service is a remote impl of the forge's integration interface, so
  its callers do not change when it comes.
- Lens WAL-14 holds this.
