# ADR 2079: A lead starts a validation session at a commit its own tree delivered

**Status**: accepted (2026-12-10)

## Context

A validation session runs one check of an agent project's policy at a
delivered commit, on a fresh executor, with no agent ([ADR
2024](2024-a-validation-session-is-platform-work-on-the-fresh-executor.md)).
A member who may write starts one through the API, as a CI job does on a
key, naming the agent project, the check, the commit, and the base.

A lead carries a change through its software engineer and its reviewer,
and answers with their reports. It held no way to start a validation
session, so it answered on the engineer's own run of the checks: the
word of the agent that wrote the change.

What a lead names is a model's input. A model that names an agent
project could reach past its own. One that names a base could take the
checks from a commit the change itself wrote. One that names any commit
would have the lead vouch for what it never carried.

## Decision

**A lead takes the `validation_sessions` toolset.** It starts a
validation session with `start_validation_session` and reads it with
`read_validation_session`. No shipped kind takes it, since a lead is a
product's kind: a product's lead names it beside `sub_agents`.

**The model names a commit and a check, and nothing else.** The agent
project is the lead's session's, which every session below it shares
([ADR
2016](2016-a-sessions-agent-project-is-set-before-it-and-never-moves.md)).
The commit is named by its full id. It counts only when the platform
kept a validation at it as the head of the lead's session or of a
session below it: that validation read the head, and the base the work
started from, out of the bound repository, outside every workspace. The
new session's base is the one that validation read, and the session it
validated is the one whose work the new session validates, so its check
runs on that session's pin ([ADR
2062](2062-a-validations-checks-run-on-the-base-its-session-pinned-with-no-egress.md)).
A commit no session of the lead's tree delivered, a baseline's commit,
and another tenant's delivery are refused before anything is written.

**The start is a member's start.** The tool asks the same
`start_validation` a member's request asks, under the lead's principal,
so a check the policy does not declare, and a principal who may not
write, are refused as they are there. The session's id is the call's
own: a call asked again answers the session it began, and a new call
starts another beside it, as a second start does.

**One verdict.** The platform agents' manager reads a session with its
verdict (`get_verdict`): its runs, judged at the grade its agent
project's policy asks of its check. The API and the lead's read both
answer that verdict.

**The read waits for the worker.** While the session's check waits or
runs, the read looks again at each poll
(`PlatformAgentsOptions.validation_poll`, five seconds), and answers
where it stands before its call's own deadline, thirty minutes. So a
lead spends no turn asking again while the worker runs.

## Consequences

- A lead validates only what its own tree delivered and the platform
  validated as a head. A commit the writing session pushed but never
  validated is not one its lead can validate. A software engineer's
  success counts only after it validated its head, so a change that
  succeeded always is.
- A session a lead starts is its principal's, as one its person started
  is, and runs on that person's authority, capped by their key
  ([ADR 2039](2039-a-key-decides-no-call-and-runs-a-validation-at-its-own-role.md)).
- A read holds its loop while the check runs, up to its deadline,
  reading one row at each poll.
- A start walks the lead's tree, reading each session's kept validations
  and its sub-agents, within the bound the lead's kind sets on its tree.
