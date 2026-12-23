# EARS-147 final independent narrow review

**Verdict: PASS for the repaired, integrated source candidates. No confirmed actionable blocker.** I did not implement the candidates. This is independent source and private-fixture acceptance, not a deployment or live catalog/device acceptance. The host is the first installation; the same configured adapter applies to any independent map installation (`belsky-doctrine`). The original AC1 and AC3–AC7 assessments remain supported because the EARS-147 executable source reviewed there is unchanged, and the focused integrated checks below passed.

## Exact candidates and integration

| Repo | Reviewed HEAD | Fetched `origin/main` at final check | Result |
| --- | --- | --- | --- |
| Earshot host | `395a1ded3c96cadee687282e7b492dcd59bf00de` | `6587ec42941f487e4b9634c66b41e548a964ee96` | Main is an ancestor. Relative to the previously reviewed `df860fcfdc83c1eea90ac6dbc332bc05a4657364`, only `_bmad-output/implementation-artifacts/deferred-work.md` changed; host executable/map documentation bytes are unchanged. |
| Earshot relay | `180357caabc1c8861516780cb50b2b5b921305d1` | `d51d0cf811f654dcb4495665c01d95d250cdb9b7` | Main is an ancestor. Relative to previously reviewed `6fbc4823e79064762e42ce5f0b629561199cf63e`, EARS-147 map executable paths are unchanged. EARS-143 `store.py` and EARS-145 admission source are byte-identical to fetched main, preserving those integrated changes. |

Both worktrees were clean at final check. Fetches found no new main advancement requiring further integration. `git diff --check` on the relay delta passed. The original review copy in `docs/verification/ears-147-independent-review.md` matches the scratch original byte for byte and remains labeled BLOCKED as historical evidence; this report supplies the fresh verdict.

## AC2 correction and durable regression

The original blocker was that `docs/map-controls.md:28` instructed using `EARSHOT_RELAY_TOKEN` as `token_env`, while `src/earshot_maps/map_config.py:46-47` accepts only names beginning `EARSHOT_MAP_TOKEN_`. The repaired instruction explicitly places the same desired credential value in `EARSHOT_MAP_TOKEN_OWNER`, names that variable in the map principal, and states that `EARSHOT_RELAY_TOKEN` is rejected there. The prefix check remains unchanged. This resolves the documented startup failure without relaxing credential policy.

I ran the scratch fixture startup probe through the actual `python -m earshot_relay serve` entrypoint with a private Ed25519 public key, real temporary SQLite store, fixture credential, and dynamic loopback port. It exited 0: authenticated active revision 1 and history returned HTTP 200; anonymous history returned HTTP 403. Its child process terminated. This confirms the corrected path for an independent relay installation. It did not contact a live service.

The new `tests/notify/test_map_stdio_matrix.py` is selected by `pyproject.toml`'s `testpaths = ["tests"]` and was explicitly run here. It drives host and relay stdio MCP child processes against real private HTTP apps and stores, covering propose, selective approve, reject, undo, rule/default changes, active/history and exact reconcile. Its child `PYTHONPATH` resolves from the repository source tree. The host/relay × HTTP/HTTP MCP/CLI coverage in the original report remains unchanged; the focused map entrance and checkpoint tests also passed on this integrated candidate. The EARS-143 revision-store and EARS-145 admission boundary tests passed in the same run.

## Commands and results

`<scratch>` = `/home/delorenj/.hermes/profiles/earshot-pm/cache/scratch`; `<relay>` = `/home/delorenj/code/earshot-relay/.worktrees/ears-147-map-controls`; `<host>` = `/home/delorenj/code/earshot/.worktrees/ears-147-map-controls`. The interpreter was `/home/delorenj/code/earshot-relay/.venv/bin/python`.

| Command | CWD | Actual exit and observation |
| --- | --- | --- |
| `git fetch origin && git rev-parse HEAD origin/main && git status --short --branch && git merge-base --is-ancestor origin/main HEAD` | Each named candidate worktree, at final check | 0 in each; exact SHAs above, clean worktrees, both main refs ancestors. |
| `git diff --quiet df860fcfdc83c1eea90ac6dbc332bc05a4657364..HEAD -- host/earshot.py host/MAP-CONTROLS.md` | Host worktree | 0, unchanged. |
| `git diff --quiet 6fbc4823e79064762e42ce5f0b629561199cf63e..HEAD -- src/earshot_maps src/earshot_relay/api.py src/earshot_relay/cli.py src/earshot_relay/mcp_server.py`; `git diff --quiet origin/main..HEAD -- src/earshot_notify/store.py src/earshot_notify/admission.py src/earshot_notify/admission_commitment.py`; `git diff --check 6fbc4823e79064762e42ce5f0b629561199cf63e..HEAD` | Relay worktree | 0 for each; unchanged map source, integrated store/admission source equal to main, no whitespace errors. |
| `cmp -s docs/verification/ears-147-independent-review.md <scratch>/ears-147-independent-review.md` | Relay worktree | 0, identical historical report copy. |
| `TMPDIR=<scratch> PYTHONPATH=<relay>/src /home/delorenj/code/earshot-relay/.venv/bin/python <scratch>/ears-147-repair-relay-startup-probe.py` | Scratch | 0; real private relay startup and HTTP outcomes above. |
| `TMPDIR=<scratch> PYTHONPATH=<relay>/src EARSHOT_HOST_SOURCE=<host>/host/earshot.py /home/delorenj/code/earshot-relay/.venv/bin/python -m pytest -q --basetemp=<scratch>/ears-147-final-focused-pytest tests/notify/test_map_entrances.py tests/notify/test_map_service_checkpoint.py tests/notify/test_map_stdio_matrix.py tests/notify/test_revision_store.py tests/notify/test_admission_store.py tests/notify/test_admission_review_repairs.py` | Relay worktree | 0; **113 passed, 4 multiprocessing fork deprecation warnings**, no skips, in 50.27 seconds. |

I inspected the implementer's saved logs and handoff rather than rerunning unchanged full gates. The saved relay full-suite log ends **2,027 passed, 7 skipped, 10 warnings**; host core ends **259 run, 1 skipped**; host Hermes ends **21 passed**. The implementer reports exit 0 for those runs, the OpenAPI check, and latest wheel build/install/import; the OpenAPI log is empty and the built wheel and installed package paths exist in scratch. Those are implementer-executed results, not independent commands or independently observed shell exits in this review.

No notification delivery was enabled. Nonempty real catalog/device activation remains EARS-149. No app was deployed, and no board, source, credential, installation, push, merge or service was changed by this review. The parent can use this PASS to direct landing of these exact candidates; it does not assert a live deployment.
