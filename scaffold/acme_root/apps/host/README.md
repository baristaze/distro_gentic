# Acme workspace host

The program a tenant installs inside its own wall to run its work there.
It is a client of the gateway, like the CLI, and never a process of the
platform's deployment: it opens every connection outward, and the
platform never calls in.

```bash
uv run acme-host probe        # what this machine would advertise
ACME_ENROLLMENT_TOKEN=hen_... uv run acme-host run   # the first start
uv run acme-host run          # every start after it
```

On a tenant's machine it runs as a service of a user of its own, which
[deployment/host/](../../deployment/host/README.md) installs on Linux and
macOS. A person's own CLI runs the same program, with its `serve` extra,
to serve the workspace of a session of theirs from their machine
(`acme agent-session start --workspace local`, or `attach`).

## What it does

- **Probes at startup.** It checks its trust store, its proxy, that the
  platform answers, and that its clock is within a minute of the
  platform's. A failed check stops it there, never mid-session. Then it
  probes each isolation mode: a VM per session, a container per session,
  a directory run as a dedicated user. It advertises its operating
  system, its shell, its capabilities, and only the modes whose probe
  passed. No setting names a mode. It advertises snapshots of a mode,
  `snapshot.<mode>`, only when that mode's probe passed, its provider
  there snapshots a workspace whole, and its snapshot store takes one and
  gives it back: a container's, today.
- **Enrolls once.** With the enrollment token its owner issued, it gets
  a credential of its own, kept owner-only in its home. Every start after
  that picks the credential up; it rotates it at half its life. It does
  so on the claimant kit (`acme.client.claimant`), as every claimant
  does, through the host's own calls.
- **Claims only what is pinned to it.** It states the version of `exec`
  work it reads, and nothing else. The platform hands it work of its own
  pool, read off its credential.
- **Waits out a failure.** An answer the platform could not serve, a
  429, or a lost connection makes it wait, longer after each in a row,
  and call again with the credential it holds. Only a refused credential
  or a version below the floor stops it.
- **Holds its owner's ceilings.** Its owner writes `ceilings.toml` in its
  home: the agent projects it serves, its minimum isolation, its egress,
  the paths a result may read, whether it accepts people's commands, how
  many items it runs at once, and the MCP servers it starts, each named
  whole: its program, its arguments, its environment, and its
  credential, a secret of its own store.
  Every item it claims is held to them, and to the modes it probed,
  before anything runs. An item that does not say what it needs is read
  as asking the most, and a refusal names the ceiling that refused.
  Nothing the platform sends changes a ceiling, and a host with no
  ceilings file does not start.
- **Serves a person's own session, as their client.** Run by a person's
  CLI, it trades the one-use key the platform issued for that session
  for a credential of the session's local pool of one, and claims the
  work of that session's tree alone: the session, its sub-agents, and
  the instances their checks ask for. It runs from a home of its own
  that goes as it stops.
  Its owner's ceilings and secrets are this machine's, in the host's
  home. As it stops it ends its host, and the session waits for the next
  client.
- **Prepares the workspaces of its pool.** A session pinned to its pool
  asks a host of the pool to prepare its workspace. The host that claims
  the ask makes it to the session's isolation, a container per session,
  and answers where it is: from then on the session's calls come to this
  host. One it cannot make is answered as refused, so another host of
  the pool may. When another host holds the workspace already, this
  host's goes.
- **Keeps its workspaces' snapshots in its own store.** A workspace kept
  by snapshots is snapshotted by this host at the end of each run, never
  by the platform. It takes back what its broker attached, takes the
  container it holds by its labels whole, and refuses the snapshot when
  it holds the value of a secret it keeps for the tenant. It keeps the
  bytes in its store, owner-only, and answers their reference, their
  SHA-256, and their size; the bytes never leave the host. The scan,
  the hash, and the archive run off the host's event loop, so a large
  snapshot holds up no other session's commands. A prepare that
  names a snapshot starts the workspace from it, replaced whole, once its
  bytes match their digest; bytes gone or altered are answered lost. An
  erase lets a session's snapshots go. It refuses a workspace kept by
  snapshots at a mode whose snapshots it did not probe.
