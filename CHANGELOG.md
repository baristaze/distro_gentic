# Changelog

The latest release is listed here; every release's notes, older ones
included, stay on its GitHub release. Releases are tagged
`vMAJOR.MINOR.PATCH`; see `CONTRIBUTING.md` for what bumps which
number.

## 0.42.0 (2026-12-13)

The platform's base moves to the engine's v0.35.0, on the guideline's
v0.68.0: a copy's type check runs ty in place of pyright, and a
session waiting for its workspace asks again sooner. Minor: no rule of
the platform's is removed or reversed.

To move, a copy takes the base with
`/distro-gentic:distro-upgrade-scaffold`. Its own
`# pyright: ignore[...]` and `# type: ignore[...]` comments become
`# ty: ignore[<rule>]` where ty still flags the line, and go where it
does not, since ty fails on a suppression that hides nothing. What it
added to `pyrightconfig.json` moves into `ty.toml`.

### Changed

- A copy's `make typecheck` runs ty 1.4.0, configured in `ty.toml`, in
  place of pyright and `pyrightconfig.json`. On a fresh copy, three
  warm runs took 0.41 to 0.49 s at a peak of 690 MB, against 16.6 to
  18.6 s at 2.9 GB before (#272).
- A session waiting for its workspace asks again after 2 s, then at
  waits that double up to a minute, in place of a fixed minute. A
  workspace provider may say how long a workspace will take
  (`IsolationRefused`'s `ready_in`); the platform's providers set none
  (#272).
- Context managers return `Generator` and `AsyncGenerator`, and the
  product suite's parcels namespace names `builtins.list` where its
  own `list` method shadowed it (#272).
- `distro-scaffold-work-kind`, ADR 2064, and the root's type-check
  comment name `ty.toml` (#272).
