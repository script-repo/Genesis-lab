# Phase 11 · Workshop

**Can the agent repair its own answer, and do saved methods help when a familiar pattern changes?** Workshop compares four ways to solve the same problem. It runs on one local model with CPU tools. It is a separate course, so your existing studies and settings stay intact when you upgrade.

## First run on your workstation

1. Follow the [installation and backup steps](PLATFORM.md). For an existing checkout, pause work and wait until pending calls finish. Run `./lab.sh backup`, `git pull --ff-only` and `./install.sh`. The database advances to schema 009.
2. In **Settings**, try **Offline demo** first. Save **16 cases**, **32 calls**, **60 minutes**, **3 seconds** between requests and **256 output tokens**. This gives two eight-case cycles with room for one revision per case. Leave room for transport retries if your server is unreliable.
3. Select **New mission → Workshop · local tool search**. Name it `workshop-demo`. Start the mission and open **Curriculum**. A score below 100% is normal. This demo uses a simple greedy strategy.
4. Expand a case under **Case history**. Look at the initial program, visible matches and subsequent improvements. If a revision was requested, inspect the example that contradicted the proposed answer. A visible match covers one of six public inputs. The final score covers twelve private inputs.
5. In Settings, switch to Magnitude or llama-swap and discover the exact local model ID. Keep the other settings. Start a **new** mission named `workshop-live`. Confirm the server handles the requests locally and can return a short JSON object without commentary.
6. Compare results at 16 cases. If replies parse and timing looks healthy, increase Settings to **48 total cases and 96 total calls**. Keep the same ID and URL. Select the completed Workshop study and click **Extend course**. The time window restarts and previous calls still count. Pause retains the original deadline. Stop is permanent.

Run one model at a time on the 3060 Ti. No additional model, Redis instance, provider credential or GPU tool is required. The worker sends synthetic data to the selected loopback server. Confirm that your server does not forward it elsewhere.

## What the agent does

```mermaid
flowchart TD
    A[Six public examples] --> B[One proposed program]
    B --> C[Keep original]
    B --> D[Try fixed swaps]
    B --> E[Search nearby programs]
    B --> F[Search with saved skills]
    E --> G{Mismatch and spare budget?}
    G -->|Yes, once| H[Return a counterexample]
    H --> I[Recheck both searches]
    G -->|No| J[Select on public evidence]
    I --> J
    C --> J
    D --> J
    F --> J
    J --> K[Score all four on twelve private inputs]
    K --> L{Verified practice pass?}
    L -->|Yes| M[Save program and two-step prefix]
    L -->|No| N[Keep evidence only]
```

**Signals** are five signed numbers. The agent can combine operations such as taking differences, calculating running totals and changing signs. **Grids** are nine digits representing three rows. Operations include rotating, moving columns and changing the border. Each subject has ten allowed operations. Levels 1, 2 and 3 require three, four and five distinct operations respectively. At level 3 there are 30,240 ordered possibilities.

For example, a valid signals proposal is `{"steps":["left","ramp","double"]}`. It moves the first number to the end, adds each position starting from zero, then doubles the result. The interpreter accepts only the listed operations. It rejects duplicate keys, extra fields, repeated or unknown operations, invalid lengths and oversized replies. A malformed first answer earns zero for the direct method. Search can still start from a fixed candidate.

### How to read the comparison

| Method | What changes |
| --- | --- |
| Model alone | Scores the initial answer unchanged. |
| Fixed swaps | Tries swapping two positions in that answer. |
| Adaptive search | Tests swaps and single replacements. Expands the best untried candidate first and stops on a complete public match or the search limit. |
| Search + skills | Also tries programs and prefixes learned on prior successful practice in this subject. |

**Selected on visible evidence** is the actual course result. Genesis chooses the program with the most public matches, then the lowest total absolute error. Exact ties prefer the earlier method in the table. Only then are the private scores computed. A perfect public match can still fail privately. Only a private 12/12 is a pass.

Recoveries count cases missed by the direct answer and solved by a method. Losses count the reverse. Candidate counts include both rounds of search if a revision occurs. Calls, output tokens and model milliseconds overlap because approaches share replies. Do not add the rows. Model milliseconds exclude tool execution and queue time. Missing token counts remain unknown. Overview includes calls charged for failed requests. The comparison includes completed replies only.

### How skills evolve

