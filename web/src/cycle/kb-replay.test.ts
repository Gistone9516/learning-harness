import { describe, expect, it } from "vitest";
import { isKeyboardUp, nextBaseline } from "./keyboard";
import { dropReplayReport, isTerminalReport, REPLAY_GUARD_MS } from "./term-report";

describe("WB-3a 키보드 판정 기준 높이", () => {
  it("초점이 없으면 지금 높이, 초점이 있으면 줄이지 않는다", () => {
    expect(nextBaseline({ prev: 839, prevWidth: 412, innerHeight: 700, width: 412, focused: false })).toBe(700);
    expect(nextBaseline({ prev: 839, prevWidth: 412, innerHeight: 480, width: 412, focused: true })).toBe(839);
  });

  it("화면을 돌려 폭이 바뀌면 새로 잡는다", () => {
    expect(nextBaseline({ prev: 839, prevWidth: 412, innerHeight: 380, width: 839, focused: true })).toBe(380);
  });

  it("innerHeight까지 줄이는 브라우저에서도 키보드를 알아챈다", () => {
    const base = nextBaseline({ prev: 839, prevWidth: 412, innerHeight: 480, width: 412, focused: true });
    expect(isKeyboardUp({ focused: true, viewportHeight: 480, windowHeight: base })).toBe(true);
    // 예전처럼 지금 innerHeight와 비교하면 놓친다
    expect(isKeyboardUp({ focused: true, viewportHeight: 480, windowHeight: 480 })).toBe(false);
  });
});

describe("WB-17a 다시 보낸 출력의 자동 응답", () => {
  const replies = [
    "\x1b[2;1R",
    "\x1b[>0;276;0c",
    "\x1b]10;rgb:2d2d/3333/3b3b\x1b\\",
    "\x1b]11;rgb:fbfb/fbfb/fcfc\x07",
    "\x1b[?12;2$y",
    "\x1b[?1;2c",
  ];

  it("터미널 자동 응답은 하나씩이든 이어 붙었든 알아본다", () => {
    for (const r of replies) expect(isTerminalReport(r)).toBe(true);
    expect(isTerminalReport(replies.join(""))).toBe(true);
  });

  it("학습자가 친 글자와 화살표, 엔터는 자동 응답이 아니다", () => {
    for (const d of ["ls -l\r", "a", "\r", "\x1b[A", "\x1b[D", "\x03", "\t"]) expect(isTerminalReport(d)).toBe(false);
  });

  it("다시 붙은 직후에만 버리고, 그 뒤 실제 프로그램의 질문에는 답한다", () => {
    expect(dropReplayReport(replies[1], 1000, 0)).toBe(true);
    expect(dropReplayReport(replies[1], REPLAY_GUARD_MS + 1, 0)).toBe(false);
    expect(dropReplayReport(replies[1], 1000, null)).toBe(false);
    expect(dropReplayReport("ls\r", 10, 0)).toBe(false);
  });
});
