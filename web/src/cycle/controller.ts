// 사이클 화면의 행동 처리. 입력 보존(WB-15), 마지막 행동 다시 보내기(WB-14), E_STALE과 E_BUSY 처리(WB-16),
// 실행 기록이 없을 때의 차단(WB-12), 이의와 정답 공개 확인(WB-8, WB-10)을 한곳에서 정한다.
// DOM을 모른다. api, store, 저장소, 타이머를 주입받아 그대로 테스트한다.

import type { Api, ApiFail } from "./api";
import type { DraftSlot, DraftStore } from "./draft";
import {
  allowsTopic,
  blockedForNoRun,
  canDispute,
  hintStep,
  TOPIC_MAX,
  type MenuItemId,
  type PrimaryKind,
  type SheetUi,
} from "./sheet-model";
import type { Store } from "./store";
import { S } from "./strings.ko";
import type { Timers } from "./timers";
import type { Action, CycleState } from "./types";

/** E_BUSY는 보이지 않게 1초 뒤 한 번 다시 보낸다(WB-16) */
export const BUSY_RETRY_MS = 1000;

export interface ControllerDeps {
  subject: string;
  api: Pick<Api, "act">;
  store: Store;
  drafts: DraftStore;
  timers: Timers;
  /** E_AUTH를 받았을 때. 토큰을 지우고 토큰 입력으로 돌아간다(WB-2) */
  onAuthLost: () => void;
  /** 화면에 한 줄로 알릴 말 */
  onMessage: (text: string) => void;
}

export interface Controller {
  /** 시트의 임시 상태. 입력 칸 글자와 이의, 정답 공개 확인 */
  getUi(): SheetUi;
  getInput(slot: DraftSlot): string;
  setInput(slot: DraftSlot, text: string): void;
  subscribe(fn: () => void): () => void;
  /** 주 버튼을 눌렀을 때 */
  pressPrimary(kind: PrimaryKind): Promise<void>;
  /** 더보기 항목을 골랐을 때 */
  pickMenu(id: MenuItemId): Promise<void>;
  /** 정답 공개 확인의 보기 */
  confirmReveal(): Promise<void>;
  /** 정답 공개 확인이나 이의 입력의 취소 */
  cancel(): void;
  /** VM 되돌리기 확인 뒤에 보낸다 */
  resetVm(): Promise<void>;
  /** 직접 행동 보내기 */
  send(action: Action, text?: string): Promise<void>;
}

