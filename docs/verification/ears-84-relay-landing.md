# EARS-84 relay source landing

## Independent approval and authorized delivery

The independently reviewed candidate is
`ed21d33830c86f231b7c236a639aa5545b68f085` (repaired code
`0ddd9fdc5d2d86c968b7ae348adde34aa2f15dd8`). The passed
[exact-candidate re-review](ears-84-evidence/independent-passed/ears-84-independent-rereview.md)
gives separate **spec/security PASS** and **quality PASS** verdicts. The original
failed review and red witnesses remain preserved alongside it; they were not
rewritten or counted as green product evidence.

The parent authorized ordinary source landing and conditional branch cleanup,
not deployment. A fresh `px --workspace 33god --board
9bf57a6a-98cc-47bf-bf8f-093cd09c061d task get EARS-84 --json` read from the bound
`/home/delorenj/code/earshot` checkout returned **In Progress**, triaged, and no
hold/review labels. The first attempt from the unbound relay checkout refused
before reading; no registry, binding, policy or ticket was changed to bypass it.
No board writes are part of this worker's delivery.

## Pre-landing evidence

- `origin/main` remains `0efd4c04b859b03b843f0060aebea839120bb31b`.
- Main checkout `/home/delorenj/code/earshot-relay` is already on `main` and clean.
  It will not be switched, reset, stashed or cleaned.
- `git pull --no-rebase origin main` in the owned integration worktree exited
  **0**, “Already up to date.” The complete tree still equals `ed21d33` before
  this documentation-only evidence addition; equality check exited **0**.
- Main has **no drift**, source or documentation, relative to the reviewed
  candidate's incorporated-main base. `git merge-base --is-ancestor origin/main
  ed21d33` and `git diff --name-status ed21d33...origin/main` exited **0**, the
  latter with empty output.
- `git merge-tree --write-tree origin/main ears-84-relay-integration` exited **0**
  with no conflict; its resulting tree equals the reviewed tree, exit **0**.
- No source, executable suite, guard, dependency, workflow or OpenAPI changes are
  made during landing. The new reviewer-created test is preserved only as
  documentary evidence, outside default test discovery.
- Remote EARS-66 and EARS-69 backups still have their exact reviewed tips:
  `946cc2f8f621ab7c784d2607c05528c31ded2e58` and
  `1af6b5eeee4e3f0084cf6f6eb528fbc82ef4d4df`. Their local worktrees belong to
  other workers; this worker has no proof of exclusive ownership or inactivity
  and **will retain both local worktrees and local branches**. Their owners can
  retire them after confirming inactivity. Remote deletion is independently
  authorized only after exact-tip remote-main containment and a fresh no-advance
  check, with compare-and-swap protection against a concurrent tip advance.

The immutable [preflight record](ears-84-evidence/independent-passed/landing-preflight.json)
records the observed refs. The landing worker will use an explicit no-ff merge
from the clean main checkout, push only main, and verify remote ancestry and
source-byte equality before retiring its own clean, inactive checkpoint.

## Preserved independent evidence

Ten original passed-review files are copied byte-for-byte under
`ears-84-evidence/independent-passed/`; their hashes are in that directory's
`SHA256SUMS`. The review report SHA-256 is
`16920b1063609df7961f2f54d0fdb5fb6d185603da2337518ce179e10ebaa3a4`.
The reviewer ran the exact `ed21d33` archive:

| Independent run | Actual result |
| --- | --- |
| Prior adversarial probes | Exit 0; 12 passed; zero post-self-check denials |
| Pairing, kit and repair targets | Exit 0; 154 passed; zero post-self-check denials |
| Additional reviewer-created repair probes | Exit 0; 16 passed; zero post-self-check denials |
| Core/control/API/scoped/plugin/contract selection | Exit 0; 144 passed, 2 deselected; 16 intentional redirect refusals |

The review did **not** independently run the complete default suite. The worker
separately ran the exact `ed21d33` archive: **895 passed, 7 skipped, zero
deselected**, exit **0** in 145.50 s; strict targets **154 passed**, unchanged
probes **12 passed**, OpenAPI **0**. See the
[repair checkpoint](ears-84-relay-prerequisite-blocker.md) for guarded commands,
source provenance and earlier immutable logs. Exact-final worker raw logs remain
at `/home/delorenj/.hermes/profiles/earshot-pm/cache/scratch/ears84-relay-repairs-wJAWeday/`:
`full-suite-exact-ed21d33.log`, `guarded-exact-ed21d33.log`,
`independent-exact-ed21d33.log`, `openapi-exact-ed21d33.log` and matching `.exit`
files. Counts overlap and must not be added together.

Approval and source delivery do not establish live MinIO IAM, provider
revocation, production ingress/TLS, Android/player behavior, physical playback
or human hearing. The seven full-suite skips (six Docker provider cases, one
private-network hook) remain unverified. No release, phone install, restart,
credential/IAM/bucket mutation, paid call or public announcement is authorized
or performed. Parent owns Android/EARS-68 disposition and board completion.

## Reproduction and delivery receipt

Read the preserved report and hash-check its directory before reusing its
verdict. Compare the final integrated candidate and landed main against
`ed21d33` for `src/`, `tests/`, `scripts/`, `plugins/`, `tools/`, dependencies,
workflows, OpenAPI and `docs/verification/ears-84-evidence/full-suite-guard.py`;
all must be byte-identical. Added landing evidence must be documentation-only.

The final worker handoff records the actual main merge SHA, remote readback,
containment/equality exits, cleanup outcomes and any exceptions. A main merge is
ordinary source publication, not a deployment receipt.
