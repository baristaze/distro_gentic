# Changelog

The latest release is listed here; every release's notes, older ones
included, stay on its GitHub release. Releases are tagged
`vMAJOR.MINOR.PATCH`; see `CONTRIBUTING.md` for what bumps which
number.

## 0.36.0 (2026-12-10)

A product shapes four more parts of the portal's shell through its
slot: the org chip, the new-org page, where a sign-in lands, and a
header above its own pages. A product that sets none of them keeps the
platform's behaviour. Minor, with no reversal.

To move, an environment does nothing: each part is optional, and an
empty slot changes no screen.

### Added

- The portal's product slot takes four optional parts. The org chip:
  which of a person's places it lists, a note under each, its foot
  entry, and where a pick lands in the place picked. The new-org page:
  the chip's new-org entry and `/orgs/new` open the product's page,
  which the product must serve. Where a sign-in lands: a sign-in that
  named no page and carried no invitation enters the place the product
  names and opens its page, and a place the person is not in, or a
  failed read, leaves the platform's choice. A header the product
  draws above its own pages, and above no platform page. ADR 2042, and
  ADR 2064's table names the engine files the slot edits (#249).
