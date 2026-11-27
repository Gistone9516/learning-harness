import { describe, expect, it } from "vitest";
import {
  blockedForNoRun,
  deriveSheet,
  menuItems,
  runsView,
  type SheetUi,
} from "./sheet-model";
import { S } from "./strings.ko";
import { makeRun, makeState } from "./test-fixtures";
import type { CycleState, Verdict } from "./types";

const ui: SheetUi = { disputing: false, confirmReveal: false };
const v = (verdict: Verdict, good = "good", look: string | null = "look", terms: string[] = []) => ({ verdict, good, look, terms });

describe("WB-5.1 단계별 시트 표", () => {
  it("idle: fallback이 없으면 준비 중, 입력과 주 버튼 없음", () => {
    const m = deriveSheet(makeState({ phase: "idle" }), ui);
    expect(m.top).toEqual({ kind: "text", text: S.preparing });
    expect(m.inputTitle).toBeNull();
    expect(m.primary).toBeNull();
  });

  it("idle: fallback이 있으면 그 문구와 다시 시도 버튼", () => {
    const m = deriveSheet(makeState({ phase: "idle", fallback: "fb" }), ui);
    expect(m.top).toEqual({ kind: "text", text: "fb" });
    expect(m.primary).toMatchObject({ kind: "retry", label: S.btnRetryIdle });
  });

  it("warmup_predict: 예측 입력과 보내기", () => {
    const m = deriveSheet(makeState({ phase: "warmup_predict" }), ui);
    expect(m.top).toEqual({ kind: "text", text: S.predictPrompt });
    expect(m.inputTitle).toBe(S.titlePredict);
    expect(m.primary).toMatchObject({ kind: "send", label: S.btnSend });
    expect(m.showRunsSummary).toBe(false);
  });

  it("warmup_run: 비교 입력과 보내기", () => {
    const m = deriveSheet(makeState({ phase: "warmup_run" }), ui);
    expect(m.top).toEqual({ kind: "text", text: S.comparePrompt });
    expect(m.inputTitle).toBe(S.titleCompare);
    expect(m.primary).toMatchObject({ kind: "send" });
  });

  it("warmup_result: 판정과 지적, 입력 없음, 다음", () => {
    const m = deriveSheet(makeState({ phase: "warmup_result", last_verdict: v("partial") }), ui);
    expect(m.top).toMatchObject({ kind: "verdict", verdict: "partial", good: "good", look: "look" });
    expect(m.inputTitle).toBeNull();
    expect(m.primary).toMatchObject({ kind: "next", label: S.btnNext });
  });

  it.each(["unit_run", "combo_run"] as const)("%s: 설명 입력과 보내기, 맨 위 줄 없음", (phase) => {
    const m = deriveSheet(makeState({ phase }), ui);
    expect(m.top).toEqual({ kind: "none" });
    expect(m.inputTitle).toBe(S.titleExplain);
    expect(m.primary).toMatchObject({ kind: "send" });
    expect(m.showRunsSummary).toBe(true);
  });

  it.each(["unit_explain", "combo_explain"] as const)("%s: 판정과 다시 설명 입력", (phase) => {
    const m = deriveSheet(makeState({ phase, last_verdict: v("wrong") }), ui);
    expect(m.top).toMatchObject({ kind: "verdict", verdict: "wrong" });
    expect(m.inputTitle).toBe(S.titleReexplain);
  });

  it("why_answer: 판정 전에는 맨 위 줄 없음, 판정 뒤에는 판정 표시", () => {
    const before = deriveSheet(makeState({ phase: "why_answer" }), ui);
    expect(before.top).toEqual({ kind: "none" });
    expect(before.inputTitle).toBe(S.titleAnswer);
    expect(before.primary).toMatchObject({ kind: "send" });
    const after = deriveSheet(makeState({ phase: "why_answer", last_verdict: v("wrong") }), ui);
    expect(after.top).toMatchObject({ kind: "verdict", verdict: "wrong" });
  });

  it("final_run: notice가 있으면 그 이유, 주 버튼은 다 고쳤음, 입력 없음", () => {
    const m = deriveSheet(makeState({ phase: "final_run", notice: "check failed" }), ui);
    expect(m.top).toEqual({ kind: "text", text: "check failed" });
    expect(m.inputTitle).toBeNull();
    expect(m.primary).toMatchObject({ kind: "final", label: S.btnFinalDone });
    expect(deriveSheet(makeState({ phase: "final_run" }), ui).top).toEqual({ kind: "none" });
  });

  it("track_done: 트랙 완료, 버튼 없음", () => {
    const m = deriveSheet(makeState({ phase: "track_done" }), ui);
    expect(m.top).toEqual({ kind: "text", text: S.trackDone });
    expect(m.primary).toBeNull();
  });
});

