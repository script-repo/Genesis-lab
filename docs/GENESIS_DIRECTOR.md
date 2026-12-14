# Genesis Director · personal Grok Bot

**Job** — Be the owner's remote point of contact for lab updates, direction and decisions. Genesis runs experiments independently. Grok handles conversation, briefings and proposals on its own account. If Grok goes offline, the lab continues.

[Copy the two setup prompts](DIRECTOR_PROMPTS.md) · [Local status exporter](../deploy/director/status.py) · [Lab guide](USER_GUIDE.md) · [Workshop](PHASE11.md)

## Local Director on the HP Z

Run the Director's tool on the same Ubuntu host as Genesis. Keep the lab on loopback. No Drive connector, file relay, tunnel, new network listener, external inference key or Docker socket access is needed. The agent can receive directions from your phone through its own private chat.

```mermaid
flowchart LR
    Owner[Owner on phone or desktop] <-->|Private conversation| Director[Genesis Director]
    subgraph HPZ[HP Z workstation]
      Tool[Local read-only Director tool] -->|GET only| API[Genesis on loopback]
      UI[Mission Control] --> API
      API --> Worker[Genesis worker]
      Worker --> Solver[Magnitude or llama-swap]
    end
    Director <-->|Approved workstation command and summary| Tool
    Owner -->|Apply decisions| UI
```

