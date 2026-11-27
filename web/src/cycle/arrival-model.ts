// 도착 카드의 순수 논리(WB-26). 새 도착지 설명은 접힌 채로 시작한다. 본문의 줄바꿈은 화면 쪽 white-space로 지킨다.

import type { Arrival } from "./types";

/** 도착지 설명이 같은가를 가리는 열쇠. 열쇠가 바뀌면 카드는 접힌 상태로 다시 시작한다 */
export function arrivalKey(a: Arrival | null): string {
  return a === null ? "" : JSON.stringify(a);
}

/** 자세히 버튼이 보일 만큼 펼칠 내용이 있는가 */
export function hasSections(a: Arrival): boolean {
  return a.sections.length > 0;
}

/** WB-31 고정 칸(현업 쓰임, 관련 파일)이나 sections 중 하나라도 있으면 자세히를 보인다 */
export function hasDetails(a: Arrival): boolean {
  return hasSections(a) || (a.usage ?? "").length > 0 || (a.files ?? []).length > 0;
}

/** 열쇠가 바뀌면 접힘, 같으면 지금 상태를 지킨다 */
export function keepExpanded(prevKey: string, nextKey: string, expanded: boolean): boolean {
  return prevKey === nextKey ? expanded : false;
}