- **Builds an agent project's workspace base in its own store.** A
  workspace on a base with setup starts from the base this host keeps,
  built here once in a workspace of its own: its setup runs the agent
  project's commands with no secret and no variable of the host's, its
  snapshot is refused when it holds a value of the host's secrets, and
  it is kept in the store beside the snapshots, never sent anywhere. A
  workspace on it runs the workspace base's image in place of the host's
  own. A prepare that finds the build running waits a while, then is
  refused until it is done. A setup command that fails keeps nothing,
  and the prepare is answered `unbuilt` with the command, its text cut
  to fit the answer, and its exit code. A command in a workspace on a
  base starts a stopped instance anew from the base the host keeps. A
  prepare whose setup reaches a registry asks for open egress, so an
  owner who closed it refuses that prepare.
- **Shares its proxy and its CA, under open egress alone.** A command in
  a workspace with open egress goes through the proxy the host's
  environment names, without any credential in its URL, and trusts the
  CA file `SSL_CERT_FILE` names, a copy of which its container holds,
  read when the host starts. A CA file it cannot read stops the host.
  A proxy on the host's loopback is the container's own address inside
  it, so a container goes without it, and the host says so when it
  starts. Nothing else of the host's environment reaches a command, not
  even the proxies Docker's own config names. A workspace with no egress
  gets neither, and no secret may land in their variables.
- **Keeps open egress off a machine that reaches its cloud's metadata
  service.** A cloud hands a machine's own credentials to whatever asks
  its metadata service from the machine. A workspace's commands leave
  from the host's own network, since a rootless engine sends a
  container's connections out as the host's user, so a command under
  open egress could read those credentials and send them on. As it
  starts, the host tries `169.254.169.254` (AWS, Azure, GCP, and most
  others), `fd00:ec2::254` (AWS), and `metadata.google.internal` (GCP).
  While one answers, it refuses every item that asks for open egress;
  an item with an allowlist still runs. `deployment/host/README.md` says
  how to drop them for the host's user.
- **Lets go of an instance when asked.** The platform asks the host
  that holds a session's workspace to release it once no run accounts
  for it past its kind's warm grace, after it has pushed the checkout's
  work. The host stops the instance it made and keeps its files, so the
  session's next call here starts it anew over them. A release runs and reads nothing,
  so only the tenant fence applies: it lets go only of what this host
  made for that session and tenant.
- **Destroys an instance when asked.** A run that validates a pinned
  session's work product has a host of the pool make an instance of its
  own, and asks the host that made it to purge it when the run ends. The
  host removes the instance, its files, and its transport's records of
  it, so nothing of that run is left for another.
- **Runs a tool call once, and stops it at once.** An `exec` item it
  claims is a command or a file operation in a workspace it holds. It
  runs it through its own transport, a container per session, sends
  what it prints back a window at a time, and pushes how it ended, each
  with the hash of the bytes it sends. It renews its lease from the
  claim, while it reads the item and prepares the workspace as while
  the command runs, and waits out a renewal or a result the platform
  fails to take while the lease lasts. Items run side by side, so a long
  command holds up no other call. It holds one control stream open to
  the platform, which wakes it to claim at once and stops a command at
  once, and opens it again with the credential it holds whenever it
  ends. An item past a
  ceiling is answered as refused, so the agent reads why. A bare
  directory runs only as the host's dedicated user, which no transport
  here does yet, so an item at that mode is refused.
- **Carries a viewer's request to a workspace's port.** A session whose
  kind declares a port is served to a member who holds a live handle to
  it. The platform asks the host on its control stream, and the host
  fetches the request and sends the answer back over calls it opens, and
  passes it to that one port of that one workspace: through a bridge
  `docker exec` runs inside its container, or at the loopback of a VM of
  the cloud pool. HTTP and WebSocket both pass. The host listens on
  nothing, and carries a port only when its owner writes
  `serves_ports = true`. It then advertises `ports` as it starts, and the
  platform asks no host that does not: a session such a host holds gets
  no handle.
