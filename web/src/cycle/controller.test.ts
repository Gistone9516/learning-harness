import { describe, expect, it, vi } from "vitest";
import type { ActRequest, ApiResult } from "./api";
import { BUSY_RETRY_MS, createController } from "./controller";
import { createDraftStore } from "./draft";
import { createStore } from "./store";
import { S } from "./strings.ko";
import { fakeTimers, makeRun, makeState, memStorage } from "./test-fixtures";
import type { CycleState } from "./types";

type ActFn = (id: string, req: ActRequest) => Promise<ApiResult<CycleState>>;

function setup(initial: CycleState, act: ActFn, storage = memStorage()) {
  const store = createStore();
  store.applyState(initial, 1);
  const timers = fakeTimers();
  const drafts = createDraftStore(storage, timers);
  const messages: string[] = [];
  const onAuthLost = vi.fn();
  const api = { act: vi.fn(act) };
  const ctrl = createController({
    subject: "s1",
    api,
    store,
    drafts,
    timers,
    onAuthLost,
    onMessage: (t) => messages.push(t),
  });
  return { store, timers, drafts, messages, onAuthLost, api, ctrl, storage };
}

const ok = (s: CycleState, rev: number): ApiResult<CycleState> => ({ ok: true, value: s, rev });
const fail = (error: string, extra: object = {}): ApiResult<CycleState> =>
  ({ ok: false, error, detail: "d", ...extra }) as ApiResult<CycleState>;

describe("WB-12 실행 기록 없는 보내기", () => {
  it("WB-12 기록이 0개면 서버로 보내지 않고 먼저 터미널에서 실행 한 줄을 띄운다", async () => {
    const t = setup(makeState({ phase: "unit_run", runs: [] }), async () => ok(makeState(), 2));
    t.ctrl.setInput("main", "my explanation");
    await t.ctrl.pressPrimary("send");
    expect(t.api.act).not.toHaveBeenCalled();
    expect(t.messages).toEqual([S.needRun]);
  });

  it("WB-12 기록이 있으면 seq와 본문을 보낸다", async () => {
    const t = setup(
      makeState({ phase: "unit_run", seq: 7, runs: [makeRun("r1")] }),
      async () => ok(makeState({ seq: 8, phase: "unit_explain" }), 2),
    );
    t.ctrl.setInput("main", "my explanation");
    await t.ctrl.pressPrimary("send");
    expect(t.api.act).toHaveBeenCalledWith("s1", { seq: 7, action: "submit", text: "my explanation" });
  });
});

describe("WB-14 마지막 행동 다시 보내기", () => {
  it("WB-14 fallback 뒤 다시 보내기는 기억한 action과 text를 그대로 보내고 입력은 그대로다", async () => {
    const base = makeState({ phase: "unit_run", seq: 4, runs: [makeRun("r1")] });
    const responses = [ok({ ...base, fallback: "fb" }, 2), ok(makeState({ seq: 5, phase: "unit_explain" }), 3)];
    const t = setup(base, async () => responses.shift() as ApiResult<CycleState>);
    t.ctrl.setInput("main", "draft text");
    await t.ctrl.pressPrimary("send");
    expect(t.ctrl.getInput("main")).toBe("draft text");
    expect(t.store.get().state?.fallback).toBe("fb");

    // 입력을 고쳐도 다시 보내기는 기억한 본문을 보낸다
    t.ctrl.setInput("main", "edited later");
    await t.ctrl.pressPrimary("retry");
    expect(t.api.act).toHaveBeenLastCalledWith("s1", { seq: 4, action: "submit", text: "draft text" });
  });

  it("WB-14 idle의 다시 시도는 기억이 없으면 next를 보낸다", async () => {
    const t = setup(makeState({ phase: "idle", fallback: "fb" }), async () => ok(makeState({ phase: "idle" }), 2));
    await t.ctrl.pressPrimary("retry");
    expect(t.api.act).toHaveBeenCalledWith("s1", { seq: 1, action: "next" });
  });

  it("WB-14 VM 되돌리기는 다시 보내기의 기억을 가로채지 않는다", async () => {
    let rev = 1;
    const t = setup(makeState({ phase: "unit_run", runs: [makeRun("r")] }), async (_i, r) =>
      ok(makeState({ phase: "unit_run", runs: [makeRun("r")], fallback: r.action === "submit" ? "fb" : null }), ++rev),
    );
    t.ctrl.setInput("main", "x");
    await t.ctrl.pressPrimary("send");
    await t.ctrl.resetVm();
    expect(t.store.get().lastAction).toEqual({ action: "submit", text: "x" });
  });

  it("WB-14 기본 문구로 끝난 응답에서는 입력을 지우지 않는다", async () => {
    const base = makeState({ phase: "unit_run", seq: 4, runs: [makeRun("r1")] });
    const t = setup(base, async () => ok({ ...base, seq: 5, fallback: "fb" }, 2));
    t.ctrl.setInput("main", "keep me");
    await t.ctrl.pressPrimary("send");
    expect(t.ctrl.getInput("main")).toBe("keep me");
  });
});

