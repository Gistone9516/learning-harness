// 휴대폰 키보드 판정과 시트 높이 계산(WB-3, WB-4). MyNAS 웹의 useKeyboardLayout 방식을 vanilla로 옮긴 순수 부분이다.
// 포커스만 보면 iOS에서 키보드를 내려도 상태가 돌아오지 않고, 높이만 보면 주소창이 줄어든 것을 키보드로 센다.
// 그래서 입력 칸 포커스와 보이는 영역의 높이를 함께 본다.

export const KEYBOARD_RATIO = 0.8;

export function isKeyboardUp(i: { focused: boolean; viewportHeight: number; windowHeight: number }): boolean {
  return i.focused && i.viewportHeight < i.windowHeight * KEYBOARD_RATIO;
}

/**
 * WB-3a 키보드 판정의 기준 높이. 어떤 휴대폰 브라우저는 키보드가 올라오면 innerHeight까지 함께 줄여서
 * 지금 innerHeight와 비교하면 키보드를 끝내 알아채지 못했다(2026-11-27, 입력 모드가 안 켜져 화면이 깨짐).
 * 그래서 입력 칸에 초점이 없을 때의 높이를 기준으로 삼는다. 초점이 있는 동안은 기준을 줄이지 않고,
 * 가로 폭이 바뀌면(화면 돌림) 지금 높이로 새로 잡는다.
 */
export function nextBaseline(i: { prev: number; prevWidth: number; innerHeight: number; width: number; focused: boolean }): number {
  if (i.width !== i.prevWidth || !i.focused) return i.innerHeight;
  return Math.max(i.prev, i.innerHeight);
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
/** WB-5a 기기 화면의 짧은 쪽이 이보다 작으면 휴대폰이다. 가로로 돌려도 PC 배치로 바꾸지 않는다 */
export const PHONE_MAX_SHORT_SIDE = 600;
export const isWide = (width: number, screenShortSide = Infinity, landscape = true): boolean =>
  width >= PC_MIN_WIDTH && screenShortSide >= PHONE_MAX_SHORT_SIDE && landscape;

/** 기기가 가로 방향인가. 창 비율이 아니라 기기 화면을 봐서 키보드가 창 높이를 줄여도 바뀌지 않는다 */
function screenLandscape(): boolean {
  const t = screen.orientation?.type;
  return t ? t.startsWith("landscape") : screen.width > screen.height;
}

/**
 * 지금 창이 PC 배치인가(WB-5a). 기기 화면의 짧은 쪽과 방향을 함께 본다.
 * 세로로 든 태블릿(폭 924px)이 PC 배치가 되고, 키보드를 올리거나 누를 때마다 배치가 바뀌었다(2026-11-27).
 */
export const isWideNow = (): boolean =>
  isWide(window.innerWidth, Math.min(screen.width, screen.height), screenLandscape());
