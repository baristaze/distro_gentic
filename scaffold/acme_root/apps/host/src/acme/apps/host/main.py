"""The host's commands. `probe` runs the startup probes and prints what the
host would advertise. `run` starts the host: it probes, enrolls once or
picks up its credential, then beats, rotates, and claims until stopped,
waiting out a failure it outlasts. Exit codes: 0 done, 2 a setting or a
file on the host is wrong, 3 not enrolled, 4 the platform is unreachable or
failing at startup, or the clock is not yet in step with it, which passes
with time, 5 a startup probe failed that a person must fix, 7 the platform
refused. 1 is Python's own, for an error nothing here expected: its unit
restarts it, as it does 4."""

import asyncio
import contextlib
import logging
import os
import random
import sys
from collections.abc import Awaitable, Callable, Coroutine, Mapping
from datetime import timedelta
from importlib.metadata import PackageNotFoundError, version
from typing import Any, NoReturn

import httpx
import typer

from acme.apps.host import ceilings
from acme.apps.host.agent import HostAgent
from acme.apps.host.config import BadSetting, Settings, settings_from_env
from acme.apps.host.exec_relay import HOST_MODES, ExecutorRelayImpl
from acme.apps.host.mcp import HostServers
from acme.apps.host.pool_vm import pool_vm_probes
from acme.apps.host.ports import PortsRelayImpl
from acme.apps.host.probe import Misconfigured, Probe, real_probes, snapshot_modes, startup
from acme.apps.host.seed import forget_key
from acme.apps.host.snapshots import HostSnapshots
from acme.client.claimant.claimant import RETRY
from acme.client.claimant.enrollment import ClientFactory, CredentialRefused, NotEnrolled
from acme.client.client import ApiClient
from acme.client.transport import WIRE_FAILURES, ApiError
from acme.client.types.hosts import IsolationMode as HostIsolation
from acme.infra.agent_workspaces import AgentWorkspaceProviderInterface, IsolationMode
from acme.infra.agent_workspaces.container import AgentWorkspaceContainerImpl
from acme.infra.agent_workspaces.network import HostNetwork
from acme.infra.agent_workspaces.pool_vm import AgentWorkspacePoolVmImpl
from acme.infra.exceptions import InfraException
from acme.infra.secrets.local import SecretsLocalImpl
from acme.infra.transports import CredentialBrokerInterface, TransportInterface
from acme.infra.transports.broker import BrokerNullImpl
from acme.infra.transports.container import TransportContainerImpl
from acme.infra.transports.pool_vm import TransportPoolVmImpl
from acme.timing import Every, Retries, RetryPolicy

log = logging.getLogger(__name__)

EXIT_USAGE = 2
EXIT_NOT_ENROLLED = 3
EXIT_UNREACHABLE = 4
EXIT_MISCONFIGURED = 5
EXIT_REFUSED = 7


def app_version() -> str:
    try:
        return f"host@{version('acme-host')}"
    except PackageNotFoundError:
        return "host@dev"


def build_client(api_url: str, token: str | None) -> ApiClient:
    """The one place a client is built; a host is a machine caller, `api`."""
    return ApiClient(api_url, app="api", app_version=app_version(), token=token)


app = typer.Typer(
    help="The Acme workspace host: probe the machine, enroll once, claim pinned work.",
    no_args_is_help=True,
    add_completion=False,
    rich_markup_mode=None,
    pretty_exceptions_enable=False,
)


def _fail(message: str, code: int) -> NoReturn:
    typer.echo(message, err=True)
    raise typer.Exit(code)


@app.command()
def probe() -> None:
    """Run the startup probes and print what this host would advertise."""
    settings = settings_from_env()

    async def go() -> None:
        probes = pool_vm_probes() if settings.vm else real_probes(settings.workspace_user)
        async with build_client(settings.api_url, None) as client:
            probed = await startup(probes, client, settings.max_clock_skew_seconds)
        for result in probed.results:
            typer.echo(f"{'ok ' if result.passed else 'no '} {result.name}: {result.detail}")
        typer.echo(probed.advertisement.model_dump_json(exclude_none=True))

    _guarded(go())


@app.command()
def run() -> None:
    """Start the host and claim until stopped."""
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    settings = settings_from_env()

    async def go() -> None:
        agent = host_agent(settings)
        await agent.start()
        if settings.vm_seed is not None:
            # Traded: a key is spent once.
            forget_key(settings.vm_seed)
        await serve(agent, settings)

    _guarded(go())


