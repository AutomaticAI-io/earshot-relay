# EARS-86 integration handback

Owner: earshot-pm. Source delivery route: ordinary reviewed delivery to the owning `AutomaticAI-io/earshot-relay` main branch. The live ticket was In Progress and triaged without holds/review labels or restrictions at initial and pre-review reads. Global `~/.agents/AGENTS.md` source-delivery approval applies to this relay work; no deployment is authorized or claimed.

## Acceptance decision

Both independent reviewers passed exact candidate `fe45a4ff2eed9b47c6fe37d5cae331fe9c4d32ad`, whose executable source is identical to tested code commit `08bc20562000a70561d2942fe92d139d839f699d`. Review reports accompany this record. Parent inspected the production diff and both verdicts, verified the evidence manifest, confirmed no source changes after review, and personally reran the entire unchanged EARS-84 probe through the strict fixture guard: **49 passed in 3.71s; exit 0; zero post-self-check boundary denials**.

1. All six endpoints validate the published request schema before dispatch/SQLite. Integer overflows and wrong types receive generic 403 without ERROR logging; direct connection sentinels, malformed raw requests, and schema-linked regressions prove this.
2. All three speaker-test routes read-check exact device/enrollment pairs before write transactions. Unknown and crossed identities cause no BEGIN IMMEDIATE; transaction-local signature/revocation/binding checks remain authoritative, including adversarial race checks.
3. The requested unchanged EARS-84 reviewer probe passes in full for implementer, both independent reviewers, and parent. Source/copy SHA-256 is `491d5daa0718bdbedc956718108c258b03177fc9de5716a508bc2032bee92870`.
4. The complete documented discovery-enabled suite passed for implementer and both reviewers: **1,383 passed, 7 built-in skips; zero deselections**. Skips are six opt-in Docker providers and one namespace-hook case, not verified passes. OpenAPI generation check and documented pairing verifier also passed.

Quality review disclosed an unexplained supplemental exit 139, not treated as passing. Unchanged split runs and combined rerun passed; no source/test changes hid the failure. Spec/security found a pre-existing non-blocking refusal cache-header discrepancy, reproduced on base and candidate. Recommendation: a separate narrow follow-up to add documented no-cache headers on pairing errors, not expansion of this accepted fix.

Consequential scope choice follows `belsky-doctrine` and pillar 3, Build LEGO, Not Statues: reuse the published schema for every pairing request rather than special-case one overflow. No new validation framework, credentials, provider writes, deployment or physical playback claims.

Integration worker must preserve reviewed source, commit only these review/handback documents, pull main with `git pull --no-rebase origin main`, merge the reviewed branch into clean main, push main, prove both source commits on origin/main, remove only this clean landed worktree/branch, and inspect owned status. If newer source collides, stop for review rather than resolve another owner's code. This record is pre-landing evidence; the remote commit and final Plane close receipt establish delivery separately.
