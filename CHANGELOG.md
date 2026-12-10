# Changelog

The latest release is listed here; every release's notes, older ones
included, stay on its GitHub release. Releases are tagged
`vMAJOR.MINOR.PATCH`; see `CONTRIBUTING.md` for what bumps which
number.

## 0.35.0 (2026-12-10)

The forge's twin reads back a pull request it opened, so on the local
stack a lead takes a change through review end to end: its software
engineer opens the pull request through the twin, and its reviewer
reads it. Minor, with no reversal.

To move, an environment does nothing: the twin serves the local stack
alone.

### Added

- A forge twin made to write answers a read of a pull request it
  opened: its head, base, title, body, and changed files with their
  patches, read back from the repository it pushed to, and a file at a
  commit. It takes the pull request's id or its `owner/name#n` address,
  and reads only through the repository owner's installation, as a
  write does. A twin made not to write answers only what is recorded in
  it. ADR 2058 (#247).
