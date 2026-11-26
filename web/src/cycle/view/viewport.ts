// 화면 높이와 키보드 상태를 문서에 반영한다(WB-3). MyNAS 웹의 방식을 옮겼다.
// visualViewport 높이를 --vvh로, 키보드가 올라오면 :root에 data-keyboard="up"을 단다.
// 키보드 판정 규칙은 keyboard.ts에 있고 여기서는 이벤트를 걸어 값을 적용할 뿐이다.

import { isKeyboardUp } from "../keyboard";

export interface ViewportInfo {
  keyboardUp: boolean;
  visibleHeight: number;
  windowHeight: number;
}

export function bindViewport(root: HTMLElement, onChange: (v: ViewportInfo) => void): () => void {
  const vv = window.visualViewport;
  const docEl = document.documentElement;
  let focused = false;
  let frame = 0;
  let last = "";

  const apply = (): void => {
    frame = 0;
    const visibleHeight = vv ? vv.height : window.innerHeight;
    const windowHeight = window.innerHeight;
    const keyboardUp = isKeyboardUp({ focused, viewportHeight: visibleHeight, windowHeight });
    root.style.setProperty("--vvh", `${visibleHeight}px`);
    root.style.setProperty("--vv-top", `${vv ? vv.offsetTop : 0}px`);
    if (keyboardUp) docEl.dataset.keyboard = "up";
    else delete docEl.dataset.keyboard;
    const key = `${keyboardUp}:${visibleHeight}:${windowHeight}`;
    if (key !== last) {
      last = key;
      onChange({ keyboardUp, visibleHeight, windowHeight });
    }
  };
  const schedule = (): void => {
    if (!frame) frame = requestAnimationFrame(apply);
  };
  const onFocusIn = (e: FocusEvent): void => {
    const t = e.target as HTMLElement | null;
    focused = !!t && (t.tagName === "TEXTAREA" || t.tagName === "INPUT");
    schedule();
  };
  const onFocusOut = (): void => {
    focused = false;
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
  };
}
