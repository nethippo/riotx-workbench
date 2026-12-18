# RIOTX Workbench 2.2.1

**English** | [한국어 (Korean)](README-ko.md)

A web workbench for Redis migration, live replication, imports, and result comparison. Configure multiple jobs, inspect their actual execution logs, and monitor source and target activity. React, FastAPI, and RIOTX ship together in one Docker image.

Workbench follows the major version of its bundled RIOTX runtime. Workbench minor and patch versions track Workbench releases independently.

## Guided imports

Choose **New job** and select File, DB, Redis or Stream import. Preview up to 20 records, map key and value fields, select a Redis target and validate the job. Saving does not write to Redis. Select **Run** to start.

- CSV, JSON, JSON Lines and SQLite backups use uploaded files or a mounted input directory.
- New CSV, JSON and JSON Lines jobs start with `record:{row}` in **Preview & mapping**. The first record gets `record:1`. Select `id` for `record:{id}:{row}` or turn off **Append row number to key** to use a stable field alone. **Include row number in value** is optional and lets you name the field. Numbering restarts at 1 for each import. Use a separate prefix for each dataset to prevent collisions. Existing jobs keep their mappings.
- **CSV column mapping** numbers columns from 1. Select the second cell with `#2`, the number 2 with `@2`, or both for keys and values. A header with spaces can be preserved by selecting its position. Values default to text. Preview suggested integer, decimal, boolean or JSON conversions and check all rows before writing.
- **JSON input scope** can store an entire document under one key, map selected fields or split an array of objects into individual keys. Field names such as `$schema` and `bom-ref` are preserved. Use `JSON.SET` for nested JSON or choose `SET` in whole-document mode with the row value option off to preserve the exact source bytes.
- In **JSON field tree**, expand objects or search by path. Choose `$.customer.region` and `$.customer.id` for a key such as `orders:kr:101:1` with the `orders:` prefix and row numbers enabled. Use the arrows to reorder fields. **Import each item** switches to per-item keys for an array of objects. A selected file collapses to its name and **Change file**.
- **Full input check** scans all CSV, JSON or JSON Lines records for missing and duplicate keys. Review verified suggestions and export issues to CSV. The default stops before writing. For JSON and JSON Lines, you can keep the first or last duplicate and use a default or fallback field for missing key parts.
- PostgreSQL and MySQL use read-only database accounts for a fresh batch query on every run. TLS verification is enabled by default.
- A dedicated Compose worker loads single Redis RDB snapshots in isolation. Existing keys are skipped by default. Stream files support preserved or newly generated IDs.
- Browser uploads are limited to 100 MiB. Mount a read-only input folder with `IMPORT_HOST_DIR` for larger files. See the [Korean import guide](docs/IMPORTS_KO.md) for supported formats, permissions and ECS settings.

## Screenshots