- **Runs a tenant's MCP server for one call.** An `exec` item of the
  operation `mcp_call` names a server and one of its tools. The host
  starts the server its owner names under that name, with its
  credential from the host's own store, calls the tool only when the
  server lists it as the definition a person reviewed, answers its
  text, and stops the server. A server its owner does not name is
  refused, and nothing starts. The platform never opens a connection to
  it.

```toml
agent_projects = ["0192f1a4-6c1e-7a51-9b0c-2f8e5d4c3b2a"]   # or "all"
min_isolation = "container"                           # vm, container, or directory
egress = ["github.com:443"]                           # or "open"
readable = ["/srv/work"]
people_commands = false
serves_ports = false                                  # a viewer's request to a port
items_at_once = 4

[mcp_servers.tracker]
command = "/usr/local/bin/tracker-mcp"
args = ["--read-only"]
credential = "tracker-token"                          # a secret of the host's own store
credential_env = "TRACKER_TOKEN"
```

<!-- agents-only
What runs an item is the executor (`agent.ExecutorInterface`), the exec
relay's in `exec_relay.ExecutorRelayImpl`, over the engine's transports
by isolation mode (`main.host_transports`). A `WORKSPACE` prepare is
made by the provider of its spec's mode (`main.host_workspaces`) and
answered through `ApiClient.answer_prepare`. A release lets go of the
instance the provider of its spec's mode holds for the session and the
host's tenant, and is answered through `ApiClient.answer_release`; a
purge removes it, with its files and its transport's records, and is
answered the same way. The fields a host reads
of an item are `agent_project_id`, `isolation`, `egress`, `reads`, and
`by_person` in its payload (`ceilings.ask_of`); a payload without them is
refused. What the item runs it reads from the gateway while it holds it:
from the claim's `detail`, or, from a claim that carries none, by
`ApiClient.exec_detail`; never from the payload (ADR 2004). A file or an
output within the detail's `inline` rides in the item or its result
(ADR 2076). A relay ask on the control stream starts
`ports.PortsRelayImpl.carry`, which fetches through
`ApiClient.relay_request` and answers through `ApiClient.answer_relay`
(ADR 2080).
-->

## Conventions

- Exit codes: 0 done, 2 a setting or a file on the host is wrong, 3 not
  enrolled, 4 the platform is unreachable at startup, 5 a startup probe
  failed, 7 the platform refused; 1, Python's own, a crash.
- `ACME_API_URL` names the platform. `ACME_HOST_HOME` (default
  `~/.config/acme-host`) holds `credential.json`, mode 600, the owner's
  `ceilings.toml`, the host's own secret store, `secrets`, owner-only and
  keyed by tenant first, and `records/`, where its transport keeps how
  each command ended. `ACME_HOST_NAME` is the name it enrolls under.
  `ACME_HOST_WORKSPACE_IMAGE` (default `python:3.14`) is the image a
  container workspace runs. An image holds Python, for the session's tools,
  and `git`, since a pinned session's repository is checked out and pushed
  inside its workspace: an image without `git` fails a session with a
  repository at the first call that reaches its workspace.
  `ACME_HOST_PULL_TIMEOUT_SECONDS` (default 900) is how long the pull of
  that image may run when a prepare finds it absent; the image is large,
  and a pull cut short leaves nothing.
  `ACME_HOST_WORKSPACE_USER` is the user a bare-directory workspace runs
  as. `ACME_HOST_SNAPSHOTS` (default `snapshots` in its home) is the store
  its workspaces' snapshots and its tenants' bases are kept in; hosts of a
  pool that share it restore one another's snapshots and start from one
  another's bases.
- `ACME_HOST_VM_SEED` names the seed of a VM of the platform's
  cloud pool ([deployment/vms/](../../deployment/vms/README.md)):
  set, the host runs as that VM's. It reads where the platform
  answers and a one-use key from the seed, trades the key once for its
  credential, asking again while the VM is warm, and makes its one
  session's workspace under `ACME_HOST_VM_WORKSPACE` (default
  `/workspace`), at the VM's level, which its pool keeps whole
  ([ADR 2052](../../docs/adr/2052-the-cloud-pool-runs-a-vm-per-session-whose-host-pulls-its-work.md)).

## Test

```bash
uv run pytest -q apps/host/tests
```
