# Genesis Lab

**v0.11.0 · Workshop**

[Genesis Director · local Grokbot setup and strategy](docs/GENESIS_DIRECTOR.md) · [Copy setup prompts](docs/DIRECTOR_PROMPTS.md)

[Phase 11 guide](docs/PHASE11.md) · [Offline comparison](examples/phase11/offline.json)

Select **New mission → Workshop · local tool search** to compare direct answers, fixed corrections, adaptive search and saved skills. Start with **16 cases and 32 calls**. In **Curriculum**, expand a case to see what changed before private scoring.

[Start here · Six-month user guide](docs/USER_GUIDE.md) · [Printable PDF](docs/Genesis-Lab-User-Guide.pdf) · [Phase 10 reference](docs/PHASE10.md)

Select **New mission → Adaptive curriculum** for 12 cases of numbers, words and lists. Review unaided checks by level, then extend the same course to keep its history.

[Phase 9 population guide](docs/PHASE9.md) · Select **New mission → Agent population** to compare a general solver and four specialists on one local model. Inspect decisions in **Agents**.

[Phase 8 memory guide](docs/PHASE8.md) · Inspect recent cases, verified solutions and strategy outcomes. Archive examples reversibly and carry retrieval preferences to another machine.

[Phase 7 runbook](docs/PHASE7.md) · Run an isolated rehearsal, test reboot recovery and compare a restored study with its source. [Example audit](examples/phase7/source/report.md) uses a simulated solver.

[Phase 6 setup and transfer guide](docs/PHASE6.md) · Enable CPU training on adaptive local practice missions with 48+ cases. Export signed, encrypted studies for offline replay and continuation on a second machine.

[Phase 5 setup](docs/ROUTING.md) · Select **Adaptive local** for live practice. External APIs require explicit configuration and a **Hybrid** mission.

[Phase 4 walkthrough](docs/EVOLUTION.md) · In Settings set the call limit to 320, then select **Evolution · 1 round** when creating a mission. The offline demo uses simulated errors.

Run local learning experiments, monitor your solver and inspect verified results.

## Install on Linux with Docker Engine and Compose v2.24+

```sh
git clone https://github.com/script-repo/Genesis-lab.git
cd Genesis-lab
./install.sh
```

Open [Mission Control](http://127.0.0.1:8080). Save the offline demo or discover your local Magnitude or llama-swap model, then create a mission.

See the [platform guide](docs/PLATFORM.md) for limits, backups, optional GPU telemetry and upgrades. Use on a trusted single-user workstation only.

[Graphite & Amber](ui/) is the default interface design system. Open `ui/index.html` locally for a visual reference.

## Alternative CLI demo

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

The first demo gives an agent a small table of measurements. It must discover a formula, request another measurement when useful, and predict unseen values. An independent simulator scores its answer. A second agent uses verified experience to select the next experiment. Evolution missions compare new strategies on fresh problems.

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
