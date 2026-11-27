// 과목 선택 화면. 과목 이름은 서버가 내려준 label만 쓴다(WB-1). 과목마다 두 모드로 가는 길을 함께 보인다(WB-28).

import { S } from "../strings.ko";
import type { Mode, SubjectItem } from "../types";
import { clear, el } from "./dom";

const MODES: ReadonlyArray<readonly [Mode, string]> = [
  ["practice", S.modePractice],
  ["sandbox", S.modeSandbox],
];

export function renderSubjects(
  root: HTMLElement,
  items: SubjectItem[],
  onPick: (item: SubjectItem, mode: Mode) => void,
  note: string | null = null,
): void {
  clear(root);
  const list = el("div", { class: "cy-list" });
  if (items.length === 0) list.append(el("p", { class: "cy-faint" }, S.subjectsEmpty));
  for (const it of items) {
    const row = el("div", { class: "cy-modes" });
    for (const [mode, label] of MODES) {
      const b = el("button", { class: "cy-mode", type: "button", "data-mode": mode }, label);
      b.addEventListener("click", () => onPick(it, mode));
      row.append(b);
    }
    list.append(el("div", { class: "cy-card" }, el("div", { class: "cy-card-name" }, it.label), row));
  }
  const page = el("div", { class: "cy-page" }, el("h1", { class: "cy-page-title" }, S.subjectsTitle));
  if (note) page.append(el("p", { class: "cy-faint cy-route-note" }, note));
  page.append(list);
  root.append(page);
}