A practice solution needs six public matches and twelve private matches to enter the library. Genesis stores its complete operation list and a two-step prefix. A prefix is a candidate building block. It has no independent claim to solve a whole task. Entries have content IDs and first and latest case numbers. A different program with the same subject, prefix and length receives the next version and a link to the previous variant. Repeated successes increase evidence. The newest version has no automatic advantage over a better-supported one.

The solver ranks eligible entries by evidence, then recency, and considers up to twelve. When a stored sequence is short, the solver fills remaining slots with distinct operations from the current best program and the allowed list. It tests the result on the new public examples. Case history shows the source ID when a saved sequence improves the candidate.

Each subject gets three practice visits and one check per cycle. Checks can use skills but cannot write them. A successful check plus at least two practice passes raises difficulty. A missed check lowers it. Otherwise the level stays unchanged. A course has a recurring pair of initial operations per subject. Every second check changes the first operation to test whether familiar methods still work. Inputs and suffixes are generated afresh and can recur.

**Review changed-rule results separately.** Improvement on familiar tasks can coexist with weakness on changed tasks. These checks influence later difficulty. They are not an independent scientific holdout. Workshop changes solver behavior and stores executable operation sequences. It does not train model weights or interpret images.

## Limits and recovery

- Search and skill search each test at most 48, 96 or 160 candidates per pass depending on level. The fixed method tries at most eleven. No model-generated Python, shell or file paths are executed.
- The search subprocess receives only public pairs, approved drafts and eligible skills. It runs Python in isolated mode with an empty environment, a 128 MiB address-space limit, two CPU seconds and a four-second timeout. It is a closed interpreter, not a general-purpose sandbox for untrusted code. Replay runs the same fixed operations locally.
- The first response is capped at 128 output tokens. A revision can use up to 192. A lower user limit wins. If adaptive search still misses a public example, both searches share one optional revision. The trigger uses the search without skills so the comparison stays independent of skill availability. A stronger earlier answer is retained. The worker requires spare calls after reserving one per remaining puzzle and time for the next interval plus one second. A slow response can still exhaust the deadline.
- A partial case persists across pauses and worker restarts. Retries consume calls. Extend an exhausted course with sufficient total calls and time. Export requires every pending case to finish. The course ceiling is 320 cases and 500 calls. Use multiple independent courses to test more seeds.
- The existing [encrypted transfer steps](PHASE6.md) preserve typed drafts, feedback, checked programs and their scores. Replay reconstructs the library, rechecks search and rejects altered evidence. On a matching release, bind the imported study to the matching model ID with a higher total case target and resume. A new study starts empty. The shared rule prefix survives transfer while new inputs use fresh randomness.

## Save a report and repeat the offline comparison

On a completed study, with uv installed, run these commands in the project directory. Use a new output directory each time.

```sh
./capsule.sh replay workshop-live --offline
./capsule.sh report workshop-live --out reports/workshop-live-01
uv run --frozen python -m genesis.workshop_benchmark --cases 32 --seeds 3
```

The last command uses three temporary databases, no configured endpoint and no operator data. It replays each study before aggregating. Timings vary by machine. [Sample output](../examples/phase11/offline.json) from the offline heuristic follows.

| Method | All 96 | 24 checks | 12 changed-rule checks |
| --- | ---: | ---: | ---: |
| Initial answer | 9 | 3 | 0 |
| Fixed swaps | 17 | 3 | 0 |
| Adaptive search | 46 | 13 | 7 |
| Search + skills | 64 | 13 | 6 |
| Selected on visible evidence | 66 | 14 | 7 |

The run used 96 initial replies and 53 revisions. Checks are included in the total. Changed-rule cases are a subset of checks. The selected approach uses more computation than the direct answer. The four methods see the same generated puzzles and the selected result drives the course for everyone. This is a paired comparison within a shared curriculum. It cannot predict results on Qwen or isolate the effect of each method running its own course.

**API.** Create with `POST /api/missions` and `{"name":"workshop-live","mode":"workshop"}`. Read the comparison, trace and library from `GET /api/curriculum/{study_id}`. Continue with `POST /api/curriculum/{study_id}/extend`. Use the existing same-origin header `X-Genesis: local` on writes. External routing, neural training, populations and tournaments remain separate modes.

Inspired by [Agentic Geometric Perception](https://arxiv.org/abs/2612.06322), especially sections 3 and 5 and Appendix F. This implementation tests bounded program search and verification on synthetic tasks.
