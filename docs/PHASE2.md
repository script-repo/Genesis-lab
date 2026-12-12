# Phase 2 operator guide

This release covers formula-v1 (G02) and the memory portion of G04, with local setup and practice commands from G01/G03. The roadmap remains a specification. Use these commands for the current build.

## PostgreSQL 16

From a fresh checkout with uv, Python 3.12+, Docker Compose and OpenSSL:

```sh
uv sync --frozen
umask 077
# Generate once for a new volume. Reuse the same secret on subsequent starts.
test -f .env || printf 'GENESIS_PASSWORD=%s\n' "$(openssl rand -hex 24)" > .env
set -a
. ./.env
set +a
export GENESIS_DB_URL="postgresql+psycopg://genesis:$GENESIS_PASSWORD@127.0.0.1:55432/genesis"
docker compose up -d --wait postgres
uv run genesis doctor --offline-only
uv run genesis init
uv run genesis create workshop
uv run genesis practice workshop --family linear --count 4
uv run genesis recall workshop linear --role solver
uv run genesis replay workshop
docker compose stop postgres
```

Use a trusted local checkout and private database. Re-export the URL after opening a new shell. Init is repeatable. The named volume persists after stop. Protect backups like the database, which contains raw local responses, seeds and hidden cases. SQLite is for one-process demos. PostgreSQL serializes changes per study. Run one operator at a time. Multiple clients could duplicate the same inference even though only one result can commit.

## Magnitude or llama-swap

Keep PostgreSQL running or use the README SQLite URL. Copy examples/lab.toml to lab.toml. Keep Magnitude running, or set local.base_url to the loopback OpenAI-compatible base of your gateway. Use only a trusted local backend with external forwarding disabled. This release rejects non-loopback endpoints and redirects. A local proxy can independently forward traffic.

1. Run `uv run genesis doctor` to list the IDs from GET /models. Set local.model to an exact ID and repeat until configured is true.
2. Run `uv run genesis create qwen-study` then `uv run genesis practice qwen-study --live --count 4`. Only --live invokes chat completions. Each manual batch is limited to 12 calls and the configured per-batch maximum. No unattended scheduler or cumulative budget accounting yet.
3. Run `uv run genesis recall qwen-study linear --role explorer` and `uv run genesis replay qwen-study`. The hit count is exact matches out of twelve withheld points. A model returning prose or Markdown instead of JSON fails the case. An outage leaves the public request pending. Repeat with the same family, split and model to resume. Re-running a whole batch after interruption starts a new count, including any pending request.
4. A study binds to its first model ID. Use a different study for a fixture, model switch or changed weights. The backend ID is operator-provided and does not prove weight identity.

## What the agents remember

Explorer is a deterministic selector. It covers all families before favoring the weakest smoothed pass rate. Two six-point failures in the ten most recent practice outcomes trigger two extra observations. Solver sees up to two recent verified same-family practice examples. This is adaptive practice. Future promotion experiments must freeze these selections before evaluation.

The short window is computed over durable history. Recall returns the latest ten outcome summaries and two reusable examples with source IDs and checksums. Both roles are in one trusted study. Role selection is not authentication. There is no general chat memory. Search with `genesis similar workshop linear '[[0,1],[1,3]]'` ranks verified formulas by mean absolute error on the supplied observations, breaking ties by recency. It scans a family in memory and does not require embeddings or Redis.

Use `uv run genesis revoke workshop EXAMPLE_UUID` with an ID from recall. Revocation prevents future retrieval while retaining historical scores. A pending request containing revoked evidence is blocked. Start a new study in that case. Replay recomputes scores from stored answers and held-out observations without model calls. It does not yet verify a signed history or transfer a study.

## Checks

```sh
uv run --frozen python -m unittest discover -s tests -v
# Optional integration test. Use a disposable database, since it creates studies.
GENESIS_TEST_DB="$GENESIS_DB_URL" uv run --frozen python -m unittest discover -s tests -v
uv build --wheel
```

Tests use temporary SQLite files by default. The API integration test serves a fixture on an ephemeral loopback port. Live Qwen performance, formal policy promotion, external provider routing, learned decision models, Redis acceleration, neural training and capsule transfer are outside this release.
