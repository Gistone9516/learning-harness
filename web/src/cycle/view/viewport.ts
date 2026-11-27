// 화면 높이와 키보드 상태를 문서에 반영한다(WB-3). MyNAS 웹의 방식을 옮겼다.
// visualViewport 높이를 --vvh로, 키보드가 올라오면 :root에 data-keyboard="up"을 단다.
// 키보드 판정 규칙은 keyboard.ts에 있고 여기서는 이벤트를 걸어 값을 적용할 뿐이다.

import { inputMode, isKeyboardUp, isWide, nextBaseline, type InputTarget } from "../keyboard";

export interface ViewportInfo {
  keyboardUp: boolean;
  /** WB-4a 입력 모드. 키보드가 올라온 휴대폰에서만 값이 있다 */
  input: InputTarget;
  visibleHeight: number;
  windowHeight: number;
}

export function bindViewport(root: HTMLElement, onChange: (v: ViewportInfo) => void): () => void {
  const vv = window.visualViewport;
  const docEl = document.documentElement;
  let focused = false;
  let target: InputTarget = null;
  let frame = 0;
  let last = "";
  // WB-3a 초점이 없을 때의 높이. 키보드가 innerHeight까지 줄이는 브라우저에서도 이것과 비교해 알아챈다
  let baseline = window.innerHeight;
  let baseWidth = window.innerWidth;

  const apply = (): void => {
    frame = 0;
    const visibleHeight = vv ? vv.height : window.innerHeight;
    baseline = nextBaseline({ prev: baseline, prevWidth: baseWidth, innerHeight: window.innerHeight, width: window.innerWidth, focused });
    baseWidth = window.innerWidth;
    const windowHeight = baseline;
    const keyboardUp = isKeyboardUp({ focused, viewportHeight: visibleHeight, windowHeight });
    root.style.setProperty("--vvh", `${visibleHeight}px`);
    root.style.setProperty("--vv-top", `${vv ? vv.offsetTop : 0}px`);
    if (keyboardUp) docEl.dataset.keyboard = "up";
    else delete docEl.dataset.keyboard;
    const input = inputMode({ keyboardUp, wide: isWide(window.innerWidth), target });
    if (input) docEl.dataset.input = input;
    else delete docEl.dataset.input;
    const key = `${keyboardUp}:${input}:${visibleHeight}:${windowHeight}`;
    if (key !== last) {
      last = key;
      onChange({ keyboardUp, input, visibleHeight, windowHeight });
    }
  };
  const schedule = (): void => {
    if (!frame) frame = requestAnimationFrame(apply);
  };
  const onFocusIn = (e: FocusEvent): void => {
    const t = e.target as HTMLElement | null;
    focused = !!t && (t.tagName === "TEXTAREA" || t.tagName === "INPUT");
    // xterm은 숨은 textarea로 입력을 받으므로 터미널 안의 초점도 여기로 온다
    target = !focused || !t ? null : t.closest(".cy-term") ? "term" : t.closest(".cy-sheet") ? "sheet" : null;
    schedule();
  };
  const onFocusOut = (): void => {
    focused = false;
    target = null;
    schedule();
  };

  vv?.addEventListener("resize", schedule);
  vv?.addEventListener("scroll", schedule);
  window.addEventListener("resize", schedule);
  document.addEventListener("focusin", onFocusIn);
  document.addEventListener("focusout", onFocusOut);
  apply();

  return () => {
    vv?.removeEventListener("resize", schedule);
    vv?.removeEventListener("scroll", schedule);
    window.removeEventListener("resize", schedule);
    document.removeEventListener("focusin", onFocusIn);
    document.removeEventListener("focusout", onFocusOut);
    if (frame) cancelAnimationFrame(frame);
    delete docEl.dataset.keyboard;
    delete docEl.dataset.input;
  };
}
