# EARS-145 independent review record

## Initial review: BLOCK / FAIL

Independent Hermes reviewer, 2026-12-23; reviewed
`7726bea0a64f5af81c1f27e5cb921f70ad2d97ec` against
`089deb088f89b64d4768f6a1f55561444b57070c`.

Three independently reproduced blockers:

1. Inflight cancellation could record `cancelled` although a claimed fixture
   effect subsequently occurred (AC 6).
2. The five-second deadline was sampled before the admission commit; a 5.3-second
   pre-witness pause allowed immediate closure after durability (AC 3/5).
3. A parser-valid extension nested about 500 levels raised `RecursionError` in
   canonicalization instead of admitting or returning a content-free error
   (AC 1/2/10).

The reviewer reported full suite 1986 passed, 7 skipped, 10 warnings; focused
admission suite 31 passed; OpenAPI check passed. These passing checks did not
negate the BLOCK. Process-death fixtures did not establish hardware power-loss
behavior, and no live source, external effect or hearing was tested.

## Independent re-review: PASS

Independent Hermes reviewer, 2026-12-23; reviewed repaired exact source candidate
`4ff15d9522e65ff12a26b5bb0aacc4dcb2363187`, direct child of the blocked
candidate, against unchanged target
`089deb088f89b64d4768f6a1f55561444b57070c`. Verdict **PASS** for source-only
admission criteria and documented trust boundaries; no actionable blockers found.

1. Inflight cancellation records `unknown`; independent barrier fixture observed
   the local effect still occur and confirmed `unknown` after late finish and
   restart. No external-effect fence is claimed.
2. First durable admission pins the revision and remains unarmed until a second
   serialized transaction samples the clock. The independent competing-admission
   probe confirmed unarmed refusal, same pinned revision and stable deadline.
   The conservative window may be extended and relies on the documented trusted
   clock. The old early-closure probe exited 1 because its previous expectation
   was deliberately inverted; the adapted probe passed.
3. Iterative serialization admitted independent depth sweep values 490–900 and
   preserved equivalent numeric retry; invalid/oversize and content-free failure
   cases are covered.

Independent checks: `uv run --extra discovery pytest -q tests/notify` returned
220 passed, four fork warnings, exit 0; `uv run python scripts/gen_openapi.py
--check` exit 0. Four independent fixture probes (fence, adapted timing, depth,
extra replay) exited 0. The reviewer did not independently rerun the full gate;
author reported 1998 passed, 7 skipped, 10 warnings. Synthetic fixture results
are not production-source, policy, live delivery, physical power-loss or hearing
proof. Coordinated DB+witness rollback remains undetectable within the documented
trust boundary. See `ears-145.md` for author checks and AC mapping.
