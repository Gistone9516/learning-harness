// 보조 키 줄(WB-18). 휴대폰에서 키보드가 올라오면 키보드 바로 위에 보인다.

import type { KeyPad, KeyDef } from "../keypad";
import { KEY_ROW } from "../keypad";
import { el } from "./dom";

export interface KeyBar {
  root: HTMLElement;
  /** Ctrl 토글 표시를 갱신한다 */
  sync(): void;
}

export function createKeyBar(pad: KeyPad, send: (d: string) => void): KeyBar {
  const buttons = new Map<KeyDef["id"], HTMLButtonElement>();
  const root = el("div", { class: "cy-keys", hidden: true });
  for (const k of KEY_ROW) {
    const b = el("button", { class: "cy-key", type: "button" }, k.label);
    // 눌러도 터미널 입력 초점이 빠지지 않게 한다
    b.addEventListener("pointerdown", (e) => e.preventDefault());
    b.addEventListener("click", () => {
      const out = pad.press(k.id);
      if (out) send(out);
      sync();
    });
    buttons.set(k.id, b);
    root.append(b);
  }
  function sync(): void {
    buttons.get("ctrl")?.classList.toggle("is-armed", pad.isCtrlArmed());
  }
  return { root, sync };
}
