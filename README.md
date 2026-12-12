# Genesis Lab

**Phase 2 · local practice, verified memory and offline replay**

[Graphite & Amber](ui/) is the default interface design system. Open `ui/index.html` locally for a visual reference.

## Run a local study

Install uv and Python 3.12+. This demo enumerates integer coefficients using only the visible observations. No model download, GPU, account or network is required after dependency installation.

```sh
uv sync --frozen
export GENESIS_DB_URL=sqlite:///lab.sqlite
uv run genesis init
uv run genesis create curves
uv run genesis practice curves --count 8
uv run genesis recall curves linear --role explorer
uv run genesis similar curves linear '[[1,3],[2,5]]'
uv run genesis replay curves
```

Each invocation opens the same on-disk database. For your own local model use a separate study and [the live setup](docs/PHASE2.md). The offline fixture tests plumbing. Its scores are not evidence of model learning.

Can a local agent learn which strategy solves a task, retain that skill across restarts and carry it to another machine? Genesis runs a controlled experiment on an Ubuntu workstation to answer that question.

The first demo gives an agent a small table of measurements. It must discover a formula, request another measurement when useful, and predict unseen values. An independent simulator scores its answer. A second agent uses verified experience to select the next experiment. A new strategy earns promotion only by beating the incumbent on fresh problems.

| Start here | Purpose |
|---|---|
| [Product and engineering spec](docs/MVP.md) | Scope, operator commands, algorithm, boundaries and failure handling |
| [Storage and transfer](docs/PORTABILITY.md) | Data contracts, privacy, capsule format and clean restore |
| [Delivery plan](docs/DELIVERY.md) | Ordered implementation tickets, tests and release gates |
| [Example configuration](examples/lab.toml) | Proposed defaults for a single 8 GB GPU |
| [Scoring examples](examples/gates.json) | Worked promotion and rejection cases |

See [Phase 2 operations](docs/PHASE2.md) for PostgreSQL, live inference, tests and current limitations. The larger MVP documents describe the target contract.

## Design commitments

- The operator controls objectives, resource limits, export permissions and pause/resume. Agents choose experiments inside those limits.
- Local operation is sufficient for the entire demo. A remote provider can help on public practice tasks within explicit allowances.
- The portable learning unit is a versioned strategy with verified evidence. The foundation model stays frozen in v0.1.
- PostgreSQL holds durable knowledge. Redis Agent Memory is an optional accelerator. A destination can recover with an empty cache.

Inspired by Buehler's [By Their Own Making](https://www.alphaxiv.org/abs/2611.shared-representations-scientific-discovery). This is a small test of verified learning and transfer. Its results cannot establish independent scientific discovery or reproduce the paper's large swarm experiments.
