# EARS-84 relay integration checkpoint

## Outcome

**Previous prerequisite blocker resolved; integrated source candidate tested and
preserved for independent review. Not landed or approved.** The earlier
blocker-only report remains historical evidence at `15d7324`; its producer-absence
claims do not describe this candidate.

- Repository: `git@github.com:AutomaticAI-io/earshot-relay.git`.
- Owned branch: `ears-84-relay-integration`.
- Owned worktree: `/home/delorenj/code/earshot-relay/.worktrees/ears-84-relay-integration`.
- Refetched integration base: `a540df2db811253f3a4ce3e7029fe467baf67918`.
- Integrated source commit: `c196267a7da2c89bca163067cde35f2873301a06`.
- This report's revision is documentation-only over that source commit; use the
  exact final checkpoint SHA supplied in the worker handoff for both independent
  spec/security and quality reviews.
- Parent supplied the current live EARS-84 read: In Progress, triaged, no holds or
  review labels. This worker made no Plane writes.

## Merge and prerequisite evidence

Fresh global standing policy was read before resuming. All three authorized
merge commands exited **0**, with no conflicts or manual conflict resolution:

1. `git pull --no-rebase origin main` in the existing clean owned worktree:
   merge `0d95d70`, bringing in main's exact reviewed EARS-65 landing `a540df2`.
2. `git merge --no-ff ears-66-device-pairing -m 'EARS-84: integrate reviewed EARS-66 pairing branch'`:
   merge `85df952`, integrating exact tip `946cc2f`.
3. `git merge --no-ff ears-69-agent-kit -m 'EARS-84: integrate reviewed EARS-69 agent kit'`:
   merge `c196267`, integrating exact tip `1af6b5e`.

| Work | Exact required commit | `merge-base --is-ancestor <commit> c196267` |
| --- | --- | --- |
| EARS-64 | `5e26c7ea1e271f3cfcabb33fdc6ea3a4e4fb5960` | Exit 0; already on main |
| EARS-65 | `48bd3abf31308cb83d92af70d37f2ce23e6eb624` | Exit 0; now on main through `a540df2` |
| EARS-66 | `946cc2f8f621ab7c784d2607c05528c31ded2e58` | Exit 0; merged into candidate |
| EARS-69 | `1af6b5eeee4e3f0084cf6f6eb528fbc82ef4d4df` | Exit 0; merged after EARS-66 |

The actual seven EARS-65 paths are now present. Comparing all `tools/provision`
bytes against `48bd3ab` exits **0** (no difference). The EARS-55/57 native Hermes
plugin tree compares byte-for-byte equal to original main `c5bfeb3`, exit **0**;
plugin 0.1.1 fixes and all newer-main history are preserved. No other worktree was
edited, switched, stashed, reset, cleaned or deleted. EARS-68/Android are separate.

## Executed checks

Protected run root, abbreviated `$RUN` below:

`/home/delorenj/.hermes/profiles/earshot-pm/cache/scratch/ears84-relay-resume-CHvOxQgP`

The tests used a `git archive c196267` snapshot at `$RUN/tree`, existing
`/home/delorenj/code/earshot-relay/.venv/bin/python` (**Python 3.12.10,
pytest 9.2.0**), and no dependency sync or shared environment mutation. The final
checkpoint repeats the full suite after its documentation-only revision; see
`full-suite-final.log` and the final handoff for that run's result.

| Check | Actual result | Evidence under `$RUN` |
| --- | --- | --- |
| Pull main | Exit 0 | `01-pull-main.log` |
| Merge EARS-66 | Exit 0 | `02-merge-66.log` |
| Merge EARS-69 | Exit 0 | `03-merge-69.log` |
| **Complete default relay suite**, `pytest -q ... tests`, no selection plugin or `-k` | **Exit 0; 845 passed, 7 skipped in 154.52s; zero deselected** | `full-suite.log`, `full-suite.exit` |
| Pairing runner, both pairing test files | **Exit 0; 59 passed in 11.71s; zero deselected** | `pairing-guarded.log`, `pairing-guarded.exit` |
| Agent-kit documented guarded runner | **Exit 0; 46 passed in 6.75s; zero denied operational attempts after self-check** | `agent-kit-guarded.log`, `agent-kit-guarded.exit` |
| **Actual landed producer** feeding real pairing owner-CLI approval and encrypted redemption, four endpoint variants | **Exit 0; 4 passed in 1.75s** | `actual-producer-proof.log`, `actual-producer-proof.exit`, `test_actual_producer.py` |
| Delivered reader bearer / wrong signer refusal and credential isolation | **Exit 0; 1 passed** | `reader-refusal.log`, `reader-refusal.exit`, `test_reader_refusal.py` |
| Generated OpenAPI matches committed file | **Exit 0** | `openapi.log`, `openapi.exit` |