def host_agent(settings: Settings, client_for: ClientFactory | None = None) -> HostAgent:
    """The host `settings` and its owner's ceilings make, not yet started:
    the executor of the relay over its own transports and workspaces, and
    the agent that claims for it, which calls through `client_for`, or the
    platform `settings` name. A VM of the cloud pool, and a client that
    serves one session's tree, are made here as any host is, so its
    ceilings and every wall stay one."""
    agents: list[HostAgent] = []
    workspaces = host_workspaces(settings)
    # A VM of the cloud pool keeps no snapshot store: the platform keeps
    # its workspace's directory, through the relay.
    store = None if settings.vm else HostSnapshots(settings.snapshots_path, settings.secrets_path)
    # One broker: what the transport attaches, a snapshot takes back.
    broker = BrokerNullImpl()
    owner = ceilings.load(settings.ceilings_path)
    executor = ExecutorRelayImpl(
        lambda: agents[0].client(),
        host_transports(settings, broker),
        workspaces,
        snapshots=store,
        broker=broker,
        snapshot_modes=lambda: frozenset(
            ENGINE_MODES[mode] for mode in snapshot_modes(agents[0].probed.advertisement)
        ),
        kept_apart=KEPT_APART if settings.vm else frozenset(),
        spool=settings.transfers_path,
        # The servers the owner names, each started for one call with a
        # credential from the host's own store.
        servers=HostServers(owner.mcp_servers, SecretsLocalImpl(settings.secrets_path)),
    )
    agent = HostAgent(
        settings,
        owner,
        pool_vm_probes()
        if store is None
        else real_probes(settings.workspace_user, host_snapshots(workspaces, store)),
        client_for or (lambda token: build_client(settings.api_url, token)),
        executor,
        # A viewer's request to the port of a workspace this host holds,
        # when its owner lets it serve one.
        ports=PortsRelayImpl(lambda: agents[0].client(), workspaces, serves=owner.serves_ports),
    )
    agents.append(agent)
    return agent


def host_network() -> HostNetwork:
    """This host's proxy and CA file, read as it starts. A CA file it cannot
    read stops it there, as a failed startup probe does, never at a
    session's prepare."""
    try:
        return HostNetwork.of(os.environ)
    except InfraException as error:  # its CA file, unreadable
        raise Misconfigured([Probe("trust_store", False, str(error))]) from error


def host_transports(
    settings: Settings, broker: CredentialBrokerInterface | None = None
) -> dict[IsolationMode, TransportInterface]:
    """The transports this host runs work through: a container per session,
    on its local Docker. A bare directory runs only as the host's dedicated
    user, which no transport here does yet, so an item at that mode is
    refused rather than run as the host's own user. A command under open
    egress goes through the host's proxy and trusts its CA file."""
    secrets = SecretsLocalImpl(settings.secrets_path)
    if settings.vm:
        return {
            IsolationMode.VM: TransportPoolVmImpl(
                settings.records_path,
                secrets,
                broker or BrokerNullImpl(),
                network=host_network(),
            )
        }
    container = TransportContainerImpl(
        settings.records_path,
        secrets,
        broker or BrokerNullImpl(),
        timedelta(seconds=30),
        host_network(),
    )
    return {IsolationMode.CONTAINER: container}


PULL_WAIT = timedelta(seconds=20)
"""How long a prepare waits on its image's pull before it is refused with a
refusal that clears, so the work's claim, a minute long, never runs out
under it: the pull runs on, and a later claim finds the image."""


def host_workspaces(settings: Settings) -> dict[IsolationMode, AgentWorkspaceProviderInterface]:
    """What makes a workspace its pool asks this host to prepare, by the
    mode its transport runs: a container per session, of the image its
    owner names, holding a copy of the host's CA file under open egress,
    its image pulled beside the prepare (`PULL_WAIT`). A VM of the cloud
    pool makes its one session's workspace in itself."""
    if settings.vm:
        return {IsolationMode.VM: AgentWorkspacePoolVmImpl(settings.vm_workspace)}
    return {
        IsolationMode.CONTAINER: AgentWorkspaceContainerImpl(
            settings.agent_workspace_image,
            timedelta(seconds=30),
            f"host-{settings.name}",
            timedelta(seconds=settings.pull_timeout_seconds),
            host_network(),
            pull_wait=PULL_WAIT,
        )
    }


ENGINE_MODES: dict[HostIsolation, IsolationMode] = {
    host: engine for engine, host in HOST_MODES.items()
}
"""The engine's mode a host's advertised mode names."""


