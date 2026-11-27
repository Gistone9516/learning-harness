// 시트 상태 계산. CycleState와 화면 임시 상태에서 시트가 보일 모양을 정한다(web.md 5.1의 표, WB-8, WB-8a, WB-14).
// 입출력이 없는 순수 함수만 둔다. 그리는 쪽(view/sheet.ts)은 이 결과를 그대로 그린다.

import { S } from "./strings.ko";
import { parseSqlTable, previewTable, type SqlTable } from "./sql-table-model";
import type { Action, Arrival, CycleState, Phase, RunRecord, Verdict } from "./types";

/** 실행 단계: 과제가 제시되었고 판정 전(core.md 2.1) */
export const RUN_PHASES: readonly Phase[] = ["warmup_run", "unit_run", "combo_run"];
/** 판정 단계: 판정을 받았거나 받는 중 */
export const VERDICT_PHASES: readonly Phase[] = ["warmup_result", "unit_explain", "combo_explain", "why_answer"];

export const isRunPhase = (p: Phase): boolean => RUN_PHASES.includes(p);
export const isVerdictPhase = (p: Phase): boolean => VERDICT_PHASES.includes(p);

/** 시트 안에서만 쓰는 화면 임시 상태 */
export interface SheetUi {
  /** 이의 입력 중인가(WB-8) */
  disputing: boolean;
  /** 정답 공개 확인을 띄웠는가(WB-10) */
  confirmReveal: boolean;
  /** 오늘 수업 입력 칸을 열었는가(WB-34). 없으면 닫힘 */
  topic?: boolean;
}

export type PrimaryKind = "send" | "next" | "retry" | "dispute" | "final" | "review" | "topic";

export interface Primary {
  kind: PrimaryKind;
  label: string;
  /** busy일 때 잠긴다(WB-13) */
  locked: boolean;
}

export type TopLine =
  | { kind: "none" }
  | { kind: "text"; text: string }
  | {
      kind: "verdict";
      verdict: Verdict;
      label: string;
      /** WB-9 좋았던 점 */
      good: string;
      /** WB-9 더 볼 곳. null이면 줄을 두지 않는다 */
      look: string | null;
      /** WB-23 good과 look 안에서 누를 수 있는 용어 */
      terms: string[];
      holdNote: string | null;
    };

export interface Comparison {
  prediction: string;
  resultLines: string[];
}

export interface SheetModel {
  top: TopLine;
  /** WB-26 도착 카드. 도착지 설명이 없으면 null */
  arrival: Arrival | null;
  /** 힌트 칸 문장. 시트 맨 위 줄 바로 아래에 보인다 */
  hintText: string | null;
  /** WB-23 힌트 안에서 누를 수 있는 용어 */
  hintTerms: string[];
  inputTitle: string | null;
  primary: Primary | null;
  comparison: Comparison | null;
  /** 입력 칸 위의 실행 기록 n개 글자를 보이는가(WB-12) */
  showRunsSummary: boolean;
  runsCount: number;
  /** 이의 입력 모드가 실제로 적용되었는가 */
  disputing: boolean;
  /** 정답 공개 확인이 실제로 보이는가 */
  confirmReveal: boolean;
  /** 오늘 수업 입력 모드가 실제로 적용되었는가(WB-34) */
  topic: boolean;
}

/** WB-35 샌드박스 단계인가 */
export const isSandbox = (s: CycleState): boolean => s.phase === "sandbox";

/** WB-34 오늘 수업은 일반 모드에서만 받는다(IF-35) */
export const allowsTopic = (s: CycleState): boolean => !isSandbox(s);

/** WB-34 오늘 수업 글자 수 상한 */
export const TOPIC_MAX = 60;

export const canDispute = (s: CycleState): boolean =>
  isVerdictPhase(s.phase) && s.last_verdict !== null && !s.disputed && s.hint_rung !== 3; // CO-4a

