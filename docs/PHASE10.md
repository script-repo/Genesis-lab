# Phase 10 · Adaptive curriculum

Read the [six-month user guide](USER_GUIDE.md) or its [print edition](Genesis-Lab-User-Guide.pdf) for setup, actions and interpretation. This page describes the decisions that a second operator can reproduce.

## Course contract

Use **New mission → Adaptive curriculum · local**. Migration 008 adds an opt-in flag, initially false for all existing missions. Each course uses one fixed solver, offline or through the configured loopback API. Phase 9 populations, neural routing, provider opinions and evolution panels stay separate. The installed scheduler still uses the same single worker, call reservations, deadlines and pause controls.

A cycle has 12 cases. Genesis rotates through numbers, words and lists. In each subject the first three visits are guided practice. The fourth visit is a fresh check with the same allowed operations and six visible examples but no strategy hint. No case contains an earlier answer. The test measures performance after intervening practice. It does not isolate the effect of long-term memory or changes to model weights.

| Subject | Available steps | Example |
| --- | --- | --- |
| Numbers | double, plus3, negate, square | 2 → 4 → 7 uses double then plus3 |
| Words | reverse, left, next, repeat | cat → atc → bud uses left then next |
| Lists | reverse, left, plus3, repeat | [1,2,3] → [3,2,1] → [3,2,1,3] uses reverse then repeat |

Words are generated lowercase strings. Left moves the first element to the end. Next advances every letter with wraparound. Repeat appends a copy of the first element. On lists, plus3 adds three to each item.

The level is the required number of distinct steps, from one to three. The solver returns a JSON object such as `{"steps":["double","plus3"]}`. The evaluator rejects extra keys, duplicates, unknown names, repeated steps, wrong lengths and malformed or oversized replies. Invalid counts as a miss. Twelve correct private outputs earn a pass. Different step orders can be equivalent. The generator checks that every sequence fitting the visible examples agrees on the private tests.

Each task uses a new study-derived token. The token and private pairs stay out of model requests and dashboard results. A rule or individual input can recur across lessons. The offline solver enumerates candidates using the public inputs only.

## Decisions and evidence

- A check pass and at least two practice passes advance that subject by one level. A failed check drops it by one. Other results hold steady. Floors and ceilings apply separately to each subject.
- Practice rotates forward simulation, backward reasoning and comparison of properties. On the second practice, Genesis borrows the method from the highest-level successful guided case in a different subject, preferring the most recent tie. Without such a case it keeps the rotation. Only the fixed hint text is reused. Reuse scores are observational. They cannot establish that borrowing caused a gain.
- The dashboard shows the latest attempted level and the next lesson separately. The checks table and exported reports group checks by level. Reuse is a subset of practice. Invalid replies count across both practice and checks.
- A pending request is committed before dispatch. Retry reconstructs and validates the original lesson. A provider failure uses a call but creates no learning event. A scored miss does create an event. A replay recomputes decisions and scores from the ordered study record.
- Curriculum records use a separate split. They never enter formula memory, router training or tournament panels. Same-study continuation retains the course. A fresh mission starts from level one.

## Local API and continuation

Use the trusted loopback dashboard or the existing same-origin JSON API with the `X-Genesis: local` header for writes.

| Request | Result |
| --- | --- |
| POST `/api/missions` with `{"name":"course-a","mode":"curriculum"}` | Queues a course with saved settings. Training and tournament rounds must be off. |
| GET `/api/curriculum/{study_id}` | Returns per-subject totals, ordered decisions and next lesson. Borrowed references are one-based case numbers. |
| POST `/api/curriculum/{study_id}/extend` with `{}` | Requeues completed or exhausted courses with saved limits and a new time window. |

Extension keeps calls already spent. Save the same model ID and URL, set a total case target above the scored count and allow at least one remaining call per additional case. Limits are 320 cases, 500 calls and 1,440 minutes per time window. A running, paused, stopped or blocked mission cannot be extended. Use Resume for paused or blocked work. A course that exhausts the call ceiling requires a new study for further experiments.

For portability follow [signed transfer](PHASE6.md) on v0.10.0 at both ends. The curriculum-v1 manifest covers the lesson requests and typed results. Import checks regenerated tasks, ordering, source selection, scores and rendered prompt hashes. After binding, the destination has its own call budget, endpoint and fresh randomness. The case total includes imported work. The proposed next subject, level and hint survive transfer. Future questions can differ.

## Acceptance

Run `uv run --frozen python -m unittest discover -s tests -p test_phase10.py` with the capsule utilities installed. An offline 12-case course should give nine practice passes and three unaided passes. Extend to 24 and expect two checks per subject. Test an invalid-output solver separately and verify that it stays at level one with no borrowed hints. Before interpreting a live result, verify server settings, response format and repeated same-level checks.
