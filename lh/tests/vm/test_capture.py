"""capture 테스트 (VM-4..VM-7). 녹화 바이트 열을 여러 방식으로 나눠 먹여 같은 결과가 나오는지 본다."""
from __future__ import annotations

from lh.core.types import RunRecord
from lh.vm.capture import Capture, CaptureResult, unescape_command

from . import fixtures as fx
from .helpers import make_runs


def mk(**runs_over: int) -> Capture:
    def clock() -> str:
        return "2026-11-26T12:00:00+09:00"

    cap = Capture(make_runs(**runs_over), clock=clock)
    # 실제 셸처럼 첫 프롬프트 신호를 먼저 먹인다. 그 전의 실행은 셸 시작 줄이라 기록하지 않는다(VM-5a).
    cap.feed(PROMPT)
    return cap


PROMPT = b"\x1b]633;A\x07"


def test_VM_5a_lines_before_first_prompt_are_not_recorded():
    cap = Capture(make_runs())
    startup = b'\x1b]633;E;[ -d "$HOME/bin" ]\x07\x1b]633;C\x07\x1b]633;D;0\x07'
    assert cap.feed(startup).runs == ()
    r = cap.feed(PROMPT + b"\x1b]633;E;ls\x07\x1b]633;C\x07out\r\n\x1b]633;D;0\x07")
    assert [x.cmd for x in r.runs] == ["ls"]


def feed_chunks(cap: Capture, chunks: list[bytes]) -> tuple[str, list[RunRecord], bool]:
    screen, runs, warn = [], [], False
    for c in chunks:
        r = cap.feed(c)
        screen.append(r.screen)
        runs.extend(r.runs)
        warn = warn or r.no_integration
    return "".join(screen), runs, warn


def one(data: bytes, **runs_over: int) -> tuple[str, list[RunRecord]]:
    s, r, _ = feed_chunks(mk(**runs_over), [data])
    return s, r


def test_VM_5_plain_command_makes_record_and_screen_has_no_signals():
    screen, runs = one(fx.SIMPLE)
    assert len(runs) == 1
    r = runs[0]
    assert (r.cmd, r.output, r.exit, r.truncated) == ("echo hi", "hi", 0, False)
    assert r.ts == "2026-11-26T12:00:00+09:00"
    assert "\x1b]633" not in screen
    assert "hi\r\n" in screen and "learner@vm:~$ " in screen


def test_VM_5_pipe_and_failed_exit():
    _, runs = one(fx.PIPE)
    assert (runs[0].cmd, runs[0].output, runs[0].exit) == ("ls | wc -l", "3", 0)
    _, runs = one(fx.FAIL)
    assert runs[0].exit == 1
    assert runs[0].output == "cat: nofile: No such file or directory"


def test_VM_5_record_ids_are_sequential_and_injectable():
    cap = mk()
    _, runs, _ = feed_chunks(cap, [fx.SIMPLE, fx.PIPE])
    assert [r.id for r in runs] == ["r-0-1", "r-0-2"]
    cap.id_factory = lambda: "r-7-1"
    _, runs, _ = feed_chunks(cap, [fx.FAIL])
    assert runs[0].id == "r-7-1"


def test_VM_5_ansi_stripped_from_record_but_kept_on_screen():
    screen, runs = one(fx.COLORED)
    assert runs[0].output == "dir  file"
    assert "\x1b[01;34m" in screen


def test_VM_5_nul_removed():
    screen, runs = one(fx.WITH_NUL)
    assert runs[0].output == "ab"
    assert "\x00" not in screen


def test_VM_5_output_goes_through_core_truncate():
    lines = "".join(f"row {i}\r\n" for i in range(200)).encode()
    data = fx.sig("E", "seq") + fx.sig("C") + lines + fx.sig("D", "0")
    _, runs = one(data)
    out = runs[0].output.split("\n")
    assert runs[0].truncated is True
    assert out[0] == "row 0" and out[-1] == "row 199"
    assert any("줄 생략" in ln for ln in out)


