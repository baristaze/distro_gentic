# Local stack

Everything that runs locally, from two compose files and a profile. Every
command below runs from the repository root.

| File or profile | Adds |
|-----------------|------|
| `docker-compose.yml` | one Postgres per database role, Valkey, ElasticMQ (its queues in `elasticmq/elasticmq.conf`), MinIO |
| `docker-compose.full.yml` | the `api`, `maintenance`, and `portal` containers, built from the working tree |
| profile `devx` | pgweb, Valkey Admin, ElasticMQ UI, Prometheus, the OpenTelemetry collector for host processes, Grafana, Jaeger, GlitchTip |
| `docker-compose.linux.yml` | Linux only, added by the Makefile: the collector on the host's network |

The compose project is `acme`, so containers are named `acme-<service>-1`
and volumes `acme_<volume>`. `COMPOSE_PROJECT_NAME` sets another.

MinIO serves no public image, so the object store is `pgsty/minio`, the
community fork of the same server. It reads the same settings and data
directory, bundles `mc`, and keeps the web console. The compose file pins
a dated release tag and its digest; a bump takes the newest `RELEASE.*`
tag and its digest from `docker buildx imagetools inspect pgsty/minio:<tag>`.

## Ports

Every host port is a knob in `.env.example`, on 127.0.0.1 only. Set one in
`.env` when it clashes, or to run a second stack beside this one. A URL
knob names its port as a number, so it changes with the port
(`.env.example` lists which). `make urls` prints the browser URLs.

| Service | Knob, default | Inside the network | Sign-in |
|---------|---------------|--------------------|---------|
| portal | `ACME_PORTAL_PORT`, 55173 | `portal:8080` | `/login` through WorkOS once `ACME_WORKOS_API_KEY` is set, as a seeded person after `make seed`; with `ACME_IDENTITY_PROVIDER=twin` in `.env`, through the twin's own page, as the address typed there |
| api (`/docs`, `/metrics`, `/healthz`) | `ACME_PORT`, 8000 | `api:8000` | |
| postgres-core | `ACME_POSTGRES_CORE_PORT`, 55452 | `postgres-core:5432` | database `acme`; the logins are below |
| postgres-activity | `ACME_POSTGRES_ACTIVITY_PORT`, 55453 | `postgres-activity:5432` | as above |
| postgres-queue | `ACME_POSTGRES_QUEUE_PORT`, 55454 | `postgres-queue:5432` | as above |
| postgres-admin | `ACME_POSTGRES_ADMIN_PORT`, 55455 | `postgres-admin:5432` | as above |
| valkey | `ACME_VALKEY_PORT`, 56399 | `valkey:6379` | none |
| elasticmq (SQS) | `ACME_ELASTICMQ_PORT`, 59344 | `elasticmq:9324` | any key |
| minio (S3) | `ACME_MINIO_PORT`, 59020 | `minio:9000` | `acme` / `acme-minio-local` |
| MinIO console | `ACME_MINIO_CONSOLE_PORT`, 59021 | | `acme` / `acme-minio-local` |
| pgweb | `ACME_PGWEB_PORT`, 58081 | | none; opens on core, and its connect dialog holds a bookmark per role |
| Valkey Admin | `ACME_VALKEY_ADMIN_PORT`, 58080 | | none; connect to host `valkey`, port `6379` |
| ElasticMQ UI | `ACME_ELASTICMQ_UI_PORT`, 53000 | | none |
| Prometheus | `ACME_PROMETHEUS_PORT`, 59090 | `prometheus:9090` | none |
| Grafana | `ACME_GRAFANA_PORT`, 53001 | | none (anonymous admin) |
| Jaeger UI | `ACME_JAEGER_PORT`, 56686 | | none |
| Jaeger OTLP | `ACME_JAEGER_OTLP_PORT`, 54318 | `jaeger:4318` | none |
| GlitchTip | `ACME_GLITCHTIP_PORT`, 58000 | `glitchtip:8000` | `admin@example.test` / `acme-local` |

The worker serves its metrics on `ACME_METRICS_PORT` (9464), inside the
network or on the host process. The collector publishes no port.

## One Postgres per role

Each database role runs on its own instance here: `core`, `activity`,
`queue`, and `admin`, each with its own port and volume. The role URLs in
`.env.example` put each role there, so a statement or a test that leans on
two roles sharing an instance fails on every local run. The cloud runs
one instance for all four, and its tasks set only the shared URLs. GlitchTip
keeps its own database on the core instance.

## Postgres logins

Only `postgres` is a superuser, and nothing of Acme connects as it.
`acme_runtime` serves every request, with DML only. `acme_system` is its
twin for the system scope. `acme_purge` deletes a session's history, which
no serving login may, and only the worker holds it. `acme_migration` owns
the schemas and runs the migrations. `acme` is the local master: the init
script in `postgres/initdb/` makes it on every instance, and `make migrate`
has it make the other four on each, with the schema of the role that lives
there. Each login's password is its name; the superuser's is `postgres`.
None of the five carries `BYPASSRLS`, so the row-level security policies
hold for all of them. The init script runs on an empty data directory only.

## Commands

