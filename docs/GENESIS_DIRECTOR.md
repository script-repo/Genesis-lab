# Genesis Director · personal Grok Bot

**Job** — Be the owner's remote point of contact for lab updates, direction and decisions. Genesis runs experiments independently. Grok handles conversation, briefings and proposals on its own account. If Grok goes offline, the lab continues.

[Copy the two setup prompts](DIRECTOR_PROMPTS.md) · [Local status exporter](../deploy/director/status.py) · [Lab guide](USER_GUIDE.md) · [Workshop](PHASE11.md)

## Architecture and trust

```mermaid
flowchart LR
    Owner[Owner on phone or desktop] <-->|Private chat| Director[Personal Grok Bot]
    Director -->|Read only| Snapshot[Private status copy]
    Publisher[Optional outbound sync] --> Snapshot
    Exporter[Local status exporter] --> Publisher
    Exporter -->|GET only| API[Genesis loopback API]
    Owner -->|Review and apply decisions| UI[Local dashboard]
    UI --> API
    API --> Worker[Genesis worker]
    Worker --> Solver[Configured lab models]
```

Grok Bot's desktop client supports Linux. Bots normally work on a separate cloud computer. Its localhost and command-based MCP connectors run there. Installing the desktop client alone does not connect that computer to Ubuntu. Local execution support can vary by platform. This design needs no desktop command access, public port, inbound tunnel, Grok API key in Genesis, or local GPU allocation for the Director.

- **Conversation.** Use one personal Bot. Its lasting instructions cover preferences, objectives and decisions. Do not treat a separate Bot as a security boundary. Bots on an account share their cloud computer and connected apps.
- **Reporting.** Read only the approved snapshot. Report its UTC timestamp, scope, offline/live configuration, worker state and exact counts. Direct percentages require a denominator. A stale heartbeat can follow a worker outage and does not prove the machine is down.
- **Direction.** Keep a dated decision log in the private conversation. Record the objective, constraints, chosen study, success measure, next review and owner decision. Mark requests proposed, accepted, applied or verified. Only an owner report or fresh evidence establishes execution. A status change alone cannot establish who caused it.
- **Separation.** Grok never solves cases, proposes answers, acts as a judge, enters the routing pool, trains agents, grades results, writes skills or consumes lab inference quotas. Use separate account usage for Director conversations and routines. No remote writes ship in this integration.
- **Failure policy.** If a snapshot is missing, unavailable, more than 35 minutes old, dated in the future or malformed, say that live status is unknown. Show the last observation time where possible. Never infer overnight progress from a single cumulative total. Keep experiments running independently.

## 1 · Install the optional reporter on the HP Z

Use a trusted checkout containing these files. If already installed, update from the original project directory using `git pull --ff-only`. No database migration or change to the v0.11 lab containers is needed for the reporter. For an older installation follow the [upgrade guide](PLATFORM.md) first.

Run these commands in the repository root as your normal Ubuntu user. Python 3.11 or later and a running systemd user session are required for the timer. The script alone works without systemd.

```sh
install -Dm700 deploy/director/status.py "$HOME/.local/lib/genesis-director/status.py"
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

### Exactly what leaves the lab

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

1. Download [Grok Bot](https://x.ai/bot) from its official site. Choose the Linux .deb matching `dpkg --print-architecture`. On the HP Z this is normally amd64. Verify the package source, open the downloaded package in Ubuntu's installer, then sign in yourself with an eligible account.
2. Choose **+ → New Bot**, name it **Genesis Director** and choose an amber icon. Send the first message in [Director prompts](DIRECTOR_PROMPTS.md). If working from an existing Bot, use the creation instruction there first.
3. Leave local execution disabled. Start with a manual status test. Review the JSON, then send only its contents in the private Director conversation if you approve sharing it with Grok. Ask for a dated briefing and compare it with the dashboard.
4. Sign into the Grok Bot mobile app on iOS or Android with the same account. Enable notifications and open the same private conversation. Ask for a change of direction. Verify the Bot drafts an action and the dashboard stays unchanged.

## 3 · Optional automatic remote updates

One practical route uses **a dedicated Google Drive account** containing only the Director feed. A separate account matters because the connector might have access beyond a single folder. Use the manual path if you cannot limit the account appropriately. Cloud access is optional and carries the account's privacy and retention terms.

1. Create a private folder named `GenesisDirector`. On Ubuntu install rclone from a trusted source if needed. Run `rclone config` interactively and configure a Google Drive remote named `director` for the dedicated account. Keep credentials local. Never send configuration files or authorization codes in chat.
2. In Grok Bot, connect the Google Drive app to that dedicated account. Prefer read-only permissions where possible. The Director's instructions forbid changes. The lab never reads this cloud copy. Bot instructions alone cannot enforce the connector's permissions.
3. After explicitly choosing to share the listed fields, run the following once. It overwrites only the named destination file. Never sync the project folder.

```sh
/usr/bin/rclone copyto "$HOME/.local/state/genesis-director/status.json" director:GenesisDirector/status.json
```

4. Ask the Director to read that exact file through the connector and return its `observed_utc`. Compare with the workstation copy. If the connector cannot read JSON content, keep manual sharing until a suitable connector is available. If the test passes and you want ongoing uploads, run `systemctl --user edit genesis-director.service` and save this drop-in. Check `command -v rclone` first and use the actual absolute path.

```ini
[Service]
ExecStartPost=/usr/bin/rclone copyto %h/.local/state/genesis-director/status.json director:GenesisDirector/status.json
```

5. Run `systemctl --user daemon-reload` and `systemctl --user start genesis-director.service`. Check the timestamp again from your phone after one timer interval. Cloud files can be cached. A newer file replaces the older snapshot. Historical comparisons need a prior recorded briefing.
6. Request the routine in the prompt file. Confirm **When to run** and the time zone. Trigger a manual test because the first scheduled run waits for its configured time. The 15-minute publication interval does not guarantee an alert every 15 minutes. More frequent Bot checks consume separate Grok usage.

**To disconnect**, disable the timer with `systemctl --user disable --now genesis-director.timer`, stop any active publisher with `systemctl --user stop genesis-director.service`, remove the upload line using the same systemd editor, disable the Bot routine, disconnect the app and revoke the dedicated credentials. Delete the cloud copy separately if desired. The lab continues.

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
