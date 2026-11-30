# EARS-84 relay integration: prerequisite blocker checkpoint

## Outcome

**Blocked before source integration.** Required EARS-65 is not contained in
current fetched `origin/main`. No EARS-66/EARS-69 merge was attempted, no conflict
was repaired, and no integrated source candidate or test-suite pass is claimed.
This checkpoint preserves the blocker for independent review and PM coordination;
it does not approve landing.

- Repository: `git@github.com:AutomaticAI-io/earshot-relay.git`.
- Fetched base: `c5bfeb301763d62cf4484b6e08adf4814dcca4f3`.
- Owned branch: `ears-84-relay-integration`.
- Owned worktree: `/home/delorenj/code/earshot-relay/.worktrees/ears-84-relay-integration`.
- This commit's parent is the exact base above; this report is its only owned path.
- Live EARS-84 was independently read: In Progress, triaged, no hold labels.
  Its AC1 explicitly requires EARS-64/65 before accepting EARS-66. Read-only
  EARS-66 confirms `blocked_by` EARS-64 and EARS-65; EARS-69 depends on EARS-66.

## Exact ancestry and remote disposition

All ancestry checks below used `git merge-base --is-ancestor <SHA> <base>`.
Exit 0 means contained; exit 1 means not contained, not a command failure.

| Work | Exact SHA | Actual exit | Disposition |
| --- | --- | --- | --- |
| EARS-64 | `5e26c7ea1e271f3cfcabb33fdc6ea3a4e4fb5960` | 0 | Already contained in main through `928c64a`. |
| EARS-65 original | `c3452579c168284a7149f47a7fdc35ef3c8faeee` | 1 | Not contained. This is the only `ears-65*` branch advertised by origin. |
| EARS-65 reviewed/resumed producer required by pairing | `48bd3abf31308cb83d92af70d37f2ce23e6eb624` | 1 | Not contained; local owner branch `ears-65-minio-provisioner-resume-20261129`. Not advertised on origin. |
| EARS-66 | `946cc2f8f621ab7c784d2607c05528c31ded2e58` | 1 | Exact local and fetched `origin/ears-66-device-pairing` match; defer integration at prerequisite gate. |
| EARS-69 | `1af6b5eeee4e3f0084cf6f6eb528fbc82ef4d4df` | 1 | Exact local and fetched `origin/ears-69-agent-kit` match; defer until EARS-66 can be accepted. |

`git fetch origin` and `git ls-remote --heads origin 'ears-65*' 'ears-84*'`
both exited 0. The latter advertised only
`c3452579c168284a7149f47a7fdc35ef3c8faeee refs/heads/ears-65-minio-provisioner`
at the initial audit. No existing worktree was edited, switched, stashed, reset,
cleaned or deleted.

## Concrete missing prerequisite

EARS-66's `docs/device-pairing.md` explicitly consumes the exact EARS-65 producer
`48bd3abf31308cb83d92af70d37f2ce23e6eb624`, specifically
`tools/provision/minio_setup.py:expected_handoffs` and `tools/provision/README.md`.
Its copied pure-function fixture is explicitly labelled an excerpt, not the
provider tool. The current base contains none of the seven additive EARS-65 paths:

- `tools/provision/README.md`
- `tools/provision/minio_setup.py`
- `tools/provision/test_extra.py`
- `tools/provision/test_minio_setup.py`
- `tools/provision/test_review_regressions.py`
- `tools/provision/test_revocation.py`
- `tools/provision/test_supported_model.py`

For every path, `git cat-file -e <base>:<path>` exited **128**, the expected
missing-object/path result. `git log --oneline <base> -- tools/provision` exited
0 with empty output. This rules out treating only a missing merge ancestry as
proof: the actual required implementation and tests are also absent from main.

A read-only AST comparison against the exact committed EARS-65 source confirms
both copied producer functions in EARS-66's fixture are byte-identical to that
producer. This demonstrates which contract the pairing tests use; it does not
supply the missing implementation or prove provider IAM behavior.

| AST source segment | SHA-256 |
| --- | --- |
| `endpoint_url` | `a87731628bce2aa144cfb83d4bb1a9db7ebd301710466cfc49e4aac2205e662b` |
| `expected_handoffs` | `ca25e71dbb310656a10b109f44974544d956c5a95c4679177a72c042f1badcb1` |

The older remote EARS-65 checkpoint is not a substitute for the resumed one:
`267d326` defines the supported exclusive trusted-administrator model, and
`48bd3ab` adds reserved-`replies` refusal and child-account permission proofs.
EARS-65's live Done comment describes local-only completion with nothing merged.
No EARS-65 merge or push of its owner's branch is authorized by this worker's
bounded assignment. Do not widen it silently.

## Checks actually executed and retained evidence

Private run root:
`/home/delorenj/.hermes/profiles/earshot-pm/cache/scratch/ears84-relay-audit-Ll5r98Ng`.