describe("WB-15 입력 보존", () => {
  it("WB-15 입력은 1초 안에 과목별 localStorage에 저장된다", () => {
    const t = setup(makeState(), async () => ok(makeState(), 2));
    t.ctrl.setInput("main", "abc");
    expect(t.storage.data.size).toBe(0);
    t.timers.advance(1000);
    expect(t.storage.getItem("lh:cycle:draft:s1:main")).toBe("abc");
  });

  it("WB-15 화면을 다시 열면 저장한 입력이 돌아온다", () => {
    const storage = memStorage();
    storage.setItem("lh:cycle:draft:s1:main", "left over");
    const t = setup(makeState(), async () => ok(makeState(), 2), storage);
    expect(t.ctrl.getInput("main")).toBe("left over");
  });

  it("WB-15 판정을 받으면(받아들여진 행동) 입력과 저장본을 지운다", async () => {
    const base = makeState({ phase: "unit_run", seq: 4, runs: [makeRun("r1")] });
    const t = setup(
      base,
      async () => ok(makeState({ seq: 5, phase: "unit_explain", last_verdict: { verdict: "wrong", good: "g", look: "l", terms: [] } }), 2),
    );
    t.ctrl.setInput("main", "answer");
    t.timers.advance(1000);
    expect(t.storage.getItem("lh:cycle:draft:s1:main")).toBe("answer");
    await t.ctrl.pressPrimary("send");
    expect(t.ctrl.getInput("main")).toBe("");
    expect(t.storage.getItem("lh:cycle:draft:s1:main")).toBeNull();
  });

  it("WB-15 과목마다 저장 위치가 다르다", () => {
    const storage = memStorage();
    const timers = fakeTimers();
    const d = createDraftStore(storage, timers);
    d.set("s1", "main", "one");
    d.set("s2", "main", "two");
    timers.advance(1000);
    expect(d.load("s1", "main")).toBe("one");
    expect(d.load("s2", "main")).toBe("two");
  });
});

describe("WB-16 E_STALE와 E_BUSY", () => {
  it("WB-16 E_STALE는 함께 온 상태로 다시 그리고 입력은 남긴다", async () => {
    const base = makeState({ phase: "unit_run", seq: 4, runs: [makeRun("r1")] });
    const fresh = makeState({ phase: "unit_run", seq: 6, runs: [makeRun("r1")] });
    const t = setup(base, async () => fail("E_STALE", { state: fresh, rev: 9 }));
    t.ctrl.setInput("main", "stay");
    await t.ctrl.pressPrimary("send");
    expect(t.store.get().state?.seq).toBe(6);
    expect(t.ctrl.getInput("main")).toBe("stay");
    expect(t.messages).toEqual([]);
  });

  it("WB-16 E_BUSY는 보이지 않게 1초 뒤 한 번 다시 보낸다", async () => {
    const base = makeState({ phase: "unit_run", seq: 4, runs: [makeRun("r1")] });
    const responses = [fail("E_BUSY"), ok(makeState({ seq: 5, phase: "unit_explain" }), 2)];
    const t = setup(base, async () => responses.shift() as ApiResult<CycleState>);
    await t.ctrl.pressPrimary("send");
    expect(t.api.act).toHaveBeenCalledTimes(1);
    expect(t.messages).toEqual([]);
    t.timers.advance(BUSY_RETRY_MS - 1);
    expect(t.api.act).toHaveBeenCalledTimes(1);
    t.timers.advance(1);
    await Promise.resolve();
    await Promise.resolve();
    expect(t.api.act).toHaveBeenCalledTimes(2);
    expect(t.messages).toEqual([]);
  });

  it("WB-16 다시 보낸 뒤에도 E_BUSY면 더 반복하지 않는다", async () => {
    const base = makeState({ phase: "unit_run", runs: [makeRun("r1")] });
    const t = setup(base, async () => fail("E_BUSY"));
    await t.ctrl.pressPrimary("send");
    t.timers.advance(BUSY_RETRY_MS);
    await Promise.resolve();
    await Promise.resolve();
    expect(t.api.act).toHaveBeenCalledTimes(2);
    expect(t.timers.pending()).toBe(0);
    t.timers.advance(10 * BUSY_RETRY_MS);
    await Promise.resolve();
    expect(t.api.act).toHaveBeenCalledTimes(2);
  });
});

describe("WB-2 인증 실패", () => {
  it("WB-2 E_AUTH를 받으면 인증 실패 처리를 부른다", async () => {
    const t = setup(makeState({ runs: [makeRun("r")] }), async () => fail("E_AUTH"));
    await t.ctrl.pressPrimary("send");
    expect(t.onAuthLost).toHaveBeenCalledTimes(1);
  });
});