def host_snapshots(
    workspaces: Mapping[IsolationMode, AgentWorkspaceProviderInterface], store: HostSnapshots
) -> dict[HostIsolation, Callable[[], bool]]:
    """The modes whose snapshots this host keeps: each one a provider of its
    own snapshots, once its store takes one and gives it back. The
    container provider snapshots its whole filesystem; a mode with no
    provider here keeps none."""
    return {HOST_MODES[mode]: store.usable for mode in workspaces if mode in SNAPSHOTTING}


KEPT_APART = frozenset({IsolationMode.VM})
"""The level a VM of the cloud pool holds a workspace kept by snapshots
at: the platform keeps its directory through the relay, and the host
takes none."""

SNAPSHOTTING = frozenset({IsolationMode.CONTAINER})
"""The engine's modes whose providers here snapshot a workspace whole: the
container's. A directory's commands write outside it, so its provider
snapshots none, and this host runs no VM."""


async def serve(agent: HostAgent, settings: Settings) -> None:
    """Claims while there is work and a free slot, waits a beat when there is
    neither, and waits out a failure the host outlasts (`HostAgent.turn`);
    the control stream, or an item that ends, cuts a wait short. Each item
    runs beside the others, so a long command holds up no other call. It
    beats and rotates its credential on a loop of its own too, so a long
    command keeps the host online and its credential live."""
    beside = [
        asyncio.ensure_future(listen(agent)),
        asyncio.ensure_future(keep_alive(agent, settings)),
    ]
    try:
        while True:
            # Cleared before the turn, so a wake that comes during it holds.
            agent.woken.clear()
            wait = await agent.turn()
            if wait > 0:
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(agent.woken.wait(), wait)
    finally:
        for task in beside:
            task.cancel()


async def keep_alive(agent: HostAgent, settings: Settings) -> None:
    """Rotates the credential when it is due and beats, every beat, start
    to start, however long a beat takes."""
    async for _ in Every(settings.beat_seconds, phase=settings.beat_seconds):
        try:
            await agent.rotate_if_due()
            await agent.beat()
        except (ApiError, *WIRE_FAILURES) as error:
            log.warning("the beat failed: %s", error)


REOPEN = RetryPolicy(base=2.0, cap=2.0, jitter=0.5)
"""The pause before the next control stream once the platform ended one:
2 s at most, half of it jitter."""


async def listen(
    agent: HostAgent,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    jitter: Callable[[], float] = random.random,
) -> None:
    """The control stream, opened again whenever it ends, with the
    credential the host holds then. Once the platform ended one, it pauses
    as `REOPEN` says; once one failed, it waits as the claimant kit says
    (`RETRY`), a 429's ask honored, and a message heard starts that wait
    over. Half of each pause and wait is jitter, so hosts whose streams
    ended together, as when the platform restarts, open the next apart."""
    retries = Retries(RETRY, draw=jitter)
    while True:
        try:
            await agent.listen(heard=retries.reset)
            wait = REOPEN.wait(1, draw=jitter)
        except ApiError as error:
            log.warning("the control stream ended: %s", error)
            wait = retries.failed(error.retry_after)
        except WIRE_FAILURES as error:
            log.warning("the control stream ended: %s", error)
            wait = retries.failed()
        await sleep(wait)


def _guarded(coroutine: Coroutine[Any, Any, None]) -> None:
    try:
        asyncio.run(coroutine)
    except BadSetting as error:
        _fail(str(error), EXIT_USAGE)
    except Misconfigured as error:
        if error.passes_with_time:
            _fail(f"not ready: {error}", EXIT_UNREACHABLE)
        _fail(f"misconfigured: {error}", EXIT_MISCONFIGURED)
    except NotEnrolled as error:
        _fail(f"not enrolled: {error}", EXIT_NOT_ENROLLED)
    except CredentialRefused as error:
        _fail(f"refused: {error}", EXIT_REFUSED)
    except ApiError as error:
        # An answer the platform could not serve, or a 429, passes with time,
        # as it does once the host runs (`HostAgent.turn`).
        if error.status >= 500 or error.status == 429:
            _fail(f"the platform failed: {error.status} {error}", EXIT_UNREACHABLE)
        _fail(f"refused: {error}", EXIT_REFUSED)
    except httpx.TransportError as error:
        _fail(f"cannot reach the platform: {error}", EXIT_UNREACHABLE)


def main() -> int:
    try:
        app(standalone_mode=True)
    except SystemExit as exit_:
        return int(exit_.code or 0)
    return 0


if __name__ == "__main__":
    sys.exit(main())
