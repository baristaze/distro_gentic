"""The runner binary: settings, container, stop handlers, `serve`, and the
`health` probe, which asks the serving process's `/healthz`.

The runner claims one kind of work, `LOOP`, from one loop lane, with the
maintenance worker's claim loop: a lease it renews while the loop runs, a
fence that cancels a run whose lease is lost, a liveness beat, and a drain
on stop. Its claim passes over a tenant that holds its share of the lane,
the cap placement names for it. Its sweep takes back the expired leases, relays the outbox
a crash left, and lets go of each workspace instance this host, or a
tenant's host, holds that no run accounts for
(`workspaces.HeldWorkspacesSweep`). It purges no
rows."""

import argparse
import asyncio
import logging
import signal
import sys
import urllib.error
import urllib.request
from datetime import timedelta

from acme.infra.cache import CacheScope
from acme.infra.observability import (
    configure_error_reporting,
    configure_logging,
    configure_tracing,
    name_process,
)
from acme.infra.trust import install_trust_store
from acme.om.agent_sessions.kinds import AgentSessionWorkKind
from acme.om.placement.rules import LOOP_LANE_PREFIX, tier_label
from acme.om.platform_root import PlatformPorts
from acme.om.root import KINDS
from acme.om.tools.attachments import AttachmentReaderInterface, AttachmentStoreInterface
from acme.workers.agent_session_runner.container import RunnerContainer
from acme.workers.agent_session_runner.runs import LoopHandlerImpl
from acme.workers.agent_session_runner.settings import AgentSessionRunnerSettings
from acme.workers.agent_session_runner.workspaces import HeldWorkspacesSweep
from acme.workers.maintenance.health import Probe, WorkerHttpServer
from acme.workers.maintenance.loop import LoopOptions, WorkerLoop

log = logging.getLogger(__name__)


def claimed_lane(settings: AgentSessionRunnerSettings, lane: str | None = None) -> str:
    """The lane the runner claims from: `--lane`, else `ACME_RUNNER_LANE`. A
    lane that is no loop lane is refused, naming it: placement lands every
    `LOOP` item on a loop lane, a plan tier's or a tenant's own, so a runner
    anywhere else claims nothing while every session waits."""
    claimed = lane or settings.runner_lane
    if not tier_label(claimed):
        raise ValueError(
            f"the runner claims from lane {claimed!r} (--lane or ACME_RUNNER_LANE), "
            + f"and placement lands every LOOP item on a lane under {LOOP_LANE_PREFIX!r}"
        )
    return claimed


def loop_options(
    settings: AgentSessionRunnerSettings, lane: str | None = None, tenant_cap: int | None = None
) -> LoopOptions:
    return LoopOptions(
        worker_id=settings.runner_id,
        lane=claimed_lane(settings, lane),
        tenant_cap=tenant_cap,
        capacity=settings.runner_capacity,
        lease=timedelta(seconds=settings.runner_lease_seconds),
        heartbeat_interval=timedelta(seconds=settings.runner_heartbeat_seconds),
        sweep_interval=timedelta(seconds=settings.runner_sweep_seconds),
        poll_interval=timedelta(seconds=settings.runner_poll_seconds),
        recovery_only=True,
    )


def build_runner(container: RunnerContainer, lane: str | None = None) -> WorkerLoop:
    """The claim loop over one handler, `LOOP`'s, which calls the loop's one
    operation. Its claim holds each tenant to the cap placement names for
    the lane, so a tenant at its share is passed over and its loop waits,
    unwritten. It purges no rows, so it has no purge of its own; its one
    duty is to the instances its host holds."""
    managers = container.managers
    loop = LoopHandlerImpl(
        managers.loop,
        managers.agent_sessions,
        managers.kinds,
        container.platform.park_alerts.notify_park,
    )
    held = HeldWorkspacesSweep(
        container.infra.get_agent_workspaces(),
        managers.tools,
        managers.agent_workspaces,
        managers.agent_sessions,
        managers.agent_steps,
        managers.work,
        managers.tenancy,
        container.platform.kinds.warm_grace,
        exec_relay=managers.exec_relay,
        cloud=managers.cloud_pool,
    )
    return WorkerLoop(
        work=managers.work,
        outbox=managers.outbox,
        purges={},
        # And the cloud pool's VMs: a start that died, a host that never
        # came, a gone session's, and the warm ones it keeps standing.
        across={"workspaces": held, "cloud_pool": managers.cloud_pool.sweep},
        kinds=KINDS,
        handlers={AgentSessionWorkKind.LOOP: loop},
        topics=container.infra.get_topics(),
        liveness=container.infra.get_cache(CacheScope.WORKER_LIVENESS),
        options=loop_options(
            container.settings,
            lane,
            container.platform.placement.lane_cap(claimed_lane(container.settings, lane)),
        ),
    )


