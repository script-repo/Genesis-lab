# Genesis Lab v0.1 • implementation contract

## 1. Release outcome

A single operator can launch a bounded autonomous study, inspect why a decision changed, pause it, roll back a regression, then transfer the surviving agents to a clean installation. A release must demonstrate one real model completing the loop. Scientific gains are measured separately from software correctness. Always report a null result.

Target Ubuntu 26.x, 96 GB RAM, RTX 3060 Ti 8 GB, existing 4-bit Qwen 35B MoE via Magnitude at a reported 15–20 generated tokens/s. Resolve the exact model ID locally. Do not install drivers or change the working inference setup. One generation request in flight across all agents. Leave model lifecycle with its existing owner.

**Required** — CLI, supervised worker, PostgreSQL, two durable agent identities, deterministic verifier, evolving strategy, memory retrieval, local inference, optional quota-limited remote adapter, encrypted full transfer, replay, audit report and rollback. All mandatory paths work without internet after installation.

**Later** — dashboard, eight-agent population, arbitrary tools or generated Python, fine-tuning and adapter conversion, cross-lab merges, partial exports, graph database and concurrent GPU jobs. Redis and learned decision engines are optional integration tests. No automatic purchases, subscription scraping or background account creation.

## 2. Operator contract

Implement a Python 3.12 package with uv lockfile, Typer CLI, Pydantic strict validation, SQLAlchemy/Alembic, psycopg and httpx. Supply Compose for PostgreSQL 16 with named volume and loopback port, a user systemd unit for the worker, and a CPU-only fake server. The CLI and worker share application services. No public HTTP listener is required.

Suggested first run from the future implementation repository:

```sh
uv sync --frozen
docker compose up -d postgres
cp examples/lab.toml lab.toml
# Set database credentials via protected environment file and select a discovered model.
uv run genesis doctor --config lab.toml
uv run genesis init --config lab.toml
uv run genesis study create --name curves --objective formula-v1 --rounds 3
uv run genesis worker --study curves --until-idle
uv run genesis report curves --json
uv run genesis pause curves
uv run genesis export curves --recipient-file owner.pub --out curves.genesis
```

Doctor lists model IDs, checks API shapes, DB permissions, disk, encryption tools and optional services. Missing optional endpoints produce warnings. Refuse live runs with placeholders. Init applies migrations under a lock and creates stable agent IDs once. Later commands default to ./lab.toml. Add status, resume, stop, inspect ATTEMPT, rollback STUDY --generation N, replay STUDY and import as specified below. All support JSON output, UTC timestamps and nonzero errors (2 config, 3 unavailable, 4 integrity, 5 blocked by policy). Never print credentials.

## 3. Workload and agent responsibilities

**Operator** selects formula-v1, round count, time budget, model and privacy policy. **Explorer** chooses which family to practice and whether to buy two more measurements. **Solver** proposes a symbolic expression. Both have independent version histories. A trusted service owns generation, scoring, promotion, external access and archive signing. Agents return typed data only. They have no filesystem, network, database or shell privileges.

Formula-v1 uses exact integer arithmetic. Each problem draws a family uniformly or as directed and nonzero coefficients a,b,c from ±1…9, and k from 2…7. Supported families are ax+b, ax²+bx+c, a|x−k|+b and a(x mod k)+b. Modulo has a nonnegative remainder. Generate distinct functions by hashing the complete output vector over integers −30…30. Reject duplicates across splits and rounds, including after import. Stop as exhausted if no fresh case after 1,000 draws. Generate from a private 256-bit seed with independent HMAC-SHA256 streams by split/round/index/counter. Pin generator version and persist materialized cases for replay.

Shuffle the domain using the stream. Show six (x,y) pairs and the family label. Explorer can reveal the next two pairs before solving. Score on the following twelve never-shown x values. Exclude coefficients, hidden pairs and seeds from model inputs. The task measures parameter inference and strategy selection within known families. Solver returns exactly one JSON object, e.g. {"family":"linear","a":3,"b":-2}. Require family in linear, quadratic, absolute, modulo, exact fields appropriate to that family and the bounds above. Reject booleans, floats, duplicate keys, extra prose or oversized responses. Compute via four hardcoded functions. A pass requires 12/12 exact predictions. No eval or generated code. A malformed answer is a scored failure. A transport outage is an incomplete comparison.

For each practice round, run 12 cases. Try every family once then choose the lowest cumulative smoothed pass rate (passes+1)/(trials+2), breaking ties by least sampled then alphabetical. Explorer starts with six observations. When the family has two or more failed six-point attempts in the previous 10 practice cases for that family, propose enabling extra observations. Solver starts with zero exemplars. On failure propose retrieving one prior verified example from the same family. Mutate exactly one field for the weakest family per round, prioritizing the observation toggle then increasing examples 0→1→2. If a setting has been tried on the same parent, skip it and scan remaining families in weakness order. Include the reverse toggle and decreasing example count as alternatives. If exhausted, stop with reason. Persist proposals, rationale, parent hash and bounds. Keep the two agents together as one versioned policy for atomic promotion.

## 4. Proving the change