/** 힌트 사다리를 쓸 수 있는가: 실행 단계와 판정 단계에서 hint_rung가 3 미만 */
export const canHint = (s: CycleState): boolean =>
  (isRunPhase(s.phase) || isVerdictPhase(s.phase)) && s.hint_rung < 3;

/** 힌트 사다리의 다음 걸음이 정답 공개인가. 확인을 거쳐 reveal_confirm을 보낸다(WB-10, core.md 2.2) */
export const nextHintIsReveal = (s: CycleState): boolean => canHint(s) && s.hint_rung === 2;

/**
 * WB-8a, 판정이 correct나 hold이거나 정답을 공개했으면 다음.
 * partial이면 입력 칸이 비었을 때 다음, 글자가 있으면 보내기. wrong이면 보내기.
 */
function judgeButton(s: CycleState, locked: boolean, hasText: boolean): Primary {
  const v = s.last_verdict?.verdict;
  if (v === "correct" || v === "hold" || s.hint_rung === 3) {
    return { kind: "next", label: S.btnNext, locked };
  }
  if (v === "partial" && !hasText) return { kind: "next", label: S.btnNext, locked };
  return { kind: "send", label: S.btnSend, locked };
}

/** 실행 단계의 주 버튼. 정답을 공개했으면 다음이다(WB-8a, CO-4) */
function runButton(s: CycleState, locked: boolean): Primary {
  return s.hint_rung === 3
    ? { kind: "next", label: S.btnNext, locked }
    : { kind: "send", label: S.btnSend, locked };
}

function verdictTop(s: CycleState): TopLine {
  const v = s.last_verdict;
  if (!v) return { kind: "none" };
  return {
    kind: "verdict",
    verdict: v.verdict,
    label: S.verdictLabel[v.verdict],
    good: v.good,
    look: v.look,
    terms: v.terms,
    holdNote: v.verdict === "hold" ? S.holdNote : null,
  };
}

/** WB-11, 예측과 마지막 실행 출력의 첫 3줄 */
export function comparisonOf(s: CycleState): Comparison {
  const last = s.runs.length > 0 ? s.runs[s.runs.length - 1] : null;
  return {
    prediction: s.prediction ?? "",
    resultLines: last ? last.output.split("\n").slice(0, 3) : [],
  };
}

type PhasePart = Pick<SheetModel, "top" | "inputTitle" | "primary" | "comparison">;

/** web.md 5.1 표를 코드로 옮긴 것. phase마다 시트 맨 위 줄, 입력 칸 제목, 주 버튼을 정한다 */
function byPhase(s: CycleState, locked: boolean, hasText: boolean): PhasePart {
  const none: TopLine = { kind: "none" };
  switch (s.phase) {
    case "idle":
      return { top: { kind: "text", text: S.preparing }, inputTitle: null, primary: null, comparison: null };
    case "warmup_predict":
    case "unit_predict":
      // WB-33 단위 예측은 워밍업 예측과 같은 시트다. 빈 문장도 보낼 수 있다
      return {
        top: { kind: "text", text: S.predictPrompt },
        inputTitle: S.titlePredict,
        primary: { kind: "send", label: S.btnSend, locked },
        comparison: null,
      };
    case "warmup_run":
      return {
        top: { kind: "text", text: S.comparePrompt },
        inputTitle: S.titleCompare,
        primary: runButton(s, locked),
        comparison: null,
      };
    case "warmup_result":
      return {
        top: verdictTop(s),
        inputTitle: null,
        primary: { kind: "next", label: S.btnNext, locked },
        comparison: comparisonOf(s),
      };
    case "unit_run":
    case "combo_run":
      return { top: none, inputTitle: S.titleExplain, primary: runButton(s, locked), comparison: null };
    case "unit_explain":
      // WB-33 예측한 단위면 판정 뒤에 예측과 실행 결과를 나란히 보인다(WB-11과 같은 부품)
      return {
        top: verdictTop(s),
        inputTitle: S.titleReexplain,
        primary: judgeButton(s, locked, hasText),
        comparison: s.challenge?.meta?.predict === true && s.prediction !== null ? comparisonOf(s) : null,
      };
    case "combo_explain":
      return { top: verdictTop(s), inputTitle: S.titleReexplain, primary: judgeButton(s, locked, hasText), comparison: null };
    case "why_answer":
      return { top: verdictTop(s), inputTitle: S.titleAnswer, primary: judgeButton(s, locked, hasText), comparison: null };
    case "final_run":
      return {
        top: s.notice ? { kind: "text", text: s.notice } : none,
        inputTitle: null,
        primary: { kind: "final", label: S.btnFinalDone, locked },
        comparison: null,
      };
    case "track_done":
      return { top: { kind: "text", text: S.trackDone }, inputTitle: null, primary: null, comparison: null };
    case "sandbox":
      // WB-35 설명 칸과 주 버튼 "방금 것 봐 줘" 하나. 판정과 도착지 카드는 일반 모드와 같은 부품이다
      return {
        top: verdictTop(s),
        inputTitle: S.titleSandbox,
        primary: { kind: "review", label: S.btnReview, locked },
        comparison: null,
      };
  }
}