def boot(settings: AgentSessionRunnerSettings) -> None:
    """Logging first, then the process's name, the trust store, error
    reporting, and tracing: the order every process boots in."""
    configure_logging(settings.log_level, settings.log_json)
    name_process(settings.service_name, settings.environment)
    install_trust_store()
    configure_error_reporting(
        settings.sentry_dsn, settings.environment, settings.service_name, settings.version
    )
    configure_tracing(
        settings.otel_endpoint,
        settings.service_name,
        timedelta(seconds=settings.otel_timeout_seconds),
    )


async def serve(
    lane: str | None,
    *,
    attachment_reader: AttachmentReaderInterface | None = None,
    attachment_store: AttachmentStoreInterface | None = None,
    ports: PlatformPorts | None = None,
) -> int:
    settings = AgentSessionRunnerSettings()
    boot(settings)
    lane = claimed_lane(settings, lane)  # refused before anything opens
    container = RunnerContainer.build(
        settings,
        attachment_reader=attachment_reader,
        attachment_store=attachment_store,
        ports=ports,
    )
    await container.start()
    runner = build_runner(container, lane)
    running = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        running.add_signal_handler(sig, runner.stop)
    # /metrics for the collector and /healthz for the container probe: the
    # loop's own last beat, held in memory.
    http = WorkerHttpServer(
        settings.metrics_host, settings.runner_metrics_port, liveness_probe(runner), running
    )
    http.start()
    try:
        await runner.run()
    finally:
        http.stop()
        await container.close()
    log.info("%s stopped", settings.runner_id)
    return 0


def liveness_probe(runner: WorkerLoop) -> Probe:
    async def alive() -> bool:
        return runner.alive()

    return alive


def health(settings: AgentSessionRunnerSettings) -> int:
    """The probe by hand: asks the serving process's `/healthz` and exits 0
    on 200, 1 otherwise."""
    host = "127.0.0.1" if settings.metrics_host == "0.0.0.0" else settings.metrics_host
    url = f"http://{host}:{settings.runner_metrics_port}/healthz"
    try:
        with urllib.request.urlopen(url, timeout=5) as response:
            return 0 if response.status == 200 else 1
    except urllib.error.HTTPError as error:
        print(f"{url} answered {error.code}", file=sys.stderr)
    except OSError as error:
        print(f"{url} is unreachable: {error}", file=sys.stderr)
    return 1


def main(
    argv: list[str] | None = None,
    *,
    attachment_reader: AttachmentReaderInterface | None = None,
    attachment_store: AttachmentStoreInterface | None = None,
    ports: PlatformPorts | None = None,
) -> int:
    """`attachment_reader` reads an attachment's text for the engine's read
    tool, None refusing every read. `attachment_store` keeps the bytes of a
    session's files, the one the API and the maintenance worker take too;
    None wires the engine's. `ports` are the platform's ports a product's
    own entry point sets, `kinds=PRODUCT_KINDS` among them; None hands the
    root `PRODUCT_KINDS` and the platform's own ports
    (`RunnerContainer.build`)."""
    parser = argparse.ArgumentParser(prog="acme-agent-session-runner")
    sub = parser.add_subparsers(dest="command", required=True)
    p_serve = sub.add_parser("serve", help="claim the loops of agent sessions and run them")
    p_serve.add_argument("--lane", help="the loop lane to claim from; defaults to ACME_RUNNER_LANE")
    sub.add_parser("health", help="exit 0 while the serving runner answers /healthz with 200")
    args = parser.parse_args(argv)
    if args.command == "health":
        return health(AgentSessionRunnerSettings())
    return asyncio.run(
        serve(
            args.lane,
            attachment_reader=attachment_reader,
            attachment_store=attachment_store,
            ports=ports,
        )
    )


if __name__ == "__main__":
    sys.exit(main())
