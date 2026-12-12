# Phase 6 · Neural routing and encrypted transfer

## Upgrade the workstation

From your existing checkout, drain active jobs, run `./lab.sh backup`, keep the original .env and Compose project, then run `git pull --ff-only` and `./install.sh`. The web service applies schema 005. Existing missions keep their settings. Verify `curl -fsS http://127.0.0.1:8080/health` returns version 0.6.0.

## Train a local router

1. In Settings discover your exact Qwen model through [Magnitude or llama-swap](ROUTING.md). Start with 112 practice cases, 160 calls, 120 minutes and 256 output tokens. Increase the call budget if using decision services. Confirm GPU use on the host.
2. To let predictions affect model selection, configure at least one different specialist on the same gateway in routing/local.toml. With just one solver the network forecasts accuracy and cannot switch models.
3. Choose **New mission → Practice only → Adaptive local → Train on local outcomes**. The control appears at 48 or more configured cases. Hybrid, fixed, offline demo, evolution and audit studies never train the network.
4. Watch **Routing → Neural router**. A training run occurs at 48 verified primary outcomes, then at 80, 112 and every further 32 within the mission budget. Specialist cases do not count. The dashboard shows paired scores, checkpoint decisions and current state. An accepted checkpoint influences subsequent cases. No promotion is a valid result.
5. Pause and drain between cases for **Rollback & freeze**. This restores the previous accepted weights or the rule and stops training for this mission. Repeat to walk back further. Revoking any example suspends neural forecasts and training. No automatic renewal or cross-study learning occurs.

### What learns

A 67-parameter CPU network estimates the probability of all 12 predictions matching. Inputs are family indicators and summaries of the visible measurements. Labels come from locally scored primary attempts, including misses. It receives no hidden points, truth coefficients, prompts, judge outputs or provider data. Training runs in the same transaction as scoring. It needs no GPU, PyTorch or model downloads. It leaves Qwen, Kev, Laya and Jev weights unchanged. Fine-tuning, LoRA and GGUF conversion are outside this release.

A candidate trains from scratch with a fixed seed and 24 epochs on the chronological prefix. The newest 16 outcomes are held out. Successive test windows do not overlap. A tested case can later become training data. Mean squared probability error (Brier score) must improve by at least 0.01 against both the recorded smoothed family rule and the incumbent. No represented family may regress by more than 0.05 against the incumbent. These small windows are an operational filter, not proof of generalization. A selected network overrides the local routing confidence estimate. The specialist trial and periodic primary probe rules still apply. Checkpoints, parent IDs, evidence hashes and paired metrics are stored in the database.

## Transfer one study

Run the commands below from the repository root. For the Docker installation, install **uv**, **age**, **minisign** and **zstd** on both Linux hosts. The host helper uses the checkout's .env and loopback PostgreSQL. Run `uv sync --frozen` while connected to stage Python dependencies on both machines. Private keys stay outside the containers. For standalone use replace `./capsule.sh` with `uv run --frozen genesis` and initialize each database with `genesis init` using the correct GENESIS_DB_URL.

### Establish trust once

On the destination, generate a decryption identity. Keep the keys outside the checkout.

```sh
umask 077
mkdir -p ../lab-keys
age-keygen -o ../lab-keys/owner.key
age-keygen -y ../lab-keys/owner.key > ../lab-keys/owner.pub
```

On the source, generate a signing key and save its passphrase securely.

```sh
umask 077
mkdir -p ../lab-keys
minisign -G -s ../lab-keys/sender.key -p ../lab-keys/sender.pub
```

Exchange only the two .pub files. Compare their SHA-256 fingerprints over an independent trusted channel. Both operators should have the same two public files in ../lab-keys. Keep separate protected backups of private keys and the signing passphrase. Test recovery with a small capsule before retiring a machine. Losing the recipient private key loses access to existing capsules.

### Source

Use a completed mission or pause between panels after at least one practice case. Wait for pending calls to settle. For CLI studies stop all writers. Use a non-sensitive study name and model ID. Substitute your actual study name for curves.

```sh
./capsule.sh replay curves --offline
./capsule.sh export curves --sign-key ../lab-keys/sender.key \
  --recipient-file ../lab-keys/owner.pub --out ../curves.genesis
```

The output must be a new file. Copy the encrypted file to the destination. Keep the source and its backup until after successful verification. Export rejects pending attempts, active panels, unresolved external requests, revoked evidence and incompatible records.

### Destination

Use the same release, a fresh study namespace and a running database. No provider credentials, Redis or inference servers are needed to verify and replay.

```sh
./capsule.sh import ../curves.genesis --identity ../lab-keys/owner.key \
  --trust ../lab-keys/sender.pub --dry-run
./capsule.sh import ../curves.genesis --identity ../lab-keys/owner.key \
  --trust ../lab-keys/sender.pub
./capsule.sh replay curves --offline
```

Compare the logical hash with the export and check for zero mismatches. Dry run performs no database writes. Repeating the same signed manifest returns the existing study. A conflicting study name, UUID or evidence ID fails. An import creates fresh randomness, preserves the seen-function registry, stores the original status and leaves scheduled missions paused with no endpoint or external authorization.

### Continue on the new machine

For a scheduled mission, save a matching primary model ID and fresh budgets in Settings. The case limit is a total including imported practice. Choose one binding command once.

```sh
./capsule.sh bind curves
# Or, only for a trainable neural study with room for 16 more primary cases
./capsule.sh bind curves --training
```

The default binding uses fixed local inference. Imported neural weights remain archived. Training opt-in uses adaptive local settings and holds neural influence until 16 additional primary outcomes test the selected checkpoint against the local rule. Regression reverts to the rule and freezes training. Use **Resume** on a paused mission. A finished evolutionary study can use the existing extension action within the four-round limit. Imported live evolutionary policies above G0 first require a new paired 24-case audit, up to 48 calls. Lower accuracy, missing token counts or cost over 125% restores G0. Allow extra calls for retries and continuation. CLI-only studies remain CLI-only and require no binding.

## Integrity and scope

The genesis/1 archive contains RFC 8785 canonical records, SHA-256 member metadata, a minisign signature, a fixed regular-file USTAR layout, zstd compression and age encryption. Limits include 256 MiB expanded, 2 MiB per row and one million rows. The reader checks physical headers, bounded decompression, pinned signature, schema, duplicate keys, function hashes, verified examples, score replay, lineage, paired promotions, rollback and neural checkpoint gates before one database transaction. The implementation buffers bounded data in memory and uses private temporary directories. Use trusted encrypted storage for temporary files and backups.

The capsule carries one study's synthetic cases including hidden scoring points, typed local predictions, example order, policies, panels and any neural router weights. It excludes free-form responses, machine settings, seeds, credentials, remote opinions and ledger, model files and Redis state. Model identity is based on the configured ID, not a hash of the weights. Historical timestamps, raw routing diagnostics and specialist IDs are not preserved. The capsule cannot merge studies or reproduce a full installation. Keep regular backups separately.

## Test

Run `uv run --frozen python -m unittest discover -s tests` with all four tools available. The encryption integration test skips when the binaries are absent. Expected diagnostics include rejection of a foreign key and a damaged encrypted payload. No live model or paid account is used by the suite.
