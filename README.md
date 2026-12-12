# Genesis Lab

**MVP specification · v0.1 · implementation pending**

Can a local agent learn which strategy solves a task, retain that skill across restarts and carry it to another machine? Genesis runs a controlled experiment on an Ubuntu workstation to answer that question.

The first demo gives an agent a small table of measurements. It must discover a formula, request another measurement when useful, and predict unseen values. An independent simulator scores its answer. A second agent uses verified experience to select the next experiment. A new strategy earns promotion only by beating the incumbent on fresh problems.

| Start here | Purpose |
|---|---|
| [Product and engineering spec](docs/MVP.md) | Scope, operator commands, algorithm, boundaries and failure handling |
| [Storage and transfer](docs/PORTABILITY.md) | Data contracts, privacy, capsule format and clean restore |
| [Delivery plan](docs/DELIVERY.md) | Ordered implementation tickets, tests and release gates |
| [Example configuration](examples/lab.toml) | Proposed defaults for a single 8 GB GPU |
| [Scoring examples](examples/gates.json) | Worked promotion and rejection cases |

Run `python3 -m unittest discover -s tests -v` with Python 3.11+ to check the handoff examples. These checks need no GPU, model, provider keys or database. The Genesis CLI and services described in the spec are deliverables for the implementation team.

## Design commitments

- The operator controls objectives, resource limits, export permissions and pause/resume. Agents choose experiments inside those limits.
- Local operation is sufficient for the entire demo. A remote provider can help on public practice tasks within explicit allowances.
- The portable learning unit is a versioned strategy with verified evidence. The foundation model stays frozen in v0.1.
- PostgreSQL holds durable knowledge. Redis Agent Memory is an optional accelerator. A destination can recover with an empty cache.

Inspired by Buehler's [By Their Own Making](https://www.alphaxiv.org/abs/2611.shared-representations-scientific-discovery). This is a small test of verified learning and transfer. Its results cannot establish independent scientific discovery or reproduce the paper's large swarm experiments.
