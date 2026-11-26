import { describe, expect, it } from "vitest";
import { createStore } from "./store";
import { makeRun, makeState } from "./test-fixtures";

describe("SV-8a rev 순서 (store)", () => {
  it("SV-8a rev가 큰 쪽이 이긴다: act 응답이 늦게 와도 더 큰 rev의 WebSocket state를 덮지 못한다", () => {
    const st = createStore();
    st.applyState(makeState({ seq: 3 }), 5);
    const accepted = st.applyState(makeState({ seq: 2 }), 4);
    expect(accepted).toBe(false);
    expect(st.get().state?.seq).toBe(3);
  });

  it("SV-8a seq가 같아도 rev가 크면 busy와 fallback 변화를 받아들인다", () => {
    const st = createStore();
    st.applyState(makeState({ seq: 2, busy: true }), 6);
    st.applyState(makeState({ seq: 2, busy: false, fallback: "fb" }), 7);
    expect(st.get().state?.busy).toBe(false);
    expect(st.get().state?.fallback).toBe("fb");
  });

  it("SV-8a 같은 rev는 한 번만 받아들인다", () => {
    const st = createStore();
    expect(st.applyState(makeState(), 3)).toBe(true);
    expect(st.applyState(makeState({ seq: 9 }), 3)).toBe(false);
  });

  it("SV-8a 새 연결이 붙으면 rev 기준을 비워 서버가 다시 시작해 rev가 낮아져도 받는다", () => {
    const st = createStore();
    st.applyState(makeState({ seq: 4 }), 40);
    st.beginConnection();
    expect(st.applyState(makeState({ seq: 4 }), 1)).toBe(true);
  });

  it("GET state 응답은 아직 상태가 없을 때만 쓴다", () => {
    const st = createStore();
    expect(st.applyFetched(makeState({ seq: 1 }))).toBe(true);
    expect(st.applyFetched(makeState({ seq: 2 }))).toBe(false);
    st.applyState(makeState({ seq: 3 }), 2);
    expect(st.get().state?.seq).toBe(3);
  });
});

describe("store 부가 메시지", () => {
  it("run 메시지는 같은 id를 두 번 넣지 않는다", () => {
    const st = createStore();
    st.applyState(makeState(), 1);
    st.addRun(makeRun("r-1-1"));
    st.addRun(makeRun("r-1-1"));
    expect(st.get().state?.runs).toHaveLength(1);
  });

  it("vm 메시지는 상태의 vm을 바꾸고 detail을 기억한다", () => {
    const st = createStore();
    st.applyState(makeState(), 1);
    st.setVm("reset_failed", "step2");
    expect(st.get().state?.vm).toBe("reset_failed");
    expect(st.get().vmDetail).toBe("step2");
  });

  it("note는 id가 맞을 때만 지워진다", () => {
    const st = createStore();
    const a = st.pushNote("one");
    const b = st.pushNote("two");
    st.clearNote(a.id);
    expect(st.get().note?.id).toBe(b.id);
    st.clearNote(b.id);
    expect(st.get().note).toBeNull();
  });
});
