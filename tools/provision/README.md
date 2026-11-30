# MinIO workspace setup (standalone)

This is an **operator-only** Python CLI, not part of the relay process. It uses MinIO's admin API via `mc`, and S3 via boto3. It creates one new `earshot-<workspace>` bucket, one put-only writer, and one list/get-only MinIO user per device. No changes are made to the relay or phone. A separate handoff consumer is needed; the relay does not yet read these JSON files automatically. Setup does not create QR codes or print credentials.

## Capability matrix

| Provider | Automated here | Claimed isolation | Caveats |
| --- | --- | --- | --- |
| MinIO with compatible IAM | Yes; a new bucket only | Separate writer and device readers; bucket and `channel/` prefix policies | Real tests run against the local MinIO image. Must be private, correctly administered, and reachable directly; existing buckets are not adopted. |
| AWS S3 / other IAM-policy S3 | No | Depends on the provider and operator-created IAM policies | Test actual list/get/put denials and revocation before use. This CLI does not manage them. |
| Cloudflare R2 | No | Bucket-scoped object Read & Write token only for a writer | R2's standard token model is not write-only or channel-prefix scoped. It cannot meet this isolation contract; do not represent it as equivalent. |
| Backblaze B2 | No | Depends on key capabilities and exact restriction support | Verify current provider documentation and real denials. This CLI does not manage B2. |

## Requirements and plan