def test_VM_5_every_split_point_gives_same_result_as_whole():
    for data in fx.ALL_INTEGRATED:
        whole_screen, whole_runs = one(data)
        for i in range(1, len(data)):
            s, r, _ = feed_chunks(mk(), [data[:i], data[i:]])
            assert s == whole_screen, (data, i)
            assert r == whole_runs, (data, i)


def test_VM_5_single_byte_chunks_match_whole():
    for data in fx.ALL_INTEGRATED:
        whole_screen, whole_runs = one(data)
        s, r, _ = feed_chunks(mk(), [bytes([b]) for b in data])
        assert (s, r) == (whole_screen, whole_runs)


def test_VM_5_split_inside_korean_character():
    data = fx.KOREAN
    pos = data.index("한".encode()) + 1  # 한 글자의 첫 바이트 뒤
    s, r, _ = feed_chunks(mk(), [data[:pos], data[pos:]])
    assert "�" not in s
    assert r[0].output == "한글 테스트" and r[0].cmd == "echo 한글 테스트"


def test_VM_5_split_inside_signal_keeps_screen_clean():
    data = fx.SIMPLE
    pos = data.index(b"633;C") + 2
    s1 = mk().feed(data[:pos])
    assert "\x1b" not in s1.screen
    s, r, _ = feed_chunks(mk(), [data[:pos], data[pos:]])
    assert "633" not in s and len(r) == 1


def test_VM_5_invalid_utf8_is_replaced_not_raised():
    data = fx.sig("E", "x") + fx.sig("C") + b"a\xffb\r\n" + fx.sig("D", "0")
    _, runs = one(data)
    assert runs[0].output == "a�b"


def test_VM_4_escaped_command_is_restored():
    _, runs = one(fx.ESCAPED)
    assert runs[0].cmd == 'echo "a;b" \\ \nx'
    assert runs[0].output == "a;b \\"


def test_VM_4_unescape_helper():
    assert unescape_command(r"a\x3bb\x5cc") == "a;b\\c"
    assert unescape_command("plain") == "plain"


def test_VM_4_unescaped_semicolon_still_takes_whole_rest_as_command():
    data = fx.sig("E", "echo a;b") + fx.sig("C") + b"x\r\n" + fx.sig("D", "0")
    _, runs = one(data)
    assert runs[0].cmd == "echo a;b"


def test_VM_4_st_terminator_is_accepted():
    data = b"\x1b]633;E;ls\x1b\\" + fx.sig("C") + b"f\r\n" + fx.sig("D", "0")
    s, runs = one(data)
    assert runs[0].cmd == "ls" and "633" not in s


def test_VM_5_unknown_exit_is_none():
    data = fx.sig("E", "x") + fx.sig("C") + b"o\r\n" + b"\x1b]633;D\x07"
    _, runs = one(data)
    assert runs[0].exit is None


def test_VM_5_lost_end_signal_closes_previous_run_without_exit():
    _, runs = one(fx.LOST_D)
    assert [(r.cmd, r.output, r.exit) for r in runs] == [("first", "one", None), ("second", "two", 0)]


def test_VM_5_run_without_command_signal_is_ignored():
    data = fx.sig("C") + b"orphan\r\n" + fx.sig("D", "0")
    _, runs = one(data)
    assert runs == []


def test_VM_5_unrelated_osc_passes_to_screen_and_stays_out_of_record():
    title = b"\x1b]0;my title\x07"
    data = fx.sig("E", "x") + fx.sig("C") + title + b"body\r\n" + fx.sig("D", "0")
    s, runs = one(data)
    assert title.decode() in s
    assert runs[0].output == "body"


def test_VM_5_carriage_return_overwrite_keeps_last_text():
    data = fx.sig("E", "dl") + fx.sig("C") + b"10%\r50%\r100%\r\ndone\r\n" + fx.sig("D", "0")
    _, runs = one(data)
    assert runs[0].output == "100%\ndone"


