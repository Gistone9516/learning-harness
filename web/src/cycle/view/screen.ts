// 사이클 화면 뼈대: 상단 줄, 터미널, 시트를 묶고 WebSocket과 store를 잇는다(WB-3 이하).
// 판단은 순수 모듈에 있고 여기서는 이벤트를 걸고 값을 적용한다.

import type { Api } from "../api";
import { createController } from "../controller";
import { createDraftStore } from "../draft";
import { createKeyPad } from "../keypad";
import { isWide, sheetHeightPx, TAIL_LINES } from "../keyboard";
import { selectionContext, selectionTerm } from "../term-model";
import { arrivalArrived, challengePresented, nextOpen, swipeStep, tapStep, verdictArrived, type SheetStep } from "../sheet-open";

/** 손잡이를 이만큼 밀어야 단계가 바뀐다 */
const SWIPE_PX = 30;
import { createSocket, wsUrl } from "../socket";
import { S } from "../strings.ko";
import type { Store } from "../store";
import type { Timers } from "../timers";
import type { CycleState } from "../types";
import { fontSizeFor, mountTerminal } from "../../parts/terminal";
import { el } from "./dom";
import { createHeader } from "./header";
import { createKeyBar } from "./keys";
import { createNotice } from "./notice";
import { ANCHOR_ATTR, createTermBubble } from "./term-bubble";
import { createSheet } from "./sheet";
import { bindViewport, type ViewportInfo } from "./viewport";

export interface ScreenDeps {
  subject: string;
  api: Api;
  store: Store;
  timers: Timers;
  getToken: () => string | null;
  onAuthLost: () => void;
}

