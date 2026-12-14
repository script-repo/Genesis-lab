# Genesis Lab user guide

**A six-month plan for your home workstation · Version 0.10.0**

Start with one question. Can the same local model solve harder tasks and still pass when the hint goes away? This guide gives you a small experiment you can run, repeat and move to another computer.

![Start with 12 live cases and gradually extend to 144 by month six.](guide/route.svg)

## Choose the right mission

**New in version 0.11.0** · Try [Workshop](PHASE11.md) after your first local run to see whether your solver can fix its mistakes with tools. The six-month plan below still works for Adaptive curriculum.

| What you want to find out | Choose in New mission |
| --- | --- |
| Can I solve longer tasks without hints? | **Adaptive curriculum**. Start here. |
| Which formula strategy works best? | **Agent population** compares five solver roles on one model. |
| Does a new formula strategy beat the old one on the same questions? | **Evolution** runs a tournament and a final audit. |
| Which local model should answer? | **Practice only → Adaptive local** with a configured specialist. |
| Would a hosted answer help after a miss? | **Practice only → Hybrid** with an approved API budget. |

**Keep the first course local.** One worker sends one request at a time. You can close the browser. Leave the computer, Docker and model server running. Each mission stops at its limits. The dates in this guide are reminders for you to review progress and decide whether to continue.

**What changes?** Genesis saves results, adjusts difficulty and reuses short methods within the course. Qwen's weights stay fixed. A new mission starts a separate history. The curriculum uses generated puzzles. It measures performance on those puzzles only.

Review each result before spending more calls.

# Week 1 · Get a clean first run

## Day 1 · Prepare the workstation

On Ubuntu, use a trusted single-user machine with Git, Docker Engine, BuildKit and Docker Compose 2.24 or later. Check that Docker is running with `docker info`. Keep ports 8080 and 55432 free. Leave the dashboard on this computer because it has no login screen.

For a **fresh installation**, open a terminal and run these commands.

```sh
git clone https://github.com/script-repo/Genesis-lab.git
cd Genesis-lab
./install.sh
```

For an **existing installation**, pause work, wait for calls to finish and open the original Genesis-lab folder. Keep the same directory, database volume and hidden `.env` file. Run these commands instead.

```sh
./lab.sh backup
git pull --ff-only
./install.sh
```

Check either installation from the Genesis-lab folder.

```sh
docker compose ps
curl -fsS http://127.0.0.1:8080/health
```

