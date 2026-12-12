# Phase 9 · Agent populations

## Run a first study

1. For an existing installation, pause work, run `./lab.sh backup`, keep the dump, checksum and a protected copy of `.env`, then run `git pull --ff-only` and `./install.sh`. Schema 007 adds a mission flag and a case assignment. Existing studies keep their previous behavior. See the [platform guide](PLATFORM.md) for installation and recovery.
2. Open [Mission Control](http://127.0.0.1:8080). Save the offline demo for a smoke test or discover one local model through Magnitude or llama-swap. For a first run try 24 cases, 30 calls, 256 output tokens and 60 minutes. Adjust the time limit for your endpoint.
3. Select **New mission → Run type → Agent population · local practice**. Use a unique name and start the mission. The worker runs sequentially. Each inference attempt consumes one call, including retries. Coordination uses local CPU code. Genesis sends population prompts only to the selected loopback endpoint. Check that the server itself uses local inference.
4. Open **Agents**. The first eight scored cases give the specialist and general solver one trial each on linear, quadratic, absolute and modulo problems. Inspect the lead, reason, policy version, observations, example count, visible checks and private score. Open **Memory** for the underlying verified examples.
5. Pause between cases to archive an example. Use Resume to continue. A pending case retains its original assignment and prompt hash. Revoking a referenced example blocks reuse of that pending case.

## What evolves

Five solver identities share the same model. Each specialist has a family-specific instruction. The general solver searches the allowed coefficient space. Nine supporting roles are functions of the scheduler, selection rules, memory and scoring pipeline. They have persistent role IDs and no independent model sessions.

| Decision | Rule |
| --- | --- |
| Director | After opening coverage, prefer weaker families. Keep the difference between the largest and smallest case counts at two or less. |
| Meta-learner | Compare leads within each family using (clean passes + 1) / (trials + 2). Ties favor the specialist. Every fifth family case tries the less used lead, with the same tie rule. |
| Critic and verifier | A clean pass requires schema compliance, agreement on visible pairs and 12 private matches. The dashboard shows the private pass count and visible flags separately. |
| Evolution manager and explorer | Each lead starts at stage zero per family with six points and one example slot. A miss or flag advances its next trial to eight points and two slots. A second miss adds a schema check instruction. Two consecutive clean passes at the same stage reduce support by one stage. Each change increments the version. |
| Researcher, archivist and resource manager | Rank eligible same-family examples using Phase 8 memory and apply the slot limit. Only active verified examples from this study can enter a new prompt. |

The worker rebuilds the policy from scored practice events. It never passes private points or past raw answers to the solver. The API exposes assignment history and role IDs at `GET /api/population/{study_id}`. Other mission types return null. Create a mission through `POST /api/missions` with mode `population`, zero rounds and training disabled.

This is bounded practice on formula-v1. A mission ends at its configured limits. This mode changes prompts, context and assignments. Model weights stay fixed. Hybrid providers, neural routing and held-out tournaments remain separate modes. Practice scores mix different cases and lead selection depends on earlier results. Use a controlled evaluation before claiming a quality improvement. Offline enumeration ignores strategy wording.

## Move the team

Use the [signed, encrypted transfer procedure](PHASE6.md) on v0.9.0 at both ends. Pause between completed cases, export, verify and import. The importer checks the roster, replays lead and policy selection, and verifies prompt hashes against the recorded examples. Historical archive actions are not reconstructed. The current archive preferences carry forward.

On the destination, save the matching model ID and a total case target above the imported count, up to 320. Bind without training and resume. The same role IDs, scores and strategy history continue with fresh future cases. The model files and server configuration stay on the source machine. A separate new study starts with a fresh population.
