// 상단 줄: 진행 점(WB-6)과 과제 한 줄(WB-7).

import { BUBBLE_MS, dots, insertText, starsLine, taskLine } from "../chrome-model";
import { S } from "../strings.ko";
import type { Timers } from "../timers";
import type { CycleState } from "../types";
import { clear, el } from "./dom";

export interface Header {
  root: HTMLElement;
  /** WB-32 디렉터리 지도 버튼. 진행률 점 줄 오른쪽, 전체 화면 버튼 왼쪽에 놓인다 */
  mapBtn: HTMLElement;
  render(s: CycleState): void;
}

export function createHeader(opts: { timers: Timers; onInsert: (text: string) => void }): Header {
  const dotsRow = el("div", { class: "cy-dots" });
  const mapBtn = el("button", { class: "cy-map-btn", type: "button", "aria-label": S.mapOpen, hidden: true }, "⌗");
  // WB-34 오늘 수업이 있으면 진행률 점 줄 아래에 옅은 한 줄. 입력 모드에서는 css가 숨긴다
  const topicLine = el("div", { class: "cy-topic", hidden: true });
  const bubble = el("div", { class: "cy-bubble", hidden: true });
  const taskText = el("span", { class: "cy-task-text" });
  const taskBtn = el("button", { class: "cy-task", type: "button" }, taskText);
  // WB-30 중요도 별. 굵게 쓰지 않는다(WB-22)
  const starsBtn = el("button", { class: "cy-stars", type: "button", hidden: true });
  const expandBtn = el("button", { class: "cy-expand", type: "button", "aria-label": S.taskExpand }, "⌄");
  const task = el("div", { class: "cy-task-row" }, taskBtn, starsBtn, expandBtn);
  const root = el("header", { class: "cy-header" }, dotsRow, mapBtn, topicLine, bubble, task);

  let tappable = false;
  let expanded = false;
  let text = "";
  let insert = "";
  let starsLabel = "";
  let bubbleTimer: unknown = null;

  const applyExpand = (): void => {
    taskText.classList.toggle("is-open", expanded);
    expandBtn.setAttribute("aria-label", expanded ? S.taskCollapse : S.taskExpand);
  };

  taskBtn.addEventListener("click", () => {
    if (tappable) opts.onInsert(insert);
    else {
      expanded = !expanded;
      applyExpand();
    }
  });
  starsBtn.addEventListener("click", () => showBubble(starsLabel));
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
    mapBtn,
    render(s) {
      clear(dotsRow);
      // WB-35 샌드박스에는 진행률 점이 없다
      for (const d of s.phase === "sandbox" ? [] : dots(s.areas, s.area_current)) {
        const b = el("button", { class: `cy-dot is-${d.kind}`, type: "button", "aria-label": d.label });
        b.addEventListener("click", () => showBubble(d.label));
        dotsRow.append(b);
      }
      topicLine.textContent = s.topic?.text ?? "";
      topicLine.hidden = !s.topic?.text || s.phase === "sandbox";
      const stars = starsLine(s.challenge);
      starsBtn.hidden = stars === null;
      if (stars) {
        starsLabel = stars.label;
        starsBtn.textContent = "★".repeat(stars.count);
        starsBtn.setAttribute("aria-label", stars.label);
      }
      const t = taskLine(s.challenge, s.phase);
      task.hidden = t === null;
      if (t) {
        if (t.text !== text) expanded = false;
        text = t.text;
        insert = s.challenge ? insertText(s.challenge) : t.text;
        tappable = t.tappable;
        taskText.textContent = t.text;
        taskBtn.classList.toggle("is-tappable", t.tappable);
        taskBtn.title = t.tappable ? S.taskInsert : "";
        applyExpand();
      }
    },
  };
}
