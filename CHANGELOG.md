# Changelog

The latest release is listed here; every release's notes, older ones
included, stay on its GitHub release. Releases are tagged
`vMAJOR.MINOR.PATCH`; see `CONTRIBUTING.md` for what bumps which
number.

## 0.41.0 (2026-12-13)

The platform's base moves to the engine's v0.34.0: a model call
carries the bytes of the files its window names, a tool's output may
carry files, and the engine keeps an attachment's bytes itself, sealed
under its session's key. Minor: the engine's spec and lenses STP-06,
BND-03, and PRV-04 gain what a call carries and where its files are
kept; no rule of the platform's is removed or reversed.

To move, a deployment creates the new `attachments` bucket in each
environment (the Terraform environment names it, and the Makefile's
`BUCKETS` locally). A product that gives its own attachment store
passes it to the API, the session runner, and the maintenance worker
alike, and implements `purge`.

### Added

- A model call carries the bytes of the files its window names, within
  its provider's limits, and a tool's output may carry files, kept as
  attachments of its response step. The platform's call gate holds an
  image at its provider's ceiling for one image and a call that carries
  a PDF at its fill's window. The engine's ADR 1050 (#270).
- The engine's attachment store, in the tenant's `attachments` bucket,
  sealed under its session's key, which every process of the platform
  wires by default; a session's purge takes its files. The engine's
  ADR 1051 (#270).

### Changed

- The API, the session runner, and the maintenance worker take an
  `attachment_store` beside their ports, and set it on the agent root
  (#270).
- The tool manager keeps a tool's files beside the platform's fork
  points (#270).
