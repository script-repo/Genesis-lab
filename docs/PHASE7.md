# Phase 7 · Ubuntu workstation acceptance

Version 0.7.0 adds a three-round local trial, offline transfer rehearsal, paired audit reports and an optional systemd user service. Hardware acceptance remains open until a workstation operator records a live run and reboot. The [sample report](../examples/phase7/source/report.md) is a synthetic test.

## 1. Install or upgrade

Use Ubuntu Linux, Docker Engine with Compose 2.24+, Git and uv. Keep the existing checkout, .env, database volume and Compose project. On an upgrade pause and drain the worker first, then run the following from the checkout.

```bash
./lab.sh backup
git pull --ff-only
./install.sh
uv sync --frozen
docker compose ps
curl -fsS http://127.0.0.1:8080/health
```

For a fresh installation follow the [platform guide](PLATFORM.md). Expect version 0.7.0 with database and worker online. Schema 005 is unchanged. Keep ports 8080 and 55432 on loopback. Check free disk, RAM, NVIDIA driver and model server separately. Genesis does not install drivers or manage model residency.

## 2. Rehearse without a model

Install age, minisign and zstd on the host. The rehearsal uses temporary SQLite databases and disposable keys. It never opens your lab database, sends requests to providers or exports your actual study. Use new output directories for every run.

```bash
uv run --frozen python -m unittest discover -s tests
uv run --frozen python -m genesis.rehearsal --out reports/rehearsal
```

The fixture pauses after 13 calls, reopens the database, verifies the paused state and recent memory, resumes through three rounds and an audit, then signs, encrypts and restores a study. It checks repeat import and compares the restored evidence before and after a rollback when there is an accepted policy. It continues the first restore through round four. Inspect original, rollback and continued subdirectories. Foreign signature and corrupt payload diagnostics during the test suite are expected. Check for skipped encryption tests if tools are missing.

## 3. Optional user service and reboot check

Compose already uses restart policies. For explicit login startup on a single-user machine with Docker access, install the unit below. It runs the existing Compose project without rebuilding it. It never launches a second worker or starts a model server. Use a trusted checkout owned by your user. Do not change the directory or Compose project name.

```bash
unit=$(systemd-escape --path --template=genesis-lab@.service "$PWD")
install -Dm644 deploy/genesis-lab@.service "$HOME/.config/systemd/user/genesis-lab@.service"
systemctl --user daemon-reload
systemctl --user enable --now "$unit"
systemctl --user status "$unit"
```

The unit is a oneshot, so active (exited) means Compose startup succeeded. Use the health endpoint to check ongoing status. Docker must run at boot. The user manager normally starts on login. For unattended operation review user lingering with your Ubuntu administrator. Stopping the unit stops this Compose stack. Disable with `systemctl --user disable --now "$unit"` after draining work.

For the reboot drill use a separate offline demo mission with a generous deadline. Pause after several calls, wait until in-flight work finishes and record the mission ID, calls, attempts and last ten outcomes. Reboot during a maintenance window. After login recompute the unit variable, check service status, Compose and health, and confirm the same paused mission has made no new calls. Restore local model availability before resuming live work. Resume the demo, verify completion and replay, and retain a dated operator record of pre/post counts with the report. Deadlines continue during downtime. If needed inspect `journalctl --user -u "$unit"` locally. Do not publish raw logs.

## 4. Run the HP Z trial

Start the trusted local Magnitude or llama-swap gateway. Verify that the selected model runs locally and leave other missions idle. In Settings discover the exact Qwen ID. For a first run set **400 calls, 180 minutes, 256 output tokens and a 3 second interval**. The scheduler needs at least 372 slots for three worst-case rounds and the final audit. Extra calls allow retries. The practice case field is ignored for evolution. There is one dispatch at a time and no external fallback.

```bash
./capsule.sh trial z7 --live --out reports/z7
```

Use a unique mission name. Only add `--cold-start` when you have independently verified the model was unloaded and discovery will not preload it. The flag labels your observation and never unloads anything. The command checks the worker heartbeat, exact model listing and saved profile, schedules the mission, then monitors it. Closing the terminal stops observation only. Use Mission Control to pause, resume or stop the actual mission. To observe a resumed mission or regenerate evidence from a completed study use the relevant command below.

```bash
./capsule.sh trial z7 --attach --out reports/z7-attached
./capsule.sh report z7 --out reports/z7-final
./capsule.sh replay z7 --offline
```

A trial returns a failure status for blocked, unfinished or unverified results. Preserve failed reports. Address the cause before resuming. A worker heartbeat older than 180 seconds ends observation. Reports never dispatch inference. CLI-only studies can use `uv run genesis report NAME --out DIRECTORY` with their own GENESIS_DB_URL.

### Interpret the archive

- Retain report.md and report.json. Record GPU type, model artifact digest, model-server version and loading configuration separately. The report fingerprints the Genesis Python source and model ID. It cannot establish a digest of weights behind a proxy.
- First practice latency includes any load delay. The later median covers remaining practice requests. Monitoring samples approximate system-wide used RAM and the first GPU's VRAM roughly every two seconds. Short spikes may be missed. Attached observations cover only their monitored interval. Historical reports have no live samples. Missing values are null or unknown.
- Split sizes count unique problems. Response and token totals count scored local calls across contenders. Missing token usage makes the affected total unknown. The history arrays follow family_order. In each history entry wins and losses are relative to the incumbent. The top-level audit compares the tested strategy with G0. Check still_active after rollback. An audit is descriptive. No new candidates is a valid outcome that still advances to audit.
- Provider accounting is local to the source and excluded on import. The shareable report omits names, endpoints, prompts, keys, raw answers and hidden points. It includes study and agent UUIDs. Review these identifiers before sharing.

## 5. Compare the transfer

Follow [Phase 6 key setup](PHASE6.md). On the source, export the same settled checkpoint used to generate the final report.

```bash
./capsule.sh export z7 --sign-key ../lab-keys/sender.key --recipient-file ../lab-keys/owner.pub --out ../z7.genesis
```

On the clean destination, copy the encrypted capsule and a trusted copy of the source report.json to the paths below. Compare before binding, continuing, or rolling back.

```bash
./capsule.sh import ../z7.genesis --identity ../lab-keys/owner.key --trust ../lab-keys/sender.pub --dry-run
./capsule.sh import ../z7.genesis --identity ../lab-keys/owner.key --trust ../lab-keys/sender.pub
./capsule.sh report z7 --compare ../source-report.json --out reports/z7-restored
```

Require verified replay, zero mismatches and a matched evidence fingerprint. The comparison hashes portable study data except mutable mission status. A report comparison is separate from signature verification. Keep the source backup. Accept workstation readiness only after documenting live trial and audit results, recovery and a clean transfer. A failed promotion or a zero gain should be recorded as such.
