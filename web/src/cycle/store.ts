// CycleState 보관과 구독. 입출력이 없는 순수 모듈이다.
// 상태 갱신 순서는 rev로만 정한다(SV-8a). WebSocket의 state와 act 응답이 엇갈려도 rev가 큰 쪽이 이긴다.

import type { Action, CycleState, RunRecord, VmState } from "./types";

export interface LastAction {
  action: Action;
  text?: string;
}

export interface Note {
  id: number;
  text: string;
}

export interface Snapshot {
  state: CycleState | null;
  rev: number;
  lastAction: LastAction | null;
  vmDetail: string | null;
  note: Note | null;
}

export interface Store {
  get(): Snapshot;
  subscribe(fn: (s: Snapshot) => void): () => void;
  /** WebSocket state 메시지나 act 응답. 지금 rev보다 클 때만 받아들이고 받아들였는지 돌려준다 */
  applyState(s: CycleState, rev: number): boolean;
  /** GET state 응답. rev가 없으므로 아직 상태가 없을 때만 쓴다 */
  applyFetched(s: CycleState): boolean;
  /** 새 WebSocket 연결이 붙을 때. 서버가 다시 시작하면 rev가 처음부터 다시 세어지므로 순서 기준을 비운다 */
  beginConnection(): void;
  setVm(v: VmState, detail?: string): void;
  addRun(r: RunRecord): void;
  pushNote(text: string): Note;
  clearNote(id: number): void;
  /** WB-14, 다시 보내기가 쓸 마지막 행동 */
  setLastAction(a: LastAction | null): void;
  /** 과목을 바꿀 때 전부 비운다 */
  reset(): void;
}

export function createStore(): Store {
  let snap: Snapshot = { state: null, rev: 0, lastAction: null, vmDetail: null, note: null };
  let noteSeq = 0;
  const subs = new Set<(s: Snapshot) => void>();

  const set = (next: Snapshot): void => {
    snap = next;
    for (const fn of [...subs]) fn(snap);
  };

  return {
    get: () => snap,
    subscribe(fn) {
      subs.add(fn);
      return () => subs.delete(fn);
    },
    applyState(s, rev) {
      if (rev <= snap.rev) return false;
      set({ ...snap, state: s, rev, vmDetail: s.vm === "reset_failed" ? snap.vmDetail : null });
      return true;
    },
    applyFetched(s) {
      if (snap.state) return false;
      set({ ...snap, state: s });
      return true;
    },
    beginConnection() {
      // 서버가 조용했으면 첫 state 프레임의 rev가 0이다. 기준을 0으로 두면 그 프레임이 버려진다(SV-8a).
      set({ ...snap, rev: -1 });
    },
    setVm(v, detail) {
      if (!snap.state) return;
      set({ ...snap, state: { ...snap.state, vm: v }, vmDetail: detail ?? null });
    },
    addRun(r) {
      if (!snap.state) return;
      if (snap.state.runs.some((x) => x.id === r.id)) return;
      set({ ...snap, state: { ...snap.state, runs: [...snap.state.runs, r] } });
    },
    pushNote(text) {
      const note = { id: ++noteSeq, text };
      set({ ...snap, note });
      return note;
    },
    clearNote(id) {
      if (snap.note && snap.note.id === id) set({ ...snap, note: null });
    },
    setLastAction(a) {
      snap = { ...snap, lastAction: a };
    },
    reset() {
      set({ state: null, rev: 0, lastAction: null, vmDetail: null, note: null });
    },
  };
}