### Isolation and full-suite coverage

The documented README/CI suite is ordinary `pytest -q` with `testpaths = ["tests"]`.
The complete run explicitly targeted `tests` without deselecting subprocess,
ffmpeg, legacy-base migration, scoped admin, stdio MCP, hook or example cases.
It collected **852 tests**; all but the seven built-in skips executed. The guarded
pairing/agent-kit results overlap the full suite and are not extra unique tests.

Both repository guard entrypoints were inspected before execution. The pairing
runner's coarse deselection policy is **not** used to claim the complete suite:
it only ran the two pairing files, neither of which was deselected. The agent-kit
runner's boundary self-check passed before importing tests.

For the complete suite, `$RUN/guard/sitecustomize.py` applies to the main Python
process and inspected Python descendants. It permits only dynamically bound
loopback fixture listeners registered by that run, blocks external DNS/datagrams
and unowned loopback connects, and translates unavailable destinations to a real
connection-refusal error. This safely exercises explicit port-9 and closed-port
negative tests without contacting unrelated services. It allowlists inspected
Python CLI/fixture shapes, the exact read-only legacy `git archive`, three static
admin-FD shell commands, local ffmpeg/ffprobe input/output paths, the reviewed curl
example after validating its fixture-owned destination, and the hook only with
its private capture-only CLI. No Docker/provider/secret-manager command is
allowed. Boundary records are in `boundaries.jsonl`.

Every execution used `env -i`, private mode-0700 HOME/TMPDIR/cache, explicit fake
AWS keys, metadata disabled, no inherited proxies, profile credentials or TLS
key-log path. Shell fixture descendants are reviewed allowlisted commands, not a
general sandbox; **this is Python-level guarding, not OS-level containment**.
`unshare --user --map-root-user --net --pid --fork /bin/true` exited **1** with
`Operation not permitted`; the namespace-only test was not forced on. Heavy full
suite execution ran through `heavy` to yield to other agents.

### Actual producer and signed-reader proof

The actual landed `tools/provision/minio_setup.py` SHA-256 is:

`101b4ed0596626e70bd22665ce950a969b4a283d46ce47fd6189cfe892eb325e`.

The supplemental provenance test imports that actual module under the unchanged
pairing safety boundary, blocks its `apply` entrypoint, compares `endpoint_url`
and `expected_handoffs` AST source segments to the copied fixture, then substitutes
the **actual producer functions** into the existing real owner-CLI regression.
For HTTPS `:443`, IPv4/IPv6 loopback HTTP `:80`, and HTTPS `:9443`, it produces the
handoff, approves through the actual CLI with protected owner FD, redeems with the
expected device signature, decrypts the exact reader bytes, and confirms the
protected source file was not rewritten. No IAM administration was invoked.

The explicit refusal probe enrolls an ordinary speaker, rejects both delivered
reader key/secret as `/v1/messages` bearers (**401**), rejects reader-secret and
foreign Ed25519 signatures at signed test send (**403**), proves zero writes for
those attempts, then accepts the enrolled signer exactly once. The result and
control database contain no plaintext reader keys. Full pairing coverage also
exercises real authenticated loopback TLS and hostname refusal, transcript/key
substitution, race/restart/revoke, uncertain PUT non-redispatch and authenticated
report ownership. Agent-kit tests exercise generated CLI examples against local
fixtures, receipt scoping, alarm authorization, ambient-secret redaction and
install/upgrade/uninstall only in fake profiles.

## Omissions and warnings

