# The session runner

The process that runs the loops of agent sessions. A person's message, an
unlock, or a loop that ends with a message still waiting turns a session
pending, and the write that does it asks for a `LOOP` work item. The runner
claims it and calls the loop's one operation,
[`LoopManagerInterface.run`](../../om/src/acme/om/agents/loop.py), under the
context the claim built: the person who woke the session, on the service
role. Every tool call asks that person's own permissions again
([ADR 1007](../../docs/adr/1007-a-delegated-call-asks-the-persons-permissions-again.md)).

It is a worker role of its own, beside the maintenance worker, and never
inside the API ([ADR 1011](../../docs/adr/1011-a-sessions-loop-runs-in-a-worker-of-its-own.md)).

## How a loop runs here

- **The claim** takes the item under a lease, and the runner renews it
  while the loop runs. It is the maintenance worker's claim loop, taken
  whole: capacity, the renewal and its fence, liveness, and the drain on
  stop. A runner serves one loop lane, a plan tier's or a tenant's own
  ([placement](../../om/src/acme/om/placement/README.md)), so a cap on the
  maintenance worker's lane counts none of a tenant's running loops. A
  runner set to a lane that is no loop lane refuses to start, and names it.
- **The fair share** is the cap the runner's lane passes to its claim:
  its tier's share, which placement names. A tenant at its cap, or at
  its own cap on the lane, is passed over, and its loop waits where it
  is, unwritten, with no attempt spent
  ([ADR 2048](../../docs/adr/2048-a-tenants-share-of-the-loops-is-the-work-queues-cap.md)).
- **The run** takes the session's next writer epoch before it reads the
  history. A run that lost its claim, to a lease that ran out or to a
  person who took the environment over, can append no step and send no
  command.
- **A run whose time is up** hands its item back at once, with no attempt
  spent, and the next claim goes on with the loop. A run that finds its
  session gone completes the item. One that misses anything else, such as
  a kind this runner does not declare, fails it: it is retried, and past
  its attempts dead-lettered, where an operator requeues it. Any other end
  completes the item.
- **A runner that dies** leaves its item claimed until the lease runs out.
  The next sweep, of any worker, puts it back, and the next run settles
  the calls the lost one left open by their effect: one that only reads or
  is safe to repeat runs again, and one that is not is answered as
  interrupted, never repeated.
- **The sweep** takes back the expired leases and relays the outbox a crash
  left. Then it reads the workspace instances this host holds for its
  deployment (`ACME_AGENT_WORKSPACE_DEPLOYMENT`). One whose session has no loop
  item queued or claimed is no run's; once a pass finds it so past its
  grace, the warm grace of its session's kind and never past the prompt
  cache's life (`ProductKinds.warm_grace`), it is released the way a run
  releases it, its work pushed to a snapshot ref first. A push that
  does not land keeps it for the next pass. One whose tenant is deleted
  is purged. One whose tenant or session the database holds no record
  of, as after a restore, is left alone and logged. One whose session is
  kept by snapshots stays while no snapshot holds it as it stands, since
  a release would lose what its commands wrote outside its files. Then it
  reads every workspace a tenant's host holds, by the exec relay's
  bindings, and holds each to the same proofs. One whose loop is parked
  on a hand-over is the person's, and stays. Past its grace, its work is
  pushed to a snapshot ref through the exec relay, unless a snapshot
  after the session's last step holds it already, as a loop's end leaves
  it; only then is its host asked to let the instance go. One whose
  release was asked since its session's last loop is not asked again,
  answered or failed (a failed one is logged), one whose host is offline
  waits for a later pass, and a deleted tenant's is left to the tenant's
  purge. The sweep purges no rows: the purges, and the purge login, are
  the maintenance worker's.

The runner holds the model providers' keys and runs tools in the
workspaces its settings name. It holds no purge login. Every call it
runs passes the [trust](../../om/src/acme/om/trust/README.md) layer
first: its audit entry is written with this runner as its executor, and
a call whose secret would cross its session's wall is refused. Then the
gates of the session's [agent
playbooks](../../om/src/acme/om/agent_playbooks/README.md) hold it, the
kind manual its kind's pin gave it among them, and only narrow what
policy let through. A session's first loop recalls the [agent
knowledge](../../om/src/acme/om/agent_knowledge/README.md) its subject
triggers before its first model call. A call of a session the tenant's
agent automation principal started runs on that principal's grant alone
([agent automations](../../om/src/acme/om/agent_automations/README.md)).

A run that parks on what only a person clears tells whoever can clear it,
on their channels, before its item completes
([park alerts](../../om/src/acme/om/park_alerts/README.md)).

## What a product gives it

The agent kinds and the tools are the product's, declared once in
`PRODUCT_KINDS` (`om/src/acme/om/product_kinds.py`). `RunnerContainer.build`
reads it, as the API's container does, since a session starts on a kind
the API knows and runs here. A product's tool is built over the managers,
read when it is called, and reaches the managers of each namespace the
product declares through them (`products.of`), which the root builds once
here from `PRODUCT_NAMESPACES`. An entry point that sets ports of its own sets
`kinds=` among them, as `tests/e2e_runner.py` does. `main` takes two
parts beside its ports. One is the reader the engine's read tool reads
an attachment's text through; with none, every read is refused. The
other is the store that keeps a session's files, the one the API and
the maintenance worker take too; with none, the engine's keeps them
sealed in the tenant's bucket.
Its settings carry the prefix `ACME_RUNNER_` for its own knobs, and read the
rest as every process does (`.env.example`).

`serve` runs the process; `health` asks the running process's `/healthz`.

## Where it runs

Locally it is a host process (`scripts/dev.sh`). In staging and
production it is a service of its own, from
`deployment/docker/agent-session-runner.Dockerfile`, rolled after the API's
migration with a count and a ceiling. There it prepares no workspace: a
session's tools run on a host of its tenant's pool, and a session that
asks the runner for one is refused at the first call that reaches it. Its role
reads a tenant's own secrets and writes none, and it reaches no inbound
queue
([ADR 2026](../../docs/adr/2026-the-runner-is-a-cloud-service-with-no-workspace-and-a-host-installs-as-a-user-of-its-own.md)).

## Test

```bash
uv run pytest -q workers/agent_session_runner/tests -m "not integration"
make migrate && uv run pytest -q workers/agent_session_runner/tests -m "integration and not live"
make test-live    # one loop on a live provider; spends, within a budget the case sets
```

The end-to-end suite runs the API in the test's process over the compose
stack and the runner as a process of its own on the scripted model. It
kills a runner with a signal in the middle of a tool call and shows the
next one take the loop over.
