# Changelog

The latest release is listed here; every release's notes, older ones
included, stay on its GitHub release. Releases are tagged
`vMAJOR.MINOR.PATCH`; see `CONTRIBUTING.md` for what bumps which
number.

## 0.37.0 (2026-12-10)

A lead hands work to a product's own kinds, not only the software
engineer, and checks the change it carried with a validation session
at the commit its tree delivered. That session runs on the base the
delivering session pinned, on the same side of the tenant's wall.
Minor, with no reversal.

To move, an environment runs its migrations: the core chain adds one
nullable column to validation sessions. A product that names kinds of
its own for a hand-off declares them in `ProductKinds.handoffs`; one
that names none keeps the software engineer's hand-off alone.

### Added

- A hand-off is a tool per kind, `hand_off_to_<kind>`, with a title
  and an objective as its only input. A product names the kinds of its
  own a hand-off may start (`ProductKinds.handoffs`), and a name that is
  no kind of the product's, or one a person may not start, is refused
  at boot. The software engineer's hand-off keeps its definition. ADR
  2078 (#251).
- A lead's `validation_sessions` toolset: `start_validation_session`
  starts a validation session at a commit a session of its own tree
  delivered, with a check its agent project's policy declares, through
  the same start a member or CI uses; `read_validation_session` answers
  its verdict, waiting while it is queued. The agent project and the
  base are the tree's, never the model's (#253).

### Fixed

- A validation session of a session's work runs on that session's pin:
  its workspace base, and its side of the tenant's wall. A pin comes
  only from a session of the check's agent project in the starter's
  tenant; any other, or one that is gone, refuses the validation
  session rather than run it bare or in the cloud. ADRs 2062, 2024, and
  2079 (#254).
- A local run serves the platform's agents with `.env.example` copied
  whole: it sets `ACME_CORPUS_ROOT` to the tree, and the compose
  stack's API and maintenance worker name `/app`. Outside local, a
  process that names no corpus is still refused at boot (#252).
- The portal's routes and watermark tests run on the empty product
  slot, so a product that fills the chip or the new-org page keeps the
  base's suite green (#255).
