// 시트: 판정, 입력, 주 버튼 하나, 더보기(WB-8 이하). 내용은 sheet-model.ts가 정하고 여기서는 그대로 그린다.
// 입력 칸은 한 번만 만들고 값만 맞춘다. 다시 그려도 초점과 조합 중인 글자를 잃지 않게 하기 위해서다.

import { isSubmitKey } from "../chrome-model";
import type { Controller } from "../controller";
import {
  comparisonOf,
  deriveSheet,
  menuItems,
  runsView,
  type MenuItemId,
  type SheetModel,
} from "../sheet-model";
import { S } from "../strings.ko";
import type { CycleState } from "../types";
import { splitTerms } from "../term-model";
import { clear, el } from "./dom";
import { appendTermText, type TermBubble } from "./term-bubble";

export interface Sheet {
  root: HTMLElement;
  /** 손잡이 요소. 접힘과 펼침은 screen이 정한다 */
  handle: HTMLElement;
  textarea: HTMLTextAreaElement;
  render(s: CycleState): void;
}

export function createSheet(ctrl: Controller, bubble: TermBubble): Sheet {
  const handle = el("button", { class: "cy-handle", type: "button", "aria-label": S.sheetHandle }, el("span", { class: "cy-handle-bar" }));
  const topLine = el("div", { class: "cy-top" });
  const hint = el("div", { class: "cy-hint", hidden: true });
  const confirmText = el("span", {}, S.revealConfirm);
  const confirmYes = el("button", { class: "cy-btn-small", type: "button" }, S.revealYes);
  const confirmNo = el("button", { class: "cy-btn-small is-quiet", type: "button" }, S.btnCancel);
  const confirm = el("div", { class: "cy-confirm", hidden: true }, confirmText, confirmYes, confirmNo);
  const compare = el("div", { class: "cy-compare", hidden: true });
  const runsBtn = el("button", { class: "cy-runs-toggle", type: "button", hidden: true });
  const runsList = el("div", { class: "cy-runs", hidden: true });
  const label = el("label", { class: "cy-label", hidden: true });
  const textarea = el("textarea", { class: "cy-textarea", rows: "3", hidden: true });
  const menuBtn = el("button", { class: "cy-more", type: "button", "aria-label": S.menuLabel }, "⋯");
  const menu = el("div", { class: "cy-menu", hidden: true });
  const primary = el("button", { class: "cy-primary", type: "button" });
  const dotsBusy = el("span", { class: "cy-wait", hidden: true }, el("i"), el("i"), el("i"));
  const actions = el("div", { class: "cy-actions" }, menuBtn, primary, dotsBusy);
  const root = el("section", { class: "cy-sheet" }, handle, topLine, hint, confirm, compare, runsBtn, runsList, label, textarea, actions, menu);

  let cur: CycleState | null = null;
  let model: SheetModel | null = null;
  let runsOpen = false;
  const expandedRuns = new Set<string>();
  let resetAsk = false;
  // 판정과 힌트 칸은 내용이 바뀔 때만 다시 만든다. 입력 중에 다시 그려도 열어 둔 말풍선이 사라지지 않게 하기 위해서다
  let topSig = "";
  let hintSig = "";
  let hadText = false;

  const slot = (): "main" | "dispute" => (model?.disputing ? "dispute" : "main");

  textarea.addEventListener("input", () => {
    ctrl.setInput(slot(), textarea.value);
    // WB-8a 입력이 비었는지가 바뀌면 주 버튼 글자가 바뀌어야 하므로 다시 그린다
    const has = textarea.value.trim().length > 0;
    if (has !== hadText) {
      hadText = has;
      if (cur) render(cur);
    }
  });
  textarea.addEventListener("keydown", (e) => {
    // WB-19 한글 조합 중의 Enter는 무시한다. 조합이 아닌 Enter는 주 버튼과 같다. 다음 버튼은 입력과 무관하므로 제외한다
    if (!isSubmitKey(e)) return;
    const p = model?.primary;
    if (p && !p.locked && p.kind !== "next") {
      e.preventDefault();
      void ctrl.pressPrimary(p.kind);
    }
  });
  primary.addEventListener("click", () => {
    if (model?.primary && !model.primary.locked) void ctrl.pressPrimary(model.primary.kind);
  });
  confirmYes.addEventListener("click", () => void ctrl.confirmReveal());
  confirmNo.addEventListener("click", () => ctrl.cancel());
  runsBtn.addEventListener("click", () => {
    runsOpen = !runsOpen;
    if (cur) render(cur);
  });
  menuBtn.addEventListener("click", () => {
    menu.hidden = !menu.hidden;
    resetAsk = false;
    if (cur) render(cur);
  });

  function pickMenu(id: MenuItemId): void {
    if (id === "reset_vm") {
      // 확인을 한 번 받는다(WB-20)
      resetAsk = true;
      if (cur) render(cur);
      return;
    }
    menu.hidden = true;
    void ctrl.pickMenu(id);
  }

  /** 이름표와 문장 한 줄. 문장 안의 용어는 누를 수 있다(WB-9, WB-23) */
  function labelRow(name: string, text: string, terms: string[], slotName: string): HTMLElement {
    const body = el("span", { class: "cy-vtext" });
    appendTermText(body, text, splitTerms(text, terms), slotName, bubble);
    return el("div", { class: "cy-vrow" }, el("span", { class: "cy-vlabel" }, name), body);
  }

  function renderTop(m: SheetModel): void {
    const sig = JSON.stringify(m.top);
    if (sig === topSig) return;
    topSig = sig;
    bubble.close();
    clear(topLine);
    const t = m.top;
    topLine.hidden = t.kind === "none";
    topLine.classList.toggle("cy-verdict", t.kind === "verdict");
    if (t.kind === "text") topLine.append(el("span", { class: "cy-top-text" }, t.text));
    if (t.kind === "verdict") {
      // WB-9 세 줄: 판정 한 단어, 좋았던 점, 더 볼 곳(없으면 줄을 두지 않음), 보류 안내
      topLine.append(
        el("div", { class: "cy-vrow cy-vhead" }, el("span", { class: `cy-vdot is-${t.verdict}` }), el("span", { class: "cy-vword" }, t.label)),
        labelRow(S.labelGood, t.good, t.terms, "good"),
      );
      if (t.look !== null) topLine.append(labelRow(S.labelLook, t.look, t.terms, "look"));
      if (t.holdNote) topLine.append(el("div", { class: "cy-faint cy-vrow" }, t.holdNote));
    }
  }

  function renderHint(m: SheetModel): void {
    const sig = JSON.stringify([m.hintText, m.hintTerms]);
    hint.hidden = m.hintText === null;
    if (sig === hintSig) return;
    hintSig = sig;
    bubble.close();
    clear(hint);
    if (m.hintText !== null) appendTermText(hint, m.hintText, splitTerms(m.hintText, m.hintTerms), "hint", bubble);
  }

  function renderRuns(s: CycleState, m: SheetModel): void {
    runsBtn.hidden = !m.showRunsSummary;
    runsBtn.textContent = S.runsCount(m.runsCount);
    runsList.hidden = !(m.showRunsSummary && runsOpen);
    clear(runsList);
    if (runsList.hidden) return;
    for (const r of runsView(s.runs, expandedRuns)) {
      const out = el("pre", { class: "cy-run-out" }, r.lines.join("\n"));
      const box = el("div", { class: "cy-run" }, el("code", { class: "cy-run-cmd" }, r.cmd), out);
      if (r.hasMore) {
        const more = el("button", { class: "cy-more-link", type: "button" }, r.expanded ? S.runLess : S.runMore);
        more.addEventListener("click", () => {
          if (expandedRuns.has(r.id)) expandedRuns.delete(r.id);
          else expandedRuns.add(r.id);
          if (cur) render(cur);
        });
        box.append(more);
      }
      runsList.append(box);
    }
  }

  function renderMenu(s: CycleState): void {
    clear(menu);
    if (menu.hidden) return;
    if (resetAsk) {
      const yes = el("button", { class: "cy-btn-small", type: "button" }, S.resetConfirmYes);
      const no = el("button", { class: "cy-btn-small is-quiet", type: "button" }, S.btnCancel);
      yes.addEventListener("click", () => {
        menu.hidden = true;
        resetAsk = false;
        void ctrl.resetVm();
        if (cur) render(cur);
      });
      no.addEventListener("click", () => {
        resetAsk = false;
        if (cur) render(cur);
      });
      menu.append(el("div", { class: "cy-menu-ask" }, S.resetConfirm), el("div", { class: "cy-menu-row" }, yes, no));
      return;
    }
    for (const it of menuItems(s)) {
      const b = el("button", { class: "cy-menu-item", type: "button" }, it.label);
      b.addEventListener("click", () => pickMenu(it.id));
      menu.append(b);
    }
  }

  function render(s: CycleState): void {
    cur = s;
    const m = deriveSheet(s, ctrl.getUi(), ctrl.getInput("main"));
    model = m;
    renderTop(m);

    renderHint(m);
    confirm.hidden = !m.confirmReveal;

    compare.hidden = m.comparison === null;
    clear(compare);
    if (m.comparison) {
      const c = s.phase === "warmup_result" ? comparisonOf(s) : m.comparison;
      compare.append(
        el("div", { class: "cy-cmp-h" }, S.comparePrediction),
        el("pre", { class: "cy-cmp-b" }, c.prediction),
        el("div", { class: "cy-cmp-h" }, S.compareResult),
        el("pre", { class: "cy-cmp-b" }, c.resultLines.length > 0 ? c.resultLines.join("\n") : S.compareNoRun),
      );
    }

    renderRuns(s, m);

    const showInput = m.inputTitle !== null;
    label.hidden = !showInput;
    textarea.hidden = !showInput;
    label.textContent = m.inputTitle ?? "";
    // 입력 칸 값은 컨트롤러가 가진 값과 다를 때만 맞춘다. 같으면 건드리지 않아 커서 위치를 지킨다
    const want = ctrl.getInput(slot());
    if (textarea.value !== want) textarea.value = want;
    hadText = slot() === "main" ? want.trim().length > 0 : hadText;

    const p = m.primary;
    primary.hidden = p === null || p.locked;
    dotsBusy.hidden = !(p !== null && p.locked);
    if (p) {
      primary.textContent = p.label;
      primary.dataset.kind = p.kind;
    }
    renderMenu(s);
  }

  return { root, handle, textarea, render };
}
