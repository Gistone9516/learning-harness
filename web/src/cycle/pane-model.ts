// 시트의 두 칸(학습, 기록)과 밀기 판정(WB-39, WB-40). 입출력이 없는 순수 모듈이다.

export type Pane = "learn" | "history";

/** WB-40 가로로 이만큼 움직이면 밀기로 보고 세로 스크롤을 막는다 */
export const SWIPE_LOCK_PX = 10;
/** WB-40 칸을 바꾸는 최소 가로 이동 */
export const SWIPE_MIN_PX = 60;
/** WB-40 가로 이동이 세로 이동의 이 배수 이상이어야 한다 */
export const SWIPE_RATIO = 1.5;

/** WB-39 새 과제가 제시되거나 판정이 도착하면 학습 칸으로 돌아온다 */
export function paneOnEvent(pane: Pane, ev: "challenge_presented" | "verdict_arrived"): Pane {
  return ev === "challenge_presented" || ev === "verdict_arrived" ? "learn" : pane;
}

/** WB-40 가로 밀기로 잠글 만큼 움직였는가. 세로가 더 크면 잠그지 않는다 */
export function swipeLocks(dx: number, dy: number): boolean {
  return Math.abs(dx) >= SWIPE_LOCK_PX && Math.abs(dx) > Math.abs(dy);
}

/** WB-40 손가락을 뗄 때의 칸. 왼쪽으로 밀면 기록, 오른쪽으로 밀면 학습 */
export function paneAfterSwipe(pane: Pane, dx: number, dy: number): Pane {
  if (Math.abs(dx) < SWIPE_MIN_PX || Math.abs(dx) < SWIPE_RATIO * Math.abs(dy)) return pane;
  return dx < 0 ? "history" : "learn";
}

/** WB-39 지도가 열려 있으면 전환을 숨긴다 */
export function switchVisible(mapOpen: boolean): boolean {
  return !mapOpen;
}

/** WB-40 밀기를 시작할 수 없는 요소(입력 칸, 버튼, 링크, 실행 출력, 표, 손잡이, 터미널 끝 보기) */
export const SWIPE_BLOCK_SELECTOR = "textarea, input, button, a, .cy-run-out, .cy-sqltab, .cy-handle, .cy-tail";