| Goal | Command |
|------|---------|
| Everything up, migrated and seeded; keeps data | `make up` |
| Pause: free the ports, keep the containers and the data | `make stop` |
| Resume what `make stop` left, with no build, migration, or seed | `make start` |
| Remove every container, keep data | `make down` |
| Wipe all data and start over | `make reset` |
| Only the backing services, for `scripts/dev.sh` | `make infra-up` |
| Backing services plus dashboards | `make devx-up` |
| Backing services plus app containers | `make stack-up` |
| Apply new migrations | `make migrate` |
| Seed again, or other people | `make seed SEED_EMAIL=you@example.com`, or the `SEED_*` knobs in `.env` |
| The cloud pool on Lima, and its session runner | `make cloud-pool`, below |

For one service at a time, name both files, both env files, and the
profile:

```bash
alias dc='docker compose --env-file .env.example --env-file .env -f deployment/local/docker-compose.yml -f deployment/local/docker-compose.full.yml --profile devx'
dc ps                        # what runs, with health
dc logs -f api               # one service's logs
dc up -d --build --wait api  # rebuild and restart the API
dc exec postgres-core psql -U acme   # a role's instance: postgres-<role>
```

On Linux, add `-f deployment/local/docker-compose.linux.yml` after the
first file, as the Makefile does.

`make up` and `make devx-up` exit 0 only when every service is healthy and
every one-shot succeeded. GlitchTip's seed is a one-shot in a profile of
its own, `devx-seed`, which the Makefile runs after the wait.

ElasticMQ keeps nothing between restarts; it declares `acme-webhooks` and
its `-dead` queue at start. Valkey snapshots on shutdown.

## A session on the cloud pool

A session whose kind asks for a VM runs on a VM of its own, from the
cloud pool ([ADR 2052](../../docs/adr/2052-the-cloud-pool-runs-a-vm-per-session-whose-host-pulls-its-work.md)).
Here the pool runs on Lima, which runs on the host and never in a
container, so its session runner runs on the host too. It needs Lima and
a hypervisor.

```bash
make up                  # the stack, migrated and seeded
make cloud-pool          # the pool's image, built once, then the runner until Ctrl-C
make cloud-pool-session  # in a second terminal: one session, and what its loop did
```

- `make cloud-pool` builds the pool's image from this checkout when Lima
  holds none named `POOL_IMAGE` (`ACME_CLOUD_POOL_IMAGE`, else
  `acme-pool-image`), which takes minutes, and keeps it. A VM reaches
  the API and MinIO at this host's ports, as `host.lima.internal`.
- No kind the platform ships asks for a VM. `scripts/cloud_pool.py`
  declares one, `vm_assistant`, which only the runner and the session it
  starts know. Nothing deployed knows it.
- The model is the one `.env` names. With no key, the scripted twin runs
  one command and answers:
  `ACME_LLM_PROVIDERS=scripted ACME_LLM_SCRIPT=deployment/local/cloud-pool-turns.json make cloud-pool`.
  The twin reads its turns once, at start, so each session takes a fresh
  runner.
- `make cloud-pool-session` prints each step, what the command printed,
  and the snapshot the loop kept. The VM goes at the loop's end. Its
  directory stays, sealed in the snapshots bucket, and the next loop's
  VM starts from it.
- `make up` alone starts no VM: the pool runs in `make cloud-pool`'s
  runner and nowhere else. Its VMs are named under `ACME_VM_PREFIX`, as
  `limactl list` shows.

## Signals

- **Metrics.** Prometheus scrapes the app containers. For host processes,
  the collector scrapes the API on `ACME_COLLECTOR_SCRAPE_PORT`, the
  worker on 9464, and the session runner on 9465, and remote-writes into
  Prometheus, as the cloud's sidecar does. The runner runs only on the
  host, so the collector is the one place its series come from. `make collector-scrape SCRAPE_PORT=<port>` points it
  elsewhere. Grafana opens on the provisioned overview dashboard, which
  the cloud's CloudWatch dashboard mirrors by panel title.
- **Traces.** The app containers export to Jaeger. A host process exports
  when `ACME_OTEL_ENDPOINT` is set in `.env`.
- **Errors.** GlitchTip is Sentry-compatible. Its seed makes one project
  with a fixed DSN key, so the DSNs in `.env.example` and the compose
  files work as they are. Every event carries its `environment`, which is
  `local` here.

## When something is off

| Symptom | Likely cause and fix |
|---------|----------------------|
| `port is already allocated` | Another process or stack holds the port: `lsof -nP -iTCP:<port> -sTCP:LISTEN`, then set its knob in `.env` |
| A `postgres-<role>` service exits right after start | A volume from another Postgres major version: `make reset` |
| `make up` fails right after `glitchtip-seed` | The seed's last line says why; fix it and rerun, since the seed is idempotent |
| The portal loads but every request fails | The API is down, or the portal was built for another `VITE_API_URL`: `dc ps api`, then `dc up -d --build --wait portal` |
| The API refuses to start, naming a setting | `.env` predates a change; compare it with `.env.example` |
| `scripts/dev.sh` fails on the API's port | The `api` container runs: `dc stop api maintenance portal` |
| `scripts/dev.sh` says `pnpm is not on PATH` | Node 25 and later ship no corepack, so a Node installed or switched to has no pnpm: `make setup` |
| `scripts/dev.sh` stops, naming a status | One process exited and the script stopped the others; the lines above it say why |