Look for database and worker **online**. Open [Mission Control](http://127.0.0.1:8080) on the workstation. The installer sets up the lab. You supply the GPU driver, model files and inference server separately.

## Day 2 · Test without a model

1. In **Settings**, choose **Offline demo**. Set **Cases** to 12, **Call limit** to 16, **Minutes** to 60, **Interval** to 3 and **Output tokens** to 256. Click **Save settings**.
2. Click **New mission**. Name it `demo-01`. Select **Adaptive curriculum · local** under **Run type**. Leave the delay at zero. Click **Start mission**.
3. In **Curriculum**, wait for **Completed**. Expect three subjects, each with 3/3 practice passes and 1/1 unaided check. The demo searches all allowed answers. These scores confirm that the software works.

If the demo stalls or misses a case, use the troubleshooting page before connecting Qwen.

# Week 1 · Connect your local model

## Days 3–4 · Run the same workflow with Qwen

Start your existing model server. With 96 GB RAM and an RTX 3060 Ti, begin with one model loaded. Keep the quantization and offload settings that already work on your machine. Use `nvidia-smi` to check GPU use if available.

1. In **Settings**, choose **Magnitude** if your working base is `http://127.0.0.1:10100/inference/v1`. For **llama-swap / custom**, enter your actual numeric loopback address with its port and a path ending in `/v1`.
2. Click **Discover models**. Select the exact ID for the Qwen model you use. Verify that the server handles requests locally. A local address can forward requests elsewhere.
3. Keep the five limits from the demo. Save settings. Create a **new** Adaptive curriculum mission called `qwen-course`. Leave inference on Fixed local. Save the exact model ID, file version and server settings in your notes.
4. Watch the first three results. If all say **Invalid**, pause and check the response format. When the course finishes, record the three unaided scores.

![The solver gets examples, proposes two operations and is tested on twelve private inputs.](guide/lesson.svg)

## Days 5–7 · Establish a baseline

A **case** is one puzzle. The model sees six examples. Genesis tests its answer on twelve other inputs. Only 12/12 earns a pass. A **call** is an attempt to contact the solver. A retry spends another call. Write down both counts and the time taken.

At your reported 15–20 tokens per second, generating 256 tokens takes about 13–17 seconds. Real time also includes loading, reading the prompt and waiting between calls. Measure the first run before scheduling a longer one.

**End the week with a backup.** From the project folder run `./lab.sh backup`. Keep the dump and checksum together and save a protected copy of `.env` separately.

# Week 2 · Read the results and extend

Open **Curriculum** and choose `qwen-course` in the mission picker. The first twelve cases contain one cycle per subject. Numbers use arithmetic, words use letter changes and lists use ordered items. Level 1 needs one operation, level 2 needs two and level 3 needs three.

![Three practices and an unaided check decide whether to move down, stay or move up.](guide/levels.svg)

## Learn to read the screen

- **Last level** shows the last task attempted. **Next lesson** or **Next if extended** shows the next scheduled task. The subjects can progress at different rates.
- **Practice** includes a hint. **Unaided checks** keep the examples and remove the hint. Use **Checks by level** to compare tasks of equal difficulty.
- **Reuse** counts practice attempts that borrowed a successful method from another subject. **Borrowed from** gives the source case. Only the suggestion travels. A borrowed hint can still fail.
- **Invalid replies** count answers that did not follow the requested format. A valid answer can also score zero by predicting everything incorrectly.

## Days 8–14 · Add twelve cases

Wait for **Completed** or **Exhausted**. In **Settings**, keep the same model and URL. Set **Cases** to **24** and **Call limit** to **30**. Keep 60 minutes, 3 seconds and 256 tokens. Save settings. Return to **Curriculum**, select the original course and click **Extend course**. Confirm once.

**The numbers are totals.** A course with 12 completed cases and 12 calls now has 12 more puzzles and 18 calls available. The timer restarts. If you already spent 20 calls, choose at least 32 calls for those 12 puzzles, plus room for retries.

At 24 cases expect two checks per subject. If the last level rose and the overall score fell, look at the results by level before changing anything.

# Month 1 · Find the weak spot

## Weeks 3–4 · Run two more cycles

If the server is stable, extend the same course to **48 total cases and 60 calls**. Keep the other settings steady. For a closer look, extend first to 36 total cases and 45 calls. At 48 cases you will have four checks per subject.

Use **Lesson history** to inspect misses. The forward hint tries steps from the beginning. The backward hint starts with the final step. The invariants hint asks what stayed the same. Compare the method and the level with earlier results.

| What you see | What to do next |
| --- | --- |
| Repeated invalid replies | Check the server's chat template and output limit. Test a single change in a fresh 12-case course. |
| Practice passes, checks fail | Record the gap. Let the course repeat easier tasks. Avoid claiming the solver learned the skill. |
| Checks pass at level 3 | Record how often it repeats. Three operations is the current ceiling. |
| A subject rarely passes level 1 | Review the task type and valid replies. Try a second model in its own course before spending more calls. |

## Save evidence you can compare later

From the project folder, install the **uv** Python tool if needed. Use a fresh report folder each time. Run these commands after the worker has finished the course.

```sh
uv sync --frozen
./capsule.sh replay qwen-course --offline
./capsule.sh report qwen-course --out reports/month-01
```

Look for zero mismatches. Replay checks saved results without asking the model again. Open `reports/month-01/report.md`. Find **Unaided checks by level**. Save that table so you can see which results changed next month.

**Monthly habit.** Save the model version, settings, totals, check counts, invalid replies and elapsed time. Back up after each important run and before an upgrade. Store a protected copy away from the workstation.

# Month 3 · Check whether gains last

## Months 2–3 · Reach 96 cases in stages

Extend to **72 cases and 90 calls**, then **96 cases and 120 calls**. Review after each stage. Keep the same weights, model ID, prompt template and output limit. If work takes longer than expected, increase Minutes before the next extension. Each 24-case extension adds two checks per subject.

By 96 cases you have eight checks per subject, divided across levels. Use **Checks by level** and compare against the report from month one. The totals include earlier runs. Subtract the earlier counts to see only the new results.

> **Worked example** · In month one, lists at level 2 showed 1/2. At month three the same cell shows 4/6. You added three passes in four new attempts. Record **3/4** for that period. A change from 1/2 to 4/6 is encouraging, but the sample is small.

If you want to test performance after a long break, finish at a multiple of 12, leave the study completed, then extend later. The next three visits to each subject include hints. An unaided check measures performance after that practice. It cannot establish how much the model remembered over the break.

## Optional · Test a different question

Choose **one** side experiment and give it a new name. These are formula studies. They have separate histories.

- **Agent population** with 24 cases and 30 calls compares general and specialist prompts. Inspect **Agents** for assignments and visible errors. Different roles can get different questions.
- **Evolution · 1 round** compares strategies on the same questions. Try 12 cases, 180 calls and 120 minutes. Inspect **Evolution → Verify replay**, then read the final audit. Keep the original strategy if the evidence is weak.
- **Adaptive local** can train a small CPU router with at least 48 cases and training enabled. To switch solvers, configure a different specialist in the routing file. Start with [the routing guide](ROUTING.md).

Return Settings to your course values before extending it. Keep a separate record for each experiment.

# Month 6 · Decide what to keep

## Months 4–6 · Finish the review

Extend to **120 total cases and 150 calls**, then **144 cases and 180 calls**. At 144 cases, each subject has 36 practices and 12 unaided checks. You may finish earlier if you have enough evidence. There is no benefit to consuming the entire allowance by default.

1. Save a new report using `reports/month-06`. Run offline replay again. Compare the level-by-level results with month three.
2. Mark each subject **stable**, **needs work** or **too little evidence**. Write down why. Treat a single pass at a new level as an early result.
3. If testing a new model, use a fresh course with the original limits. Compare the same levels and include time and invalid replies. Independent courses draw different tasks. Avoid ranking models on a tiny difference.
4. Keep a copy of the working model configuration. Back up the lab. Test a signed transfer to a separate installation before retiring the source.

## Your review sheet

Copy this into your notes once per milestone. Use one row per subject and level. A dash means you have no checks yet.

| Date and model | Subject and level | Checks passed / tried | Invalid replies in subject | Next action |
| --- | --- | --- | --- | --- |
| Example · month 3 | Lists · 2 | 4 / 6 | 1 | Repeat at same settings |
| __________ | __________ | ______ | ______ | __________ |
| __________ | __________ | ______ | ______ | __________ |
| __________ | __________ | ______ | ______ | __________ |

Also record total cases, calls used, wall time and any changes to the server.

**Beyond six months.** A course can reach 320 cases and 500 calls. Choose 312 for the last complete 12-case cycle. At the limit, keep the old study for comparison and start a new one. An export preserves the existing history and case count. It cannot merge two courses or remove the case ceiling.

# Keep your work safe

![One path saves the entire database. Another moves a signed and encrypted course.](guide/move.svg)

## Protect the whole installation

Run `./lab.sh backup` with PostgreSQL running. The database dump is **unencrypted**. Protect it and the separate credentials. The dump does not include model files, routing files or your inference server. Keep those separately. See [platform recovery](PLATFORM.md) for the restore command, database switch and rollback.

## Move one course

Use the same Genesis version on both machines. Install uv, age, minisign and zstd. Follow the [key setup instructions](PHASE6.md) first. Only exchange public keys. Keep the signing key and recipient's private key in protected locations. Do not copy secrets into GitHub.

On the source, finish the course and choose a new output filename.

```sh
./capsule.sh export qwen-course --sign-key ../lab-keys/sender.key \
  --recipient-file ../lab-keys/owner.pub --out ../course.genesis
```

Copy the encrypted file to the second machine. In the destination project folder, verify it before making changes.

```sh
./capsule.sh import ../course.genesis --identity ../lab-keys/owner.key \
  --trust ../lab-keys/sender.pub --dry-run
```

After successful verification, repeat without `--dry-run`. Compare the logical hash to the source. Run `./capsule.sh replay qwen-course --offline` and check for zero mismatches. Inspect the course in the dashboard.

To continue, save the matching model ID, a higher total case target and enough calls. Run `./capsule.sh bind qwen-course` and click **Resume**. Keep the original installation until the new one works. New lessons use fresh inputs.

# When something goes wrong

## Check the smallest thing first

| Symptom | Action |
| --- | --- |
| No dashboard | Open the local address on the workstation. Run the health checks from week one. Check for a port conflict. |
| Worker looks stale | Run `docker compose logs --tail=50 web worker`. Check that Docker and PostgreSQL are running. Keep the database volume. |
| Discover models fails | Verify the numeric loopback URL, port and final `/v1`. The server must provide models and chat completions without authentication on that local address. |
| Mission is blocked | Three consecutive service errors can block it. Fix the server first. Choose Resume before the deadline. |
| Repeated Invalid results | Check for extra prose, code fences or a cut-off reply. A valid level-one answer might be `{"steps":["double"]}`. Check the server's structured output settings. |
| No Extend course button | Select a completed or exhausted curriculum. Check the case and call ceilings. A stopped mission cannot resume. |
| Extend fails | Save the same model ID and URL, a higher total case count and enough unused calls. Settings alone do not restart a course. |
| No entries in Memory | Curriculum keeps strategy history in its own tab. Memory is for formula examples. |

**Pause** prevents new calls. The current call may finish. The clock continues during pauses, shutdowns and reboots. **Stop** ends the mission permanently. To take a long break, let a short course finish first.

## Keep external costs under control

Curriculum uses the selected local endpoint. Check its forwarding rules. Hosted providers are optional for separate **Hybrid** formula missions. Use an API plan that permits automation and has a confirmed spending cap. Free chat access or a subscription alone does not establish an API allowance. Keep keys outside Git. After restoring a backup, reconcile usage before enabling providers again.

For deeper setup, see [Phase 10](PHASE10.md), [memory](PHASE8.md), [agent roles](PHASE9.md), [evolution](EVOLUTION.md) and [provider limits](ROUTING.md). Record the software version with each result.
