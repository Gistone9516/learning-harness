// 시트의 접힘과 펼침(WB-4). 입력 칸에 초점이 가거나 판정이 도착하면 펼침, 손잡이를 내리면 접힘.

import type { CycleState } from "./types";

export type SheetOpenEvent = "focus_input" | "verdict_arrived" | "handle_down" | "handle_up";

export function nextOpen(open: boolean, ev: SheetOpenEvent): boolean {
  switch (ev) {
    case "focus_input":
    case "verdict_arrived":
    case "handle_up":
      return true;
    case "handle_down":
      return false;
    default:
      return open;
  }
}

/** 새 판정이 도착했는가: 턴이 진행되었고 지금 상태에 판정이 있다 */
export function verdictArrived(prev: CycleState | null, next: CycleState): boolean {
  if (next.last_verdict === null) return false;
  if (prev === null) return false;
  return next.seq > prev.seq || prev.last_verdict === null;
}
