// 상단 줄: 진행 점(WB-6)과 과제 한 줄(WB-7).

import { BUBBLE_MS, dots, taskLine } from "../chrome-model";
import { S } from "../strings.ko";
import type { Timers } from "../timers";
import type { CycleState } from "../types";
import { clear, el } from "./dom";

export interface Header {
  root: HTMLElement;
  render(s: CycleState): void;
}

export function createHeader(opts: { timers: Timers; onInsert: (text: string) => void }): Header {
  const dotsRow = el("div", { class: "cy-dots" });
  const bubble = el("div", { class: "cy-bubble", hidden: true });
  const taskText = el("span", { class: "cy-task-text" });
  const taskBtn = el("button", { class: "cy-task", type: "button" }, taskText);
  const expandBtn = el("button", { class: "cy-expand", type: "button", "aria-label": S.taskExpand }, "⌄");
  const task = el("div", { class: "cy-task-row" }, taskBtn, expandBtn);
  const root = el("header", { class: "cy-header" }, dotsRow, bubble, task);

  let tappable = false;
  let expanded = false;
  let text = "";
  let bubbleTimer: unknown = null;

  const applyExpand = (): void => {
    taskText.classList.toggle("is-open", expanded);
    expandBtn.setAttribute("aria-label", expanded ? S.taskCollapse : S.taskExpand);
  };

  taskBtn.addEventListener("click", () => {
    if (tappable) opts.onInsert(text);
    else {
      expanded = !expanded;
      applyExpand();
    }
  });
  expandBtn.addEventListener("click", () => {
    expanded = !expanded;
    applyExpand();
  });

  function showBubble(label: string): void {
    bubble.textContent = label;
    bubble.hidden = false;
    if (bubbleTimer !== null) opts.timers.clear(bubbleTimer);
    bubbleTimer = opts.timers.set(() => {
      bubble.hidden = true;
      bubbleTimer = null;
    }, BUBBLE_MS);
  }

  return {
    root,
    render(s) {
      clear(dotsRow);
      for (const d of dots(s.areas, s.area_current)) {
        const b = el("button", { class: `cy-dot is-${d.kind}`, type: "button", "aria-label": d.label });
        b.addEventListener("click", () => showBubble(d.label));
        dotsRow.append(b);
      }
      const t = taskLine(s.challenge);
      task.hidden = t === null;
      if (t) {
        if (t.text !== text) expanded = false;
        text = t.text;
        tappable = t.tappable;
        taskText.textContent = t.text;
        taskBtn.classList.toggle("is-tappable", t.tappable);
        taskBtn.title = t.tappable ? S.taskInsert : "";
        applyExpand();
      }
    },
  };
}
