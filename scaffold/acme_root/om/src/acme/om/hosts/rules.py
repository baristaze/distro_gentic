"""Pure rules of the hosts namespace: the enrollment token's prefix and a
client key's, the versions of the wire types a host reads and their
floors, when a host counts as online, and how a rotation ends the
credential it replaces. Values in, values out; no clock, no storage, no
settings."""

from datetime import datetime, timedelta
from enum import StrEnum

from acme.om.hosts.types.host import Host, IsolationMode

ENROLLMENT_PREFIX = "hen_"
"""An enrollment token's prefix, whatever claimant kind it enrolls. It
enrolls a claimant of the kind it names into its pool and does nothing
else. A claimant's own credential carries its kind's prefix
(`placement.kinds.ClaimantKindSpec.prefix`)."""

CLIENT_KEY_PREFIX = "hck_"
"""A client key's prefix. The platform issues one to a person for their
own session whose workspace is local, and their client trades it, once,
for a host's credential of the session's local pool of one. It lets in
nothing else, and an enrollment token's call refuses it."""

CLIENT_KEY_TTL = timedelta(minutes=5)
"""How long a client key waits to be traded: its client trades it at
once, so one copied from a terminal lets nothing in for long."""


class WireType(StrEnum):
    """The work a VM outside the platform's processes reads off the wire:
    public types, versioned like any other."""

    EXEC = "exec"  # what a workspace host runs: commands, file operations, workspaces


WIRE_VERSION: dict[WireType, int] = {WireType.EXEC: 4}
"""The version of each wire type this build writes."""

USER_VERSION = 3
"""The first version of `exec` work whose hosts run a command as the user it
names. A host below it leaves the user out and runs the command as its
workspace's own, so it is handed no command that names one."""

INLINE_VERSION = 4
"""The first version of `exec` work whose hosts read a write's file in its
item's detail. A host below it reads the file from the store alone, so its
writes go there whatever their size."""

WIRE_FLOOR: dict[WireType, int] = {WireType.EXEC: 2}
"""The oldest version of each wire type this build still hands work to. A
breaking change to a type ships as its next version and raises its floor
only once the hosts in the field read it, since a customer upgrades on its
own schedule."""


def at_or_above_floor(wire: WireType, version: int) -> bool:
    """Whether a VM that reads `version` of the wire type may be handed
    work of it."""
    return version >= WIRE_FLOOR[wire]


def online(host: Host, now: datetime, window: timedelta) -> bool:
    """A host is online while it called within the window, is not revoked,
    and reads `exec` work at or above the floor: a host that may not be
    handed work does not count as one that serves its pool."""
    return (
        host.revoked_at is None
        and host.last_seen_at > now - window
        and at_or_above_floor(WireType.EXEC, host.exec_version)
    )


class HostState(StrEnum):
    """A host as the platform's gauge counts it: the label is bounded, and a
    host's own view is an operator-plane read."""

    ONLINE = "online"  # called within the window, at or above the floor
    OFFLINE = "offline"  # silent past the window
    BELOW_FLOOR = "below_floor"  # reads a version of `exec` work below the floor


def host_state(seen: bool, at_floor: bool) -> HostState:
    """The state a count of hosts is labelled with: a host below the floor
    is that first, whether it calls or not, since no work reaches it."""
    if not at_floor:
        return HostState.BELOW_FLOOR
    return HostState.ONLINE if seen else HostState.OFFLINE


def retired_at(expires_at: datetime, now: datetime, grace: timedelta) -> datetime:
    """When a rotated credential ends: after the grace, so a call in flight
    with it still lands, and never later than it would have. It does not
    rotate again in the grace: a credential rotates once."""
    return min(expires_at, now + grace)


# What a host's snapshot holds, by the level it runs a workspace at.

SNAPSHOTS: dict[IsolationMode, tuple[str, str]] = {
    IsolationMode.VM: ("snapshot.vm", "a VM's whole disk"),
    IsolationMode.CONTAINER: ("snapshot.container", "a container's whole filesystem"),
    IsolationMode.DIRECTORY: ("snapshot.directory", "the directory alone"),
}
"""The capability a host advertises once its probe showed it keeps a
snapshot of a workspace at that level in its own store, and what such a
snapshot holds: everything a workspace's commands could write there, and
no running process."""


def snapshots_advertised(host: Host, mode: IsolationMode) -> bool:
    """Whether the host's probe showed it keeps snapshots of a workspace at
    `mode`."""
    return SNAPSHOTS[mode][0] in host.advertisement.capabilities


PORTS = "ports"
"""The capability a host advertises when its owner's ceilings let it serve
its workspaces' ports. A host of a release before them advertises none,
and reads no ask to carry a viewer's request."""


def ports_advertised(host: Host) -> bool:
    """Whether the host advertised that it serves its workspaces' ports."""
    return PORTS in host.advertisement.capabilities