describe("WB-8a 판정 단계의 주 버튼", () => {
  const phases = ["unit_explain", "combo_explain", "why_answer"] as const;

  it.each(phases)("%s: correct나 hold면 다음", (phase) => {
    expect(deriveSheet(makeState({ phase, last_verdict: v("correct") }), ui).primary?.kind).toBe("next");
    expect(deriveSheet(makeState({ phase, last_verdict: v("hold") }), ui).primary?.kind).toBe("next");
  });

  it.each(phases)("WB-8a %s: partial은 입력이 비면 다음, 글자가 있으면 보내기", (phase) => {
    const s = makeState({ phase, last_verdict: v("partial") });
    expect(deriveSheet(s, ui).primary).toMatchObject({ kind: "next", label: S.btnNext });
    expect(deriveSheet(s, ui, "").primary?.kind).toBe("next");
    expect(deriveSheet(s, ui, "   ").primary?.kind).toBe("next");
    expect(deriveSheet(s, ui, "다시 설명").primary).toMatchObject({ kind: "send", label: S.btnSend });
  });

  it.each(phases)("WB-8a %s: wrong이면 입력과 상관없이 보내기", (phase) => {
    expect(deriveSheet(makeState({ phase, last_verdict: v("wrong") }), ui).primary?.kind).toBe("send");
    expect(deriveSheet(makeState({ phase, last_verdict: v("wrong") }), ui, "x").primary?.kind).toBe("send");
  });

  it.each(phases)("%s: hint_rung이 3이면 wrong이어도 다음", (phase) => {
    expect(deriveSheet(makeState({ phase, last_verdict: v("wrong"), hint_rung: 3 }), ui).primary?.kind).toBe("next");
  });

  it.each(["unit_run", "combo_run", "warmup_run"] as const)("%s: 실행 단계에서도 hint_rung이 3이면 다음", (phase) => {
    expect(deriveSheet(makeState({ phase, hint_rung: 3 }), ui).primary?.kind).toBe("next");
    expect(deriveSheet(makeState({ phase, hint_rung: 2 }), ui).primary?.kind).toBe("send");
  });
});

describe("WB-8 이의 모드와 더보기 메뉴", () => {
  const judged = (over: Partial<CycleState> = {}) =>
    makeState({ phase: "unit_explain", last_verdict: v("wrong"), ...over });

  it("WB-8 이의를 고르면 입력 제목이 이의, 주 버튼이 이의 보내기가 된다", () => {
    const m = deriveSheet(judged(), { disputing: true, confirmReveal: false });
    expect(m.inputTitle).toBe(S.titleDispute);
    expect(m.primary).toMatchObject({ kind: "dispute", label: S.btnDispute });
    expect(m.disputing).toBe(true);
  });

  it("WB-8 취소하면 원래대로 돌아간다", () => {
    const m = deriveSheet(judged(), ui);
    expect(m.inputTitle).toBe(S.titleReexplain);
    expect(m.primary?.kind).toBe("send");
  });

  it("WB-8 이의가 허용되지 않는 상태에서는 이의 모드가 적용되지 않는다", () => {
    const m = deriveSheet(judged({ disputed: true }), { disputing: true, confirmReveal: false });
    expect(m.disputing).toBe(false);
    expect(m.inputTitle).toBe(S.titleReexplain);
  });

  it("WB-8 메뉴: 실행 단계에서는 힌트와 VM 되돌리기만", () => {
    const ids = menuItems(makeState({ phase: "unit_run" })).map((i) => i.id);
    expect(ids).toEqual(["hint", "switch_mode", "reset_vm"]);
  });

  it("WB-8 메뉴: 판정이 있고 이의를 안 썼으면 이의 항목이 있다", () => {
    expect(menuItems(judged()).map((i) => i.id)).toEqual(["hint", "dispute", "switch_mode", "reset_vm"]);
  });

  it("WB-8 메뉴: 이의를 이미 썼으면 이의 항목이 없다", () => {
    expect(menuItems(judged({ disputed: true })).map((i) => i.id)).toEqual(["hint", "switch_mode", "reset_vm"]);
  });

  it("WB-8 메뉴: hint_rung이 3이면 힌트 항목이 없다", () => {
    // CO-4a 정답 공개 뒤에는 이의도 없다
    expect(menuItems(judged({ hint_rung: 3 })).map((i) => i.id)).toEqual(["switch_mode", "reset_vm"]);
  });

  it("WB-8 메뉴: 판정이 없으면 이의 항목이 없다", () => {
    expect(menuItems(makeState({ phase: "why_answer" })).map((i) => i.id)).toEqual(["hint", "switch_mode", "reset_vm"]);
  });

  it.each(["idle", "warmup_predict", "final_run", "track_done"] as const)(
    "WB-8 메뉴: %s에서는 VM 되돌리기만",
    (phase) => {
      expect(menuItems(makeState({ phase })).map((i) => i.id)).toEqual(["switch_mode", "reset_vm"]);
    },
  );

  it("WB-8 메뉴: 힌트 사다리 세 번째는 정답 보기로 표시된다", () => {
    expect(menuItems(makeState({ hint_rung: 1 }))[0].label).toBe(S.menuHint);
    expect(menuItems(makeState({ hint_rung: 2 }))[0].label).toBe(S.menuReveal);
  });
});

