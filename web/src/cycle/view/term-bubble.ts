// 용어 뜻 말풍선(WB-23, WB-24). 한 번에 하나만 열리고, 누른 자리 바로 아래에 붙는다.
// 상태 전이는 term-model.ts가 맡고 여기서는 DOM과 뜻 요청만 이어 준다.

import type { Api } from "../api";
import { S } from "../strings.ko";
import { selectionContext, closeBubble, failBubble, openBubble, resolveBubble, type BubbleState } from "../term-model";
import { clear, el } from "./dom";

/** 이 속성이 붙은 요소를 누르는 것은 바깥 누름으로 치지 않는다 */
export const ANCHOR_ATTR = "data-term-anchor";

export interface TermBubble {
  /** anchor 안에 말풍선을 열고 뜻을 가져온다. 같은 key를 다시 누르면 닫는다 */
  toggle(anchor: HTMLElement, key: string, term: string, context?: string): void;
  close(): void;
  dispose(): void;
}

export function createTermBubble(deps: { api: Pick<Api, "term">; subject: string }): TermBubble {
  const box = el("span", { class: "cy-tip", role: "status" });
  let state: BubbleState = null;

  const paint = (): void => {
    if (!state) {
      box.remove();
      return;
    }
    clear(box);
    if (state.status === "loading") box.append(el("span", { class: "cy-tip-dots" }, el("i"), el("i"), el("i")));
    else box.append(state.status === "ready" ? state.meaning : S.termFailed);
  };

  // 말풍선 안을 누르는 것이 용어 누름으로 번지지 않게 한다
  box.addEventListener("click", (e) => e.stopPropagation());

  const onOutside = (e: Event): void => {
    if (!state) return;
    const t = e.target as Element | null;
    if (t && (box.contains(t) || t.closest?.(`[${ANCHOR_ATTR}]`))) return;
    close();
  };
  document.addEventListener("pointerdown", onOutside, true);

  function close(): void {
    state = closeBubble();
    paint();
  }

  function toggle(anchor: HTMLElement, key: string, term: string, context?: string): void {
    state = openBubble(state, key, term);
    if (!state) {
      paint();
      return;
    }
    anchor.append(box);
    paint();
    void deps.api.term(deps.subject, term, context).then((r) => {
      state = r.ok ? resolveBubble(state, key, r.value.meaning) : failBubble(state, key);
      paint();
    });
  }

  return {
    toggle,
    close,
    dispose() {
      document.removeEventListener("pointerdown", onOutside, true);
      close();
    },
  };
}

/** 글을 용어와 나머지로 나눠 parent에 붙인다. 용어는 점선 밑줄을 달고 누를 수 있다 */
export function appendTermText(
  parent: HTMLElement,
  text: string,
  segs: { text: string; term: boolean }[],
  slot: string,
  bubble: TermBubble,
): void {
  segs.forEach((seg, i) => {
    if (!seg.term) {
      parent.append(seg.text);
      return;
    }
    const w = el("span", { class: "cy-tw", role: "button", tabindex: "0", [ANCHOR_ATTR]: "1" }, seg.text);
    const open = (): void => bubble.toggle(w, `${slot}:${i}`, seg.text, selectionContext(text));
    w.addEventListener("click", open);
    w.addEventListener("keydown", (e) => {
      if (e.key === "Enter" || e.key === " ") {
        e.preventDefault();
        open();
      }
    });
    parent.append(w);
  });
}
