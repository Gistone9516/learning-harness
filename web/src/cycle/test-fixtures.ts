// 테스트가 함께 쓰는 만들기 도우미. 테스트 파일이 아니다(vitest는 *.test.ts만 돌린다).

import type { CycleState, RunRecord } from "./types";

export function makeState(over: Partial<CycleState> = {}): CycleState {
  return {
    schema: 1,
    subject: "s1",
    config_hash: "h",
    seq: 1,
    phase: "unit_run",
    challenge: { kind: "unit", text: "task-a", card_key: "task-a", area: "a1", uses: [] },
    prediction: null,
    last_verdict: null,
    arrival: null,
    notice: null,
    hint_rung: 0,
    hint_text: null,
    hint_terms: [],
    disputed: false,
    runs: [],
    areas: [
      { id: "a1", label: "Area One", done: false },
      { id: "a2", label: "Area Two", done: false },
    ],
    area_current: "a1",
    busy: false,
    fallback: null,
    vm: "ready",
    ...over,
  };
}

export function makeRun(id: string, output = "out", cmd = "cmd"): RunRecord {
  return { id, cmd, output, truncated: false, exit: 0, ts: "2026-11-26T14:03:00+09:00" };
}

/** 메모리 Storage. localStorage 대신 쓴다 */
export function memStorage(): Storage & { data: Map<string, string> } {
  const data = new Map<string, string>();
  return {
    data,
    get length() { return data.size; },
    clear: () => data.clear(),
    getItem: (k: string) => (data.has(k) ? (data.get(k) as string) : null),
    key: (i: number) => Array.from(data.keys())[i] ?? null,
    removeItem: (k: string) => void data.delete(k),
    setItem: (k: string, v: string) => void data.set(k, String(v)),
  };
}

/** 손으로 움직이는 타이머 */
export function fakeTimers() {
  let now = 0;
  let id = 0;
  const jobs = new Map<number, { at: number; fn: () => void }>();
  return {
    set(fn: () => void, ms: number) {
      jobs.set(++id, { at: now + ms, fn });
      return id;
    },
    clear(h: unknown) {
      jobs.delete(h as number);
    },
    advance(ms: number) {
      now += ms;
      for (const [k, j] of [...jobs]) {
        if (j.at <= now) {
          jobs.delete(k);
          j.fn();
        }
      }
    },
    pending: () => jobs.size,
  };
}
