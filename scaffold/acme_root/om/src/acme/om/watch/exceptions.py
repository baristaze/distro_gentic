"""The refusals of the watch."""

from acme.om.exceptions import NotAuthenticated, OmException, PreconditionFailed, Unavailable


class WatchException(OmException): ...


class LiveReadRefused(WatchException, NotAuthenticated):
    """A live read whose handle does not verify, or has expired. It reads
    nothing; the viewer asks for a new handle."""

    code = "live_read_refused"


class NotHandedOver(WatchException, PreconditionFailed):
    """A command by hand on a session whose agent holds its workspace. The
    person takes control first, so the two never act there at once."""

    code = "not_handed_over"


class CommandRunning(WatchException, PreconditionFailed):
    """A giving back while a command of the person's still runs, which would
    run beside the agent's next ones. The person waits for it to end, or
    gives back with `stop`."""

    code = "command_running"


class PortRefused(WatchException, NotAuthenticated):
    """A request to a workspace's port whose handle is missing, does not
    verify, has expired, names another session than the origin it reached,
    or names a port the session's kind does not declare. Nothing of it
    reaches a host; the viewer asks for a new handle."""

    code = "port_refused"


class PortUnserved(WatchException, Unavailable):
    """A port no host serves now: the session's kind declares none, the
    platform has no origin for ports, no host holds the session's
    workspace, or the host that holds it does not serve ports. A loop that
    prepares the workspace on a host that does serves it again."""

    code = "port_unserved"