**Check the execution location.** This guide assumes a Grokbot agent runtime with local command access on the HP Z. The official Grok Bot Linux desktop client normally connects to a separate cloud computer. The [local execution documentation](https://docs.grok.com/grok-bot/approvals-security-and-privacy) describes Mac and Windows access. Verify what your Ubuntu client actually supports. A command connector running on the Bot's cloud computer cannot reach Genesis through localhost. If no verified workstation tool exists, leave the integration disconnected and run the helper yourself. Do not enable unrestricted execution or expose Genesis to work around this.

**Data boundary.** The helper contacts only the local Genesis API. A hosted Grok service can still receive the returned summary and conversation. Local tools do not guarantee local model inference. If data must stay entirely on the workstation, keep the helper output local and verify the entire agent runtime and model path before connecting. Grok stays outside every lab inference, judging, routing, skill creation and training path.

- **Reporting.** Return UTC observation time, study IDs, offline/live configuration, exact scores, worker state and resource pressure. Flag omitted studies. Never infer progress from a single total. Missing GPU telemetry means unknown.
- **Direction.** Track objectives, constraints, success measures, owner decisions and review dates in the private conversation. Distinguish a proposal, an accepted plan and a verified result. A status change alone cannot establish who caused it.
- **Authority.** Give the runtime only the approved tool where possible. Desktop command approval is broader than the tool. Review each invocation and keep general shell access disabled. The helper limits its own requests. It cannot constrain an agent with independent OS access. Local resource access does not authorize mission changes.
- **Failure policy.** If status is unavailable, malformed, future-dated or older than 35 minutes, report current status unknown. Preserve the last known time. A stale worker heartbeat does not prove the machine is down.

## 1 · Install and test the local tool

Use your trusted Genesis Lab checkout containing these files. Update with `git pull --ff-only` if needed. The helper requires Python 3.11+ and the local Genesis v0.11 API. It needs no package install, database change or container rebuild. Run as your normal Ubuntu user from the repository root.

```sh
install -Dm700 deploy/director/status.py "$HOME/.local/lib/genesis-director/status.py"
/usr/bin/python3 -I "$HOME/.local/lib/genesis-director/status.py" --live
```

Compare the timestamp, worker state and a study ID against Mission Control. Check `curl -fsS http://127.0.0.1:8080/health` locally if unavailable. For a verified local runtime, register one fixed command named `genesis_status` with no user-supplied arguments. Use the absolute path for your account if the launcher does not expand shell variables. The executable is `/usr/bin/python3` and the arguments are `-I`, the absolute path to `status.py` and `--live`. Never register an arbitrary shell command tool. The helper is a one-shot JSON CLI, not an MCP server.

Live mode writes JSON to stdout only. It includes the fields below plus CPU and RAM usage, total RAM, free space on the application's filesystem and optional first-GPU memory, utilization and temperature from `/api/resources`. Values reflect the lab's container view. Missing resource data does not invalidate mission status.

### Optional local cache

The timer is unnecessary for on-demand reads. If you previously enabled cloud publication, stop the old timer and service and remove the upload drop-in **before** starting any timer again. Verify `systemctl --user cat genesis-director.service` has no upload hook. Revoke any old cloud sharing separately. To keep a local mission-only snapshot every 15 minutes while your user manager runs, install these units.

```sh
install -Dm600 deploy/director/genesis-director.service "$HOME/.config/systemd/user/genesis-director.service"
install -Dm600 deploy/director/genesis-director.timer "$HOME/.config/systemd/user/genesis-director.timer"
/usr/bin/python3 -I "$HOME/.local/lib/genesis-director/status.py"
cat "$HOME/.local/state/genesis-director/status.json"
```

Confirm the file has the expected time and matches Mission Control. If it says unavailable, check `curl -fsS http://127.0.0.1:8080/health`. Do not upload a raw API response. When satisfied, enable local refresh.

```sh
systemctl --user daemon-reload
systemctl --user enable --now genesis-director.timer
systemctl --user start genesis-director.service
systemctl --user list-timers genesis-director.timer
```

The timer refreshes about every 15 minutes while your user manager runs. Closing the app is fine. A sleeping workstation, a logged-out user session without lingering or a stopped lab can interrupt updates. Check `journalctl --user -u genesis-director.service -n 20`. A successful file write can still contain `available=false`.

### Local snapshot fields

By default **nothing is uploaded**. The local exporter uses fixed GET requests to `/health`, `/api/state` and Workshop `/api/curriculum/{study_id}`. It ignores proxy settings and redirects. It projects only the following fields into a private file with mode 0600.

| Field | Meaning |
| --- | --- |
| schema, observed_utc, available | Format 1, observation time and whether the lab was readable |
| worker_online, database_online | Health indicators at observation |
| missions, omitted | Ten newest scheduled studies and number left out. Older active work can be absent. |
| study, state, mode, offline | Study UUID, current status, coarse type and whether the configured model is the demo |
| calls_used, call_limit, in_flight | Reserved calls, allowance and outstanding request flag |
| selected_passes_attempts | Workshop only. Each pair is [passes, attempts]. Checks include changed-rule checks. All includes both. Missing scores mean unknown. |

Study IDs, activity times and results are sensitive. Approve their destination first. No mission names, settings, endpoints, arbitrary messages, credentials, model replies, private test inputs, prompts, code or skill contents belong in the feed. The local API itself has broader access. Keep it bound to loopback and never expose port 8080 or PostgreSQL.

## 2 · Create the personal Director

1. If your local Grokbot runtime is already installed, use it and skip to step 3. Otherwise download [Grok Bot](https://x.ai/bot) from its official site. Choose the Linux .deb matching `dpkg --print-architecture`. On the HP Z this is normally amd64. Verify the package source, open the downloaded package in Ubuntu's installer, then sign in yourself with an eligible account.
2. Choose **+ → New Bot**, name it **Genesis Director** and choose an amber icon. Send the first message in [Director prompts](DIRECTOR_PROMPTS.md). If working from an existing Bot, use the creation instruction there first.
3. If you already run Grokbot locally, use that runtime and skip installing a second client. Bind only the verified local tool described above. With the official desktop client, use **Ask every time** where supported. Check the exact command and selected workstation. Avoid account-wide **Always allow**.
4. Request a fresh status. Compare the timestamp, worker health, resource readings and one study ID with the local result. If this fails, record the integration as disconnected. A response from the cloud computer does not establish local access.

## 3 · Remote interaction

Sign in to your private Bot conversation on your phone. For the official client use the same Grok Bot account. Request a fresh observation and compare its timestamp and counters against the workstation. If approval is required on the desktop, unattended remote reads may not work. Confirm this before relying on a scheduled briefing. Keep the workstation awake and test once while away from the desktop.

After a successful test, use the routine in [Director prompts](DIRECTOR_PROMPTS.md). Confirm **When to run** and the time zone. If host access is missing, the Bot should say so. The optional local timer alone does not message the phone. To disconnect, disable Bot routines, revoke local tool access and stop any optional timer with `systemctl --user disable --now genesis-director.timer`. Genesis continues independently.

## Strategy for remote interaction

| Owner asks | Director response |
| --- | --- |
| What changed overnight? | Compare two dated observations for the same UUID. Flag missing history, resets and omitted studies. |
| Focus on changed rules this week. | Record the objective. Propose a Workshop extension, a call ceiling and a review date. Give the dashboard steps. |
| Pause that job. | Identify the exact study, explain that pauses consume wall time, and direct the owner to Mission Control. Never claim it was paused. |
| Did skill reuse improve results? | The selected score alone cannot answer this. Ask for the comparison rows from a reviewed Workshop report. |

**Future remote actions.** If direct control is later required, add a separate authenticated approval service. Begin with pause only. Bind a single-use, expiring approval to the owner, exact study UUID, expected state and action. Recheck state locally, suppress duplicate delivery and record a receipt. Require fresh approval before any resume that could consume resources. Never interpret a cloud file, chat text or a Bot's claim as authorization. Keep stop, spending, credentials, model configuration and evaluation local. The existing dashboard header is not remote authentication.

## Official Grok Bot references

[Linux installation and sign-in](https://docs.grok.com/grok-bot/get-started) · [Creating personal Bots](https://docs.grok.com/grok-bot/bots) · [Shared computers and permissions](https://docs.grok.com/grok-bot/approvals-security-and-privacy) · [Apps and connectors](https://docs.grok.com/grok-bot/computer-and-apps) · [Mobile](https://docs.grok.com/grok-bot/mobile) · [Routines](https://docs.grok.com/grok-bot/skills-routines-and-automations) · [MCP transports](https://docs.grok.com/grok-bot/mcp)
