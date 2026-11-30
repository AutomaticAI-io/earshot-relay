"""Run all fixture-safe relay tests through the existing strict network/process guard.

Use the clean environment and --basetemp required by test_agent_kit_guarded.py.
Subprocess/media/Docker and closed/non-owned-port cases below are deliberately
NOT RUN, never treated as passing. Selection is by test, not source substring,
so safe MCP, example and TTS cases are still exercised.
"""
from __future__ import annotations

import runpy
import sys
from pathlib import Path

NOT_RUN = (
    "tests/test_providers.py",
    "tests/test_scoped_admin.py",
    "tests/test_hermes_hook.py",
    "tests/test_cli.py::test_unreachable_relay_exits_1",
    "tests/test_mcp.py::test_stdio_smoke",
    "tests/test_examples.py::test_hook_notification_says_needs_attention",
    "tests/test_examples.py::test_hook_notification_types_that_need_you",
    "tests/test_examples.py::test_hook_notification_types_that_do_not_need_you_stay_silent",
    "tests/test_examples.py::test_hook_stop_speaks_a_short_gist",
    "tests/test_examples.py::test_hook_stop_defaults_off",
    "tests/test_examples.py::test_hook_stop_falls_back_to_the_transcript",
    "tests/test_examples.py::test_hook_skips_when_stop_hook_active",
    "tests/test_examples.py::test_hook_always_exits_zero",
    "tests/test_examples.py::test_codex_notify",
    "tests/test_examples.py::test_curl_script",
    "tests/test_scoped_adapters.py::test_documented_admin_fd_and_exclusive_output",
    "tests/test_scoped_adapters.py::test_stdio_owner_legacy_relay_capabilities",
    "tests/test_scoped_adapters.py::test_stdio_scoped_capability_and_identity",
    "tests/test_scoped_service.py::test_real_base_crash_gap",
    "tests/test_tts.py::test_server_speech_request_shape_and_leadin",
    "tests/test_tts.py::test_ffmpeg_failure_is_tts_failed",
    "tests/test_tts.py::test_tts_unreachable",
    "tests/test_elevenlabs.py::test_leadin_path_still_produces_ogg_opus",
    "tests/test_gemini.py::test_gemini_pcm_request_and_decoded_audio",
    "tests/test_gemini.py::test_each_adapter_has_at_least_700_ms_decoded_leadin",
)


def main():
    guard = Path(__file__).resolve().with_name("test_agent_kit_guarded.py")
    sys.argv = [str(guard), *sys.argv[1:], "tests", *(f"--deselect={case}" for case in NOT_RUN)]
    print("SAFE SUITE: operational cases explicitly deselected (not run); strict guard unchanged", flush=True)
    return runpy.run_path(str(guard))["main"]()


if __name__ == "__main__":
    raise SystemExit(main())