Python 3.11+ on Linux with `renameat2(RENAME_NOREPLACE)` support (including the state directory's filesystem), `boto3` (the repo already declares it), and `mc` on `/usr/local/bin`, `/usr/bin` or `/bin`. TLS verification is required for HTTPS. HTTP is accepted only on the explicit loopback IPs `127.0.0.1` or `::1` for local testing. An explicit port must be in 1–65535. No proxy is used; inherited `SSLKEYLOGFILE` is cleared before provider TLS connections so TLS session secrets are not written to that file. Obtain an explicitly authorized MinIO admin account with the necessary bucket and IAM administration rights, including `ListAllMyBuckets`, bucket versioning, object-version and multipart-upload inspection. Never run the CLI inside the relay container or give admin access to the relay.

Create a spec containing **no credentials**, e.g. `workspace.json`:

```json
{
  "workspace": "household",
  "bucket": "earshot-household",
  "channels": ["phone", "alarm"],
  "readers": {"speaker": ["phone"], "alert-device": ["alarm"]}
}
```

`workspace` uses lowercase letters, digits and hyphens; bucket must be exactly `earshot-<workspace>`. Channel and device names use `[a-z0-9][a-z0-9_-]{0,31}`; at least one channel must be non-`alarm` so the relay can select a default, and each device grant must be a nonempty subset of requested channels. These are **ordinary followed channels**, even though this tool makes their storage private: `replies` is reserved by the app for its separate private delivery route and is refused anywhere in `channels`, including mixed lists, before any apply side effects. This CLI does not provision or extend that private route. A workspace owns its bucket; no shared-bucket prefix mapping or existing-bucket adoption is attempted. The tool creates no channel marker objects.

Run from the repository root (or use the absolute script path):

```sh
python tools/provision/minio_setup.py --spec /private/workspace.json
```

This is an offline plan (`--plan` is also accepted explicitly and is mutually exclusive with `--apply`). It validates and prints the normalized spec plus the trusted-administration prerequisite; it does not read credentials, create a state directory, run `mc`, or contact a provider. There is no hidden auto-apply.

## Supported administration model

Apply (including reapply/recovery) requires `--exclusive-admin`. This is an **operator attestation**, not a provider lock: before using it, ensure no other administrator, automation, replication/import job, or application can create/replace this workspace bucket, change its binding/privacy, or modify the generated IAM users/policies during the operation. On fresh setup, allow no external object writes until successful handoff; on reapply, the already-issued put-only writer may continue writing its authorized channels. A state-directory lock serializes only processes sharing that directory; it does not coordinate independent state directories, hosts or provider consoles. Coordinate those operations yourself. Without the attestation the CLI refuses before reading admin credentials, creating state or contacting the provider. If exclusive trusted administration cannot be ensured, do not supply the flag; use the protected manual procedure instead.

The isolation contract is between untrusted **writer, device-reader and anonymous roles**, including neighboring channels and other workspace buckets. Those roles must not be able to change other users' IAM grants, a bucket policy, or the private binding. MinIO may let a user mint its own child service accounts through an `mc admin` command without administrative grants; **not every IAM-looking command is denied**. A child session policy cannot exceed its parent's permissions: even a broad child policy cannot turn the writer into a reader or grant another workspace, and the writer cannot create a reader's child account. Reapply conservatively refuses users with child service accounts for operator inventory/reconciliation, without removing them; this is not revocation or evidence of privilege escalation. Provider administrators and the protected local operator are trusted: they already have authority to read data, grant arbitrary access or override IAM. This tool does not promise containment of a malicious/compromised administrator, concurrent privileged bucket replacement, provider authorization plugins, or later administrative drift. Control privileged access continuously after setup. Observed drift is still an error; the flag never bypasses any checks or authorizes existing-bucket adoption.

## Apply and handoff

Put an admin credential JSON with exactly `access_key` and `secret_key` in an operator-owned, regular, single-link file with mode 0600 or stricter. Create it using your secret manager's protected file delivery, not shell arguments, environment variables, terminal output, a QR code or an agent prompt. Use a private parent directory. The tool does not fall back to AWS profiles, metadata, `mc` aliases, proxies or environment credentials.

```sh
python tools/provision/minio_setup.py --spec /private/workspace.json --apply --exclusive-admin \
  --endpoint https://minio.example.org --admin-file /private/admin.json \
  --state-dir /private/earshot-household
```

The state directory is created mode 0700 or must already be owned by the operator and mode 0700 or stricter. `state.json` is a version 2 protected recovery journal **containing all generated writer and reader secrets**; keep it safe, back it up securely, and do not put it in the checkout or share it with the relay or devices. Temporary `mc` admin configuration lives under that private directory while the command runs. An abrupt kill or crash can leave `.provider-*` directories containing admin credentials; after reviewing the failed run remove only that run's private temporary directory. Normal completion removes it.

On success the tool writes `writer.json` and `reader-<device>.json`, each mode 0600. Before provider changes, input paths must not collide or alias `state.json`, `.lock`, or any expected handoff, and unrelated existing handoffs are refused. Handoffs are published by an atomic no-replace rename; their temporary-file device/inode provenance and exact contents are recorded in the protected journal for interruption recovery and reapply. Existing handoffs are never replaced, and missing, changed, copied or ambiguous journal-owned files require manual reconciliation. Keep the state directory on the same filesystem and preserve its files' identities; copied/restored journals and handoffs may not support reapply. A crash before a temporary handoff is journaled may leave an orphan `.handoff-*` file containing a generated credential. Treat all such files as secrets and inspect the journal before any manual cleanup.

Each handoff is version 1 JSON with `provider`, `workspace`, `endpoint`, `region`, `bucket`, `role`, `device`, `channels`, `access_key`, and `secret_key`. No admin credentials are in a handoff. Transfer the writer handoff privately only to the operator configuring the relay, and each reader handoff privately only to its intended device/pairing operator. For the current relay, configure `EARSHOT_S3_ENDPOINT`, `EARSHOT_BUCKET`, `EARSHOT_REGION`, `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY` and `EARSHOT_RELAY_CHANNELS` from the writer file using your secret manager; do not source JSON as shell. Reader handoff is **not** a currently implemented automatic pairing flow. Do not paste keys into QR codes, prompts, logs, URLs, tickets or chat.

Rerunning the same spec, endpoint, admin file and state directory verifies existing binding, policies and users, preserves objects and credentials, and retains the same handoffs. A changed spec or endpoint is refused rather than reconciling permissions. A disabled, deleted, modified, or additionally privileged identity is refused rather than silently recreated/re-enabled. The tool cannot prove absence of external access granted to other identities, provider-side global plugins, or later administrative drift. Use a trusted, privately managed MinIO deployment and monitor policy changes.

**Bucket continuity and drift checks:** On fresh setup, the CLI records MinIO's reported creation timestamp immediately after creation, checks it around binding and before identity operations, checks that no visible objects, versions, delete markers or multipart uploads exist before binding, and rechecks for only its marker before each new user and each reader/writer policy attachment until writer attachment starts. Binding, creation time and private bucket policy are checked before every attachment and again before handoff. They are checked on reapply too; unbound interrupted buckets are never adopted, even if a marker exists. These are useful drift checks under the supported trusted-administration model, **not an immutable bucket identity, provider transaction or defense against arbitrary privileged concurrency**. Timestamps can collide, a privileged actor can copy the marker, and a change can happen after any check. No sequence of S3 checks can atomically join a bucket's lifetime with MinIO IAM attachment. A detected change refuses further work without deleting data or undoing earlier grants; a nonzero exit does not mean earlier credentials are inert. Investigate and revoke any issued identities through the provider when necessary. Do not try to make concurrent provider-admin replacement safe by adding more checks, or infer an isolation failure by granting an administrator powers that the scoped roles do not have.

## Failure and revocation

A nonzero exit means **not complete**, even if some provider operations succeeded. Check the protected journal's `bucket_phase`, `progress`, and identity `*_attempted`/`*_confirmed` flags; attempted is not proof of success. Handoff files from an earlier successful run may still exist and must not be treated as evidence of a later failed run. The tool never deletes a bucket, object, user or policy. Retry only with the same spec/endpoint/state after inspecting provider state. It can resume a confirmed bound bucket and operations whose outcomes are safely inspectable.

If `bucket_phase` is `creating` or `created` after interruption, bucket identity/continuity is unknown: the name may refer to a replacement, even if a marker exists. The CLI refuses to bind or issue credentials; it does not automatically adopt or repair it. An authorized operator must investigate bucket ownership, data and audit history. Do not edit the journal or copy a marker to force adoption. Keep the existing bucket and data untouched; if continuity cannot be established, use a new, explicitly authorized workspace/bucket name and fresh state, or use the protected manual path below. Reconcile any provider resources separately with the owner; never delete them merely to make retry succeed. The candidate does not automatically migrate journals written by earlier unreleased CLI revisions without timestamp and handoff provenance; preserve them for operator reconciliation rather than adopting their handoffs.

An attempted but unconfirmed user might have been created and subsequently revoked or modified. The CLI refuses automatic recovery whether that user is absent or still exists; in particular, it never recreates the same access key. An authorized operator should investigate provider audit history and revocation, preserve the journal, and arrange a fresh identity and secret through a deliberate manual rotation/reprovisioning procedure; no CLI command automatically resolves this uncertainty. The same applies to a confirmed user or attachment that is missing. Do not clear journal flags or restore revoked credentials by hand. For a foreign existing bucket, stop and follow the manual path below.

**Remove local secrets is not revocation.** Removing a handoff or uninstalling the app does not disable a key at MinIO. To revoke a device, an authorized administrator must disable or delete that exact MinIO parent user, inventory its child service accounts, and verify both parent and child keys are denied. Disabling the parent also denies its children in the tested MinIO model; do not rely on local deletion or reapply refusal. Remove child accounts deliberately as part of provider cleanup when appropriate. `mc admin user disable <operator-alias> <device-access-key>` is a provider-side example; run only in the operator's explicitly configured admin environment. The access key identifies the user and should be handled privately. Then remove that device's handoff and local copies as appropriate. Do not delete the whole journal casually: it contains recovery information and the other identities. Reapply refuses a disabled or removed confirmed user and does not re-enable it. Rotation/replacement is a separate manual process, not implemented here.

## Existing bucket / other providers (manual, protected)

Do not point this automation at an existing bucket. An operator can instead inventory ownership, bucket policy/anonymous access, existing IAM users and service accounts; choose a private bucket and explicit authorized `channel/` prefixes; create a separate writer restricted to `PutObject` and per-device identities restricted to `ListBucket` with an `s3:prefix` condition and `GetObject` on each authorized prefix. Verify every allowed and denied request on that provider, including anonymous access, neighboring prefixes, another bucket, admin calls and revocation. Never remove or replace an existing bucket policy, data or identities merely to make setup pass. If the provider cannot enforce the boundaries, do not claim it meets the scoped-access contract. Deliver secrets through protected local files or a secret manager, not QR codes, prompts or chat. This is a manual procedure, not another automated provider.

## Test

Unit plan checks do not require Docker. The integration tests start disposable uniquely named MinIO containers on an OS-assigned `127.0.0.1` port using the already-present `minio/minio:latest` image (`--pull=never`), generated credentials, an isolated `mc` config and the local Docker socket. They remove only their own containers; no existing MinIO endpoint, host credential or alias is used. The TLS regression also needs `openssl` and runs against a loopback server with a generated test certificate. Override `TMPDIR` and pytest `--basetemp` to a private scratch location, and do not run this on a host where using its local Docker daemon is unauthorized.

```sh
export EARSHOT_MINIO_TESTS=1 AWS_EC2_METADATA_DISABLED=true NO_PROXY='*'
pytest -q -p no:cacheprovider --basetemp /private/scratch/ears65-test \
  tools/provision/test_minio_setup.py tools/provision/test_extra.py \
  tools/provision/test_revocation.py tools/provision/test_review_regressions.py \
  tools/provision/test_supported_model.py
```

The test command requires an unused basetemp path; pytest removes that path at startup. It retains private fixture files (including throwaway credentials) under that path after the run, so remove only that test run's scratch directory when finished. Without `EARSHOT_MINIO_TESTS=1`, Docker tests skip rather than using any alternate provider.