describe("WB-9 WB-10 WB-11 표시", () => {
  it("WB-9 판정이 hold면 보류 안내를 함께 보인다", () => {
    const m = deriveSheet(makeState({ phase: "unit_explain", last_verdict: v("hold") }), ui);
    expect(m.top).toMatchObject({ kind: "verdict", label: S.verdictLabel.hold, holdNote: S.holdNote });
  });

  it("WB-9 판정은 좋았던 점, 더 볼 곳, 용어로 나뉘어 담긴다. 더 볼 곳이 null이면 그대로 null", () => {
    const a = deriveSheet(makeState({ phase: "unit_explain", last_verdict: v("partial", "g", "l", ["t"]) }), ui);
    expect(a.top).toMatchObject({ good: "g", look: "l", terms: ["t"] });
    const b = deriveSheet(makeState({ phase: "unit_explain", last_verdict: v("correct", "g", null) }), ui);
    expect(b.top).toMatchObject({ good: "g", look: null });
  });

  it("WB-23 힌트의 용어 목록이 모델에 실린다", () => {
    const m = deriveSheet(makeState({ hint_text: "see ip", hint_terms: ["ip"] }), ui);
    expect(m.hintTerms).toEqual(["ip"]);
  });

  it("WB-9 판정 한 단어는 맞음, 부분, 틀림, 보류", () => {
    expect(S.verdictLabel).toEqual({ correct: "맞음", partial: "부분", wrong: "틀림", hold: "보류" });
    const m = deriveSheet(makeState({ phase: "unit_explain", last_verdict: v("correct") }), ui);
    expect(m.top).toMatchObject({ label: "맞음", holdNote: null });
  });

  it("WB-10 정답 공개 확인은 hint_rung이 2일 때만 시트 안에 보인다", () => {
    const on: SheetUi = { disputing: false, confirmReveal: true };
    expect(deriveSheet(makeState({ hint_rung: 2 }), on).confirmReveal).toBe(true);
    expect(deriveSheet(makeState({ hint_rung: 1 }), on).confirmReveal).toBe(false);
    expect(deriveSheet(makeState({ hint_rung: 2 }), ui).confirmReveal).toBe(false);
  });

  it("WB-11 워밍업 결과에 예측과 마지막 실행 출력 첫 3줄", () => {
    const m = deriveSheet(
      makeState({
        phase: "warmup_result",
        prediction: "my guess",
        last_verdict: v("correct"),
        runs: [makeRun("r1", "old"), makeRun("r2", "l1\nl2\nl3\nl4\nl5")],
      }),
      ui,
    );
    expect(m.comparison).toEqual({ prediction: "my guess", resultLines: ["l1", "l2", "l3"] });
  });

  it("힌트 칸 문장은 있을 때만 보인다", () => {
    expect(deriveSheet(makeState({ hint_text: "hint" }), ui).hintText).toBe("hint");
    expect(deriveSheet(makeState({ hint_text: null }), ui).hintText).toBeNull();
  });
});

