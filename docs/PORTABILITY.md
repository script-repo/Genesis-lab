# Memory and portable studies

For working v0.6 commands, supported records and limits, see the [Phase 6 operator guide](PHASE6.md). The following contract describes the broader design target.

## Persistence contract

PostgreSQL is authoritative. Use UUIDs for stable identities, UTC timestamps, explicit schema versions, foreign keys and append-only revisions. Use JSONB for versioned payloads with application-level strict validation. The following are minimum logical fields in addition to ID and creation time.

| Relation | Required data and invariants |
|---|---|
| study | objective, status, active generation ID, remaining round/time limits, generator version, seed reference, model fingerprint |
| agent | study, role, label, unique (study, role) |
| policy | study, generation number, parent, per-family reveal flags and example counts, ordered example IDs, template hash, policy hash, state, rationale |
| problem | study, round, split, family, function hash unique per study, public pairs, private extra and test pairs, coefficients |
| attempt | problem, agent, policy, stage, sequence, status, canonical request hash, model revision, response, tokens, elapsed ms, pass count, reason, usage source |
| memory | scope, agent or study owner, kind, structured content, source attempt, verification, export class, expiry, supersedes, hash |
| event | study, sequence unique within study, type, actor, policy, payload, previous hash, hash |
| reservation | pool, window, request ID, upper bounds, actual usage, settlement status, reset time |
| transfer | capsule ID, source study, manifest digest unique, import time, validation report |

**Short term.** Last ten practice outcomes per family and pending work survive restart in PostgreSQL. Optionally mirror sanitized observations under lab/study/agent/version keys with 24-hour TTL. Redis Agent Memory may propose relevant IDs. Reauthorize each ID against PostgreSQL. The deterministic SQL query controls experiment ordering and membership. Cache outage, reset or stale results must leave scores unchanged. No duplicate vector store required.

**Long term.** Record all local practice episodes including failures. Create one structured reusable example per verified local pass, unique by source. Share only verified examples across Explorer and Solver in that study. Raw model output is untrusted data. Serialize only typed fields into future prompts. No cross-study retrieval. Supersede corrections without editing history. Revoking a source invalidates dependent policies and pauses further use until rollback or replacement. Evaluation tables are accessible only to trusted services. Training and external transmission default to denied.

## Capsule v1

One capsule transfers one paused or finished study to an empty destination namespace. This is a verified learning export. It omits process state, credentials and machine-specific settings. Require a controlled pause between panels and zero unsettled requests. Take one repeatable-read snapshot.

1. Produce a UTF-8 manifest and fixed-name JSONL members. Required members are agents, policies, problems, attempts, memories and events, each suffixed .jsonl, plus study.json and replay.json. Order records by ID except events by sequence. Use RFC 8785 canonical JSON and LF. Hash each member with SHA-256. The manifest excludes its own digest.
2. Include format genesis/1, capsule UUID, source study UUID, created UTC, active policy hash, generator and scorer versions, model and template fingerprints, per-member digest, byte count and row count, exclusions by reason and a destination-independent logical state hash. Compute that hash over the canonical sorted map of member names to digests. Study member includes the seen-function registry. Replay member includes expected aggregate scores, promotion decisions and selected exemplar IDs.
3. Use an explicit allowlist. Include only synthetic study records and local evidence permitted for transfer. Export the verifier's historical cases encrypted for offline replay. New panels always use a fresh destination seed. Never include secret references, prompts containing personal text, raw remote content, host paths, local accounts, external provider configurations, quota balances or private keys. Events use typed fields only. Keep remote billing logs outside the portable event chain. Abort on missing required evidence, disallowed dependencies or unresolved references and identify the affected IDs. No silent data loss.
4. Sign manifest.json with an operator-controlled Ed25519 key using minisign. Include manifest.json.minisig. Pack regular files only as tar + zstd and stream into age encryption to an explicit recipient. Use a private temporary directory, restrictive permissions and atomic rename. Clean up on interruption. Keep owner decryption keys and trusted signing keys outside the archive. Losing a decryption key makes the capsule unrecoverable.

## Destination runbook

Install the same release, initialize a fresh database, provision destination keys and select a local inference backend. Confirm the sender public key through a separate trusted channel. Example future commands:

```sh
genesis import curves.genesis --identity owner.key --trust sender.pub --dry-run
genesis import curves.genesis --identity owner.key --trust sender.pub
genesis replay curves --offline
genesis report curves --json
genesis doctor --config lab.toml
genesis resume curves --rounds 1
```

Decrypt locally. Enforce 16 files, 256 MiB total expanded, 2 MiB per row and 1 million rows overall before allocating unbounded memory. Reject nonregular members, links, nested paths, absolute paths, traversal, duplicates, unknown members and unknown schema versions. Stream into isolated staging. Verify signature against pinned key, all member hashes, counts, strict field schemas, event chain, policy ancestry, evidence and references. Do not execute imported content. Dry run writes no durable state.

Replay without inference by reconstructing each score from stored typed predictions and hidden observations, recomputing promotions and rollback events. Verify active policy, lineage, exemplar hashes and replay summary. On mismatch abort the single import transaction. Identical manifest reimport returns existing study ID without duplication. Reject same study UUID with divergent content. Record provenance. Start paused with cloud disabled and empty cache. Preserve original terminal status as history. Require fresh local resource limits before extending a finished study.

**Acceptance criterion.** On clean host B, with no Redis or provider credentials, replay matches source scores, active policy, exemplar order, function registry and lineage exactly. A new live run can vary. If model digest, template or runtime differs or cannot be verified, label transfer uncalibrated and require a fresh paired 24-case baseline versus imported policy check. If imported policy trails baseline or exceeds the token gate, keep it archived and activate baseline. Record the change. Never claim neural weights were transferred.

Capsules do not replace regular encrypted database backups. Operator documentation must include backup restoration and key recovery rehearsal.