def test_VM_5_buffer_cap_keeps_only_rolling_tail():
    cfg = dict(buffer_chars=300, head_lines=5, tail_lines=3, max_chars=6000)
    body = "".join(f"line {i:04d}\r\n" for i in range(500)).encode()
    data = fx.sig("E", "big") + fx.sig("C") + body + fx.sig("D", "0")
    _, runs = one(data, **cfg)
    r = runs[0]
    assert r.truncated is True
    assert "line 0000" in r.output
    assert r.output.rstrip().endswith("line 0499")
    assert "line 0250" not in r.output
    assert len(r.output) < 600


def test_VM_5_buffer_cap_memory_stays_bounded():
    cap = mk(buffer_chars=1000, tail_lines=4)
    cap.feed(fx.sig("E", "big") + fx.sig("C"))
    for _ in range(50):
        cap.feed(b"x" * 5000 + b"\r\n")
    assert cap._len <= 1000
    assert len(cap._tail) <= 4
    r = cap.feed(fx.sig("D", "0")).runs[0]
    assert r.truncated is True


def test_VM_7_alt_screen_keeps_only_command_and_exit_code():
    screen, runs = one(fx.ALT)
    assert (runs[0].cmd, runs[0].output, runs[0].exit) == ("less notes.txt", "", 0)
    # 화면에는 전환 신호와 내용이 그대로 간다
    assert "\x1b[?1049h" in screen and "line one" in screen


def test_VM_7_alt_screen_split_inside_sequence():
    data = fx.ALT
    pos = data.index(b"?1049h") + 3
    s, r, _ = feed_chunks(mk(), [data[:pos], data[pos:]])
    assert r[0].output == ""
    assert "\x1b[?1049h" in s


def test_VM_7_output_before_alt_screen_is_dropped_too():
    data = (
        fx.sig("E", "pager") + fx.sig("C") + b"before\r\n"
        + fx.ESC + b"[?1049h" + b"inside" + fx.ESC + b"[?1049l" + fx.sig("D", "0")
    )
    _, runs = one(data)
    assert runs[0].output == ""


def test_VM_6_missing_signals_make_no_record_and_warn_once():
    cap = mk()
    cap.note_input("ls\r")
    r1 = cap.feed(b"\r\nfile\r\n$ ")
    assert r1.runs == () and r1.no_integration is True
    assert "file" in r1.screen
    cap.note_input("pwd\r")
    r2 = cap.feed(b"\r\n/home\r\n$ ")
    assert r2.no_integration is False


def test_VM_6_warning_again_after_signals_return():
    cap = mk()
    cap.note_input("sudo -s\r")
    assert cap.feed(b"\r\nroot# ").no_integration is True
    feed_chunks(cap, [fx.SIMPLE])
    cap.note_input("sudo -s\r")
    assert cap.feed(b"\r\nroot# ").no_integration is True


def test_VM_6_integrated_shell_never_warns():
    cap = mk()
    for data in (fx.SIMPLE, fx.PIPE):
        cap.note_input("cmd\r")
        _, _, warn = feed_chunks(cap, [data])
        assert warn is False


def test_VM_6_empty_enter_at_prompt_does_not_warn():
    cap = mk()
    feed_chunks(cap, [fx.PROMPT])
    cap.note_input("\r")
    r = cap.feed(b"\r\n" + fx.PROMPT)
    assert r.no_integration is False


def test_VM_6_typing_without_enter_does_not_warn():
    cap = mk()
    cap.note_input("l")
    assert cap.feed(b"l").no_integration is False


def test_VM_5_reset_drops_half_finished_run():
    cap = mk()
    cap.feed(fx.sig("E", "x") + fx.sig("C") + b"partial")
    cap.reset()
    r = cap.feed(fx.sig("D", "0"))
    assert r.runs == ()


def test_VM_5_result_type():
    assert isinstance(mk().feed(b""), CaptureResult)