/**
 * input은 기본 입력 칸에 든 글자다. WB-8a의 부분 판정에서 주 버튼을 가르는 데 쓴다.
 */
export function deriveSheet(s: CycleState, ui: SheetUi, input = ""): SheetModel {
  const base = byPhase(s, s.busy, input.trim().length > 0);
  let { top, inputTitle, primary } = base;

  // WB-8b 다음 말고 할 일이 없으면(맞음, 보류, 정답 공개 뒤) 입력 칸을 숨긴다.
  // 쓸 일이 없는 칸이 남아 있으면 다시 써야 하는지 헷갈리게 한다 (실제 화면 점검, 2026-11-26).
  // 부분 판정은 주 버튼이 다음이어도 다시 설명할 수 있으므로 입력 칸을 남긴다.
  // 다만 도착지 설명이 붙었으면 이미 도착지를 본 것이라 다시 설명할 이유가 없다(WB-27).
  const partialKeep =
    s.last_verdict?.verdict === "partial" && s.hint_rung !== 3 && s.phase !== "warmup_result" && s.arrival === null;
  if (s.arrival !== null && primary?.kind === "send") primary = { kind: "next", label: S.btnNext, locked: s.busy };
  if (primary?.kind === "next" && !partialKeep) inputTitle = null;

  // 이의 모드(WB-8): 입력 칸 제목과 주 버튼을 바꾼다
  const disputing = ui.disputing && canDispute(s);
  if (disputing) {
    inputTitle = S.titleDispute;
    primary = { kind: "dispute", label: S.btnDispute, locked: s.busy };
  }

  // fallback(WB-14): 맨 위 한 줄에 그 문구를 두고 주 버튼은 다시 보내기. 다른 모든 것보다 앞선다.
  // idle의 주 버튼 이름만 다시 시도다.
  if (s.fallback !== null && s.phase !== "track_done") {
    top = { kind: "text", text: s.fallback };
    primary = { kind: "retry", label: s.phase === "idle" ? S.btnRetryIdle : S.btnResend, locked: s.busy };
  }

  // 오늘 수업(WB-34): 입력 칸 하나와 보내기. 이의와 같은 방식으로 칸 제목과 주 버튼을 바꾼다
  const topic = ui.topic === true && allowsTopic(s);
  if (topic) {
    inputTitle = S.titleTopic;
    primary = { kind: "topic", label: S.btnSend, locked: s.busy };
  }

  return {
    top,
    arrival: s.arrival,
    hintText: s.hint_text && s.hint_text.length > 0 ? s.hint_text : null,
    hintTerms: s.hint_terms ?? [],
    inputTitle,
    primary,
    comparison: base.comparison,
    showRunsSummary: inputTitle !== null && s.phase !== "warmup_predict" && s.phase !== "unit_predict" && !topic,
    runsCount: s.runs.length,
    disputing,
    confirmReveal: ui.confirmReveal && nextHintIsReveal(s),
    topic,
  };
}

