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

/**
 * WB-4c 손잡이로 고르는 시트 단계. 전체는 시트를 터미널 위에 얹어 판정과 도착지 설명을 넓게 읽게 한다.
 * 누르면 접힘, 펼침, 전체 순으로 돌고, 밀면 한 단계씩 오르내린다.
 */
export type SheetStep = "collapsed" | "open" | "full";

export function tapStep(s: SheetStep): SheetStep {
  return s === "collapsed" ? "open" : s === "open" ? "full" : "collapsed";
}

export function swipeStep(s: SheetStep, dir: "up" | "down"): SheetStep {
  if (dir === "up") return s === "collapsed" ? "open" : "full";
  return s === "full" ? "open" : "collapsed";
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
