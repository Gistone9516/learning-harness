// 시트의 접힘과 펼침(WB-4, WB-26). 새 과제가 나오거나 입력 칸에 초점이 가거나 판정이나 도착지 설명이 도착하면 펼침, 손잡이를 내리면 접힘.

import type { CycleState } from "./types";

export type SheetOpenEvent =
  | "focus_input"
  | "verdict_arrived"
  | "arrival_arrived"
  | "challenge_presented"
  | "handle_down"
  | "handle_up";

export function nextOpen(open: boolean, ev: SheetOpenEvent): boolean {
  switch (ev) {
    case "focus_input":
    case "verdict_arrived":
    case "arrival_arrived":
    case "challenge_presented":
    case "handle_up":
      return true;
    case "handle_down":
      return false;
    default:
      return open;
  }
}

/** WB-4c 손잡이를 이만큼 움직이기 전에는 탭(열고 닫기)으로 본다 */
export const DRAG_TAP_PX = 6;
/** 끌어 내린 높이가 접힘 높이에서 이만큼 안쪽이면 접는다 */
export const DRAG_SNAP_PX = 40;
/** 터미널이 이보다 낮아지면 시트를 터미널 위에 얹는다(그 아래로 fit하면 줄이 깨짐) */
export const MIN_TERM_PX = 120;
/** 끝까지 끌어 올려도 머리 아래에 이만큼 터미널을 남긴다(시트가 머리에 붙어 답답하지 않게) */
export const SHEET_TOP_GAP_PX = 32;

/** WB-4c 끈 만큼 시트 높이를 바꾼다. 위로 끌면(dy 음수) 커진다 */
export function dragHeight(i: { startPx: number; dy: number; minPx: number; maxPx: number }): number {
  return Math.min(i.maxPx, Math.max(i.minPx, Math.round(i.startPx - i.dy)));
}

/** WB-4c 터미널 자리가 MIN_TERM_PX보다 좁아지면 시트를 얹는다. availPx는 머리 아래 전체 높이 */
export function sheetOverlays(heightPx: number, availPx: number): boolean {
  return heightPx > availPx - MIN_TERM_PX;
}

/** 새 과제가 제시되었는가. 접힌 시트 안의 입력 칸에는 초점을 줄 수 없으므로 새 과제마다 펼친다 (WB-4) */
export function challengePresented(prev: CycleState | null, next: CycleState): boolean {
  if (next.challenge === null) return false;
  if (prev === null || prev.challenge === null) return true;
  return prev.challenge.text !== next.challenge.text || prev.challenge.kind !== next.challenge.kind;
}

/** 새 판정이 도착했는가: 턴이 진행되었고 지금 상태에 판정이 있다 */
export function verdictArrived(prev: CycleState | null, next: CycleState): boolean {
  if (next.last_verdict === null) return false;
  if (prev === null) return false;
  return next.seq > prev.seq || prev.last_verdict === null;
}

/** WB-26 새 도착지 설명이 도착했는가: 지금 상태에 있고 이전에는 없었거나 내용이 달라졌다. 처음 불러온 상태는 제외한다 */
export function arrivalArrived(prev: CycleState | null, next: CycleState): boolean {
  if (next.arrival === null || prev === null) return false;
  return prev.arrival === null || prev.arrival.summary !== next.arrival.summary;
}