The read-only `audit.py` there ran under `env -i`, system Python `-I -B`, private
HOME/TMPDIR, no inherited credential/proxy environment, and no application or
provider import. It only launches explicit read-only local git commands. The
whole audit exited **0**. `audit.json` retains each command's actual and expected
exit and individual `.log` path. This committed report retains the substantive
evidence even after temporary scratch is pruned.

| Check | Actual result | Run-root evidence |
| --- | --- | --- |
| Resolve fetched base | Exit 0, exact SHA above | `base.log` |
| EARS-64 containment | Exit 0 | `ancestry-EARS-64.log` |
| EARS-65 original/required, EARS-66/69 containment | Exit 1 each | `ancestry-EARS-65-original.log`, `ancestry-EARS-65-required.log`, `ancestry-EARS-66.log`, `ancestry-EARS-69.log` |
| Resolve fetched EARS-66/69 | Exit 0 each, exact requested SHAs | `remote-ears-66-device-pairing.log`, `remote-ears-69-agent-kit.log` |
| Enumerate seven required provider files | Exit 0 | `required-provider-paths.log` |
| Check missing paths | Exit 128 each | `absent-README.md.log`, `absent-minio_setup.py.log`, `absent-test_extra.py.log`, `absent-test_minio_setup.py.log`, `absent-test_review_regressions.py.log`, `absent-test_revocation.py.log`, `absent-test_supported_model.py.log` |
| Provider history on base | Exit 0, empty | `main-provider-history.log` |
| Read exact consumer/producer/fixture | Exit 0 each; AST equality assertions passed | `pairing-dependency-contract.log`, `actual-producer-source.log`, `copied-producer-fixture.log` |
| Preserve EARS-55/57 native plugin 0.1.1 tree | Exit 0; no source changes made | `e55-e57-plugin-tree.log` |
| Initial owned-worktree status / unmerged files | Exit 0 each, empty | `candidate-initial-status.log`, `unmerged-paths.log` |

### Tests not run

- Full documented relay suite: **not run**, because no integrated source
  candidate was constructed after the prerequisite gate failed.
- Pairing suite/actual enrollment proof: **not run**; EARS-66 was not merged.
- Agent-kit guarded tests: **not run**; EARS-69 was not merged.
- Provider/MinIO, phone/emulator, Docker smoke, live TLS and audibility: **not run**.

Historical green tests/reviews on other branches are not execution evidence for
this checkpoint. The EARS-66 guard was inspected read-only: it deliberately
selects out subprocess/coarse suites, so it must not be relabelled a complete
suite if integration resumes. Signed-reader refusal and credential isolation
have not been newly exercised here and must remain explicit later gates.

## Independently reproducible review

Review this checkpoint commit, not a moving branch name, and confirm its sole
change from the pinned base is this report. No application import, provider
credential or fixture service is required to reproduce this blocker:

```sh
BASE=c5bfeb301763d62cf4484b6e08adf4814dcca4f3
PRODUCER=48bd3abf31308cb83d92af70d37f2ce23e6eb624
PAIRING=946cc2f8f621ab7c784d2607c05528c31ded2e58
KIT=1af6b5eeee4e3f0084cf6f6eb528fbc82ef4d4df

git merge-base --is-ancestor 5e26c7ea1e271f3cfcabb33fdc6ea3a4e4fb5960 "$BASE" # 0
git merge-base --is-ancestor "$PRODUCER" "$BASE" # 1
git merge-base --is-ancestor "$PAIRING" "$BASE" # 1
git merge-base --is-ancestor "$KIT" "$BASE" # 1
git cat-file -e "$BASE:tools/provision/minio_setup.py" # 128
git log --oneline "$BASE" -- tools/provision # empty, exit 0
git show "$PAIRING:docs/device-pairing.md"
git show "$PAIRING:tests/fixtures/ears65_handoff_contract.py"
git show "$PRODUCER:tools/provision/minio_setup.py"
git diff --stat "$BASE" HEAD
git diff --check "$BASE" HEAD
```

The producer SHA is currently available locally, not on an advertised remote
branch. A reviewer lacking that object must obtain it through the owner/PM's
coordinated durable preservation; do not silently substitute `c345257`.

## Next bounded step

PM should reconcile/preserve the exact EARS-65 resumed candidate and coordinate
its separately authorized reviewed prerequisite landing, or explicitly revise
this integration assignment. Then resume from a newly fetched main, verify the
prerequisites again, preflight and merge EARS-66 before EARS-69 in the isolated
worktree. Abort any conflict in unowned files. Run the full documented suite and
separate guarded pairing/agent-kit proofs using sanitized disposable fixtures,
then obtain independent exact-candidate spec/security and quality verdicts.
Do not land this branch, retire other worktrees or change live services merely
because this blocker checkpoint is pushed.