Captured in **December 2026**, using actual RIOTX runs against isolated test databases. These screenshots contain generated fixtures, not customer data. Job and connection names are user content and remain unchanged when switching languages. [Korean screenshots and documentation](README-ko.md#ui-주요-화면) are also available.

### Replication and the ObsidianUI style

The workspace keeps source and target database key totals visible above the data flow and activity graph. On wide screens, open Monitor or Logs from the right end of the key totals bar. On tablets, use the right edge. Drag the panel header to uncover the area you are working on, or use **Panel position** to select a corner or dock it again. The panel remembers its position. On phones, the controls sit beside execution history. Database totals are distinct from the keys included in a comparison.

![Replication overview with ObsidianUI-inspired light colors](docs/screenshots/en/01-overview.png)

In **Create a job → Workspaces**, choose an existing workspace or select **＋ Create a new workspace** to enter a name. The current job’s workspace is selected by default. For your first job, enter the name directly. Switching to a file or database import keeps your selection.

![Choosing the existing Inventory workspace for a new job](docs/screenshots/en/11-workspace-picker.png)

### DB import

In **Create a job → DB import**, select a PostgreSQL or MySQL connection. Choose the database for this job, then a schema if needed, and a table. Changing databases here leaves the saved connection intact. For SQLite, choose a backup file. **Preview** becomes available once Workbench reads the table columns.

For a table named `Item` with primary key `Id`, the suggested Redis key is `db:Item:#{Id}`. Edit the prefix, change the field order, or override the suggested value types before saving. Exact decimals and dates default to text. Use `JSON.SET` for typed documents. Typed imports need temporary disk space for the converted rows and a key index.

![Redis key template and SQL-based value type suggestions for Item](docs/screenshots/en/12-db-import.png)

### Comparison results

**Source keys match** reports the selected source keys at the configured QUICK or FULL level. The default result also says **Target-only keys not checked**. Enable **Check for target-only keys** in the parent replication settings to scan the target within the same key scope. The comparison history records the direction and mode used by each run.

![Source keys match in the selected scope](docs/screenshots/en/02-comparison-same.png)

![Missing and target-only keys in a bidirectional comparison](docs/screenshots/en/03-comparison-different.png)

The result shows missing and target-only keys independently. **Match in both directions** requires complete checks in both directions. QUICK skips values. During LIVE replication, both passes observe changes over time. The reverse check reads Redis and retains up to ten sample names according to profile masking preferences.

### Notifications, execution logs, and connections

Select a job and open **Global settings → Notifications and input settings** to see keyspace notification status for each endpoint. Open **About** in the top bar for runtime versions and dependencies. Activity subscriptions and deliberate Redis server configuration changes are separate controls. The execution history drawer opens upward and links to the selected run's logs.

![Source and target notification detection in Global settings](docs/screenshots/en/04-notifications.png)

![Comparison logs and execution history drawer](docs/screenshots/en/05-logs.png)

### Redis connection modes

Use **Connections → Add connection** to choose a product and a connection mode. The same profile can be used as a source or a target.

| Product | Single endpoint | Cluster routing |
| --- | --- | --- |
| Redis Open Source | Standalone server or a routing proxy | **Cluster** with a seed node URL |
| Redis Enterprise Software | Database endpoint | **OSS Cluster compatible** with the [OSS Cluster API enabled on the database](https://redis.io/docs/latest/operate/rs/databases/configure/oss-cluster-api/) |

**Test connection** checks the draft without saving. **Save connection** repeats the check. Workbench sends `PING` and checks for cluster routing. With a single endpoint and restricted visibility it reports when only PING could be verified. A failed check preserves the saved profile and activity subscription. Re-enter the password when changing the host, port or TLS mode.

![Redis Open Source cluster connection and verified slot coverage](docs/screenshots/en/06-connections.png)

For cluster routing, use DB 0. Workbench checks `CLUSTER INFO`, discovers the topology with `CLUSTER SLOTS` and verifies all 16,384 slots and a `PONG` from every primary endpoint. The Redis client also uses `COMMAND` during discovery. The advertised addresses must be reachable from Workbench. Verify job-specific read and write permissions separately.

![Enterprise OSS Cluster compatible mode in dark theme](docs/screenshots/en/09-connections-dark.png)

In Docker, `localhost` points to the Workbench container. For Redis published on the host at port 6379, try `redis://host.docker.internal:6379/0` if your runtime supports it.

![Redis PING error for localhost in a Docker deployment](docs/screenshots/en/10-connection-ping.png)

### Global settings and dark mode

Select English/Korean and System match/Dark in Global settings. The defaults are Korean and System match; preferences persist per browser. Auxiliary dialogs occupy 50% of viewport width and height, with a fixed header and a scrolling body. Restore deleted jobs from Global settings.

![Global language and theme settings](docs/screenshots/en/07-settings.png)

![ObsidianUI-inspired dark colors](docs/screenshots/en/08-dark.png)

## Quick start: local demo

Requires Docker Engine or Docker Desktop with Compose v2.

```sh
git clone https://github.com/nethippo/riotx-workbench.git
cd riotx-workbench
docker compose up -d --build
```

Open [RIOTX Workbench](http://127.0.0.1:8088/).

| Service | Local endpoint |
| --- | --- |
| Workbench | `http://127.0.0.1:8088` |
| Demo source Redis | `redis://127.0.0.1:6401/0` |
| Demo target Redis | `redis://127.0.0.1:6402/0` |

The default Compose project creates two dedicated demo Redis instances and demo jobs. Inside Docker their addresses are `source:6379` and `target:6379`. Register your own endpoints separately in Connections. Change the UI language in **전체 설정 → 언어 → English** on the initial Korean screen.

## Features

- Multiple workspaces, saved job revisions, immutable execution snapshots, independent run history, and recoverable job/workspace deletion.
- Explicit replication engines: legacy RIOTX `replicate`, RIOTX 2 reactive `sync`, and Workbench managed duplicate auditing. Existing jobs retain their engine semantics.
- SCAN/LIVE replication, chunk and Stream controls, and QUICK/FULL comparison nested beneath its parent replication job.
- Pub/Sub channel and pattern bridging, channel-name transformations, message limits, and honest best-effort observation.
- Databricks/Snowflake CDC configuration and generated-data validation, with per-job Redis Streams output and checkpoint metadata. **Generated mode does not validate a real external account.** RDI installation and final Hash/JSON ingestion are separate.
- MongoDB batch imports using a cursor, bounded staging chunks, and explicit checkpoint resume.
- Redis Enterprise Proxy/Bloom defaults, exact existence checks after Bloom positives, and duplicate-key dashboards linked to audit events.
- File-specific input counts, metadata-based change detection, atomic replacement, and automatic reimport after the first manual execution.
- Source/target database key totals sampled every two seconds, separate notification detection and activity observation, and masked credentials/logs.
- ObsidianUI-inspired light/dark colors, English/Korean UI, right-side inspector drawers, and an upward-opening execution history drawer.
- Official stable-release update notices based on [redis/riotx-dist](https://github.com/redis/riotx-dist).

## Production Docker deployment

Run the application without demo Redis services and enable an access token:

```sh
./scripts/deploy/docker.sh init
./scripts/deploy/docker.sh up
./scripts/deploy/docker.sh status
```

Use the generated `WORKBENCH_TOKEN` in `deploy/docker/.env` to sign in. Environment files are excluded from Git. See the [Docker deployment guide, in Korean](docs/DEPLOY_DOCKER_KO.md) for HTTPS, network access, and backup configuration.

## AWS ECS deployment

Terraform, AWS CLI v2, and Docker Buildx are required. The scripts create billable resources only when you execute the apply steps.

```sh
cp infra/ecr/terraform.tfvars.example infra/ecr/terraform.tfvars
cp infra/ecs/terraform.tfvars.example infra/ecs/terraform.tfvars
# Set your region, VPC, subnets, ACM certificate, and Secrets Manager ARN.
./scripts/deploy/ecs.sh ecr-plan
./scripts/deploy/ecs.sh ecr-apply
./scripts/deploy/ecs.sh image
./scripts/deploy/ecs.sh plan
./scripts/deploy/ecs.sh apply
./scripts/deploy/ecs.sh status
```

The configuration uses **one ECS-on-EC2 host, one Workbench task, encrypted EBS, an HTTPS ALB, Secrets Manager, and CloudWatch Logs**. It references your existing VPC, subnets, ACM certificate, and token secret. The ALB is internal by default.

SQLite WAL requires local storage. This configuration does not use a shared EFS database or horizontal task scaling. Deployment stops the old task before starting its replacement and may cause a short outage. The infrastructure has been generated and statically checked; it has **not been applied to a real AWS account**. See the [ECS guide, in Korean](docs/DEPLOY_ECS_KO.md).

## Documentation

Detailed guides are currently written in Korean. Start with [README-ko.md](README-ko.md) for the Korean project overview.

| Topic | Guide |
| --- | --- |
| First use, jobs, files, logs, and themes | [User guide](docs/USER_GUIDE_KO.md) |
| Comparison verdicts and verification | [Comparison results](docs/COMPARISON_RESULTS_KO.md) |
| RIOTX 2 engines, Pub/Sub, and generated CDC | [Feature guide](docs/RIOTX_2_GUIDE_KO.md) · [Validation](docs/RIOTX_2_VALIDATION_KO.md) |
| MongoDB, Enterprise, and duplicate auditing | [Ingestion guide](docs/INGESTION_KO.md) |
| ObsidianUI colors and design tokens | [Theme reference](docs/DESIGN_OBSIDIAN_KO.md) |
| Docker / AWS ECS deployment | [Docker](docs/DEPLOY_DOCKER_KO.md) · [ECS](docs/DEPLOY_ECS_KO.md) |
| Operations, backup, and update policies | [Guidelines](docs/GUIDELINES_KO.md) |
| Architecture and APIs | [Technical notes](docs/TECHNICAL_NOTES_KO.md) |

## Runtime and dependencies

The bundled RIOTX version is **2.0.0**. The baseline for existing functionality is **1.15.1**; reactive sync and Databricks support require **2.0.0**. Docker builds pin the distribution checksum, and startup verifies the installed runtime version. Follow the official [RIOTX distribution repository](https://github.com/redis/riotx-dist) when updating.

The application uses Python 3.12, JRE 21, SQLite WAL, React 19, and Vite 6. **redis-py 6.4.0** in About is the Python Redis client version, independent of your Redis server version. Python dependencies are pinned in `requirements.txt`, frontend dependencies in `ui/package-lock.json`, and runtime information in `runtime.json`.

A small Java adapter supplies the existing credential environment variables to RIOTX 2 reactive commands while retaining RIOTX's own parser and execution strategy. JDK 21 is used only during compilation; the runtime image keeps JRE 21. Passwords are not moved into command-line arguments or temporary credential files. See the [RIOTX 2 guide](docs/RIOTX_2_GUIDE_KO.md).

```text
backend/            FastAPI, SQLite, Redis observation, RIOTX execution
ui/                 React application and frontend tests
scripts/            Runtime updates and data-generation helpers
scripts/deploy/     Docker, ECR, and ECS deployment scripts
deploy/docker/      Production Compose and environment template
infra/ecr/          ECR Terraform stack
infra/ecs/          ECS, EC2, EBS, ALB, and IAM Terraform stack
docs/               Usage, deployment, operations, and screenshots
tests/              Backend unit tests and isolated integration tests
```

## Validation

```sh
(cd ui && npm ci && npm run build && node --test tests/*.test.mjs)
docker compose build workbench
docker run --rm --entrypoint python \
  -v "$PWD:/src:ro" -w /src -e DATA_DIR=/tmp/workbench-tests \
  riotx-workbench:2.2.1 -m unittest discover -s tests -p 'test_*.py'
./scripts/deploy/validate.sh
```

Run integration scripts **only in an isolated test deployment**. They write fixtures, modify notification settings, and cancel runs. Never point them at shared or production Redis. See the [comparison validation](docs/COMPARISON_RESULTS_KO.md) and [RIOTX 2 validation](docs/RIOTX_2_VALIDATION_KO.md) for observed coverage and untested cases.

## Persistence and limits

Back up the entire `/data` directory, including SQLite, the encryption key, connection profiles, logs, and uploaded files. Running RIOTX processes do not resume automatically after a container restart. Keyspace notifications and Pub/Sub can lose messages during disconnection; equal key totals or a successful process exit do not guarantee equal data.

This is a single-operator tool for trusted users. Jobs can contain SQL, SpEL, and JavaScript expressions. Multi-user RBAC and a highly available control plane are outside the implementation. Native Stream consumer groups and pending entries are not migrated by the new sync path. Real external CDC, module-specific behavior, and Enterprise/Cluster topologies require their own environment-specific validation.

## License

RIOTX follows its [upstream distribution license](https://github.com/redis/riotx-dist/blob/main/LICENSE.md); a copy is included in [RIOTX-LICENSE.md](RIOTX-LICENSE.md). The JRE, Python/JavaScript packages, and fonts retain their respective licenses. Review the upstream terms for your deployment.