Freeze the eligible memory IDs and their hashes for the candidate. A deployed version always uses its own frozen exemplar list. Rank by exact family match, most recent verified practice pass, then ID. Exclude duplicate functions and evaluation evidence. Rejected candidates cannot change incumbent prompts. Generation zero always gets six points and no examples.

For each candidate run the frozen baseline, incumbent and candidate on the same 24 fresh cases, six per family. Reuse identical policy hashes within that round. Rotate order across cases. Fix engine, model digest where available, prompt template, temperature 0, decoding settings and output budget. Store actual responses for replay since generation may vary. No cloud, extra retries, adaptive retrieval or learning during evaluation. Expose aggregate metrics only to the proposer. Burn the panel after one comparison. Keep a final independent 24-case audit panel per completed study for baseline versus deployed policy. Never use audit results for promotion.

Promote only with complete results, at least two additional passes over incumbent, no family losing more than one pass, at least baseline total passes, and candidate total generated tokens ≤125% of incumbent. Count all generated tokens including reported reasoning. Missing comparable usage blocks promotion. Publish paired wins/losses, per-family counts, total input/output, extra measurements, latency, errors and model identity. This small gate is an operational heuristic. Report the audit as descriptive evidence with raw counts. No significance claim. A valid negative result is expected sometimes.

Example budget per round before final audit is 12 + 3×24 = 84 local calls maximum. At 256 output tokens each this is 21,504 tokens, roughly 18–24 minutes of decoding at the reported speed, excluding prompt processing and tools. Stop dispatching before any configured cap. Preserve incomplete panels for resume with unchanged inputs.

## 5. Runtime and failures

Study states are draft → running → draining → paused, completed, exhausted or blocked. Resume only from paused or resolved blocked. Stop drains to cancelled. No scheduled work after final state. Continuous mode requires explicit operator renewal of a study budget. Worker checks persisted controls before every request, stops dispatch immediately on pause, waits up to request timeout and checkpoints. Enforce one worker per lab with a PostgreSQL advisory lock. If DB connectivity fails, cease inference until lock reacquired.

Persist attempt intent and quota reservation before calling a backend. Unique key = study, round, split, case, policy hash, stage and attempt number. Commit response, usage and outcome together. On crash mark unfinished requests uncertain, keep their reserved usage and require reconciliation before any remote retry. Local retry once after timeout or 5xx, counted separately. Three consecutive infrastructure failures block study. Never count missing responses as scientific failures. Resume only missing comparisons. Recheck active parent in a serializable promotion transaction. Rollback records an event and switches the active pointer to a previously accepted ancestor while paused. Preserve all branches. Never rewind accounting.

## 6. Inference and decision integrations

Use [Magnitude](https://docs.magnitude.dev/api/overview) directly at http://127.0.0.1:10100/inference/v1 or configure [llama-swap](https://github.com/mostlygeek/llama-swap/blob/main/docs/config.example.yaml) as gateway. Discover GET /models and POST /chat/completions relative to the configured base. Probe JSON output and usage before the first study. Exact IDs only. Record backend versions. A swap proxy does not guarantee a separately running peer releases VRAM.

DecisionPort takes family, recent counts, legal options and policy version. Returns choice, optional probability vector, engine version and latency. Validate vector length, finite values in [0,1] and sum within 0.001. Default deterministic Explorer rule. Optional shadow scoring with [Kev](https://github.com/jaredpalmer/kev), [Laya](https://github.com/NandhaKishorM/laya) or [Jev](https://docs.typesafe.ai/introduction) via separately tested adapters. Laya is the provisional interpretation of O-Laya. Do not assume chat gateways forward /v1/systemone. Compare shadow choices with paired practice outcomes before enabling any influence. Remote judgments obey the same budget policy. No decision model can authorize spending or promotion.

## 7. Optional remote practice

Ship one generic HTTPS OpenAI-compatible client tested with a fake provider. Require explicit hostname allowlist, secret reference, supported automated access, approved data class and quota window. Default disabled and zero incremental spend. Never reuse web session cookies. Subscription-only access without an authorized programmatic interface stays disabled. Reject unknown billing, unknown remaining quota, redirects and unbounded requests. Treat shared plans as one allowance. Default to local when a provider fails.

Only synthetic public practice cases that failed locally qualify. Send family, observations and schema only. No history, personal data, hidden tests or credentials in payload. One remote second opinion per case. Verify locally. Record separately from local results. Keep only usage and outcome metadata unless retention rights explicitly allow more. Exclude remote material from exemplars, export and training by default.

Among eligible failed cases prioritize repeated failures. Among authorized pools prefer earliest reset with spare allowance above interactive reserve. Before dispatch atomically reserve conservative input bound plus maximum output, one request and worst-case cost in integer microcurrency against all rate, daily and billing windows. Use provider tokenization or a documented upper bound. Disable routes without reliable metering or provider-side hard caps for billed traffic. Reconcile actual usage, respect Retry-After and pause a depleted pool until confirmed reset. No synthetic traffic just to consume tokens. Expose used, reserved, remaining, reset, denied reason and verified recoveries in report.