- **Six built-in skips:** SeaweedFS/Garage provider compatibility requires the
  separate opt-in `EARSHOT_COMPAT_PROVIDERS=1`; not enabled.
- **One built-in skip:**
  `tests/test_hermes_hook.py::test_real_cli_wire_never_falls_back_to_localhost_in_private_namespace`;
  requires private namespaces unavailable on this host invocation.
- Docker image smoke, real MinIO IAM/revocation suite, external compatibility
  client installation, Python 3.11/3.13 matrix, deployment, live ingress,
  Android/emulator, acoustic audibility and paid providers were **not run**.
  EARS-65's standalone `tools/provision` tests are outside default discovery and
  were not newly claimed as executed. Producer contract proof is not IAM proof.
- Raw `git diff --check a540df2 HEAD` exits **2** for ten inherited Markdown
  hard-break whitespace lines in three EARS-66 archival review reports. They are
  preserved, not silently edited. Excluding archival `docs/verification/ears-66-*.md`
  gives exit **0**. No source whitespace findings.
- No application code or test was authored/repaired during this integration;
  only this owned checkpoint report changed beyond the conflict-free merges.

## Reproduce independent exact-candidate review

Pin the final checkpoint SHA from the worker handoff, not a moving branch. Confirm
its diff from `c196267` is only this report, verify all four ancestry checks,
compare plugin/provisioner trees as above, then archive that pinned commit into a
fresh protected scratch directory. Inspect the retained guard before reuse and
replace only its `RUN` constant with the new run root. Scratch may be pruned;
these retained paths are local evidence, not public artifacts. A new independent
reviewer must retain their own fresh logs and verdict.

The original complete-suite command from `$RUN/tree` was:

```sh
PY=/home/delorenj/code/earshot-relay/.venv/bin/python
heavy env -i HOME="$RUN/home" TMPDIR="$RUN/tmp" XDG_CACHE_HOME="$RUN/cache" \
  PATH=/home/delorenj/code/earshot-relay/.venv/bin:/usr/bin:/bin \
  GIT_DIR=/home/delorenj/code/earshot-relay/.git \
  PYTHONPATH="$RUN/guard:$RUN/tree/src:$RUN/tree" \
  PYTHONDONTWRITEBYTECODE=1 PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 \
  AWS_ACCESS_KEY_ID=fixture AWS_SECRET_ACCESS_KEY=fixture-secret \
  AWS_DEFAULT_REGION=us-east-1 AWS_EC2_METADATA_DISABLED=true NO_PROXY='*' \
  "$PY" -B -m pytest -q -p no:cacheprovider --basetemp "$RUN/full-pytest" tests
```

Use an unused basetemp on every run. Pairing proof command:

```sh
env -i PATH=/usr/bin:/bin HOME="$RUN/pair-home" TMPDIR="$RUN/pair-tmp" \
  XDG_CACHE_HOME="$RUN/pair-cache" AWS_ACCESS_KEY_ID=ears66-fixture \
  AWS_SECRET_ACCESS_KEY=ears66-fixture-secret AWS_EC2_METADATA_DISABLED=true \
  NO_PROXY='*' "$PY" -I -B scripts/verify_pairing.py -q -p no:cacheprovider \
  --basetemp "$RUN/pair-tmp/pytest" tests/test_pairing.py tests/test_pairing_regressions.py
```

For the agent-kit runner use the same clean recipe but keys `fixture` /
`fixture-secret`, kit-specific private directories, and
`"$PY" -I -B scripts/test_agent_kit_guarded.py --basetemp "$RUN/kit-tmp/pytest"`.
For each supplemental probe use the pairing recipe, a new basetemp, and replace
the test paths with `--confcutdir "$RUN" -p tests.conftest "$RUN/test_actual_producer.py"`
or `"$RUN/test_reader_refusal.py"`. The OpenAPI command uses the full-suite guard
recipe with `"$PY" -B scripts/gen_openapi.py --check`.

Independent spec/security and quality reviews of the **final exact checkpoint**
remain pending. Parent coordinates verdicts and any separately authorized
landing. Do not merge main, deploy, change credentials or delete worktrees based
on this worker's green fixture results alone.