// 더보기 메뉴(WB-8)

export type MenuItemId = "hint" | "dispute" | "topic" | "switch_mode" | "reset_vm";

export interface MenuItem {
  id: MenuItemId;
  label: string;
}

/**
 * 지금 허용되는 행동만 돌려준다. VM 되돌리기는 일반 모드에서 언제나 있다.
 * 오늘 수업(WB-34)은 withTopic일 때만 더한다. 샌드박스의 VM 되돌리기는 시트 위쪽 작은 버튼이다(WB-35).
 * WB-28a 두 모드를 오가는 항목은 언제나 있다. 과목이 하나면 목록을 건너뛰어 다른 모드로 갈 길이 이것뿐이다.
 */
export function menuItems(s: CycleState, withTopic = false): MenuItem[] {
  if (isSandbox(s)) return [{ id: "switch_mode", label: S.menuToPractice }];
  const items: MenuItem[] = [];
  if (canHint(s)) items.push({ id: "hint", label: nextHintIsReveal(s) ? S.menuReveal : S.menuHint });
  if (canDispute(s)) items.push({ id: "dispute", label: S.menuDispute });
  if (withTopic) items.push({ id: "topic", label: S.menuTopic });
  items.push({ id: "switch_mode", label: S.menuToSandbox });
  items.push({ id: "reset_vm", label: S.menuResetVm });
  return items;
}

/** 힌트 항목을 골랐을 때 하는 일. 세 번째는 확인을 먼저 띄운다(WB-10) */
export function hintStep(s: CycleState): { kind: "send"; action: Action } | { kind: "confirm" } {
  return nextHintIsReveal(s) ? { kind: "confirm" } : { kind: "send", action: "hint" };
}

// 실행 기록(WB-12)

export const RUN_PREVIEW_LINES = 5;

export interface RunView {
  id: string;
  cmd: string;
  lines: string[];
  /** 접힌 줄이 더 있는가. 더 보기 글자를 보인다 */
  hasMore: boolean;
  expanded: boolean;
  /** WB-37 출력이 SQL 결과 표면 표로 보인다. 이때 lines 대신 이것을 그린다 */
  table: SqlTable | null;
}

/** 최근 기록이 위에 온다. 기록마다 명령 한 줄과 출력 앞 5줄(표면 앞 5행), 더 긴 출력은 더 보기로 접는다 */
export function runsView(runs: RunRecord[], expanded: ReadonlySet<string>): RunView[] {
  return [...runs].reverse().map((r) => {
    const all = r.output.length > 0 ? r.output.split("\n") : [];
    const open = expanded.has(r.id);
    const parsed = parseSqlTable(r.output);
    if (parsed) {
      const p = previewTable(parsed, open);
      return { id: r.id, cmd: r.cmd, lines: all, hasMore: p.hasMore, expanded: open, table: p.table };
    }
    return {
      id: r.id,
      cmd: r.cmd,
      lines: open ? all : all.slice(0, RUN_PREVIEW_LINES),
      hasMore: all.length > RUN_PREVIEW_LINES,
      expanded: open,
      table: null,
    };
  });
}

/** 실행 단계에서 보내기를 눌렀을 때 실행 기록이 없으면 서버까지 보내지 않는다(WB-12) */
export function blockedForNoRun(s: CycleState, action: Action): boolean {
  const needsRun = (action === "submit" && isRunPhase(s.phase)) || (action === "review" && isSandbox(s));
  return needsRun && s.runs.length === 0;
}