export function mountScreen(root: HTMLElement, deps: ScreenDeps): () => void {
  const { store, timers } = deps;
  store.reset();

  const drafts = createDraftStore(localStorage, timers);
  const ctrl = createController({
    subject: deps.subject,
    api: deps.api,
    store,
    drafts,
    timers,
    onAuthLost: deps.onAuthLost,
    onMessage: (t) => store.pushNote(t),
  });
  const pad = createKeyPad();

  const termHost = el("div", { class: "cy-term" });
  const header = createHeader({ timers, onInsert: (t) => term.insert(t) });
  const notice = createNotice({ store, timers, onRetryReset: () => void ctrl.resetVm() });
  const bubble = createTermBubble({ api: deps.api, subject: deps.subject });
  const sheet = createSheet(ctrl, bubble);
  // WB-24 터미널 위 오른쪽의 뜻 보기. 글자를 골랐을 때만 보인다
  const lookup = el("button", { class: "cy-lookup", type: "button", hidden: true, [ANCHOR_ATTR]: "1" }, S.termLookup);
  const termWrap = el("div", { class: "cy-termwrap" }, termHost, lookup);
  const keyBar = createKeyBar(pad, (d) => socket.send({ t: "in", d }));
  const body = el("div", { class: "cy-body" }, notice.root, termWrap);
  // WB-4a 시트에 설명을 쓰는 동안 터미널이 숨으므로 출력 끝 몇 줄을 시트 위쪽에 고정해 보여 준다
  const tail = el("pre", { class: "cy-tail" });
  sheet.root.insertBefore(tail, sheet.root.children[1] ?? null);
  const frame = el("div", { class: "cy-frame" }, header.root, body, keyBar.root, sheet.root);
  root.replaceChildren(frame);

  const term = mountTerminal(termHost, { fontSize: fontSizeFor(isWide(window.innerWidth)) });
  term.onData((d) => socket.send({ t: "in", d: pad.filter(d) }));
  term.onResize((cols, rows) => socket.send({ t: "resize", cols, rows }));
  term.onSelectionChange(() => {
    const has = selectionTerm(term.getSelection()) !== null;
    lookup.hidden = !has;
    if (!has) bubble.close();
  });
  lookup.addEventListener("click", () => {
    const picked = selectionTerm(term.getSelection());
    if (picked === null) return;
    bubble.toggle(lookup, `term:${picked}`, picked, selectionContext(term.getSelectionLine()));
  });

  const socket = createSocket({
    url: wsUrl(location, deps.subject),
    getToken: deps.getToken,
    timers,
    handlers: {
      onOpen: () => {
        store.beginConnection();
        // 서버가 최근 출력을 다시 보내므로 비우고 받는다(SV-7). 연결 전 resize는 버려졌으니 크기를 다시 알린다.
        term.reset();
        term.fit();
      },
      onDown: () => store.pushNote(S.socketDown),
      onMessage: (m) => {
        switch (m.t) {
          case "out": return term.write(m.d);
          case "state": store.applyState(m.s, m.rev); return;
          case "run": return store.addRun(m.r);
          case "vm": return store.setVm(m.v, m.detail);
          case "note": store.pushNote(m.d); return;
        }
      },
    },
  });

  // 시트 접힘과 펼침(WB-4)
  let open = false;
  let full = false;
  let vp: ViewportInfo = { keyboardUp: false, input: null, visibleHeight: window.innerHeight, windowHeight: window.innerHeight };
  let prev: CycleState | null = null;

  const layout = (): void => {
    const wide = isWide(window.innerWidth);
    frame.classList.toggle("is-wide", wide);
    const h = sheetHeightPx({ open, keyboardUp: vp.keyboardUp, windowHeight: vp.windowHeight, visibleHeight: vp.visibleHeight });
    frame.style.setProperty("--sheet-h", wide ? "auto" : `${h}px`);
    sheet.root.classList.toggle("is-open", open || wide);
    // WB-4c 전체 단계는 시트를 터미널 위에 얹는다. 머리는 가리지 않는다
    const isFull = full && open && !wide && !vp.keyboardUp;
    sheet.root.classList.toggle("is-full", isFull);
    frame.style.setProperty("--hdr-h", `${header.root.offsetHeight}px`);
    // WB-4a 보조 키는 터미널에 칠 때만 보인다
    keyBar.root.hidden = !(vp.keyboardUp && !wide && vp.input !== "sheet");
    // 터미널은 남은 높이를 쓰므로 레이아웃이 자리를 잡은 뒤 크기를 맞춘다. 시트 입력 중에는 터미널이 숨어 있어 맞추지 않는다
    // 전체 단계에서는 터미널이 시트 아래에 가려지므로 크기를 그대로 둔다(내렸을 때 줄이 흔들리지 않게)
    if (isFull) return;
    if (vp.input !== "sheet") requestAnimationFrame(() => term.fit());
    else tail.textContent = term.tailLines(TAIL_LINES).join("\n");
  };

  const setOpen = (ev: Parameters<typeof nextOpen>[1]): void => {
    open = nextOpen(open, ev);
    if (!open) full = false;
    layout();
  };
  const setStep = (s: SheetStep): void => {
    open = s !== "collapsed";
    full = s === "full";
    layout();
  };
  const step = (): SheetStep => (!open ? "collapsed" : full ? "full" : "open");
  // 손잡이를 밀어 오르내린다. 밀었으면 뒤따르는 click은 무시한다
  let swipeY: number | null = null;
  let swiped = false;
  sheet.handle.addEventListener("touchstart", (e) => {
    swipeY = e.touches[0]?.clientY ?? null;
    swiped = false;
  }, { passive: true });
  sheet.handle.addEventListener("touchend", (e) => {
    const y = e.changedTouches[0]?.clientY;
    if (swipeY === null || y === undefined || Math.abs(y - swipeY) < SWIPE_PX) return;
    swiped = true;
    setStep(swipeStep(step(), y < swipeY ? "up" : "down"));
  }, { passive: true });
  sheet.handle.addEventListener("click", () => {
    if (swiped) {
      swiped = false;
      return;
    }
    setStep(tapStep(step()));
  });
  sheet.textarea.addEventListener("focus", () => setOpen("focus_input"));

  const renderAll = (): void => {
    const snap = store.get();
    notice.render(snap);
    if (!snap.state) return;
    header.render(snap.state);
    sheet.render(snap.state);
    keyBar.sync();
    if (challengePresented(prev, snap.state)) setOpen("challenge_presented");
    else if (arrivalArrived(prev, snap.state)) setOpen("arrival_arrived");
    else if (verdictArrived(prev, snap.state)) setOpen("verdict_arrived");
    prev = snap.state;
  };
  const offStore = store.subscribe(renderAll);
  const offCtrl = ctrl.subscribe(renderAll);
  const offVp = bindViewport(frame, (v) => {
    vp = v;
    layout();
  });
  const onResize = (): void => layout();
  window.addEventListener("resize", onResize);
  layout();

  // 처음 상태. WebSocket의 state가 먼저 오면 이 응답은 버려진다
  void deps.api.state(deps.subject).then((r) => {
    if (r.ok) store.applyFetched(r.value);
    else if (r.error === "E_AUTH") deps.onAuthLost();
  });

  return () => {
    drafts.flush();
    offStore();
    offCtrl();
    offVp();
    window.removeEventListener("resize", onResize);
    socket.close();
    bubble.dispose();
    term.dispose();
  };
}
