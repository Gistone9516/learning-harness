// 시트: 판정, 입력, 주 버튼 하나, 더보기(WB-8 이하). 내용은 sheet-model.ts가 정하고 여기서는 그대로 그린다.
// 입력 칸은 한 번만 만들고 값만 맞춘다. 다시 그려도 초점과 조합 중인 글자를 잃지 않게 하기 위해서다.

import { isSubmitKey } from "../chrome-model";
import type { Controller } from "../controller";
import {
  allowsTopic,
  comparisonOf,
  deriveSheet,
  isSandbox,
  menuItems,
  TOPIC_MAX,
  runsView,
  type MenuItemId,
  type SheetModel,
} from "../sheet-model";
import { S } from "../strings.ko";
import type { CycleState } from "../types";
import { splitTerms } from "../term-model";
import { arrivalKey, hasDetails, keepExpanded } from "../arrival-model";
import { lsInsert } from "../chrome-model";
import { otherModeUrl } from "../route-model";
import { parseSqlTable, previewTable } from "../sql-table-model";
import { tableEl } from "./sql-table";
import { clear, el } from "./dom";
import { appendTermText, type TermBubble } from "./term-bubble";

export interface Sheet {
  root: HTMLElement;
  /** 손잡이 요소. 접힘과 펼침은 screen이 정한다 */
  handle: HTMLElement;
  textarea: HTMLTextAreaElement;
  render(s: CycleState): void;
}

export interface SheetOpts {
  /** WB-31 관련 파일 경로를 탭하면 터미널 입력줄에 글자를 넣는다 */
  onInsert: (text: string) => void;
}

