# A Spec for a Closed-loop, Cloud-first, Distributed Agentic Platform

*`distro_gentic`, a platform spec for closed-loop agent fleets. A
personal edition, preliminary.*

An engine runs an agent. A platform defines, runs, and hosts a fleet of
them: for many tenants, unattended, for days at a time, on machines it
does not always own.

- It **defines** an agent as an [agent
  kind](#the-agents-a-platform-ships): its toolsets, the model size
  each of its roles asks, the bounds it runs in, and a kind manual a
  tenant may pin to it. The kinds it ships are templates a product
  copies. A tenant shapes them with [agent playbooks and
  agent knowledge](#agent-playbooks-and-agent-knowledge) and
  [connectors](#connectors), each read for what would mislead an agent before a person publishes
  it.
- It **runs** each agent as a [session on the work
  queue](#sessions-are-work), and it **closes the loop**: work arrives
  on its own, evidence goes out, and the world's answer comes back into
  the same session.
- It **hosts** the session's work in a
  [workspace](#workspaces-and-isolation) kept as a cache or a snapshot,
  on the platform's own machines or on a customer's host inside its
  wall.

This spec says what the parts of such a platform are and what they
guarantee, and why. The how belongs to its scaffold and its lenses
([The Repository](#the-repository)).

## How to Read This

The conventions are [`agentic_core`'s How to Read
This][e-read]: section tags in the
guideline's sense, present-tense rules, **Principle** boxes, *Example*
lines that illustrate and never add a rule, and `agents-only` comments
for nuance only an agent needs.

`distro_gentic` stands on two foundations and repeats neither:

- **The guideline**, [`swe_guidelines`][g]: general software design. The
  object model, interfaces, context, storage and its roles, the work
  queue and workers, the gateway, realtime, twins, deployment, and
  operations.
- **The engine**, [`agentic_core`][e]: steps,
  sessions, context, models, tools, policy, the runtime interfaces,
  streams, steering, identity, agent kinds, budgets, parking, and
  privacy.

This spec says only what a platform adds.

## The Core

These are the invariants. Each links the section that states it.

- [A loop is closed by evidence and returning
  feedback](#what-closes-a-loop), and the platform enforces it.
- [The brain runs in the platform's cloud, always](#agent-session-runners); a
  runner never runs inside the sandbox it drives.
- [Hosts pull; the platform never calls into a customer's
  wall](#workspace-hosts), and a host advertises only what it probed.
- [Isolation is pinned, probed, and refused](#pinned-probed-refused).
- [Every execution is a record with its version and
  provenance](#execution-records), and [work completes through one
  gate](#the-result-gate).
- [Executor, principal, spender, and actor are four
  answers](#four-identities).
- [A secret is resolved where it is used](#secrets-by-placement), and a
  cloud secret never crosses a customer's wall.
- [One ledger and one price source](#one-price-source), failing closed.

## Contents

- [The Running Example](#the-running-example)
- [What Closes a Loop](#what-closes-a-loop)
- [At a Glance](#at-a-glance)
- [Sessions Are Work](#sessions-are-work)
- [Agent Session Runners](#agent-session-runners)
- [Placement and Workspace Hosts](#placement-and-workspace-hosts)
- [Workspaces and Isolation](#workspaces-and-isolation)
- [Watching and Steering](#watching-and-steering)
- [Work In, Results Out](#work-in-results-out)
- [Evidence](#evidence)
- [Trust](#trust)
- [Money](#money)
- [Models Are an Agent Fleet Decision](#models-are-an-agent-fleet-decision)
- [The Agents a Platform Ships](#the-agents-a-platform-ships)
- [Data, Retention, and the Wall](#data-retention-and-the-wall)
- [Failure at Agent Fleet Scale](#failure-at-agent-fleet-scale)
- [Operations](#operations)
- [Deviations from the Guideline](#deviations-from-the-guideline)
- [The Repository](#the-repository)
- [What This Spec Does Not Cover](#what-this-spec-does-not-cover)
- [Next: Rodeo](#next-rodeo)

## The Running Example

> A team files a ticket: *"The checkout service sometimes drops a
> request under load. Investigate and fix it."* An agent automation turns it
> into a session pinned to the team's host pool, because its builds and
> devices must stay there. The agent's loop runs in the platform's cloud;
> its tool calls run on a workspace host in that pool. At 2 a.m. a model
> provider fails; two hundred sessions park within a second and resume
> when it recovers. By morning the session has a pull request, a report
> citing every run behind its claims, and a cost to the cent. A
> reviewer's comment wakes it again before lunch.

## What Closes a Loop

`core`

An agent that writes a fix and stops has done half the job. A loop is
closed when the evidence of each action picks the next one, and when the
world's answer to the result comes back into the same session. A failed
test is the input of the next iteration, not a report to a person. A
review comment reopens the work; it never starts a conversation that has
forgotten the old one.

A platform claims a closed loop only if it keeps seven promises:

1. **Every execution is recorded,** durably, tied to the version and
   the environment it ran in. Hypotheses and findings are records too,
   and the plan is a projection of the agent's steps, never chat.
2. **A baseline comes first,** recorded before a change, so "fixed" has
   something to be compared with.
3. **Work completes through one gate,** which refuses a success unless
   the agent project's validation passed at the exact version delivered,
   with the runs behind each claim cited.
4. **Failed and inconclusive are first-class.** A failure with an
   evidence-backed explanation is a result; a success without validation
   is not.
5. **Feedback returns** to the same session after delivery.
6. **Success is judged by behavior,** against checks the agent cannot
   weaken; acceptance and benchmarks add checks it cannot see.
7. **Autonomy stops exactly where policy says:** at an approval, a bound,
   or a limit.

> **Principle:** A loop is closed when evidence picks the next step and
> feedback returns to the same session. A platform enforces it; it never
> just hopes for it.

## At a Glance

```mermaid
flowchart LR
    subgraph Outside [People and their tools]
        Apps[Portal, CLI]
        Ops[Operator console]
        Ext[Trackers, chat,<br/>source control]
    end
    subgraph Cloud [The platform's cloud]
        CP[Control plane:<br/>gateway, sessions, intake,<br/>agent automations, policy, approvals]
        CW[Control workers:<br/>intake, agent automations]
        Q[(Work queue)]
        SR[Agent session runners:<br/>the engine, the brain]
        CWS[Cloud workspace hosts:<br/>a VM per session]
        Rec[(Steps, records,<br/>artifacts)]
        Money[Metering, limits,<br/>agent billing, model matrix]
    end
    subgraph Wall [Inside a customer's wall]
        WH[Workspace host:<br/>runs tool calls]
    end
    LLM[Model providers]

    Apps --> CP
    Ops --> CP
    Ext -->|signed events| CP
    CP --> Q
    CW --> Q
    SR -->|claims loops| Q
    CWS -->|pulls exec work| CP
    WH -->|pulls exec work| CP
    SR --> LLM
    SR --> Rec
    Money -.->|gates every call| SR
```

| Plane | Parts | Where it runs |
|---|---|---|
| **Control** | The gateway, sessions, intake and routing, agent automations, policy, approvals, realtime; the control workers | The platform's cloud |
| **Brain** | Agent session runners hosting the engine: model calls, the history, the budget gate | The platform's cloud, always |
| **Hands** | Workspace hosts and the workspaces they hold | The platform's cloud, or inside a customer's wall |
| **Records and money** | Steps, execution records, artifacts; metering, limits, agent billing, the model matrix | The platform's cloud |

Every connection that crosses a customer's wall is opened from inside
it.

## Sessions Are Work

### Kinds of Work

A session always lives in the control plane, whatever machine runs its
commands. To make progress it becomes work, a row of the guideline's
[work queue][g-workq]. What is agentic is that one session produces
several kinds of work, and each must run where its environment is:

| Work | Runs on | Claimed from |
|---|---|---|
| `loop`: run or resume a session's loop | Any agent session runner | The loop lanes |
| `exec`: a tool call relayed to a host, inside a customer's wall or on a VM of the cloud pool, or a person's command in any workspace | The host that holds the workspace | That host's lane |
| `workspace`: prepare, release, purge | A host in the session's placement | The placement's lane to prepare; the holding host's to release or purge |
| Platform work: intake, agent automations | Control workers | Their own lanes |

A lane is the guideline's work-item lane, so every kind is one queue
with one shape. A runner claims from the queue directly; a host
outside the cloud claims through the gateway, and the control
plane claims the row on its behalf. A VM of the cloud pool is such a
host: a tool call to it is `exec` work its host claims. Only a
workspace on the runner's own machine, such as a container beside it,
needs no item: the runner reaches it by the direct transport.

A product built on the platform adds kinds of its own, each with its
lane and the claimant that takes it through the gateway. The platform's
kinds are registered the same way, and a claimant takes only its own.
Each claimant holds a control stream open, as a host does ([The Exec
Relay Transport](#the-exec-relay-transport)): it claims when its work
lands, stops when an item it holds is taken back, and reads when a
stream it reads gains entries. Its own slow timer is only the fallback.
A product's scarce resource, a thing one holder uses at a time, is a
kind it registers too: the guideline's [leases][g-leases] grant it,
asking the product's hooks at each grant and its check at each ask.

### Fair Share

Loops are long and expensive, so the platform shares them by the
guideline's means. Loop work runs in a lane per plan tier, and a tenant
whose bulk work still crowds its neighbours gets a lane of its own
([Scalability by Design][g-scale]). Each tier's share is its lane's
cap: the most loops one tenant holds claimed there. A tier that names
no share takes the platform's default. An operator can give one tenant
a cap of its own on its lane, in place of its tier's share. The claim
holds both, as the guideline's [work queue][g-workq] holds every cap: a
tenant at its cap is passed over, and its loops wait unwritten and
spend no attempt. The claim order within a lane stays the guideline's.

## Agent Session Runners

`core`

An **agent session runner** is a worker role ([Worker Roles][g-workers]) that
claims `loop` work and hosts the engine while it runs a session's loop.
It holds nothing that cannot be rebuilt from storage, so any runner
resumes any session; a session's first run and its second, a week
later, rarely share a machine.

- **The brain runs in the platform's cloud, always.** Model keys, the
  history, and the budget gate never leave it. A runner never runs
  inside the sandbox it drives.
- **Agent kinds live in the platform.** They are defined, versioned, and
  policy-checked there; no host carries one, and no customer install
  runs its own.
- **A lost claim stops its writes.** A runner holds its lease as every
  worker does ([Shape of a Worker][g-worker]); the engine adds the
  writer epoch, which refuses a stale run's steps and commands
  ([`agentic_core` Durable by
  Default][e-durable]).

A runner chooses the transport by where the session's workspace is: an
**exec relay transport** to a host, inside a customer's wall or on a VM
of the cloud pool ([The Exec Relay
Transport](#the-exec-relay-transport)), or a **direct transport** to a
workspace on the runner's own machine, such as a container beside it.
The engine sees one transport interface either way.

> **Principle:** The brain runs in the platform, and a lost claim stops
> a runner's writes, whatever its clock says.

## Placement and Workspace Hosts

### Placement

**Placement** is part of a session: the cloud pool, or a customer's
**host pool** (one or more hosts inside their wall that share labels),
in a region. A session pinned to a host pool waits, visibly, while no
host in the pool is online. It never moves to the cloud unless a
principal changes its placement, because a team pins a machine for a
reason: a device, a license, a build that must stay local.

A session's workspace has three places. It has none when its kind asks
for none, and runs with no workspace tools. It is the cloud's, a VM of
the cloud pool when its kind asks for one, from any client. Or it is
**local**: the person who starts the session serves it from their own
machine, through their own client, for as long as the client runs
([Workspace Hosts](#workspace-hosts)). A local session is pinned to a
pool of one of its own, and waits, as any pinned session does, while no
client serves it.

Placement keeps the checkout, the builds, the devices, and the secrets
inside the wall, never the content the model reads. Every tool result,
source code included, is stored in the platform's history and sent to
the model provider. A tenant that must keep some content inside declares
read deny-lists, which its hosts enforce before a result leaves, and
resolves only to fills eligible for its policy.

### Workspace Hosts

`core`

A **workspace host** prepares workspaces and runs tool calls in them.
The platform runs a pool of them in its cloud, a VM per session
([The Cloud Pool](#the-cloud-pool)), and a customer installs the same
program inside their wall. A host outside the cloud is a client
of the gateway, like the CLI, never a process of the platform's
deployment. It opens every connection outward; the platform never calls
in. The one request it carries in is a viewer's to the port its
workspace's kind declares, and it fetches that one over a connection it
opens too ([A Workspace's Port](#a-workspaces-port)).

- **Its own credential.** A host enrolls once with its organization's
  enrollment token and receives a short-lived, rotating credential of a
  kind and prefix of its own ([The Gateway][g-gateway]). That is the
  executor identity ([Four Identities](#four-identities)).
- **Versioned work.** `exec` work is a public wire type, versioned
  like any other ([Public Types][g-public]). A host states its
  version at every claim, and one below the supported floor is refused,
  since a customer upgrades on its own schedule.
- **Probing.** At startup a host checks that it reaches what it needs
  (its trust store, its proxy, the platform, a sane clock), so a
  misconfigured host fails at startup, never mid-session. It advertises
  its operating system and shell, its capabilities, and only the
  isolation modes it probed, because an overclaimed mode silently
  weakens the sandbox of every session that trusts it. It advertises
  snapshots only at the levels it probed them, for the same reason
  ([A Snapshot Is Durable State](#a-snapshot-is-durable-state)).
- **Pinned claims.** A host is handed only the work pinned to its pool,
  filtered by its identity, never by what it asks for.
- **Owner's ceilings.** A host enforces limits its owner sets and the
  platform cannot raise: the agent projects it serves, its minimum
  isolation, its egress, the paths it lets a result read, whether it
  accepts people's commands, whether it serves its workspaces' ports
  ([A Workspace's Port](#a-workspaces-port)), and the MCP servers it
  starts, each named whole ([Connectors](#connectors)). A refusal
  names the ceiling that refused. A compromised control plane still
  cannot widen what a host does.
- **What it holds.** No database credential, no model key, no history:
  its own credential, its local secret store (keyed by tenant first, as
  every secret is), and the files of its workspaces. The one credential
  the platform issues it is a push token minted per session, short-lived
  and scoped to the session's branch, never the integration's own
  credential.
- **Workspace binding.** A workspace lives on the host that prepared it,
  so its `exec` work goes to that host's lane. A host that is lost takes
  its workspaces with it, since a workspace is a cache, and the next
  loop prepares another in the same pool.
- **A person's own client.** A client serves a session's local
  workspace as a host of the session's pool of one, on a credential of
  that session's tree, never on the person's own: it is handed the work
  of the session, of its sub-agents, and of the instances their checks
  ask for, and no other session's. The platform issues the person who
  started the session a one-use key, and the client trades it once, as
  a VM of the cloud pool does. It runs the host program's own claim
  loop, so the exec relay, the owner's ceilings, and every wall stay
  one; its machine's ceilings are the host's file, which a person
  writes as any owner does. Its workspace is a container on the
  person's own engine, and the container is its wall. The latest client
  serves: a new one ends the one before, and a client ends its host as
  it stops. A client that attaches to a session whose workspace a VM, a
  host, or another person's client holds is told to follow: it streams
  the session and serves nothing, so no workspace has two servers.

### The Cloud Pool

`default`

A session of the platform's cloud whose workspace is a VM runs on a
VM of its own, from the **cloud pool**: one VM per
session, which boots the pool's image, named by the id its cloud gives
it, and runs the same host program a customer installs, with a
container engine inside. The runner reaches it through the exec relay,
as it reaches any host: the VM pulls, and the platform never calls
in. A run claims or starts its session's VM at its first call that
reaches the workspace, so no model call waits for a boot, and a run
that only reads, plans, or answers starts none. A run of a kind that
prepares early ([`agentic_core` The Runtime][e-runtime]) claims or
starts it beside its first model call instead: the call that reaches
the workspace waits only for what is left of the boot, and a run that
reaches none lets the VM go at its end, as any run's end does. A kind
kept by snapshots never prepares early, and the platform refuses one
that says it does as it loads the kind, with its cause: a run that
reaches no workspace takes no snapshot, and an instance no snapshot
holds is never let go ([A Snapshot Is Durable
State](#a-snapshot-is-durable-state)), so its VM would stay running for
no call.

- **Its own credential, for one session.** The pool hands each VM,
  as it starts, a one-use key, and its host trades the key once for a
  credential of the session's own pool. That host is handed the
  session's work and no other session's, whatever lane it reaches.
- **Nothing to steal.** A VM holds no database credential, no model
  key, no history, and no role in the cloud. Its key and its credential
  live in its memory, never on its disk. Its commands hold the VM
  whole: the VM is the session's wall.
- **Closed at its network.** A VM's egress is closed outside its
  guest, to the gateway and what its session's egress allows, never by a
  rule its own commands could undo. Its lookups are closed there too. The
  pool's network is its own, and resolves the names a closed VM needs
  and no other, so no command carries data out in the names it asks. A
  VM whose session chose open egress resolves the rest through a public
  resolver its egress reaches.
- **Its files are its snapshot, never its disk.** For a session kept
  by snapshots, the run's end pushes what the workspace holds, then
  keeps the workspace's directory as the engine keeps a VM's
  ([`agentic_core` Workspace Snapshots][e-snapshots]): measured and
  packed in the VM, refused past its bound before any byte leaves,
  and read out through the relay in parts, each sealed under the
  session's key in the object store. An archive that fails part way
  keeps no part. The VM then goes, and the pool keeps no image of any
  disk: a disk costs about ten times its files, is bound to one zone,
  and is sealed under no session's key. The next loop's VM boots the
  pool's image and takes the files back, so what its commands
  installed outside the directory comes from the image again. A
  restore that fails lets its VM go and touches nothing kept.
- **Kept while its session is active.** A session's archives stay 30
  days after its last activity, by default, then the sweep removes
  them. Its purge removes them, and its key's revocation leaves them
  noise.
- **No host, no compute; its disk stays.** A VM whose host never
  enrolled, was ended, or went silent is stopped, its disk kept, and the
  session's next loop starts it again under a new key, its host with it.
  The sweep destroys no disk a live session's VM ran on: the
  session's release, its purge, or its end does.
- **Bounded, by records.** The pool holds at most a maximum of VMs at
  once, and one tenant at most a maximum of its own, the pool's default
  unless an operator set it one. A VM counts from its start or its
  claim until it is let go, so a VM left running counts too. These are
  records an operator writes, never deploy settings: every claim and
  every refill reads them, and every write records who set what. A
  claim past either maximum starts no VM. Its session waits on the
  resource and asks again, and its park names no count and no other
  tenant's use.
- **Sized by its kind.** A kind asks its VM's size by name, `xs`, `s`,
  or `m`, and gets `s` when it asks none. The deployment maps each name
  it allows onto a machine type, with its CPUs and its memory, and the
  pool's role in the cloud launches no other type. A size the
  deployment does not map is refused for good, with its cause, before
  the loop's first model call, and no VM starts. So is an ask of CPUs or
  memory, which names no machine a cloud runs: a VM is never met with
  another size.
- **Warm, and always let go.** A few VMs may stand started ahead of
  demand, as many as an operator sets, below the maximum, all of the
  default size: a claim of another size starts its own. They name no
  tenant until a session claims one, and serve that session alone. At
  the maximum, a session that cannot take one takes the place of an
  idle one, which goes.
  Every path that starts a VM has the one that lets it go: the run's
  release, the sweep past the grace, a run's end past the VM's age, a
  session or a tenant that is gone, a VM that died, and a purge, since
  a VM left running is money.
- **Idle, it goes after the grace.** After a run, a VM stays for its
  kind's grace, so a follow-up finds it, and is then let go. No session
  has a time budget of its own: the grace bounds an idle VM, and the
  bounds of its loops a busy one.
- **Recycled at an age, between runs.** A VM that serves its session
  across runs keeps every change its commands made, and the image it
  booted, however old. Past a maximum age, 72 hours by default, it goes
  at its run's end, once the run kept its work, and the session's next
  loop starts another, from its kept state when it has one. Nothing
  lets a VM go for its age under a running loop, or before its work is
  kept: a VM kept by snapshots goes at each run's end that snapshots it,
  and never for its age before one does. A warm VM past its age goes
  at the sweep.
- **Its boot is timed, and so is what a claim waits for.** Each cold
  start records how long it took from its start to its host's
  enrollment. Every VM boots the pool's image, and a warm claim records
  none, so that time is what the warm count is set by. Each claim counts
  once, by how it got its VM: a warm one, a new one, the one its session
  held, or that one started again. The warm share of claims is the
  warm-hit ratio. Each claim records its wait once, from the claim
  until its prepare hands the session the workspace. The model's turns
  before a call reaches the workspace are no part of it, so it reads
  what the pool costs even when the VM boots beside them. Each restore
  records its time, by its archive's size in a few classes. These
  readings say which of the warm VMs, the restore, or the image needs
  work.
- **No race between a claim and the sweep.** A VM's host is handed
  its session's work only once it holds the session's workspace. The
  sweep takes a warm VM's record before it destroys the VM, under the
  lock a claim takes, so no claim takes a VM being destroyed.

### The Exec Relay Transport

A tool call to a host, inside a customer's wall or on a VM of the cloud
pool, travels as `exec` work:

1. The engine's tool call becomes an `exec` item whose id derives from
   the tool request's idempotency key ([Identifiers][g-ids]). It carries
   the command or file operation, the tool's effect, the deadline, the
   writer epoch, and the session's isolation spec.
2. The host claims it under a lease, and the claim hands it what it
   runs in the same call. It runs it through its local transport and
   streams output parts back.
3. The host pushes the result, and the control plane stores it under
   the key.
4. The runner writes the `tool_response` from that result.

A file or an output of at most 64 KiB rides in its item or its result,
as what most commands print does. It is the session's content, like the
operation, and is sealed with it under the session's key, so revoking
that key leaves it noise. One past that crosses the store as an object,
by URLs signed for it alone, as every blob does
([Buckets][g-buckets]): a file a write hands its host, a file a read
uploads, and what a command printed. The item names each object, its
size, and its digest, and the result names what its host uploaded the
same way, so a result stays bounded whatever the command printed. An
object is sealed under a key of its own, which the item keeps under the
session's key, so revoking that key leaves the object noise too. Nothing
of a file reaches a workspace, or the runner, until it matches its
digest, and a result whose inline bytes miss theirs is refused. A file
leaves the store once its item settles; an output is the item's record,
and goes with it. A command whose output rides in its result, and which
ends before its first part is sent, sends that output there alone.

<!-- agents-only
The bound is the scaffold's `INLINE_BYTES` (`exec_relay/types/exec.py`).
A write's file rides inline only to a host that reads `exec` work at
`INLINE_VERSION` or later; the detail's `inline` names what the runner
that sent the item reads in a result, which the item records as that
runner sends it (`reads_inline`), and a host sends nothing inline past
it. The claim's
`detail` comes from the gateway's hosts service, by work kind
(`details`).
-->

A host also holds one long-lived outbound stream to the control plane,
which carries wake-ups, cancels, interrupts, deadline cuts, and lease
revocations, so a command starts at once and stops at once. The work row
stays the record. A person's terminal is a recorded terminal session over
the same stream, never a remote desktop.

The runner that waits on an item is woken the same way. Each part and the
result wake it as they land, and it reads the item at once, so a call
ends when its command does. A wake names the item alone and wakes no
other runner; the runner reads the item as it always does. Its own slow
timer is only the fallback for a wake that never comes.

<!-- agents-only
The wake is the engine's `Topics.STREAM_APPENDED` of kind
`exec_relay.exec_output`, its group the item's id. The scaffold's
`exec_relay/impl/manager.py` sends it, and its `watch` waits on it;
the runner's wait is `TransportRelayImpl._wait`.
-->

Because an item is keyed, a run that resumes after a crash attaches to
the first execution, or reads its stored result, and never starts a
second one. An item whose lease expires is requeued only when its effect
is `read_only` or `idempotent`, and only to the host that holds its
workspace; an `unsafe` one completes `interrupted`, outcome unknown.

The runner measures each item it sends by its phases, once it reads how
the item ended. It is **queued** from its send to its claim, the host's
wake included. **Detail** runs from the claim to the host's read of the
item, at once when the claim hands it, and **start** from that read to
the command's start, the
workspace's prepare and a write's download included. Then comes the
**command** itself, then
**store**, from the command's end to its result stored, its uploads
included. **Read** runs from the result stored to the runner's read of
it. The item's **overhead** is its time from the send to the read, less
the command's own: what the relay costs a call. The host times its
parts by its own clock and sends them in the result it already pushes.
Those times are a measure alone. The platform keeps them only while they
fit the time it held the item and end by its deadline. A result whose
times are missing or do not fit settles as it would without them, and
records its queue and its read alone.

<!-- agents-only
The scaffold's runner observes each phase in
`acme_exec_relay_phase_seconds`, by phase and operation, and the
overhead in `acme_exec_relay_overhead_seconds`, by operation
(`infra/observability.py`); the rules are `exec_relay/rules.py`'s
`host_times` and `phases`.
-->

> **Principle:** Hosts pull; the platform never calls in. A host
> advertises only what it probed, claims only what is pinned to it,
> holds its owner's ceilings, and never repeats an unsafe call.

## Workspaces and Isolation

### A Workspace Is a Cache

A **workspace** is the checkout the tools work on: a session branch,
inside the instance a host prepared. The branch, its commits, and the
artifacts live elsewhere. After a loop, the instance stays warm for its
kind's grace so a follow-up can reattach; then it is released. No grace
runs past the provider's prompt-cache life, since a later follow-up
writes its cached prefix again anyway. The one hold past the grace is a
viewer's live handle to the port the kind declares, bounded by its own
ceiling ([A Workspace's Port](#a-workspaces-port)). It is
released at once when the session is archived or cancelled, handle or
not. A session that merely exists holds no machine.

Before an instance is released, uncommitted work is committed to a
snapshot ref and pushed, and the next loop that reaches the workspace is
told about it, before the call that reached it runs. When a
session's branch has vanished, the platform rebuilds it only when it
knows why (a merged or closed pull request). Anything else fails loudly;
nothing restarts silently from the default branch.

### A Snapshot Is Durable State

`optional`

Some sessions must resume on their whole machine: the tools they
installed, a local database, the files they generated. For them, a
**snapshot** of the workspace is durable state, like the branch and the
artifacts ([`agentic_core` Workspace Snapshots][e-snapshots]). The
workspace itself stays a cache.

- **Who chooses.** An agent kind says `cache`, the default, or
  `snapshot`. An agent project narrows it: one that keeps its sessions'
  workspaces as caches makes each of them a cache. A session that keeps
  no content at rest keeps no snapshot, so a kind kept by snapshots is
  refused for it when it is created.
- **What it holds.** What the workspace's commands wrote that its next
  start does not bring back: the whole filesystem of a container; the
  directory alone of a VM, whose every start boots its image or its
  base; and on a bare host the directory alone, where its host's
  provider takes one. No process is held; each starts again. No
  credential is held: what the broker attached is taken back first, and
  a snapshot that holds a secret's value is refused.
- **When.** The run that holds the workspace snapshots it at its end,
  before its instance goes, and its release pushes uncommitted work to a
  snapshot ref as any release does. An instance no snapshot holds as it
  stands is never let go, so a kind kept by snapshots never prepares
  its workspace early ([The Cloud Pool](#the-cloud-pool)). The next loop
  starts from the latest snapshot, and the restored tree stands: the
  session's branch is not brought over it. A person who takes control
  gets that tree too.
- **Where it lives follows the wall.** A workspace in the platform's
  cloud, a VM of the cloud pool's included, keeps its snapshots in the
  platform's object store, sealed under the session's key. A workspace
  on a customer's host keeps them in that host's own store, inside the
  wall.
  Their bytes never cross: the platform records the reference and the
  hash alone, and a host of the same pool whose store holds one restores
  it. A snapshot kept on one side of the wall never restores on the
  other. A sub-agent forked from a workspace on a customer's host starts
  from a copy that host takes at the spawn and keeps as the child's.
- **Probed, or it waits.** A host advertises snapshots at a level only
  when its probe showed it can keep one there. A session kept by
  snapshots and pinned to a pool with no such host waits on the
  resource, and says why. It is never prepared as a cache in its stead.
  A provider that can never keep one refuses the workspace for good,
  with the reason.
- **For how long.** A snapshot is content. When a session's content
  expires, its key is revoked, or the session is purged, its snapshots go
  from the object store and from each host's store that keeps one, and
  their records go with them. Those of a session of the cloud pool go
  too once the session has been idle past their bound
  ([The Cloud Pool](#the-cloud-pool)).

### An Agent Project's Workspace Base

`optional`

A software engineer works with no network, so it cannot install what its
work needs, and open egress would make every command after its first
tool result wait for a person. An agent project names its **workspace
base** instead: an image, the commands that set it up, and the package
registries the setup reaches. The platform builds it once and keeps it
as a snapshot, and each session of the agent project starts from it,
sealed. It is the engine's base ([`agentic_core` Workspace
Snapshots][e-snapshots]), as an agent project names it.

- **Who chooses.** The agent project, set by whoever writes the tenant's
  configuration. An agent kind takes its agent project's workspace base
  only from a version that says so, as the platform's software engineer
  does. A kind that takes none, and an agent project that names none,
  work as before.
- **Pinned with the session.** A session pins the workspace base its
  agent project names when it is created, and keeps it. A changed
  workspace base is another one, built again for the sessions created
  after it. A session already running keeps the one it started on.
- **Built where its workspaces run.** In the cloud, the runner's
  provider builds it and keeps it in the platform's object store, under
  the tenant. On a customer's host, that host builds it and keeps it in
  its own store, inside the wall, as it keeps a snapshot. One build
  serves the agent project on each side, and the hosts of a pool share
  one when they share a store.
- **The setup reaches registries, the workspace nothing.** A setup that
  names a registry runs with open egress, the agent project's recorded
  choice, and one that names none reaches nothing. A workspace on it
  keeps its kind's egress; the software engineer's is none. A host
  whose owner closed egress refuses a setup that reaches out.
- **Its checks run on it.** A validation of a session's work runs on a
  new instance of the workspace base the session pinned, never on its
  workspace, and with no egress: the checks find what the setup
  installed, and reach nothing.
- **No agent, no secret.** The setup runs the agent project's commands
  alone: no model, no secret, no platform credential, and nothing of the
  tenant's records. A workspace base whose snapshot holds a secret's
  value is not kept.
- **A failed setup keeps nothing.** In the cloud, the loop ends with the
  failing command and its exit code. On a host, it waits on the
  resource with them, since another host may build it. The next build
  starts again.

### Isolation Levels

`default`

| Level | Separates | Typical use |
|---|---|---|
| A microVM or VM per session | Filesystem, processes, network, and kernel, across sessions and tenants | The cloud's level, on a VM of the cloud pool |
| A container per session | Processes and filesystem; the host kernel is shared, unless a user-space kernel stands between | Validation executors; a customer's laptop |
| A directory on the host | Only what a dedicated user and the directory separate | Work that needs the host itself: GUI tools, GPU drivers |
| A twin | Nothing; it plays the lifecycle for tests and says so | `local` only |

### Pinned, Probed, Refused

`core`

A session's isolation is pinned when it is created and enforced by the
host. A spec its placement can never meet, such as a VM size the cloud
pool's deployment does not map, is refused before the loop's first
model call, with its cause, and nothing is made. The workspace is
prepared at the first call that reaches it, or beside the run's first
model call for a kind that prepares early, and only the call that
reaches it waits. A host that cannot provide it now refuses the
`workspace` work, and the loop parks on `resource` at the call that
reaches it, the call open, until a host in its placement can. Every
level runs from a process environment stripped of every platform
credential. The cloud never runs a session
directly on a shared host, and a bare directory exists only inside a
customer's wall.

A bare-directory workspace runs as a dedicated, unprivileged user that
cannot read the host's credential, its secret store, or another
workspace. A host that cannot enforce the session's egress for that user
refuses the session, as it refuses any isolation it cannot provide.
Concurrency follows isolation: a host that offers only a bare directory
runs one session at a time, unless its owner says otherwise.

### Egress

A workspace's egress opens outward only, to a per-agent-project
allowlist that names destinations and methods: source control, through a
credential scoped to the session's branch; package registries,
read-only, through a vetting mirror; the platform's endpoints. Open
egress is an explicit policy choice, recorded. A workspace never reaches
the platform's internal network or a cloud metadata endpoint. No surface
renders a URL from agent output as a fetch, such as an image in a
comment or a mirror. The one way in is a member's request to the port
the kind declares, which the workspace's host carries over a connection
it opened; it widens no egress ([A Workspace's Port](#a-workspaces-port)).

> **Principle:** A workspace is a cache of durable state, and its
> snapshot is durable state, kept on the side of the wall where it
> lives. Isolation is pinned, probed, and refused; never weakened.
> Egress is an allowlist of destinations and methods.

## Watching and Steering

### Live Streams

The engine streams everything ([`agentic_core`
Streams][e-streams]); the platform carries it on two
paths:

- **The realtime channel** carries every change as the guideline's hint
  and record ([Realtime at the Edge][g-realtime]): a stream opened or
  completed, a status changed, a loop started or ended.
- **The live read** carries content, and it is a read, never a push. A
  viewer is handed a short-lived, scoped handle, the way a browser app is
  handed a presigned URL ([Client Rendering][g-client]), and reads an
  open stream from the part it last saw.

A live part is a cache whose loss costs nothing, because the step or
tool output it adds up to is the record. The stream service holds a bounded
buffer per open stream, which is all the state a lightly stateful service
may hold ([Stateless vs Stateful Services][g-stateful]). A late viewer of
a tool output reads its bytes so far; a late viewer of a model stream sees
the buffered tail. A video stream is an index of encoded segments, and a
slow viewer drops the oldest, never the newest. The live view is a
window onto the evidence, never a second world beside it.

### A Workspace's Port

`optional`

An agent kind may declare one port its workspace serves, such as the
server its agent runs to show what it builds. A member of the session's
tenant reaches that port from a browser, live, the way a viewer reads a
stream ([Live Streams](#live-streams)): by a short-lived, scoped handle,
through the gateway, over a connection the host opened. Nothing is
deployed, and no door opens into the host. The platform refuses a
declared port no server can take as it loads the kind, and one declared
by a kind that runs in no workspace.

- **A handle, minted by the API alone.** A member who may read the
  session asks the API for a handle, and the API mints one only for a
  session whose kind declares a port, and whose workspace a host that
  serves ports holds. It names the session, the port,
  the viewer, and when it expires, ten minutes on. It is signed for this
  purpose alone, so a live read's handle never reaches a port, and a
  port's handle reads no stream. A member removed from the tenant is
  refused at the next mint, and reaches the port for what is left of a
  handle they hold, and no longer.
- **An origin of the session's own.** What the port serves is the
  agent's work, and it runs in the viewer's browser. So it is served at
  a host name that names the session, under a domain the deployment
  sets for ports, never at the API's origin or the portal's. The first
  request carries the handle. The gateway answers it with a cookie that
  holds the handle on that origin alone, for no longer than the handle
  lasts, and sends the viewer on without it.
- **Refused at the gateway.** The gateway checks the handle's
  signature, then its expiry, then that it names the session the host
  name names, that the session's kind still declares the port it names,
  and that a host that serves ports holds the session's workspace. A
  request that fails
  any of them is refused there: no handle, a lapsed one, another
  session's, another tenant's, or one for another port. None of its
  bytes reaches a host.
- **The host dials out; it never listens.** The gateway asks the host
  that holds the workspace over its control stream. The host fetches the
  request, and sends the answer back, over connections it opens outward,
  as it opens every other ([Workspace Hosts](#workspace-hosts)). It
  passes the request to the declared port of that workspace alone, never
  to another port, another workspace, or its own network, and only when
  its owner's ceilings let it serve a port at all. A host says so as it
  starts, and the platform asks no other, so a host of a release before
  ports is never sent a request it cannot read. HTTP passes,
  and so does a WebSocket, which a dev server's live reload uses. A
  connection lasts no longer than the handle that opened it; the viewer
  opens the next with a new one. Each of the host's connections carries
  a keepalive while the request is quiet, so no idle timeout on the way
  closes it, and one that breaks ends the request at once: the viewer's
  socket closes, and its page opens the next.
- **Egress is unchanged.** The relay carries a viewer's request in and
  its answer out, and opens nothing for the workspace. What the
  workspace's commands reach is still its allowlist
  ([Egress](#egress)).
- **A handle holds the instance.** While a handle is live, the session's
  instance stays past its kind's grace, so a preview never dies while a
  person watches it. Once the last handle lapses, the instance goes at
  the grace's end or the handle's, whichever comes later. No handle
  holds it more than an hour past the session's last loop, and archiving
  or cancelling the session releases it at once, handle or not ([A
  Workspace Is a Cache](#a-workspace-is-a-cache)).

<!-- agents-only
The handle is the watch's (`om/watch/rules.py`), signed under the live
read's key, and a kind's port is `ProductKinds.ports`. The gateway's
side is `gateway/ports.py`, which the served app puts ahead of every
route for a session's host name; the host's is `apps/host/ports.py`. A
relay's frames cross between API processes on the shared cache's
streams (`om/watch/impl/relay.py`). The hold is the binding's
`held_until`, which the runner's sweep reads
(`agent_session_runner/workspaces.py`).
-->

### Steering

A message from the portal, the CLI, or a chat surface reaches the
session's inbox over the API, and the engine delivers it at its next
model call ([`agentic_core` Steering][e-steering]). A
chat message counts as a principal's only when a chat user mapped to a
platform user addresses it to the agent; everything else relayed from
chat is data.

A second start leaves an open session as it is: it is another session
beside it, with its own history. A start sent again under the same key
answers the session it began ([`agentic_core` A Session Never
Ends][e-never-ends]). A person who wants the open session to change
course steers it.

### Take Control, Give Back

Sometimes a person needs their hands on the work. They **take control**:
the agent stands down, its loop parked on a hand-over, and the session,
its workspace, and its evidence stay as they are. The person's commands
run as `exec` work on the host that holds the workspace, through the
same transport and the same stripped environment, recorded as runs
attributed to that person. When they **give it back**, their summary
becomes a message the agent reads on resume. A remote desktop would give
the person everything and the platform nothing: no record of what ran,
by whom, with what result.

The environment is the holder's alone. Only they run commands in it and
give it back, and every other member sees who holds it. Any member who
may write can still **end the run** instead: a cancel ends the loop
`cancelled`, a held hand-over too ([`agentic_core` Taking
Over][e-takeover]). Wherever the platform offers a person a resume, it
offers that cancel beside it ([Long-Running Orchestrations][g-lro]).

### Mirrors

`optional`

A session's progress may be mirrored into another product's agent
surface, such as an issue tracker's: thoughts, actions, questions, and
the outcome, coalesced and throttled. A mirror subscribes to the stream.
The session never waits on it and never depends on its being reachable.

## Work In, Results Out

### Intake

External events arrive through the guideline's inbound queue
([Queues][g-queues]); the platform adds the routing.

### Feedback Routing

An event finds its session by the pull request, the branch, or the
session id it names. Only some feedback wakes the agent:

| Arrival | Effect |
|---|---|
| A principal's message | Wakes; unarchives an archived session |
| A comment on the agent's work by a mapped user who may instruct the session | Wakes, as that principal's message |
| Any other person's comment | Wakes, as data |
| A ticket reopened or reassigned to the agent | Wakes |
| A bot's comment, a line of CI output | Waits in the inbox, read at the next model call |
| A failing check | Wakes |
| A passing check | Waits |
| A person's push to the agent's branch | Hands the session over: the agent stands down rather than fight them |
| Anything for an archived session | Recorded only |

### Twins and Provenance

Every integration has the guideline's twin, which names its provenance
on every record and refuses to run outside `local` ([Twins for External
Services][g-twins]). Gating suites run twins and the scripted model
provider. Acceptance and benchmarks run as a non-gating job, as the
guideline's own benchmark does: integrations as twins, the model on real
providers. The platform carries provenance one step further, into
evidence ([Execution Records](#execution-records)).

### Agent Automations

**Agent automations** turn events into bounded work. A trigger, an event
with filters or a schedule, leads to an action: start a session, or
message a standing session (a CI triage session, say). A message action
is refused while its agent automation is enabled, until a run's cap can
end with its run, since a standing session outlives the run. A product
adds actions of its own, each with a check that says when the work it
started ended, so its run stays at work until then. A product's action
may also refuse the person who writes the agent automation, or the
principal it is set to run as, so one its firings would refuse is never
saved, and that person hears why when they can fix it. An agent
automation runs as its creator or as the tenant's agent automation
principal, and has limits of its own: a cost cap, a rate, a concurrency,
and whether to queue when limited. An agent automation ignores the
events its own sessions caused, unless it declares otherwise, and a
chain of agent automations stops at a hop limit, so an agent's comment
cannot start an endless chain. Every firing is a recorded run. A firing
while a run is open starts another beside it, as the agent automation's
limits allow: it starts, queues, or is refused. An event delivered
again, or a schedule's slot met again, answers the run it made.

### Agent Playbooks and Agent Knowledge

**Agent playbooks** are a team's procedures as versioned, executable
briefs: what is needed, the steps, the safety requirements, the approval
gates, the success measures, and what is forbidden. They follow the
[Agent Skills](https://agentskills.io/specification) format, with their gates
in a namespaced metadata extension, so a brief runs in any agent that
reads the standard. Only a person publishes an agent playbook. A
principal invokes one into a session they may instruct, from the API,
the command line, or the session's page, and an agent automation's start
invokes one into the session it starts. Its brief arrives as that
principal's message, and its gates compile into the session's policy,
where they can only narrow it.

A person who manages the tenant may also pin an agent playbook to an
[agent kind][e-kinds], for the tenant or for one agent project, as the kind's
**kind manual**: the standing instructions of every session of that
kind. It is one noun, invoked as a procedure or pinned as a kind manual.
Each session of the kind made after the pin, a sub-agent and a hand-over
among them, pins the kind manual's brief as its [standing
text][e-rendering]: whole in the system layer of every request, before
and after every compaction, and cached with the kind's prompts. Its
gates narrow the session's policy as an invoked agent playbook's do. A
pin names one version, and a session keeps the kind manual it was made
with: a later pin reaches only the sessions made after it. The kind's
own manuals come first in that standing text ([The Agents a Platform
Ships](#the-agents-a-platform-ships)), and a brief that would not fit
after them is refused when it is pinned.

**Agent knowledge** is recalled into a session when its trigger matches,
so a new session does not rediscover its environment. It renders as
data. An agent may suggest agent knowledge, and a person reviews it
before any session recalls it, so one session cannot plant instructions
for the next. A kind's own entries ship in its folder, reviewed as its
code is, and reach only the sessions of that kind.

An agent playbook and a reviewed entry are a tenant's **levers**: texts
written for people that an agent then follows. A lever is read as a
person publishes it, by checks that call no model, for what makes an
agent spin: a phrase repeated until it looks load-bearing, a must and a
must-not on one subject, a tool no kind it reaches holds, a retry with
no stopping condition, a brief longer than a session holds whole. A
finding advises and never refuses the publish; it is kept with the
version it read. Afterwards, an operator reads which levers the
sessions that stalled reached, the kind manual each was made with among
them, against the sessions that did not reach them, from the steps'
headers alone. The same checks read a connector's tool
descriptions as a person reviews them ([Connectors](#connectors)).

### Connectors

`optional`

A **connector** is a tenant's own MCP server, which its agents take as
a toolset ([`agentic_core` Agent Kinds][e-kinds]): a tracker, a wiki, a
cloud's read API. A person who manages the tenant connects one, reviews
the tools of it a session may call, and attaches it to a kind, for one
agent project or for every session. A session of that kind holds it as a
toolset, deferred until its agent loads it unless it is attached
otherwise.

- **Reviewed, then pinned.** A person binds each tool at the definition
  they read, pinned by its hash, and gives it its class and its effect,
  since what a server says of its own tool is a hint. Each call lists
  the server again and refuses a tool whose definition moved, so a
  server's change never reaches a model before a person reviews it.
- **Still within a session.** A session pins its connectors as its first
  run begins. A later review or attachment reaches the next session, so
  a session's tool definitions never move under it. A tool a person
  withdraws, or reviews again, stops at its next call in every session.
- **On its session's side of the wall.** A server on the internet is
  called from the platform's cloud, for the sessions there, and its
  credential is the tenant's secret, resolved at the call. A server
  inside the customer's wall runs on the tenant's host, which its owner
  configures, for the sessions placed there. Its call is `exec` work to
  the host that holds the session's workspace, its credential stays in
  that host's store, and the platform never opens a connection to it.
- **The cloud calls the internet.** An address the platform's cloud
  calls is public: never this host, a private network, or a link-local
  one, whether it is named or resolved.

What a server answers is data, quoted as any tool's output.

### Park Alerts

A park that needs a person notifies whoever can clear it (the requester,
eligible approvers, a budget's owner) on their channels, with a link to
the one action that clears it.

> **Principle:** Only some feedback wakes the agent, and only a principal
> instructs it. An agent playbook narrows policy; agent knowledge a person has not
> reviewed is never recalled.

## Evidence

The result is not the work product. It is the evidence that the work
product does what was asked, at the version delivered.

### Execution Records

`core`

Every execution is a record: the version it ran against, whether the
tree had uncommitted changes, the run image (an image digest, the
toolchain), the host and isolation it ran under, the check and its
version, its parameters, metrics, timing, outcome, and its artifacts,
each with a hash and a provenance. Every dependency an execution relied
on carries a **provenance**: `real`, `twin`, `double` (a test double), or
`unavailable`. A double is never validation, and twin evidence is never
reported as real. Hypotheses and findings are records too, each linked
to the runs that support or refute it.

### Validation Policy and Protected Checks

Each agent project declares a **validation policy**: which checks must
pass, at what grade, for which kinds of change, for a success to count.
The checks, their fixtures, the policy itself, and every path that
changes how tests are found or how the runtime starts are **protected**,
by pattern: the agent cannot edit them, and a change that touches one
voids validation.

Validation never runs in the agent's workspace. It runs on a fresh
executor, from the delivered commit, with the checks, fixtures, and
runner taken from the protected source, under an environment the agent
did not set. The executor writes and hashes the results, and the gate
accepts only results whose provenance names it.

A **baseline** of the same checks is recorded at the base version before
any change. For an intermittent defect, the baseline reproduces it at a
measured rate. A check nobody ran is a claim, not evidence, as the
guideline says of a negative control ([Tests][g-tests]).

### Statistical Evidence

`core`

Intermittent behavior needs repeated trials, and a rate is never shown
to be zero, only bounded. A claim about a rate reports a one-sided exact
or Wilson bound at a declared confidence, never a normal approximation,
which collapses at zero failures. The trial count, or a sequential test
valid under optional stopping, is declared before the trials. The gate
counts every trial at that version, run at the check version the policy
declares, and an aborted trial is classified by a declared rule, never
dropped. Candidate and baseline trials interleave on the same host, and
a claim across many scenarios corrects for the number of comparisons.

<!-- agents-only
With zero failures in n trials, the one-sided 95% upper bound on the
rate is about 3/n, so bounding a rate below 1% takes about 300 clean
trials.
-->

### The Result Gate

`core`

Work completes through one gated tool ([`agentic_core` Done Rules and
the Result Gate][e-gate]).
It records the outcome (succeeded, failed, or inconclusive), the report,
the uncertainties, and the runs each claim cites. It refuses a success
that changed the work product unless a baseline came first and the
validation policy passed at the committed head, with a clean tree, on
results its executor wrote. A baseline comes first when it ran at the
work product's base before its head was validated; acceptance holds the
same rule, and a session whose base moves takes one again. A run counts
only at the version of its check the policy declares now, so a policy
that changes a check asks for the head to be validated again. A run that
validated nothing gets no exemption; it is inconclusive.

### The Results Contract

The platform defines the protocol, never the runner. A check is
declared: a command template, its kind, the capabilities it needs, and
the version of the results schema it writes. A run writes a strict,
versioned results file and streams its cases as they finish. A
compatibility check refuses a run before anything runs. One
collector serves every place a check can run.

### Acceptance and Benchmarks

**Acceptance** judges an agent's work the same way. The objective hides
its root cause. A hidden suite must pass beside the visible one, and the
result is judged by behavior, so any valid fix passes. The head's code
runs apart, as its own user, and leaves answers, never verdicts: the
hidden suite's runner decides each case from them, outside the head's
tree, and never loads that code. Editing the checks or the system under
test is forbidden and checked. No surface the agent reads (prompts, agent
knowledge, tool sources, evidence, pull requests) mentions the hidden
suite, and a scanner checks every one. The harness judges the chain of evidence (a failing baseline, the runs, the
hypotheses resolved, a clean validation, a cited report), never the
presence of files.

**Benchmarks** follow from it: preserved runs, judged scores, their cost,
and regressions flagged against a baseline, each pinned to the fill set
and agent-kind version that produced it.

> **Principle:** The result is the evidence. Validation is declared,
> protected, run apart from the agent, and checked at the version
> delivered.

## Trust

### Four Identities

`core`

The engine names the actor on every step, the principal on inputs and
tool calls, and the spender on model requests ([`agentic_core` Who Is
Who][e-who]). The platform adds the machine,
and keeps four apart. Confusing any two is a defect.

| Identity | What it is | Example |
|---|---|---|
| **Executor** | A machine's credential | A workspace host's key |
| **Principal** | On whose behalf, and with what authority | The person who asked; an agent automation's creator; a service principal the tenant granted |
| **Spender** | Who pays for a model call | The author of the latest principal input the model received |
| **Actor** | Who acted | The software engineer agent in one session; a person; the engine |

An audit entry shows all four, so "which agent did this, for whom, paid
by whom, on which machine" has four answers. The agent holds no
authority of its own, and the plumbing runs under the context the
guideline's claim builds ([The Work Queue][g-workq]). So a session whose
creator left the tenant
is still recovered, and if its steady principal is no longer valid, its
tool calls park until a person assigns another.

A person's approval from chat counts only when the person clicking maps
to a platform user holding the approve permission, and it is audited as
that user.

### Untrusted by Default

Text from outside is data ([`agentic_core` Only a Principal
Instructs][e-principal]). A comment,
an issue, a chat message relayed by an integration reaches the agent
quoted and labelled, never as an instruction: the engine renders it so,
and the platform sets its origin. A principal speaks only through the
portal, the CLI, the API, an agent automation, or a mapped user
addressing the agent in chat or on its work.

### Secrets by Placement

`core`

An environment secret is declared by name on an agent project, with the
variable a command sees and a scope. The platform stores names
only. Where it can, the executor brokers the secret outside the
workspace; otherwise the machine that executes the call resolves it from
its own store, short-lived and scoped, injects it into that one process,
redacts it everywhere, and audits its use by name ([`agentic_core`
Secrets Never Enter a
Step][e-secrets]). A cloud secret
never reaches a customer's host; the per-session push token is minted
for it ([Workspace Hosts](#workspace-hosts)). A workspace never holds a
platform credential.

A process's own credential is injected at start
([Secrets][g-secrets]). One that reaches into every tenant's own
systems, where nothing at the provider fences one tenant from
another, and would give its holder reach it lacks, is held by an
internal service of its own instead ([Custodian
Services][g-custodian]). The forge's App key is one,
since one App serves every tenant's repositories. A runner, which
reads what tenants and the internet send, never holds it, and neither
does the gateway's process, which answers the internet. They reach
the forge through that service, behind the integration interface they
call today. The service exposes only the forge's operations the
platform uses. It holds the App's own credentials, its key and its
OAuth client, and no other outside credential. Like every process, it
also holds the platform's own: its database credential, and the
verifier of the internal credential it is called under. It checks
there, from intake's mapping of installations to tenants, that the
installation belongs to the caller's tenant. Until it runs, a
deployed process refuses the key. A model key stays in the runner: it
reaches spend, never a tenant's data, each call it signs is on a path
a person waits on, and the budget gate bounds that spend before the
call. The identity provider's key stays where it is used. The
gateway's process already issues every tenant's sign-in, so the key
adds no reach it lacks. The maintenance worker, which deletes a
person at the provider, answers no one on the internet.

### The Tenant's Provider Keys

`optional`

A tenant's own provider key is a secret too. Each rotation mints a new
reference, so a client cached by reference never serves a rotated key. A
key is probed when it is saved. The tenant sees who added it and when it
was last used, never its value. A refused key parks the sessions that
need it.

### Exfiltration

The rule of two ([`agentic_core` Bound What a Convinced Model Can
Do][e-convinced]) is
enforced by policy, never hoped for. The platform sets the untrusted
mark from the origin of what a session reads, and the egress allowlist
([Egress](#egress)) is what makes "beyond its allowlist" checkable. A
session's own branch and its pull request on the tenant's bound
repository are its work product, never an outward write.

### Operator Access

An operator reads a tenant's sessions only through the operator plane,
naming the tenant ([The Operator Context][g-operator]). Opening a
session's content takes an operator permission of its own, which `read`
never implies, so shape is an operator's to read and content is not, by
default.

> **Principle:** Executor, principal, spender, and actor are four
> identities, and the agent holds no authority. A secret is resolved
> where it is used, and a cloud secret never crosses a customer's wall.

## Money

The engine meters every call and gates it before it starts
([`agentic_core` Bounds and
Budgets][e-budgets]). The platform
supplies everything behind the gate.

### Metering and Limits

**Metering** collects the engine's usage records, one per model call or
spending job, and one aggregation serves every view of them: a
dashboard, a list, a cap. **Limits** are budgets over a scope (person,
agent project, team, tenant, or one agent kind's sessions in the tenant)
and a window (hour, day, week, month, or custom). A kind's limit names
the kind, and binds that kind's sessions in the tenant that sets it and
no other spend. Days and weeks follow the tenant's time zone, months
follow the billing period, and a change of time zone never manufactures
budget. A limit counts settled spend plus open holds, and a one-time
raise applies to the current window only.

### Spend Units, Charges, and Agent Billing

Beside native usage and reference cost, the platform defines a
**spend unit**: a token unit weighted by cost, so a unit plan can include
usage across models and providers without promising dollars or a token
count. The weights are the platform's to publish. The **charge** is what
a tenant is billed.

**Agent billing** keeps spend accounts, versioned unit plans, and an
append-only spend ledger. A hold draws on buckets in a fixed order: the
unit plan's included units,
granted units, prepaid credits, and an enterprise line of credit.
Prepaid and postpaid differ in which bucket pays, never in the path a
call takes. Credits count only after the payment provider's signed
confirmation, and a top-up never raises a limit.

### Rate Limits Are Not Spend Limits

A rate limit governs how fast; a spend limit governs how much. A rate
limit throttles, queues, or parks the session on the provider, and no
top-up relaxes it. A spend limit parks the session on its budget. They
are evaluated apart, and neither is ever reported as the other.

### Outages and Anomalies

The platform shares the guideline's outage signal across its runners
([Composition by decoration][g-decoration]), one mark per provider and
credential, in the shared cache. A session that reads a mark parks on
the provider, the engine's park, so it meets a known outage in a second
([`agentic_core` Provider Errors][e-provider-errors]). An unreachable cache is a
declared degraded answer: calls proceed, and each session's own
retries and its park on the provider hold. A tenant on its own key has a signal of its own, and a
billing or credential error on that key parks only its sessions. An
**anomaly guard** parks a call for a person when its expected cost is
far above its session's norm, and pages the operator.

### One Price Source

`core`

Every hold, settlement, and charge posts to one ledger, and a cap and a
bill read the same price, from the same versioned table. The platform
fails closed for spend: when it cannot tell who pays, nothing
is spent, and an unreadable funding mode never falls back to the
platform's key.

> **Principle:** One gate, one ledger, one price source. Rate and spend
> are different limits, and neither is reported as the other.

## Models Are an Agent Fleet Decision

The platform is the expert on which model serves which task. It answers
with a **matrix**: for each environment, model size, model role, agent
kind, plan tier, and workload class, a fill ([`agentic_core` Roles and
Fills][e-roles]). The most specific row
wins, and a row that matches everything is required, so every question
has an answer.

- **Versioned and published.** The matrix is edited as a pending version
  and published. A running session keeps the version it started with
  until it switches explicitly.
- **Qualified first.** A model enters the matrix only after its price
  does, and only after a benchmark run passes for the model roles it
  will serve. Benchmarks never gate a code change; they gate a matrix
  release.
- **A kind asks a size, never a model.** In a version that holds a row
  for the model size a kind asks of a role, the role takes a row that
  names the kind first, then the size's row before the role's, so a new
  kind needs no row of its own. In a version that holds none, the role
  resolves as one asked no size. A version is published only with a row
  for each size a kind asks.
- **Tenants choose only among qualified fills.** By default a tenant
  never names a model. A tenant on its own keys may override the fill for
  a model role, among qualified fills from providers it holds keys for.
- **Eligibility filters resolution.** A tenant that requires zero data
  retention, or a region, is resolved only to fills that support it,
  fallbacks included.
- **Retirement.** When a provider retires a model, sessions on it
  re-resolve at their next loop, with a `switched` step.

*Example:* a spike of cache misses on the operator dashboard traces to
the matrix version just published, before the bill shows it.

## The Agents a Platform Ships

One loop, many kinds ([`agentic_core` Agent
Kinds][e-kinds]). A platform ships a few, each a
profile with its own powers, built from the platform's **toolsets**:
groups of tools a kind takes whole. A kind also asks a model size of
each role it calls, and holds its workspace warm for a grace of its own
([A Workspace Is a Cache](#a-workspace-is-a-cache)). A product adds
kinds the same way, as data, and the models and the rhythm follow. A
tenant adds toolsets of its own to a kind: its connectors
([Connectors](#connectors)).

Each kind is a folder of its own, as the engine keeps one: its typed
versions, and each version's prompt in Markdown, pinned by its digest.
Beside them, the folder ships the kind's own texts. Its **manuals**
open the standing text of each new session of the kind, before the
kind manual its tenant pins. Its **wiki** is agent knowledge its
sessions recall, search, and read beside the tenant's ([Agent Playbooks
and Agent Knowledge](#agent-playbooks-and-agent-knowledge)). Both are
the kind's, never a tenant's: no tenant edits or erases them, and a
session of another kind never reaches them. The gate reads each one
with the checks a lever gets, and fails on what they find. A product
keeps its own kinds as folders the same way.

- The **software engineer** takes an objective to a validated,
  reviewable change. Its workspace has no network and starts from its
  agent project's workspace base ([An Agent Project's Workspace
  Base](#an-agent-projects-workspace-base)). Nearly every run of it
  works there, so it prepares the workspace early, beside the run's
  first model call ([`agentic_core` The Runtime][e-runtime]).
- **Analysis** agents read what a run produced (telemetry, logs, video)
  in their workspace and turn it into findings, each citing the files
  and commands that show it. They prepare the workspace early too.
- A **planner** turns findings into tasks and decides whether an
  existing session should continue or a new one should start.
- A **validation session** runs a work product's checks with no agent at
  all, on a fresh executor (a workspace nobody used, never the agent's),
  on the same queue, and writes the same execution record. A second
  start runs another beside it, and a start sent again under its key
  answers the one it began.
- The **platform assistant** helps the people who set up and run their
  part of the platform. It explains the product, citing a corpus. It
  diagnoses live state with tools, never with guesses: why a session is
  queued, what a host offers against what the queue needs. It drafts
  configuration, validates it against the tenant's real records, and
  shows the difference from what is live; a person applies it. It hands
  engineering work to a software engineer session with a self-contained
  objective, then steps back. Its authority is delegated, and it has no
  workspace, repository, or shell.
- The **reviewer** reads a pull request through the forge's
  integration: its diff, its checks, and its files at its head. It
  answers with a review through its result tool: findings, each with a
  file, a line, and a grade, and the gate checks that each one is a
  finding it noted on a line that is there. It changes no code. It has no
  workspace, and it comments on the pull request only through the
  forge's integration, where its kind's policy allows: a person approves
  each comment. It asks the largest model size of its own turns, since a
  review is worth the defects it finds.
- The **ops analyst** reads the tenant's operations on its person's own
  permissions: its sessions and what they wait on, each loop's place on
  the work queue, its hosts and what they offer, and its budgets and
  what they spent. Every tool it holds reads, so it changes nothing. A
  fix it finds leaves as a self-contained objective, which a person
  hands to a software engineer.
- The **support assistant** answers in the portal's support dock. It
  reads and drafts what the platform assistant does, on its person's own
  permissions, and hands no work on.

Where a kind's loop runs is its own ([`agentic_core` Where a Loop
Runs][e-where]). The support assistant's runs in the request that asks
it, so the dock shows its answer as it is written, with no queue and no
claim before its first word. Every other kind the platform ships runs in
a worker: each holds a workspace, a sub-agent, a hand-off, or bounds past
a request's. Every process knows which kinds run in the request. The
runner never runs one's loop, and no sweep wakes one's session. No agent
automation starts one, since a firing asks no question, and no connector
attaches to one, since its calls outlast a request and most wait for a
person. A question's session runs as its person and stands in no agent
project, so the tenant's own policies hold it. Its loop in the API takes
the model matrix's fills, on the tenant's own keys where it pays with
them, as a worker's does.

A role of roles is a kind like any other: a lead, whose toolsets include
starting the others as sub-agents. A lead that takes a change through
review starts a software engineer on it, then a reviewer on the pull
request the software engineer opened, and answers with both reports. A
child holds no tool its lead may not call, each call passes its own
kind's policy and the lead's, and each spends from its own share, so the
lead adds no power and no noun. A spawn starts only a kind that names an
agent among those who may start it ([`agentic_core` Agent
Kinds][e-kinds]). The software engineer, analysis, and the reviewer
name an agent and a person. The planner, the platform assistant, the
ops analyst, and the support assistant are a person's alone, so no
spawn starts one.

A hand-off starts a session of another kind, a root of its own, with a
self-contained objective. A kind hands work only to the kinds its
toolsets name a hand-off to: the platform assistant and the planner to
the software engineer, and a product's kind to a kind of the product's
own, such as its lead. Each hand-off starts the one kind it names, so a
model names neither the kind nor the org. The new session is in the
handing session's org, holds the objective and where it came from, and
starts when its person confirms it. The kind that hands it on gains no
other tool, so a kind that only reads still only reads.

The assistant's corpus is what the guideline's knowledge map lists for
the tenant's users ([The Knowledge Map][g-kmap]), so internal text never
leaks by default, and the words a customer reads and the words the team
works from are the same text. There is no router between the assistant
and the software engineer: a person chooses by choosing where to type.

## Data, Retention, and the Wall

What is stored where is a decision, never an accident.

- **Storage.** Sessions live in `core`; steps, events, and audit are
  append-only, in `activity` ([`agentic_core`
  History][e-history]). Step content is sealed under a
  key per session, and the keys live in a key service the tenant can
  revoke; a tenant may bring its own key service.
- **Retention policy** is declared per tenant and narrowed per agent
  project: the content's lifetime, the shape's lifetime, the storage
  mode, zero retention, and region. A session takes a snapshot of the
  policy when it is created. Tightening reaches existing sessions at the
  next sweep; loosening never reaches back.
- **Enforcement and proof.** The sweep revokes the keys of sessions whose
  content has expired, and purges shape past its own lifetime. The audit
  holds each key destruction as the key service reported it, and a
  tenant with its own key service sees the same event in its own logs.

What never crosses into the platform's cloud: the environment secrets
scoped to a customer's wall, and whatever a tenant's deny-lists keep
inside it. What never crosses out to a customer's host: the platform's
secrets, model keys, integration credentials, and the history.
Everything that does cross (enrollment, claims, stream parts, artifacts,
results) is opened from inside the wall and verified by hash.

## Failure at Agent Fleet Scale

When a provider fails, its outage signal turns on and every session
that meets it parks within a second, naming the provider. When the
signal's retry time passes, the parked sessions are woken, staggered.

Sessions die with their runners, and the platform notices through the
guideline's sweep ([Maintenance Without a Scheduler][g-sweep]), which
every cloud worker runs; hosts, not worker roles, never run it. A
runner's beat is a signal, never a trigger. The platform adds its duties
to the sweep:

- a loop whose lease expired is requeued, and its next run takes a new
  writer epoch;
- an `exec` item whose lease expired follows [The Exec Relay
  Transport](#the-exec-relay-transport): requeued by effect, or
  completed `interrupted`;
- a workspace instance nobody claims is purged;
- a hold nobody settled settles at usage retrieved from the provider,
  else at its full amount, and is released only when the provider
  provably did not bill;
- an approval past its expiry is asked again;
- a session with a pending input and no queued loop is woken, unless its
  kind's loop runs in the request that asks it: its next question takes
  it up;
- expired content's keys are revoked, and expired shape is purged
  ([Data, Retention, and the Wall](#data-retention-and-the-wall)).

## Operations

The platform is operated the way the guideline operates every system:
each task that repeats is a skill a person runs with an agent, and the
boundary is the credential it holds ([Operational Skills][g-opskills]).
The scaffold ships these beside the guideline's own, and makes two of
its optional audits required, `audit-provider-calls` and
`audit-credential-lifetimes`, since a platform of agents lives on
provider calls and credentials:

| Skill | Role | Answers |
|---|---|---|
| `ops-session-stuck` | supporter | Why one session is not moving: its park, its lease, its host, and its place in line, read from the operator plane's aggregates |
| `ops-host-idle` | supporter | Why a host takes no work: what it advertises against what its lane needs |
| `ops-provider-outage` | investigator | Which provider and credential fails, its outage signal, and how many sessions park on it |
| `audit-matrix-spend` | investigator | Spend by matrix version and plan tier, cache hits and misses, the cost of rebuilt caches |
| `audit-agent-levers` | supporter | Which agent playbooks and agent knowledge a tenant's sessions reached before they stalled, against the sessions that did not reach them |
| `audit-ontology-drift` | none | Which concept sits in a layer its nature contradicts, read from the product down to the guideline |

The gates hold the layers consistent with each other. They cannot say
whether a concept sits in the right layer: they guarantee consistency,
not relevance. Whether a concept belongs to a layer of the chain is an
ontology question, and `audit-ontology-drift` asks it from the product,
the one checkout where every layer is in view. A concept's layer is
the lowest one that can incorporate it whole, borrowing no noun or
concept from a layer above; whether every instance of that layer needs
it decides at most whether it is `optional` there, never its layer. A
drift goes either way: a concept held above its layer, whether or not
that layer holds it yet, or a higher layer's noun sunk below it.

The operator dashboard, declared as code, adds the platform's signals,
each with a bounded label: parks by reason and age, loop lanes' depth by
plan tier, hosts by pool, cache hit rates, and spend by matrix version.
Views of one tenant or one host are operator-plane reads, never labels.
The default alarm set adds one: the prompt cache's share of settled
model calls' prompt tokens falls below its threshold, read from the
runner's line for each call, which carries its token counts and no text
of it.
The guideline's telemetry round trip follows one run's request id across
the runner, the host, and the steps it wrote ([The Telemetry Round
Trip][g-roundtrip]).

## Deviations from the Guideline

The platform inherits the engine's deviations that hold for it, ASY-13
and STO-32/STO-34 ([`agentic_core` Deviations from the
Guideline][e-deviations]), and
records two of its own:

| Rule | Summary |
|---|---|
| NET-20 (Apps, Push-First Apps) | A live view reads stream content through a scoped streaming read beside the realtime channel. The channel still carries every change as a hint and a record; the read is a read, never a push. |
| DEL-01 (Apps, Apps Are Dumb) | A workspace host, a client of the gateway, holds logic: its probes and its owner's ceilings decide what runs. The guard nearest the machine must hold when the platform is wrong or gone. |

## The Repository

`distro_gentic` ships in the shape of `swe_guidelines`. This spec is the
story; the rest is its planned shape:

- **Lenses**, in the guideline's [lens format][g-lenses]:

  | Group | Prefix | Covers |
  |---|---|---|
  | `placement` | `PLC` | Sessions Are Work; Agent Session Runners; Placement and Workspace Hosts |
  | `workspaces` | `WSP` | Workspaces and Isolation |
  | `watch` | `WAT` | Watching and Steering |
  | `intake` | `INT` | Work In, Results Out |
  | `evidence` | `EVD` | Evidence |
  | `wall` | `WAL` | Trust; Data, Retention, and the Wall |
  | `money` | `MNY` | Money; Models Are an Agent Fleet Decision |
  | `agent-fleet` | `FLT` | The Agents a Platform Ships; Failure at Agent Fleet Scale; Operations |

- **Skills**, named `distro-*` and following the Agent Skills standard: a
  review per lens group and a full review, `distro-explain`,
  `distro-deviate`, `distro-upgrade-scaffold` for a product built on the
  platform, and scaffolds for an agent session runner, a workspace host, a
  workspace provider, an integration with its twin, an agent kind, an
  agent automation trigger, and a product's own kind of work.
- **A scaffold**, with the operational skills of
  [Operations](#operations) in its `.agents/skills/`. The platform wires
  in files of its own over the engine's: its root builds over the
  engine's root through hooks, and each process builds the platform's
  half beside the engine's. A product built on it declares what it adds
  in three files and edits no wiring file: its kinds
  (`product_kinds.py`), its namespaces with their purges
  (`product_namespaces.py`), and their routes and services
  (`product_api.py`). So a base move meets the layer below only where
  that layer's own lines change.

**Its names.** A noun a product could own is named for the agent or the
mechanism it serves, on every surface a copy shares: `agent_automations`,
`agent_playbooks`, `agent_knowledge`, `agent_billing`, `park_alerts`. The
bare word stays the product's, as the guideline's naming rule holds of
every noun a scaffold brings ([Naming Entities][g-naming], OM-19).

**Its first commit.** `distro_gentic` takes its base from
`agentic_core`'s first stable release, by its tag, as [`agentic_core`
Being Adopted][e-adopted] describes, and main
merges it ([Upgrade a copy of the scaffold][g-adopting]).

## What This Spec Does Not Cover

The wire protocols of the exec relay, the control stream, and the live
read; the technology of the stream service; default values (grace
periods, lease lengths, fairness weights, hop limits, anomaly
thresholds), which belong to each system; the console's screens; the
price table; and the threat model each deployment writes.

## Next: Rodeo

`rodeo` is the reference product built on `distro_gentic`.

[g]: https://github.com/baristaze/swe_guidelines/blob/v0.67.1/architecture.md
[g-naming]: https://github.com/baristaze/swe_guidelines/blob/v0.67.1/architecture.md#naming-entities
[g-workq]: https://github.com/baristaze/swe_guidelines/blob/v0.67.1/architecture.md#the-work-queue
[g-lro]: https://github.com/baristaze/swe_guidelines/blob/v0.67.1/architecture.md#long-running-orchestrations
[g-leases]: https://github.com/baristaze/swe_guidelines/blob/v0.67.1/architecture.md#leases-on-a-leasable-resource
[g-worker]: https://github.com/baristaze/swe_guidelines/blob/v0.67.1/architecture.md#shape-of-a-worker
[g-workers]: https://github.com/baristaze/swe_guidelines/blob/v0.67.1/architecture.md#worker-roles
[g-scale]: https://github.com/baristaze/swe_guidelines/blob/v0.67.1/architecture.md#scalability-by-design
[g-gateway]: https://github.com/baristaze/swe_guidelines/blob/v0.67.1/architecture.md#the-gateway
[g-public]: https://github.com/baristaze/swe_guidelines/blob/v0.67.1/architecture.md#public-types
[g-ids]: https://github.com/baristaze/swe_guidelines/blob/v0.67.1/architecture.md#identifiers
[g-secrets]: https://github.com/baristaze/swe_guidelines/blob/v0.67.1/architecture.md#secrets
[g-custodian]: https://github.com/baristaze/swe_guidelines/blob/v0.67.1/architecture.md#custodian-services
[g-realtime]: https://github.com/baristaze/swe_guidelines/blob/v0.67.1/architecture.md#realtime-at-the-edge
[g-client]: https://github.com/baristaze/swe_guidelines/blob/v0.67.1/architecture.md#client-rendering
[g-buckets]: https://github.com/baristaze/swe_guidelines/blob/v0.67.1/architecture.md#buckets
[g-stateful]: https://github.com/baristaze/swe_guidelines/blob/v0.67.1/architecture.md#stateless-vs-stateful-services
[g-queues]: https://github.com/baristaze/swe_guidelines/blob/v0.67.1/architecture.md#queues
[g-twins]: https://github.com/baristaze/swe_guidelines/blob/v0.67.1/architecture.md#twins-for-external-services
[g-tests]: https://github.com/baristaze/swe_guidelines/blob/v0.67.1/architecture.md#tests
[g-operator]: https://github.com/baristaze/swe_guidelines/blob/v0.67.1/architecture.md#the-operator-context
[g-kmap]: https://github.com/baristaze/swe_guidelines/blob/v0.67.1/architecture.md#the-knowledge-map
[g-sweep]: https://github.com/baristaze/swe_guidelines/blob/v0.67.1/architecture.md#maintenance-without-a-scheduler
[g-decoration]: https://github.com/baristaze/swe_guidelines/blob/v0.67.1/architecture.md#composition-by-decoration
[g-opskills]: https://github.com/baristaze/swe_guidelines/blob/v0.67.1/architecture.md#operational-skills
[g-roundtrip]: https://github.com/baristaze/swe_guidelines/blob/v0.67.1/architecture.md#the-telemetry-round-trip
[g-lenses]: https://github.com/baristaze/swe_guidelines/blob/v0.67.1/lenses/README.md
[g-adopting]: https://github.com/baristaze/swe_guidelines/blob/v0.67.1/docs/adopting.md#upgrade-a-copy-of-the-scaffold
[e]: https://github.com/baristaze/agentic_core/blob/main/agentic_core_spec.md
[e-read]: https://github.com/baristaze/agentic_core/blob/main/agentic_core_spec.md#how-to-read-this
[e-durable]: https://github.com/baristaze/agentic_core/blob/main/agentic_core_spec.md#durable-by-default
[e-streams]: https://github.com/baristaze/agentic_core/blob/main/agentic_core_spec.md#streams
[e-steering]: https://github.com/baristaze/agentic_core/blob/main/agentic_core_spec.md#steering
[e-never-ends]: https://github.com/baristaze/agentic_core/blob/main/agentic_core_spec.md#a-session-never-ends
[e-takeover]: https://github.com/baristaze/agentic_core/blob/main/agentic_core_spec.md#taking-over
[e-gate]: https://github.com/baristaze/agentic_core/blob/main/agentic_core_spec.md#done-rules-and-the-result-gate
[e-who]: https://github.com/baristaze/agentic_core/blob/main/agentic_core_spec.md#who-is-who
[e-principal]: https://github.com/baristaze/agentic_core/blob/main/agentic_core_spec.md#only-a-principal-instructs
[e-secrets]: https://github.com/baristaze/agentic_core/blob/main/agentic_core_spec.md#secrets-never-enter-a-step
[e-convinced]: https://github.com/baristaze/agentic_core/blob/main/agentic_core_spec.md#bound-what-a-convinced-model-can-do
[e-budgets]: https://github.com/baristaze/agentic_core/blob/main/agentic_core_spec.md#bounds-and-budgets
[e-provider-errors]: https://github.com/baristaze/agentic_core/blob/main/agentic_core_spec.md#provider-errors
[e-roles]: https://github.com/baristaze/agentic_core/blob/main/agentic_core_spec.md#roles-and-fills
[e-kinds]: https://github.com/baristaze/agentic_core/blob/main/agentic_core_spec.md#agent-kinds
[e-runtime]: https://github.com/baristaze/agentic_core/blob/main/agentic_core_spec.md#the-runtime
[e-where]: https://github.com/baristaze/agentic_core/blob/main/agentic_core_spec.md#where-a-loop-runs
[e-rendering]: https://github.com/baristaze/agentic_core/blob/main/agentic_core_spec.md#rendering
[e-history]: https://github.com/baristaze/agentic_core/blob/main/agentic_core_spec.md#history
[e-snapshots]: https://github.com/baristaze/agentic_core/blob/main/agentic_core_spec.md#workspace-snapshots
[e-deviations]: https://github.com/baristaze/agentic_core/blob/main/agentic_core_spec.md#deviations-from-the-guideline
[e-adopted]: https://github.com/baristaze/agentic_core/blob/main/agentic_core_spec.md#being-adopted
