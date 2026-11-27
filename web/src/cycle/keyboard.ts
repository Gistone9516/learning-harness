// 휴대폰 키보드 판정과 시트 높이 계산(WB-3, WB-4). MyNAS 웹의 useKeyboardLayout 방식을 vanilla로 옮긴 순수 부분이다.
// 포커스만 보면 iOS에서 키보드를 내려도 상태가 돌아오지 않고, 높이만 보면 주소창이 줄어든 것을 키보드로 센다.
// 그래서 입력 칸 포커스와 보이는 영역의 높이를 함께 본다.

export const KEYBOARD_RATIO = 0.8;

export function isKeyboardUp(i: { focused: boolean; viewportHeight: number; windowHeight: number }): boolean {
  return i.focused && i.viewportHeight < i.windowHeight * KEYBOARD_RATIO;
}

export type InputTarget = "term" | "sheet" | null;

/** WB-4a 초점이 간 칸이 터미널인지 시트인지. 키보드가 없으면 입력 모드가 아니다 */
export function inputMode(i: { keyboardUp: boolean; wide: boolean; target: InputTarget }): InputTarget {
  return i.keyboardUp && !i.wide ? i.target : null;
}

/** WB-4a 시트 입력 중 시트 위에 고정해 보여 줄 터미널 출력 줄 수 */
export const TAIL_LINES = 6;

/** 접힘 단계의 시트 높이(손잡이와 한 줄), px */
export const SHEET_COLLAPSED_PX = 72;
export const SHEET_RATIO_NO_KEYBOARD = 0.4;
export const SHEET_RATIO_KEYBOARD = 0.6;

/**
 * WB-4 시트 높이. 펼침은 키보드가 없으면 화면의 40%, 있으면 키보드 위 남은 공간의 60%다.
 * windowHeight는 화면 전체 높이, visibleHeight는 visualViewport 높이(키보드 위 남은 공간)다.
 */
export function sheetHeightPx(i: { open: boolean; keyboardUp: boolean; windowHeight: number; visibleHeight: number }): number {
  if (!i.open) return SHEET_COLLAPSED_PX;
  const h = i.keyboardUp
    ? i.visibleHeight * SHEET_RATIO_KEYBOARD
    : i.windowHeight * SHEET_RATIO_NO_KEYBOARD;
  return Math.max(SHEET_COLLAPSED_PX, Math.round(h));
}

/** WB-5, 가로 900px 이상이면 시트가 오른쪽 패널이 된다 */
export const PC_MIN_WIDTH = 900;
export const isWide = (width: number): boolean => width >= PC_MIN_WIDTH;
