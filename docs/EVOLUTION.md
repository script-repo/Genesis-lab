# Phase 4 • Behavioral evolution

Version 0.4.0 evolves **how Explorer and Solver use measurements and verified examples**. An individual is one joint strategy. Each strategy has a stable study-local G number, parent IDs and a hash of its four family settings. G numbers count strategies, including rejected branches. They do not count successful promotions. Model weights remain fixed.

## Upgrade from 0.3.0

Pause active work and wait for in-flight requests to finish. Use the original checkout, .env and Docker Compose project so PostgreSQL uses the same volume.

```sh
./lab.sh backup
git pull --ff-only
./install.sh
```

The API runs migration 003, adding evolution and panels tables. Existing missions remain practice-only. Keep the backup and its checksum private. Use the matching 0.3 checkout if you need to roll back the database and software together. A strategy rollback only changes the selected policy.

## First tournament

1. Open [Mission Control](http://127.0.0.1:8080). Under Settings select **Offline demo**, call limit **320**, interval **1 second** and a 60-minute time budget. Save. The call limit is deliberately larger than the default for practice.
2. Choose New mission, supply a unique name and select **Evolution · 1 round**. Start. For evolution, 12 practice cases per round override the practice case count. Each round runs two challengers when available. A final independent audit follows the last round.
3. Open Evolution. Select any G number to inspect points and frozen examples by family. Solid edges show the primary parent. Dashed edges identify a second donor. Diversity is the mean proportion of eight gene fields that differ across all pairs in the archive, including example identities.
4. Read the matched wins/losses, total passes, individual family scores, generated tokens, observations and seconds. The audit never promotes a challenger. The Overview chart and Memory list cover practice only.
5. Choose **Verify replay**. Genesis re-renders the recorded prompts, checks their hashes, re-scores stored model answers, and recomputes decisions without contacting a model. A count of zero means no panel has finished. This is a consistency check, not cryptographic proof of origin.
6. For a real study select the exact model in Settings, then start a separate evolution mission. Keep the backend weights, template and model ID stable. Genesis cannot detect a model server replacing weights under an existing ID. Missing or zero completion token counts prevent promotion. Do not infer improvement from the demo.

| Rounds | Minimum call limit | With retry room |
|---|---:|---:|
| 1 | 156 | 180 |
| 2 | 264 | 300 |
| 3 | 372 | 400 |
| 4 | 480 | 500 |

The admission bound is 12 practice calls plus up to 4 × 24 tournament calls per round, then up to 2 × 24 audit calls. Identical baseline and incumbent IDs share a single evaluation. A first round can finish in 108 calls with no promotion, or 132 with a promotion. At 15 tokens/s, 156 calls using the full 256 output tokens would require about 44 minutes for decoding alone. Allow time for prompt ingestion, cold starts and intervals. Budgets include interrupted dispatches. Time and call limits can end a study before its audit. Partial panels never promote.

## How a strategy earns promotion

- G0 uses six points and no saved examples. Practice outcomes rank families by smoothed success over the last ten attempts. A specialist can reveal two extra observations or change the selection of up to two verified same-family examples. The other candidate attempts a crossover using a family from another branch, including archived candidates. Otherwise it favors a distinct specialist. Duplicate genomes are skipped.
- A panel freezes the example contents, matches all strategies on the same 24 new functions (six per family) and rotates dispatch order. Hidden points stay in the evaluator. Function hashes prevent panel and practice reuse. Panel responses cannot become practice examples.
- To qualify, beat the incumbent by at least two passes, match or exceed the baseline total, lose at most one pass per family and spend at most 125% of incumbent completion tokens. Among qualifiers prefer more passes, then fewer tokens, then lower ID. This heuristic does not establish statistical significance.
- If the incumbent trails G0 by two or more overall or in any family during a tournament, revert to G0 before considering a promotion. This is a behavioral regression check. It says nothing about neural forgetting. The separate audit is descriptive.
- Offline simulation uses the existing enumeration solver. On evaluation and audit only, the simulator replaces six-point, zero-example answers with an invalid response when the first byte of the function hash is below 128. It charges 32 simulated tokens plus two per example. This deliberately favors some mutations to exercise selection. Live runs use actual responses and reported usage.

## Recovery and checkpoints

The PostgreSQL worker holds the lab lease. Each successful evaluation commits one answer and cursor update together. After interruption, a pending request can be retried and charged again. Pause or stop takes effect between calls. An already dispatched result may finish. A stopped job cannot be resumed.

To restore, pause and drain the mission or use a completed checkpoint. Select an earlier primary ancestor, then **Restore checkpoint**. A pending practice case must finish first. A partially scored tournament is discarded, with its functions still reserved. The system preserves charged calls and historical decisions. A replacement panel may require more budget than remains.

For completed missions with at least 156 calls left and fewer than four rounds, **Run another round** starts a new timed round and independent audit using the selected checkpoint and original model. It preserves existing charges. Historical audits describe their original parents. Use a new study if the budget is insufficient.

## Local API

- POST /api/missions accepts name, delay (minutes) and rounds (0 for practice or 1–4 for evolution).
- GET /api/evolution/{study_id} returns lineage, decisions and progress. Practice-only missions return null. Add ?replay=true for verification.
- POST /api/evolution/{study_id}/rollback/{strategy_number} restores an eligible ancestor.
- POST /api/evolution/{study_id}/extend starts a further bounded round.

All POSTs require X-Genesis set to local. Use a trusted single-user machine. The interface has no public authentication. Signed portable capsules, neural training and external inference are separate milestones.