export function createSheet(ctrl: Controller, bubble: TermBubble, opts: SheetOpts): Sheet {
  const handle = el("button", { class: "cy-handle", type: "button", "aria-label": S.sheetHandle }, el("span", { class: "cy-handle-bar" }));
  // WB-35 샌드박스에서만 보이는 VM 되돌리기. 메뉴 안이 아니라 시트 위쪽에 바로 둔다(확인은 한 번)
  const sbxReset = el("button", { class: "cy-reset-small", type: "button" }, S.menuResetVm);
  const sbxYes = el("button", { class: "cy-btn-small", type: "button" }, S.resetConfirmYes);
  const sbxNo = el("button", { class: "cy-btn-small is-quiet", type: "button" }, S.btnCancel);
  const sbxAsk = el("span", { class: "cy-reset-ask", hidden: true }, S.resetConfirm, sbxYes, sbxNo);
  const sbxRow = el("div", { class: "cy-reset-row", hidden: true }, sbxReset, sbxAsk);
  const topLine = el("div", { class: "cy-top" });
  const arrivalBox = el("div", { class: "cy-arrival", hidden: true });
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
  const topicCancel = el("button", { class: "cy-btn-small is-quiet", type: "button", hidden: true }, S.btnCancel);
  const primary = el("button", { class: "cy-primary", type: "button" });
  const dotsBusy = el("span", { class: "cy-wait", hidden: true }, el("i"), el("i"), el("i"));
  const actions = el("div", { class: "cy-actions" }, menuBtn, topicCancel, primary, dotsBusy);
  const root = el("section", { class: "cy-sheet" }, handle, sbxRow, topLine, arrivalBox, hint, confirm, compare, runsBtn, runsList, label, textarea, actions, menu);

  let cur: CycleState | null = null;
  let model: SheetModel | null = null;
  let runsOpen = false;
  const expandedRuns = new Set<string>();
  let resetAsk = false;
  // 판정과 힌트 칸은 내용이 바뀔 때만 다시 만든다. 입력 중에 다시 그려도 열어 둔 말풍선이 사라지지 않게 하기 위해서다
  let topSig = "";
  let hintSig = "";
  let arrivalSig = "";
  let arrivalOpen = false;
  let hadText = false;

  const slot = (): "main" | "dispute" | "topic" => (model?.topic ? "topic" : model?.disputing ? "dispute" : "main");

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
  sbxReset.addEventListener("click", () => {
    sbxAsk.hidden = false;
    sbxReset.hidden = true;
  });
  const closeSbxAsk = (): void => {
    sbxAsk.hidden = true;
    sbxReset.hidden = false;
  };
  sbxNo.addEventListener("click", closeSbxAsk);
  sbxYes.addEventListener("click", () => {
    closeSbxAsk();
    void ctrl.resetVm();
  });
  topicCancel.addEventListener("click", () => ctrl.cancel());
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
    if (id === "switch_mode") {
      // WB-28a 다른 모드는 다른 상태라서 주소를 바꿔 새로 연다
      const to = otherModeUrl(location.pathname);
      if (to) location.assign(to);
      return;
    }
    menu.hidden = true;
    // WB-34 오늘 수업 칸이 열리면 바로 쓸 수 있게 초점을 준다
    void ctrl.pickMenu(id).then(() => {
      if (id === "topic") textarea.focus();
    });
  }

  /** 좋았던 점과 더 볼 곳을 이어진 한 문단으로. 문장 안의 용어는 누를 수 있다(WB-9, WB-23) */
  function verdictParagraph(good: string, look: string | null, terms: string[]): HTMLElement {
    const para = el("p", { class: "cy-vtext" });
    appendTermText(para, good, splitTerms(good, terms), "good", bubble);
    if (look !== null) {
      para.append(" ");
      appendTermText(para, look, splitTerms(look, terms), "look", bubble);
    }
    return para;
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
      // WB-9 판정 값 한 줄, 그 아래 좋았던 점에서 더 볼 곳으로 이어지는 한 문단, 보류 안내
      topLine.append(
        el("div", { class: "cy-vrow cy-vhead" }, el("span", { class: `cy-vdot is-${t.verdict}` }), el("span", { class: "cy-vword" }, t.label)),
        verdictParagraph(t.good, t.look, t.terms),
      );
      if (t.holdNote) topLine.append(el("div", { class: "cy-faint cy-vrow" }, t.holdNote));
    }
  }

  /** WB-26 도착 카드. 요약은 늘 보이고 자세히를 누르면 제목과 본문이 펼쳐진다. 새 도착지 설명은 접힌 채 시작한다 */
  function renderArrival(m: SheetModel, force = false): void {
    const a = m.arrival;
    const sig = arrivalKey(a);
    if (sig === arrivalSig && !force) return;
    arrivalOpen = keepExpanded(arrivalSig, sig, arrivalOpen);
    arrivalSig = sig;
    bubble.close();
    clear(arrivalBox);
    arrivalBox.hidden = a === null;
    if (a === null) return;
    const head = el("div", { class: "cy-arrival-head" }, el("span", { class: "cy-arrival-label" }, S.arrivalLabel));
    const sum = el("p", { class: "cy-arrival-sum" });
    appendTermText(sum, a.summary, splitTerms(a.summary, a.terms), "arrival-sum", bubble);
    arrivalBox.append(head, sum);
    if (!hasDetails(a)) return;
    const toggle = el("button", { class: "cy-more-link", type: "button" }, arrivalOpen ? S.arrivalLess : S.arrivalMore);
    toggle.addEventListener("click", () => {
      arrivalOpen = !arrivalOpen;
      renderArrival(m, true);
    });
    arrivalBox.append(toggle);
    if (!arrivalOpen) return;
    const list = el("div", { class: "cy-arrival-list" });
    // WB-31 고정 칸은 sections 앞에 둔다. 값이 없는 칸은 두지 않는다. 문단은 flex가 아니다(WB-9)
    if (a.usage) {
      list.append(el("div", { class: "cy-arrival-sec" }, el("div", { class: "cy-arrival-title" }, S.arrivalUsage), el("p", { class: "cy-arrival-body" }, a.usage)));
    }
    if (a.files && a.files.length > 0) {
      const files = el("div", { class: "cy-arrival-sec" }, el("div", { class: "cy-arrival-title" }, S.arrivalFiles));
      for (const f of a.files) {
        const pathBtn = el("button", { class: "cy-file-path", type: "button" }, f.path);
        pathBtn.addEventListener("click", () => opts.onInsert(lsInsert(f.path)));
        files.append(el("div", { class: "cy-file" }, pathBtn, el("span", { class: "cy-file-about" }, f.about)));
      }
      list.append(files);
    }
    a.sections.forEach((sec, i) => {
      const body = el("p", { class: "cy-arrival-body" });
      appendTermText(body, sec.body, splitTerms(sec.body, a.terms), `arrival-${i}`, bubble);
      list.append(el("div", { class: "cy-arrival-sec" }, el("div", { class: "cy-arrival-title" }, sec.title), body));
    });
    arrivalBox.append(list);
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
      // WB-37 SQL 결과는 표로 그린다
      const out = r.table ? tableEl(r.table) : el("pre", { class: "cy-run-out" }, r.lines.join("\n"));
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
    const items = menuItems(s, allowsTopic(s));
    // 샌드박스처럼 항목이 없으면 더보기 자체를 두지 않는다
    menuBtn.hidden = items.length === 0;
    if (items.length === 0) menu.hidden = true;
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
    for (const it of items) {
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
    renderArrival(m);
    renderHint(m);
    confirm.hidden = !m.confirmReveal;
    sbxRow.hidden = !isSandbox(s);
    topicCancel.hidden = !m.topic;
    // WB-34 오늘 수업은 60자까지
    if (m.topic) textarea.setAttribute("maxlength", String(TOPIC_MAX));
    else textarea.removeAttribute("maxlength");

    compare.hidden = m.comparison === null;
    clear(compare);
    if (m.comparison) {
      const c = s.phase === "warmup_result" ? comparisonOf(s) : m.comparison;
      compare.append(
        el("div", { class: "cy-cmp-h" }, S.comparePrediction),
        el("pre", { class: "cy-cmp-b" }, c.prediction),
        el("div", { class: "cy-cmp-h" }, S.compareResult),
      );
      // WB-37 실행 결과가 SQL 표면 마지막 실행의 전체 출력으로 표를 그린다
      const last = s.runs.length > 0 ? parseSqlTable(s.runs[s.runs.length - 1].output) : null;
      if (last && c.resultLines.length > 0) compare.append(tableEl(previewTable(last, false).table));
      else compare.append(el("pre", { class: "cy-cmp-b" }, c.resultLines.length > 0 ? c.resultLines.join("\n") : S.compareNoRun));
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