export function createController(deps: ControllerDeps): Controller {
  const { subject, api, store, drafts, timers } = deps;
  const input: Record<DraftSlot, string> = {
    main: drafts.load(subject, "main"),
    dispute: drafts.load(subject, "dispute"),
    topic: drafts.load(subject, "topic"),
  };
  let ui: SheetUi = { disputing: false, confirmReveal: false };
  const subs = new Set<() => void>();
  const emit = (): void => subs.forEach((f) => f());

  /** 받아들여진 행동 뒤: 쓰던 입력을 비우고 시트의 임시 상태를 처음으로 돌린다 */
  function consumeInput(): void {
    input.main = "";
    input.dispute = "";
    drafts.clear(subject, "main");
    drafts.clear(subject, "dispute");
    ui = { disputing: false, confirmReveal: false };
  }

  function failMessage(f: ApiFail): string {
    switch (f.error) {
      case "E_NO_RUN": return S.needRun;
      case "E_PHASE": return S.errPhase;
      case "E_BAD_INPUT": return S.errBadInput;
      case "E_VM": return S.errVm;
      case "E_NETWORK": return S.networkError;
      default: return S.errInternal;
    }
  }

  async function dispatch(action: Action, text: string | undefined, retriedBusy: boolean): Promise<void> {
    const st = store.get().state;
    if (!st) return;
    const res = await api.act(subject, { seq: st.seq, action, ...(text !== undefined ? { text } : {}) });

    if (res.ok) {
      store.applyState(res.value, res.rev ?? 0);
      // 기본 문구로 끝난 응답은 받아들여진 행동이 아니므로 입력을 지우지 않는다(IF-24, WB-14)
      // 힌트와 정답 공개는 설명을 대신하지 않으므로 쓰던 설명을 남긴다(WB-15)
      const consumes = action === "submit" || action === "dispute" || action === "next";
      if (consumes && res.value.seq > st.seq && res.value.fallback === null) consumeInput();
      // 샌드박스의 review는 단계가 그대로라 seq가 오르지 않을 수 있다. 받아들여졌으면 쓰던 설명을 비운다(WB-35)
      else if (action === "review" && res.value.fallback === null) consumeInput();
      // 오늘 수업(WB-34)은 설명 입력을 건드리지 않고 자기 칸만 닫는다
      else if (action === "topic" && res.value.fallback === null) {
        input.topic = "";
        drafts.clear(subject, "topic");
        ui = { ...ui, topic: false };
      }
      emit();
      return;
    }
    switch (res.error) {
      case "E_AUTH":
        deps.onAuthLost();
        return;
      case "E_STALE":
        // 함께 온 상태로 다시 그리고 입력은 남긴다(WB-16)
        if (res.state) store.applyState(res.state, res.rev ?? 0);
        emit();
        return;
      case "E_BUSY":
        if (retriedBusy) {
          deps.onMessage(S.busy);
          return;
        }
        timers.set(() => void dispatch(action, text, true), BUSY_RETRY_MS);
        return;
      default:
        deps.onMessage(failMessage(res));
    }
  }

  async function send(action: Action, text?: string): Promise<void> {
    const st = store.get().state;
    if (!st) return;
    if (blockedForNoRun(st, action)) {
      deps.onMessage(S.needRun);
      return;
    }
    // 마지막 행동 기억. VM 되돌리기는 다시 보내기를 가로채지 않도록 제외한다
    if (action !== "reset_vm") store.setLastAction({ action, ...(text !== undefined ? { text } : {}) });
    await dispatch(action, text, false);
  }

  /** WB-14, 기억한 마지막 행동을 그대로 다시 보낸다. 기억이 없으면 단계에 맞는 기본 행동을 보낸다 */
  async function resend(st: CycleState): Promise<void> {
    const last = store.get().lastAction;
    if (last) {
      await send(last.action, last.text);
      return;
    }
    if (st.phase === "idle") await send("next");
    else if (st.phase === "sandbox") await send("review", input.main);
    else await send("submit", input.main);
  }

  return {
    getUi: () => ui,
    getInput: (slot) => input[slot],
    setInput(slot, text) {
      input[slot] = text;
      drafts.set(subject, slot, text);
    },
    subscribe(fn) {
      subs.add(fn);
      return () => subs.delete(fn);
    },
    send,
    async pressPrimary(kind) {
      const st = store.get().state;
      if (!st || st.busy) return;
      switch (kind) {
        case "send":
        case "final":
          // final_run의 submit은 본문이 없다
          return send("submit", kind === "send" ? input.main : undefined);
        case "next":
          return send("next");
        case "dispute":
          return send("dispute", input.dispute);
        case "review":
          return send("review", input.main);
        case "topic":
          return send("topic", input.topic.trim().slice(0, TOPIC_MAX));
        case "retry":
          return resend(st);
      }
    },
    async pickMenu(id) {
      const st = store.get().state;
      if (!st) return;
      if (id === "hint") {
        const step = hintStep(st);
        if (step.kind === "confirm") {
          ui = { ...ui, confirmReveal: true };
          emit();
        } else {
          await send(step.action);
        }
      } else if (id === "dispute") {
        if (canDispute(st)) {
          ui = { ...ui, disputing: true };
          emit();
        }
      } else if (id === "topic") {
        if (allowsTopic(st)) {
          // 값이 있으면 고치기 쉽게 지금 값을 채워 연다
          if (input.topic === "" && st.topic) input.topic = st.topic.text;
          ui = { ...ui, topic: true };
          emit();
        }
      }
      // reset_vm은 확인을 받는 view가 resetVm()을 부른다
    },
    async confirmReveal() {
      ui = { ...ui, confirmReveal: false };
      emit();
      await send("reveal_confirm");
    },
    cancel() {
      ui = { disputing: false, confirmReveal: false, topic: false };
      emit();
    },
    resetVm: () => send("reset_vm"),
  };
}
