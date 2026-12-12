# Phase 8 · Shared practice memory

Version 0.8.0 consolidates the evidence from a formula-v1 study as it is read. The SQL ledger remains authoritative. Explorer and Solver share memory within that study. Neither agent can retrieve examples from another study, an evaluation, an audit or a remote second opinion. Consolidation uses no model calls or background service.

## Upgrade and try it

Pause and drain active work first. Keep the same checkout, Compose project, database volume and .env.

```bash
./lab.sh backup
git pull --ff-only
./install.sh
curl -fsS http://127.0.0.1:8080/health
```

Migration 006 adds an archive flag, initially false for all existing examples. The web container applies it on startup. Standalone CLI installations should run `uv run --frozen genesis init` against their existing database. Redis is optional.

For a quick check, create a 24-case offline practice mission named curves with at least 24 calls. Open **Memory** and switch among the three views.

| View | What to look for |
| --- | --- |
| Semantic | Example IDs, verified coefficients, source case, reuse count, priority and eligibility. |
| Episodic | The ten latest practice attempts, including misses, observation counts and number of examples supplied. |
| Procedural | Results grouped by family, number of observations and number of examples. Compare the sample counts alongside the smoothed success rates. |

The procedural view describes outcomes under the existing sampling policy. More examples may have been supplied on harder problems. A higher rate alone does not prove a strategy caused the improvement.

## Retrieval and forgetting

A candidate needs 12/12 matches and a valid checksum. Its solution must agree with the typed response and visible measurements. Incompatible solutions to identical observations are marked as conflicts and withheld. Equivalent predictions across the full integer domain are grouped within a family. The newest eligible representative is used. Original attempts remain available for replay.

Adaptive local and hybrid practice consider up to 16 eligible examples per family ordered by priority. Each reuse contributes one trial. Confidence is (successful reuses + 1) / (reuses + 2). Priority equals confidence multiplied by 2 raised to the power of −age/32. Age counts subsequent same-family practice attempts since creation or last use. A new example starts at 50%. After 32 unused family cases its priority is 25%. Priority affects retrieval alongside numerical fit, recency and optional local similarity hints. Fixed practice retains recency order. Tournament policies keep their frozen evidence.

Choose **Archive** on a completed practice mission, or pause and drain it between cases. This prevents future retrieval. **Restore** rechecks eligibility. Evolution missions cannot be edited this way. Archiving keeps the original evidence, existing checkpoints and aggregate statistics. It does not erase an example from previous prompts, trained parameters, backups or a Redis service. Permanent revocation is a separate integrity operation that can block training or transfer.

## Host commands

The Compose companion uses uv and reads the local .env. Substitute your study name and an example ID from the first command.

```bash
./capsule.sh memory curves
./capsule.sh memory-set curves EXAMPLE_ID archive
./capsule.sh memory-set curves EXAMPLE_ID restore
./capsule.sh memory-benchmark curves linear --iterations 20
```

For a standalone database use `uv run --frozen genesis` in place of `./capsule.sh`. The memory command includes synthetic solutions. Keep its output private. The benchmark emits aggregate metrics only.

### Optional Redis Agent Memory benchmark

The supported interface is the legacy [Agent Memory Server V0](https://github.com/redis/agent-memory-server/tree/main/V0) HTTP API. A standalone Redis socket or managed Iris account is insufficient. Use a trusted loopback service configured for local processing. In routing/local.toml set the top-level redis field before the first section, as shown in [the configuration example](../routing/example.toml). Follow the [routing guide](ROUTING.md) and create a fresh adaptive mission with enough extra calls for indexing and retrieval.

The worker writes eligible practice solutions with deduplication under a genesis- plus study UUID namespace. Only exact matches returned with the same namespace can boost an already eligible SQL example. Old unscoped entries are ignored. Missing, malformed, foreign and unavailable cache results cannot introduce new evidence. A restored installation can start with an empty cache.

```bash
./capsule.sh memory-benchmark curves linear --iterations 20 --redis
```

The optional probe sends the visible observations of an eligible example to the configured service. It performs read-only searches independently of mission call slots. Each series is bounded to 1–50 queries and stops after three errors. Compare hits, error counts, median and p95 latency, client CPU milliseconds and approximate system CPU percentage with Magnitude idle and active. SQL measures the authoritative candidate query. Redis measures the additional HTTP lookup for the same example. These timings do not measure scientific accuracy or imply a speedup. Disable Redis if it adds contention without useful recall.

## Transfer and verification

The [signed and encrypted study capsule](PHASE6.md) now includes a versioned memory checkpoint. Its digest binds practice outcomes, visible targets, example references, content checksums and archived IDs. Import validates the checkpoint before committing and rebuilds views from the transferred evidence. Earlier capsules without this field remain readable. Use the same software version on both machines for comparisons. Keep a full backup for disaster recovery.

Run `uv run --frozen python -m unittest discover -s tests` with age, minisign and zstd installed to include encrypted restore tests. A loopback HTTP fixture checks cache request and response behavior. A live Redis installation and workstation contention still require a local benchmark.