describe("오류 안내", () => {
  it.each([
    ["E_NO_RUN", S.needRun],
    ["E_PHASE", S.errPhase],
    ["E_BAD_INPUT", S.errBadInput],
    ["E_VM", S.errVm],
    ["E_NETWORK", S.networkError],
    ["E_INTERNAL", S.errInternal],
  ])("%s는 한 줄 안내가 된다", async (code, text) => {
    const t = setup(makeState({ runs: [makeRun("r")] }), async () => fail(code));
    await t.ctrl.pressPrimary("send");
    expect(t.messages).toEqual([text]);
  });
});

describe("WB-8 WB-10 힌트, 이의, 정답 공개", () => {
  const judged = (over: Partial<CycleState> = {}) =>
    makeState({ phase: "unit_explain", seq: 3, last_verdict: { verdict: "wrong", good: "g", look: "l", terms: [] }, ...over });

  it("WB-8 힌트(rung 0과 1)는 바로 hint 행동을 보낸다", async () => {
    const t = setup(judged({ hint_rung: 1 }), async () => ok(judged({ hint_rung: 2 }), 2));
    await t.ctrl.pickMenu("hint");
    expect(t.api.act).toHaveBeenCalledWith("s1", { seq: 3, action: "hint" });
  });

  it("WB-10 세 번째 힌트는 보내지 않고 확인을 먼저 띄운다. 보기를 누르면 reveal_confirm", async () => {
    const t = setup(judged({ hint_rung: 2 }), async () => ok(judged({ hint_rung: 3 }), 2));
    await t.ctrl.pickMenu("hint");
    expect(t.api.act).not.toHaveBeenCalled();
    expect(t.ctrl.getUi().confirmReveal).toBe(true);
    await t.ctrl.confirmReveal();
    expect(t.api.act).toHaveBeenCalledWith("s1", { seq: 3, action: "reveal_confirm" });
    expect(t.ctrl.getUi().confirmReveal).toBe(false);
  });

  it("WB-10 취소하면 아무것도 보내지 않고 확인이 닫힌다", async () => {
    const t = setup(judged({ hint_rung: 2 }), async () => ok(judged(), 2));
    await t.ctrl.pickMenu("hint");
    t.ctrl.cancel();
    expect(t.ctrl.getUi().confirmReveal).toBe(false);
    expect(t.api.act).not.toHaveBeenCalled();
  });

  it("WB-8 이의는 입력 모드를 켜고, 이의 보내기는 dispute와 이의 입력을 text로 보낸다", async () => {
    const t = setup(judged(), async () => ok(judged({ disputed: true, seq: 4 }), 2));
    await t.ctrl.pickMenu("dispute");
    expect(t.ctrl.getUi().disputing).toBe(true);
    t.ctrl.setInput("dispute", "I disagree");
    await t.ctrl.pressPrimary("dispute");
    expect(t.api.act).toHaveBeenCalledWith("s1", { seq: 3, action: "dispute", text: "I disagree" });
    expect(t.ctrl.getUi().disputing).toBe(false);
  });

  it("WB-8 이의를 취소해도 쓰던 설명 입력은 그대로다", async () => {
    const t = setup(judged(), async () => ok(judged(), 2));
    t.ctrl.setInput("main", "my explanation");
    await t.ctrl.pickMenu("dispute");
    t.ctrl.cancel();
    expect(t.ctrl.getUi().disputing).toBe(false);
    expect(t.ctrl.getInput("main")).toBe("my explanation");
  });

  it("WB-8 이의가 허용되지 않는 상태에서는 이의 모드가 켜지지 않는다", async () => {
    const t = setup(judged({ disputed: true }), async () => ok(judged(), 2));
    await t.ctrl.pickMenu("dispute");
    expect(t.ctrl.getUi().disputing).toBe(false);
  });

  it("WB-8 다음 버튼은 next를 보낸다. final_run의 다 고쳤음은 본문 없는 submit", async () => {
    const t = setup(makeState({ phase: "final_run", seq: 9 }), async () => ok(makeState({ phase: "final_run", seq: 9, notice: "n" }), 2));
    await t.ctrl.pressPrimary("final");
    expect(t.api.act).toHaveBeenCalledWith("s1", { seq: 9, action: "submit" });
    await t.ctrl.pressPrimary("next");
    expect(t.api.act).toHaveBeenLastCalledWith("s1", { seq: 9, action: "next" });
  });

  it("WB-13 busy일 때 주 버튼은 아무것도 보내지 않는다", async () => {
    const t = setup(makeState({ busy: true, runs: [makeRun("r")] }), async () => ok(makeState(), 2));
    await t.ctrl.pressPrimary("send");
    expect(t.api.act).not.toHaveBeenCalled();
  });

  it("WB-20 VM 되돌리기는 reset_vm 행동을 보낸다", async () => {
    const t = setup(makeState(), async () => ok(makeState(), 2));
    await t.ctrl.resetVm();
    expect(t.api.act).toHaveBeenCalledWith("s1", { seq: 1, action: "reset_vm" });
  });
});
