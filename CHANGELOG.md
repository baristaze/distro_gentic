# Changelog

The latest release is listed here; every release's notes, older ones
included, stay on its GitHub release. Releases are tagged
`vMAJOR.MINOR.PATCH`; see `CONTRIBUTING.md` for what bumps which
number.

## 0.39.0 (2026-12-12)

A viewer reaches the one port a session's kind declares, live, over its
host's outward calls; and a product's tool reaches its own namespaces'
managers, which each process builds once. Minor: the spec gains A
Workspace's Port with lens WAT-08, and a product's namespaces are read
from one build in each process.

To move, a product runs the release's migration, sets `ACME_PORT_ORIGIN`
on the API where a kind declares a port, and redeploys its hosts before
a kind of its declares one: only a host that advertises `ports` is asked
to serve one. A tool that reached a namespace's managers some other way
reads them from `managers().products.of(<NAMESPACE>)`.

### Added

- A kind declares one port (`ProductKinds.ports`). A reader mints a
  ten-minute handle signed for that port alone, served at the session's
  own origin; the gateway refuses a bad handle before a host sees it.
  The host fetches and answers over its own calls, kept alive, never
  listens, and dials that one port. A live handle holds the session's
  instance past its grace, an hour at most. ADR 2080, lens WAT-08, and
  migration `202612121200` (#264).
- `PlatformManagers.products`: each process's root builds the managers
  of every namespace the product declares, once, over the same storage,
  and a product's tool, action, or resource kind reaches them through
  `managers().products.of(<NAMESPACE>)`, which refuses a namespace the
  product does not declare (#265).

### Changed

- The API's product services and the maintenance worker's purges read
  the root's one build of a product's namespaces' managers;
  `ProductNamespace.swept` and `ProductApi.services` take it. ADR 2064
  states it (#265).
