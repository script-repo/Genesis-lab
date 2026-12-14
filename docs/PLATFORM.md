# Genesis Lab 0.11.0 • workstation guide

Start with the [six-month user guide](USER_GUIDE.md). The steps below also cover formula missions.

## Install

Use Linux with Docker Engine, BuildKit, Compose v2.24+ supporting --wait, Git and several GB of free Docker storage. Allow extra space for builds and backups. Run as a user with Docker access. Reserve loopback ports 8080 and 55432. The first build downloads images and dependencies. It leaves GPU drivers, models and existing model servers alone.

Run ./install.sh from the checkout. For upgrades, back up first, keep the checkout directory, project name, named volume and .env password, pull changes and rerun the installer. The web service migrates PostgreSQL automatically. Existing CLI studies remain accessible through the CLI. The dashboard lists scheduled missions only. SQLite files stay separate. Avoid running a CLI worker against a dashboard study.

Open **http://127.0.0.1:8080** on the workstation. Web and worker use Linux host networking for access to inference. PostgreSQL publishes only on loopback. This is a trusted single-user application without authentication. Other local processes and users can access the controls. Do not expose the API to a LAN or public proxy.

## Run a mission

1. Save the offline demo in Setup. The fixture enumerates coefficients using visible observations. High scores here say nothing about Qwen.
2. Select **New mission**, choose a unique name and start. Delay zero queues work immediately. Close the browser if desired.
3. **Overview** shows cumulative practice accuracy. A pass requires all twelve hidden predictions to match. **Experiments** shows each case. Explorer favors weaker families and requests more observations after failures. Solver gets up to two verified same-family examples. **[Memory](PHASE8.md)** shows verified solutions, recent cases and strategy outcomes. Archive and restore examples between practice cases.
4. For live inference start Magnitude, or choose llama-swap / custom in **Settings**. Enter a numeric loopback HTTP URL with port ending in /v1. Magnitude defaults to http://127.0.0.1:10100/inference/v1. Discover models, select the exact ID and save. The backend must support unauthenticated GET /models and POST /chat/completions under this base. Confirm your proxy forwards locally.
5. Start a new mission. Inspect the first results. Extra prose, Markdown and truncated JSON can score zero. Consider increasing the 256-token default if responses are cut short.

Each mission snapshots settings. An explicit curriculum extension uses the newly saved limits and starts a new time window. The scheduler runs one call at a time across missions, earliest due first. It reserves each call before inference. A restart can retry pending work using another slot. Only one result commits per case. Three consecutive service failures block a mission. Fix the endpoint then resume. Start delay and interval are minimum waits. Wall time begins at first dispatch and includes pauses and downtime. Pause or stop prevents further dispatches. In-flight calls may finish. Stop is terminal. Resume preserves the deadline. Missions end at the case, call or time limit. No automatic renewal.

## Operations

```sh
docker compose ps
curl -fsS http://127.0.0.1:8080/health
docker compose logs --tail=50 web worker
docker compose stop
docker compose up --no-build -d --wait
```

Services restart unless explicitly stopped, including after reboot if Docker starts on boot. A worker can look online for 140 seconds after it stops. Check for duplicate workers if the PostgreSQL advisory lock fails. For startup failures inspect ports, Docker storage and .env credentials. Preserve volumes when troubleshooting.

CPU and memory reflect the system visible to the container. Free disk measures the application filesystem. For optional GPU metrics with NVIDIA Container Toolkit, add the line below to .env and rerun ./install.sh. Remove it and rerun if unsupported. Only the web container requests NVIDIA utility access. Inference remains with the host model server.

```ini
COMPOSE_FILE=compose.yaml:compose.gpu.yaml
```

## Backup and restore

With PostgreSQL running, use ./lab.sh backup and keep both the printed dump and its .sha256 sidecar. Store them securely with a separate protected copy of .env. These unencrypted PostgreSQL backups contain seeds, responses, hidden cases and server settings. They exclude models and SQLite files. Checksums detect corruption but cannot authenticate a sender. Only restore your own trusted backups of the same version.

Run `./lab.sh restore backups/NAME.dump` using the actual filename. Restore validates the checksum, imports into a separate database, pauses unfinished jobs and switches GENESIS_DATABASE in .env. The previous database is retained. Verify history and settings before resuming. For rollback, set GENESIS_DATABASE to the previous name printed during restore (initially genesis) and run docker compose up --no-build -d --wait. Pause work before backup if the old database must remain idle on rollback. Avoid shell overrides of Compose credentials and database names.

## Scope

This release schedules [Workshop tool search](PHASE11.md), [adaptive courses](PHASE10.md), [agent populations](PHASE9.md), formula-v1 practice and [evolution tournaments](EVOLUTION.md). Names label missions. See [adaptive local and opt-in hybrid practice](ROUTING.md). See [neural routing and portable studies](PHASE6.md) for training and transfer. Free-form goals remain a roadmap item. See [delivery plan](DELIVERY.md).