describe("WB-12 실행 기록", () => {
  it("WB-12 실행 기록 n개 글자의 개수는 state.runs와 같다", () => {
    const m = deriveSheet(makeState({ runs: [makeRun("a"), makeRun("b")] }), ui);
    expect(m.runsCount).toBe(2);
    expect(m.showRunsSummary).toBe(true);
  });

  it("WB-12 펼친 기록은 명령 한 줄과 출력 앞 5줄, 더 긴 출력은 더 보기", () => {
    const long = Array.from({ length: 8 }, (_, i) => `line${i}`).join("\n");
    const [view] = runsView([makeRun("a", long, "ls")], new Set());
    expect(view.cmd).toBe("ls");
    expect(view.lines).toHaveLength(5);
    expect(view.hasMore).toBe(true);
    const [open] = runsView([makeRun("a", long)], new Set(["a"]));
    expect(open.lines).toHaveLength(8);
  });

  it("WB-12 5줄 이하 출력에는 더 보기가 없다", () => {
    const [view] = runsView([makeRun("a", "x\ny")], new Set());
    expect(view.hasMore).toBe(false);
  });

  it("WB-12 최근 기록이 위에 온다", () => {
    expect(runsView([makeRun("a"), makeRun("b")], new Set()).map((r) => r.id)).toEqual(["b", "a"]);
  });

  it.each(["warmup_run", "unit_run", "combo_run"] as const)(
    "WB-12 %s에서 기록이 0개인 보내기는 서버로 가지 않는다",
    (phase) => {
      expect(blockedForNoRun(makeState({ phase, runs: [] }), "submit")).toBe(true);
      expect(blockedForNoRun(makeState({ phase, runs: [makeRun("a")] }), "submit")).toBe(false);
      expect(blockedForNoRun(makeState({ phase, runs: [] }), "hint")).toBe(false);
    },
  );

  it("WB-12 실행 단계가 아니면 기록이 없어도 막지 않는다", () => {
    expect(blockedForNoRun(makeState({ phase: "unit_explain", runs: [] }), "submit")).toBe(false);
  });
});

describe("WB-13 WB-14 대기와 실패", () => {
  it("WB-13 busy면 주 버튼이 잠기고 입력 칸은 그대로 보인다", () => {
    const m = deriveSheet(makeState({ busy: true }), ui);
    expect(m.primary?.locked).toBe(true);
    expect(m.inputTitle).toBe(S.titleExplain);
  });

  it("WB-14 fallback이 있으면 맨 위 줄에 그 문구, 주 버튼은 다시 보내기", () => {
    const m = deriveSheet(makeState({ phase: "unit_explain", last_verdict: v("wrong"), fallback: "fb" }), ui);
    expect(m.top).toEqual({ kind: "text", text: "fb" });
    expect(m.primary).toMatchObject({ kind: "retry", label: S.btnResend });
    expect(m.inputTitle).toBe(S.titleReexplain);
  });

  it("WB-14 이의 입력 중 fallback이 와도 주 버튼은 다시 보내기다", () => {
    const m = deriveSheet(
      makeState({ phase: "unit_explain", last_verdict: v("wrong"), fallback: "fb" }),
      { disputing: true, confirmReveal: false },
    );
    expect(m.primary?.kind).toBe("retry");
    expect(m.inputTitle).toBe(S.titleDispute);
  });
});

describe("WB-8b 다음만 남으면 입력 칸을 숨김", () => {
  it.each(["correct", "hold"] as const)("WB-8b 판정이 %s이면 입력 칸이 없다", (verdict) => {
    const m = deriveSheet(makeState({ phase: "unit_explain", last_verdict: v(verdict) }), ui);
    expect(m.primary?.kind).toBe("next");
    expect(m.inputTitle).toBeNull();
    expect(m.showRunsSummary).toBe(false);
  });

  it("WB-8b 부분 판정이면 주 버튼이 다음이어도 입력 칸이 남는다", () => {
    const m = deriveSheet(makeState({ phase: "unit_explain", last_verdict: v("partial") }), ui, "");
    expect(m.primary?.kind).toBe("next");
    expect(m.inputTitle).not.toBeNull();
    expect(m.showRunsSummary).toBe(true);
  });

  it("WB-8b 부분 판정이어도 정답 공개 뒤에는 입력 칸을 숨긴다", () => {
    const m = deriveSheet(makeState({ phase: "unit_explain", last_verdict: v("partial"), hint_rung: 3 }), ui);
    expect(m.inputTitle).toBeNull();
  });

  it("WB-8b 이의 모드에서는 다시 나타난다", () => {
    const m = deriveSheet(makeState({ phase: "unit_explain", last_verdict: v("correct") }), { ...ui, disputing: true });
    expect(m.inputTitle).not.toBeNull();
  });
});
