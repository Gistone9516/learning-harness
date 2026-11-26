// 토큰 입력 화면(WB-2). 토큰은 번들이 아니라 학습자가 입력해 localStorage에 둔다.

import { S } from "../strings.ko";
import { clear, el } from "./dom";

export function renderGate(root: HTMLElement, opts: { bad: boolean; onSubmit: (token: string) => void }): void {
  clear(root);
  const input = el("input", { type: "password", class: "cy-input", autocomplete: "off", "aria-label": S.gateTitle });
  const btn = el("button", { class: "cy-btn", type: "button" }, S.gateSubmit);
  const submit = (): void => {
    const v = input.value.trim();
    if (v) opts.onSubmit(v);
  };
  btn.addEventListener("click", submit);
  input.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.isComposing) submit();
  });
  root.append(
    el(
      "div",
      { class: "cy-page" },
      el("h1", { class: "cy-page-title" }, S.gateTitle),
      el("p", { class: "cy-faint" }, opts.bad ? S.gateBad : S.gateHint),
      input,
      btn,
    ),
  );
  input.focus();
}
