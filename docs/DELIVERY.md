# Build order and release checklist

One implementation team can ship in the order below. Each row is a separate reviewable change. Use synthetic fixtures throughout CI. No paid API or live model dependency in CI.

| ID | Depends on | Build | Required evidence |
|---|---|---|---|
| G01 | — | Package, migrations, Compose, doctor, config validation and fixture server | Fresh DB initializes twice. Refuse invalid limits, placeholder live model and missing keys. Local-only doctor succeeds offline. |
| G02 | G01 | Versioned generator, strict solver parser and independent evaluator | Golden cases for four families, negative modulo, schema rejection, duplicate function handling, deterministic replay. Prompt snapshots contain zero hidden data. |
| G03 | G02 | Session state, CLI control, serialized worker and local adapter | Run against stub and Magnitude or llama-swap. Simulate timeout, malformed reply, lost DB connection, duplicate worker, pause mid-call and process kill after reservation. No duplicate scored row. |
| G04 | G03 | Memory, Explorer, candidate evaluation, immutable histories and rollback | Force a successful promotion, a cost rejection and a rollback. Repeat with cold cache. Compare exact scores, retrieval IDs and ancestry. |
| G05 | G03 | Metered remote fallback, redaction and usage report | Simulated free account with 1,000 tokens and 25% reserve admits 750 total, denies one more. Exercise concurrent reservations, shared pool, 429, missing usage, reset and disabled cloud. Assert zero evaluation egress. |
| G06 | G04, G05 | Signed encrypted capsules, dry run and offline replay | Restore to new DB with no credentials for providers. Reject corrupt signature, invalid parent, tampering, oversized records, duplicate paths and foreign trust key. Reject without partial writes. Reimport idempotently. |
| G07 | G06 | Ubuntu runbook, systemd unit, example reports and real hardware trial | Archive sanitized environment versions, cold and warm latencies, peak RAM/VRAM, full audit and transfer comparison. Show recovery after reboot. |
| G08 | G07, optional | Redis Agent Memory and local decision shadow adapter | Bench CPU contention with Magnitude active. Retain only if useful. No impact on release eligibility. |

## Golden acceptance walk-through

1. On A run two rounds with a deterministic fixture that returns valid parameters on 14 baseline cases and 16 candidate cases on panel one. Use the promote fixture and matching per-family distribution. Verify active generation changes. On panel two force an excessive token cost. Confirm rejection.
2. Pause, restart and query the last ten outcomes. Compare against SQL. Confirm no queued inference while paused. Roll back and inspect the preserved accepted generation. Test transfer once before rollback and once after rollback in separate destination databases.
3. Export with known recipient. Check rejected dry run with wrong trust key. Import twice with correct key. Replay should report zero mismatches and zero inference calls. Disconnect all remote services and resume one additional round with no reused case.
4. Repeat a full three-round study using the workstation's actual local backend. Document results even if every promotion fails. Compare baseline and active policy on the independent audit and record any missing telemetry. A fixture-only win cannot be advertised as measured improvement.

## Release report

Emit one machine-readable JSON report and a concise Markdown rendering. Include build and model fingerprints, study status, agent IDs, active version and parent, objective, split sizes, pass counts per family, paired wins/losses, token totals, measurement count, elapsed time, budget denials, provider recovery rate, promotions and reasons, replay mismatch count and resume eligibility. Mark missing values unknown. Include exact command sequence and redacted configuration. Keep prompts, keys and hidden cases out of public reports.

**Definition of done:** G01–G07 pass, repeatable clean restore demonstrated, no external spend by default, no concealed evaluation failures, all CLI examples exercised from a fresh checkout. Record separately whether a learned policy actually beats generation zero.
