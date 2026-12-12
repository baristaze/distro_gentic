# ADR 2080: A viewer reaches the one port a session's kind declares, over its host's outward connections

**Status**: accepted (2026-12-12)

## Context

An agent that builds something a person looks at, a page or an app,
often runs a server for it in its workspace. The person wants to see it
live, from a browser, while the agent works, without a deploy.

Three walls stand in the way. A workspace's network opens outward only,
to its allowlist. A host opens every connection outward, and the
platform never calls in. And an instance is released at its kind's
grace, whether or not someone still looks at what it serves.

A tunnel per workspace, or a port the host publishes, would open a door
into the host, past its owner's ceilings. A proxy at the API's own
origin would run what the agent wrote with the API's cookies. Keeping
the instance up for as long as a tab is open would hold a machine
forever.

## Decision

**A kind declares one port.** A product names it beside its kinds
(`ProductKinds.ports`), and the platform refuses one no server can take,
one for a kind not its own, and one for a kind that runs in no
workspace, as it loads the kinds. The platform's own kinds declare none.

**A handle, minted by the API alone.** A member who may read the
session asks for one (`POST /v1/agent-sessions/{id}/port`). It names
the tenant, the session, the port, the viewer, and its expiry, ten
minutes on, and is signed with the live read's key under a purpose of
its own (`port-read:`), so neither handle stands in for the other.

**An origin of the session's own.** The deployment sets an origin for
ports (`port_origin`), and a session's port is served at its id, one
label, directly under it. What the agent serves never runs at the
API's or the portal's origin. The first request carries the handle; the
gateway trades it for an `HttpOnly` cookie on that origin alone, for
the handle's life, and redirects without it. Neither the handle nor the
viewer's credential reaches the workspace, and a cookie of the handle's
name the workspace sets never reaches the viewer.

**The gateway refuses first.** A route ahead of every route of the API
matches a session's origin and nothing else. It checks the handle's
signature, its expiry, its session, the port the kind still declares,
and that the host that holds the workspace serves ports. A request that
fails is refused there, and no frame of it is written.

**The host fetches; it never listens.** An admitted request is asked of
the host on its control stream. The host fetches the request's frames
and posts the answer's, over calls it opens with its own credential, and
passes the request to that one port of that one workspace: at its
loopback for a VM of the cloud pool or a directory, and through a
bridge `docker exec` runs inside a container, which may have no network
the host reaches. HTTP is one exchange on a connection of its own; a
WebSocket lasts until a side closes it or its handle lapses. Each call
carries a keepalive frame at the control stream's ping spacing while it
carries nothing else, well within the load balancer's idle timeout, and
the other side drops it. An answer call that breaks ends the relay on
the host, and closes the viewer's side at the gateway. The frames
cross between the gateway's processes on the shared cache, so any
process serves either end. A host carries a port only when its owner's
ceilings say `serves_ports`; a VM of the cloud pool, the session's own
wall, does. Such a host advertises `ports` as it starts, and the
platform mints a handle, and asks a request, only for a session whose
host advertised it: a host of a release before ports has no `relay` in
its control stream's kinds, and is never sent one. A host skips a
control message of a kind it does not read, and listens on.

**A live handle holds the instance, under a ceiling.** Minting a handle
writes its expiry on the session's binding (`held_until`). The sweep
lets the instance go at its grace's end or the handle's, whichever is
later, and never more than an hour past the pass that first found no
run accounting for it. An archived session, or one whose last loop was
cancelled, takes no grace and no hold.

## Consequences

- The workspace's egress is unchanged: the relay carries a viewer's
  request in and its answer out, and opens nothing for the workspace.
- A deployment that serves ports needs a wildcard name and certificate
  for its origin of ports. One that sets none mints no handle, and says
  so.
- Each request crosses the cache and the host's two calls, so a page of
  many small files is slower than a direct connection. A preview is for
  looking, not for load.
- A removed member reaches the port for what is left of a handle they
  hold, and is refused at the next mint.
- A viewer who keeps a tab open keeps a machine for at most an hour
  after the agent's last loop, then the next loop prepares it again.
- A relayed WebSocket carries each way at once, as two tasks of the
  request that holds it, cancelled when it ends: a web service's work
  that outlives no request (ASY-15's exception, by path).
- A port's grant names its tenant: the gateway reads it off the handle
  before it knows one, so the grant is an entity with no tenant of its
  reader's (OM-02's `tenantless`).
- A broken frame ends one relay where its two ends meet and is never a
  response, so it is the wire's own error (DEL-18's exception). A leg is
  the relay's private view of one way, made per request, never a
  dependency a root wires (CON-03's exception).
