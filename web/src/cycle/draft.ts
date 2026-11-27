// 보내기 전 입력의 보존(WB-15). 과목별로 localStorage에 1초마다 저장하고, 받아들여진 행동 뒤에 지운다.
// 화면이 닫혀도 쓰던 설명을 잃지 않기 위한 것이다.

import type { Timers } from "./timers";

export type DraftSlot = "main" | "dispute" | "topic";

export interface DraftStore {
  load(subject: string, slot: DraftSlot): string;
  /** 바뀐 글을 모아 두었다가 1초 안에 한 번 저장한다 */
  set(subject: string, slot: DraftSlot, text: string): void;
  clear(subject: string, slot: DraftSlot): void;
  /** 모아 둔 글을 지금 저장한다 */
  flush(): void;
}

export const DRAFT_INTERVAL_MS = 1000;

const keyOf = (subject: string, slot: DraftSlot): string => `lh:cycle:draft:${subject}:${slot}`;

export function createDraftStore(
  storage: Pick<Storage, "getItem" | "setItem" | "removeItem">,
  timers: Timers,
  intervalMs: number = DRAFT_INTERVAL_MS,
): DraftStore {
  const pending = new Map<string, string>();
  let handle: unknown = null;

  const flush = (): void => {
    if (handle !== null) {
      timers.clear(handle);
      handle = null;
    }
    for (const [k, v] of pending) {
      if (v === "") storage.removeItem(k);
      else storage.setItem(k, v);
    }
    pending.clear();
  };

  return {
    load: (subject, slot) => storage.getItem(keyOf(subject, slot)) ?? "",
    set(subject, slot, text) {
      pending.set(keyOf(subject, slot), text);
      if (handle === null) {
        handle = timers.set(() => {
          handle = null;
          flush();
        }, intervalMs);
      }
    },
    clear(subject, slot) {
      const k = keyOf(subject, slot);
      pending.delete(k);
      storage.removeItem(k);
    },
    flush,
  };
}
