import { describe, expect, it } from "vitest";
import type { ActRequest, ApiResult } from "./api";
import { arrivalKey, hasSections, keepExpanded } from "./arrival-model";
import { createController } from "./controller";
import { createDraftStore } from "./draft";
import { deriveSheet } from "./sheet-model";
import { arrivalArrived, nextOpen } from "./sheet-open";
import { createStore } from "./store";
import { S } from "./strings.ko";
import { fakeTimers, makeState, memStorage } from "./test-fixtures";
import { splitTerms } from "./term-model";
import type { Arrival, CycleState } from "./types";

const ui = { disputing: false, confirmReveal: false };
const partial = { verdict: "partial" as const, good: "g", look: "l", terms: [] };
const correct = { verdict: "correct" as const, good: "g", look: null, terms: [] };
const arr = (over: Partial<Arrival> = {}): Arrival => ({
  summary: "ARP 표를 본 것",
  sections: [{ title: "무엇", body: "첫 줄\n둘째 줄" }],
  terms: ["ARP"],
  ...over,
});

describe("WB-26 도착지 설명", () => {
  it("WB-26 arrival이 있으면 시트 모델에 그대로 실린다", () => {
    const a = arr();
    const m = deriveSheet(makeState({ phase: "unit_explain", last_verdict: correct, arrival: a }), ui);
    expect(m.arrival).toBe(a);
    expect(deriveSheet(makeState({ phase: "unit_explain", last_verdict: correct }), ui).arrival).toBeNull();
  });

  it("WB-26 새 도착지 설명이 오면 시트를 펼친다", () => {
    const a = makeState({ seq: 1, phase: "unit_explain", last_verdict: correct });
    const b = makeState({ seq: 2, phase: "unit_explain", last_verdict: correct, arrival: arr() });
    expect(arrivalArrived(a, b)).toBe(true);
    expect(nextOpen(false, "arrival_arrived")).toBe(true);
  });

  it("WB-26 같은 도착지 설명이 다시 오거나 처음 불러온 상태면 펼치지 않는다", () => {
    const b = makeState({ arrival: arr() });
    expect(arrivalArrived(b, { ...b, busy: true })).toBe(false);
    expect(arrivalArrived(null, b)).toBe(false);
    expect(arrivalArrived(b, makeState())).toBe(false);
  });

  it("WB-26 내용이 다른 도착지 설명은 새것이다", () => {
    const a = makeState({ arrival: arr() });
    expect(arrivalArrived(a, makeState({ arrival: arr({ summary: "다른 요약" }) }))).toBe(true);
  });

  it("WB-26 새 도착지 설명은 접힌 채 시작하고 같은 것은 펼침을 지킨다", () => {
    const k1 = arrivalKey(arr());
    const k2 = arrivalKey(arr({ summary: "다른 요약" }));
    expect(keepExpanded(k1, k1, true)).toBe(true);
    expect(keepExpanded(k1, k2, true)).toBe(false);
    expect(arrivalKey(null)).toBe("");
  });

  it("WB-26 펼칠 구역이 없으면 자세히를 두지 않는다", () => {
    expect(hasSections(arr())).toBe(true);
    expect(hasSections(arr({ sections: [] }))).toBe(false);
  });

  it("WB-26 용어는 요약과 본문 어디서든 같은 방식으로 가른다", () => {
    const a = arr();
    expect(splitTerms(a.summary, a.terms)[0]).toEqual({ text: "ARP", term: true });
    expect(splitTerms("본문 ARP 줄", a.terms).filter((s) => s.term)).toHaveLength(1);
  });

  it("WB-26 맞음과 보류에 도착지 설명이 있어도 입력 칸은 숨긴다(WB-8b)", () => {
    for (const v of [correct, { ...correct, verdict: "hold" as const }]) {
      const m = deriveSheet(makeState({ phase: "unit_explain", last_verdict: v, arrival: arr() }), ui);
      expect(m.inputTitle).toBeNull();
      expect(m.primary?.kind).toBe("next");
    }
  });

  it("WB-26 정답 공개 뒤 도착지 설명이 있어도 입력 칸은 숨긴다", () => {
    const m = deriveSheet(makeState({ phase: "unit_run", hint_rung: 3, arrival: arr() }), ui);
    expect(m.inputTitle).toBeNull();
    expect(m.primary?.label).toBe(S.btnNext);
  });
});

describe("WB-27 다음 버튼과 도착지", () => {
  const base = { phase: "unit_explain" as const, last_verdict: partial };

  it("WB-27 부분이고 도착지 설명이 없으면 입력이 비었을 때 다음", () => {
    const m = deriveSheet(makeState(base), ui, "");
    expect(m.primary).toEqual({ kind: "next", label: S.btnNext, locked: false });
  });

  it("WB-27 기다리는 동안 버튼은 잠겨 대기 표시가 된다", () => {
    const m = deriveSheet(makeState({ ...base, busy: true }), ui, "");
    expect(m.primary?.locked).toBe(true);
  });

  it("WB-27 도착지 설명이 뜬 뒤 버튼은 다시 다음이다", () => {
    const m = deriveSheet(makeState({ ...base, arrival: arr() }), ui, "");
    expect(m.primary).toEqual({ kind: "next", label: S.btnNext, locked: false });
  });

  it("WB-27 다음을 누르면 next를 보낸다", async () => {
    const store = createStore();
    store.applyState(makeState({ ...base, seq: 5 }), 1);
    const timers = fakeTimers();
    const act = async (_id: string, _r: ActRequest): Promise<ApiResult<CycleState>> => ({
      ok: true,
      value: makeState({ ...base, seq: 6, arrival: arr() }),
      rev: 2,
    });
    const calls: ActRequest[] = [];
    const ctrl = createController({
      subject: "s1",
      api: { act: async (id, r) => (calls.push(r), act(id, r)) },
      store,
      drafts: createDraftStore(memStorage(), timers),
      timers,
      onAuthLost: () => {},
      onMessage: () => {},
    });
    await ctrl.pressPrimary("next");
    expect(calls).toEqual([{ seq: 5, action: "next" }]);
    expect(store.get().state?.arrival).not.toBeNull();
  });
});

describe("WB-27 도착지 뒤에는 다음만", () => {
  it("WB-27 부분 판정에 도착지 설명이 붙으면 입력 칸을 숨기고 다음만 남긴다", () => {
    const st = makeState({
      phase: "unit_explain",
      last_verdict: { verdict: "partial", good: "g", look: "l", terms: [] },
      arrival: { summary: "s", sections: [{ title: "t", body: "b" }], terms: [] },
    });
    const m = deriveSheet(st, { disputing: false, confirmReveal: false }, "쓰던 글");
    expect(m.primary?.kind).toBe("next");
    expect(m.inputTitle).toBeNull();
  });
});
