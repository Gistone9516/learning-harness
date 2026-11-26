"""AI 호출 (SV-12, SV-9c, SV-14)과 가짜 AI 픽스처 (server.md 10절)."""
from __future__ import annotations

import json
import sys
import textwrap
import time
from pathlib import Path


from lh.server.ai import AiReply, ClaudeCli, build_args, parse_cli_output
from lh.server.fake import ScriptedAi

from .harness import run

STUB = textwrap.dedent(
    """
    import json, sys, time
    from pathlib import Path
    prompt = sys.stdin.buffer.read().decode("utf-8")
    if "SLEEP" in prompt:
        time.sleep(2.0)
        Path(sys.argv[0]).with_name("survived").write_text("yes")
    if "FAIL" in prompt:
        sys.stderr.write("boom")
        sys.exit(3)
    out = {"type": "result", "subtype": "success", "is_error": False,
           "result": json.dumps({"argv": sys.argv[1:], "stdin": prompt}),
           "usage": {"input_tokens": 5, "cache_read_input_tokens": 4000, "cache_creation_input_tokens": 12}}
    print(json.dumps(out))
    """
)


def _stub(tmp_path: Path) -> ClaudeCli:
    p = tmp_path / "stub.py"
    p.write_text(STUB, encoding="utf-8")
    return ClaudeCli(exe=[sys.executable, str(p)])


def test_sv12_args_have_no_resume_and_use_json_output_and_no_tools() -> None:
    args = build_args("sonnet", "low", sources="project,local")
    assert "--resume" not in args and "--session-id" not in args  # 세션을 재개하지 않는다
    assert args[args.index("--output-format") + 1] == "json"
    assert args[args.index("--tools") + 1] == ""
    assert args[args.index("--model") + 1] == "sonnet" and args[args.index("--effort") + 1] == "low"
    assert args[args.index("--setting-sources") + 1] == "project,local"
    assert "--system-prompt" in args and "-p" in args


def test_sv9c_no_streaming_flags() -> None:
    args = build_args("m", "e")
    assert "stream-json" not in args and "--include-partial-messages" not in args and "--verbose" not in args


def test_sv12_args_omit_empty_model_and_all_sources() -> None:
    args = build_args("", "", sources="all")
    assert "--model" not in args and "--effort" not in args and "--setting-sources" not in args


def test_sv14_parse_result_and_usage() -> None:
    out = json.dumps(
        {"type": "result", "is_error": False, "result": "hi",
         "usage": {"cache_read_input_tokens": 50000, "cache_creation_input_tokens": 7}}
    )
    assert parse_cli_output(out) == AiReply(True, "hi", "", 50000, 7)
    listed = json.dumps([{"type": "system"}, {"type": "result", "result": "x"}])
    assert parse_cli_output(listed).text == "x" and parse_cli_output(listed).cache_read == 0


def test_sv12_parse_failures() -> None:
    assert not parse_cli_output("not json").ok
    assert not parse_cli_output(json.dumps({"type": "result", "is_error": True, "result": "bad model"})).ok
    assert "bad model" in parse_cli_output(json.dumps({"type": "result", "is_error": True, "result": "bad model"})).error
    assert not parse_cli_output(json.dumps({"type": "result", "result": ""})).ok


def test_sv12_call_pipes_prompt_on_stdin_and_reads_usage(tmp_path: Path) -> None:
    async def body() -> None:
        r = await _stub(tmp_path).call("unit", "한글 prompt", model="sonnet", effort="low", timeout_s=20)
        assert r.ok and (r.cache_read, r.cache_write) == (4000, 12)
        got = json.loads(r.text)
        assert got["stdin"] == "한글 prompt" and "--resume" not in got["argv"]
        assert got["argv"][got["argv"].index("--model") + 1] == "sonnet"

    run(body())


def test_sv12_nonzero_exit_is_a_failed_reply(tmp_path: Path) -> None:
    async def body() -> None:
        r = await _stub(tmp_path).call("unit", "FAIL", model="m", effort="e", timeout_s=20)
        assert not r.ok and "exit 3" in r.error and "boom" in r.error

    run(body())


def test_sv12_timeout_kills_process_and_counts_as_failure(tmp_path: Path) -> None:
    async def body() -> None:
        t0 = time.monotonic()
        r = await _stub(tmp_path).call("unit", "SLEEP", model="m", effort="e", timeout_s=0.5)
        assert not r.ok and "timeout" in r.error and time.monotonic() - t0 < 1.9
        import asyncio

        await asyncio.sleep(2.6)
        assert not (tmp_path / "survived").exists()  # 죽은 프로세스는 끝까지 돌지 못한다

    run(body())


def test_sv12_missing_executable_is_a_failed_reply() -> None:
    async def body() -> None:
        r = await ClaudeCli(exe=["definitely-not-a-real-command-xyz"]).call(
            "unit", "p", model="m", effort="e", timeout_s=5
        )
        assert not r.ok

    run(body())


def test_scripted_ai_from_fixture_dir_returns_responses_in_order(tmp_path: Path) -> None:
    (tmp_path / "unit.txt").write_text('first\n\nsecond\n!error\n', encoding="utf-8")

    async def body() -> None:
        ai = ScriptedAi.from_dir(tmp_path)
        kw = {"model": "m", "effort": "e", "timeout_s": 1.0}
        got = [await ai.call("unit", "p", **kw) for _ in range(4)]
        assert [g.text for g in got[:2]] == ["first", "second"]
        assert not got[2].ok and not got[3].ok  # 다 쓰면 마지막 줄을 되풀이한다
        assert not (await ai.call("verdict", "p", **kw)).ok  # 픽스처가 없는 역할
        assert ai.count("unit") == 4

    run(body())


def test_fake_mode_deps_use_fixtures_and_fake_vm(tmp_path: Path) -> None:
    from lh.server.app import default_deps
    from lh.server.settings import Settings

    s = Settings(subjects=(tmp_path,), token="t", ai_fake=tmp_path, vm_fake=True)
    deps = default_deps(s)
    assert isinstance(deps.ai, ScriptedAi)
    cfg_vm = {"vmx": "x", "host": "h"}
    from lh.core.defaults import load_config

    cfg = load_config({"areas": [{"id": "a", "label": "A"}], "vm": cfg_vm})
    vm = deps.vm_factory(cfg, tmp_path)
    assert vm is not None and type(vm.connection._t).__name__ == "FakeVmTransport"
    assert deps.vm_factory(load_config({"areas": [{"id": "a", "label": "A"}]}), tmp_path) is None
