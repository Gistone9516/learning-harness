// 과목 선택 화면. 과목 이름은 서버가 내려준 label만 쓴다(WB-1).

import { S } from "../strings.ko";
import type { SubjectItem } from "../types";
import { clear, el } from "./dom";

export function renderSubjects(root: HTMLElement, items: SubjectItem[], onPick: (id: string) => void): void {
  clear(root);
  const list = el("div", { class: "cy-list" });
  if (items.length === 0) list.append(el("p", { class: "cy-faint" }, S.subjectsEmpty));
  for (const it of items) {
    const b = el("button", { class: "cy-card", type: "button" }, it.label);
    b.addEventListener("click", () => onPick(it.id));
    list.append(b);
  }
  root.append(el("div", { class: "cy-page" }, el("h1", { class: "cy-page-title" }, S.subjectsTitle), list));
}
