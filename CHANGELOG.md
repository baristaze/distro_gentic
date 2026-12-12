# Changelog

The latest release is listed here; every release's notes, older ones
included, stay on its GitHub release. Releases are tagged
`vMAJOR.MINOR.PATCH`; see `CONTRIBUTING.md` for what bumps which
number.

## 0.38.0 (2026-12-12)

A local stack on the `container` workspace backend validates a
session's work on the platform's executor, so a local session ends with
a result the gate judged. The base moves to the engine's v0.31.0, on
the guideline's v0.67.0: a tunable number has one home, and the
identity twin signs in through its own page. Minor. It reverses one
rule by name: `local` no longer keeps the loud null on the `container`
or `vm` backend.

To move, an environment needs no migration. A local stack that
validates sets `ACME_AGENT_WORKSPACE_BACKEND=container`; on `none`,
`host`, or `account`, validation is refused and names the backend. A
product's own settings whose numeric default repeats an options field
read it from that field (CON-07).

### Added

- In `local`, the root wires the platform's executor on the `container`
  or `vm` workspace backend. On `container`, each run gets a new
  container with no egress. A local stack's VMs cannot close egress, so
  on `vm` only a session inside its tenant's wall validates, on a host
  of its pool. On `none`, `host`, or `account`, the loud null stays and
  names the backend. Each process sets the executor's isolation to its
  workspace backend's. ADR 2024 (#259).
- The engine's v0.31.0, on the guideline's v0.67.0: CON-07 and
  `option_default`, `GET /v1/retention`, the identity twin's sign-in
  page (ADR 0110), and the identity provider `make up` reads from
  `.env`. The platform's API hands the retention view to the engine's
  services, the local stack's compose defaults use the ports
  `.env.example` shows, and the VM boot bound has one home,
  `BOOT_WITHIN` (#260).

### Fixed

- The forge's twin names a pull request by its repository and branch,
  and numbers it above every number its repository holds, kept as a ref
  of its own, so a process started again never answers an earlier
  session's pull request with a newer branch (#257).
- The host's timing tests measure against their own run, so they hold
  on a loaded machine (#258).
