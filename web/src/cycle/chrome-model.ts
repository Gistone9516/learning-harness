// 상단 줄과 VM 띠, 입력 칸의 순수 규칙(WB-6, WB-7, WB-19, WB-20).

import { S } from "./strings.ko";
import type { AreaProgress, Challenge, VmState } from "./types";

/** WB-6 영역 이름 말풍선이 보이는 시간 */
export const BUBBLE_MS = 2000;
/** WB-20 note 메시지가 띠에 보이는 시간 */
export const NOTE_MS = 4000;

export type DotKind = "done" | "current" | "todo";

export interface Dot {
  id: string;
  label: string;
  kind: DotKind;
}

/** 영역마다 점 하나. 현재 영역은 진한 채움, 완료는 옅은 채움, 나머지는 테두리만 */
export function dots(areas: AreaProgress[], current: string): Dot[] {
  return areas.map((a) => ({
    id: a.id,
    label: a.label,
    kind: a.id === current ? "current" : a.done ? "done" : "todo",
  }));
}

export interface TaskLine {
  text: string;
  /** WB-7 kind가 unit이나 warmup일 때만 탭하면 터미널 입력줄에 글자를 넣는다 */
  tappable: boolean;
}

export function taskLine(c: Challenge | null): TaskLine | null {
  if (!c) return null;
  return { text: c.text, tappable: c.kind === "unit" || c.kind === "warmup" };
}

export interface VmBand {
  text: string;
  /** 다시 시도 버튼이 있는가(reset_failed) */
  retry: boolean;
}

/** WB-20 ready면 아무것도 보이지 않는다. 그 밖이면 한 줄 띠 */
export function vmBand(vm: VmState, detail: string | null): VmBand | null {
  switch (vm) {
    case "ready":
      return null;
    case "connecting":
    case "resetting":
      return { text: S.vmConnecting, retry: false };
    case "disconnected":
      return { text: S.vmReconnecting, retry: false };
    case "reset_failed":
      return { text: S.vmResetFailed(detail ?? ""), retry: true };
    case "absent":
      return { text: S.vmAbsent, retry: false };
  }
}

/** WB-19 한글 조합 중(isComposing)의 Enter는 보내기로 치지 않는다 */
export function isSubmitKey(ev: { key: string; isComposing: boolean; shiftKey?: boolean }): boolean {
  return ev.key === "Enter" && !ev.isComposing && !ev.shiftKey;
}
