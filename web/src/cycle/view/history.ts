// 기록 칸(WB-41)과 칸 전환 표시(WB-40 점, WB-40 PC 버튼). 줄 모양은 history-model.ts가 정한다.

import { historyRows } from "../history-model";
import type { Pane } from "../pane-model";
import { S } from "../strings.ko";
import type { HistoryReply, UnitForm } from "../types";
import { clear, el } from "./dom";

export interface HistoryPane {
  root: HTMLElement;
  render(reply: HistoryReply | null, nowMs: number): void;
}

export function createHistoryPane(opts: { onInsert: (cmd: string, form: UnitForm) => void }): HistoryPane {
  const root = el("div", { class: "cy-history" });
  const expanded = new Set<string>();
  let last: { reply: HistoryReply | null; nowMs: number } = { reply: null, nowMs: 0 };

  function render(reply: HistoryReply | null, nowMs: number): void {
    last = { reply, nowMs };
    clear(root);
    const rows = historyRows(reply, expanded, nowMs);
    if (rows.length === 0) {
      root.append(el("p", { class: "cy-faint" }, S.historyEmpty));
      return;
    }
    for (const r of rows) {
      const head = el(
        "button",
        { class: "cy-hrow", type: "button", "aria-expanded": r.expanded ? "true" : "false" },
        el("span", { class: "cy-hkey" }, r.key),
        el("span", { class: "cy-hcount" }, r.countLabel),
        el("span", { class: "cy-hwhen" }, r.when),
      );
      head.addEventListener("click", () => {
        if (expanded.has(r.key)) expanded.delete(r.key);
        else expanded.add(r.key);
        render(last.reply, last.nowMs);
      });
      root.append(head);
      for (const it of r.items) {
        const b = el(
          "button",
          { class: "cy-hitem", type: "button" },
          el("span", { class: "cy-hcmd" }, it.cmd),
          el("span", { class: "cy-hcount" }, it.countLabel),
          el("span", { class: "cy-hwhen" }, it.when),
        );
        b.addEventListener("click", () => opts.onInsert(it.cmd, r.form));
        root.append(b);
      }
    }
  }
  render(null, 0);
  return { root, render };
}

export interface PaneBar {
  /** 휴대폰: 손잡이 아래 점 두 개 */
  dots: HTMLElement;
  /** PC: 패널 위 두 칸 전환 버튼 */
  segment: HTMLElement;
  sync(pane: Pane): void;
}

export function createPaneBar(onPick: (p: Pane) => void): PaneBar {
  const dots = el("div", { class: "cy-pdots", "aria-hidden": "true" }, el("i"), el("i"));
  const learnBtn = el("button", { class: "cy-seg-btn", type: "button" }, S.paneLearn);
  const historyBtn = el("button", { class: "cy-seg-btn", type: "button" }, S.paneHistory);
  const segment = el("div", { class: "cy-seg", role: "group", "aria-label": S.paneSwitchLabel }, learnBtn, historyBtn);
  learnBtn.addEventListener("click", () => onPick("learn"));
  historyBtn.addEventListener("click", () => onPick("history"));
  function sync(pane: Pane): void {
    dots.children[0].classList.toggle("is-on", pane === "learn");
    dots.children[1].classList.toggle("is-on", pane === "history");
    learnBtn.classList.toggle("is-on", pane === "learn");
    historyBtn.classList.toggle("is-on", pane === "history");
    learnBtn.setAttribute("aria-pressed", String(pane === "learn"));
    historyBtn.setAttribute("aria-pressed", String(pane === "history"));
  }
  sync("learn");
  return { dots, segment, sync };
}
