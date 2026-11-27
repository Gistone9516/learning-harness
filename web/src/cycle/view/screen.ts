// 사이클 화면 뼈대: 상단 줄, 터미널, 시트를 묶고 WebSocket과 store를 잇는다(WB-3 이하).
// 판단은 순수 모듈에 있고 여기서는 이벤트를 걸고 값을 적용한다.

import type { Api } from "../api";
import { createController } from "../controller";
import { createDraftStore } from "../draft";
import { createKeyPad } from "../keypad";
import { isWide, SHEET_COLLAPSED_PX, sheetHeightPx, TAIL_LINES } from "../keyboard";
import { selectionContext, selectionTerm } from "../term-model";
import { arrivalArrived, challengePresented, dragHeight, DRAG_SNAP_PX, DRAG_TAP_PX, nextOpen, SHEET_TOP_GAP_PX, sheetOverlays, verdictArrived } from "../sheet-open";
import { createSocket, wsUrl } from "../socket";
import { S } from "../strings.ko";
import type { Store } from "../store";
import type { Timers } from "../timers";
import type { CycleState, Mode } from "../types";
import type { DirMapItem } from "../dir-map-model";
import { fontSizeFor, mountTerminal } from "../../parts/terminal";
import { el } from "./dom";
import { createDirMap } from "./dirmap";
import { historyInsert } from "../history-model";
import { paneAfterSwipe, paneOnEvent, swipeLocks, SWIPE_BLOCK_SELECTOR, type Pane } from "../pane-model";
import type { HistoryReply } from "../types";
import { createHistoryPane, createPaneBar } from "./history";
import { createHeader } from "./header";
import { createKeyBar } from "./keys";
import { createNotice } from "./notice";
import { ANCHOR_ATTR, createTermBubble } from "./term-bubble";
import { createSheet } from "./sheet";
import { bindViewport, type ViewportInfo } from "./viewport";
import { parseSqlTable, previewTable } from "../sql-table-model";
import { tableEl } from "./sql-table";
import { dropReplayReport } from "../term-report";

export interface ScreenDeps {
  subject: string;
  /** IF-28 화면 모드. 소켓 인증에 실린다(REST의 mode는 api가 붙인다) */
  mode: Mode;
  /** IF-37 과목의 디렉터리 지도. 비어 있으면 지도 버튼을 두지 않는다 */
  dirMap: DirMapItem[];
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
  const sheet = createSheet(ctrl, bubble, { onInsert: (t) => term.insert(t) });
  // WB-24 터미널 위 오른쪽의 뜻 보기. 글자를 골랐을 때만 보인다
  const lookup = el("button", { class: "cy-lookup", type: "button", hidden: true, [ANCHOR_ATTR]: "1" }, S.termLookup);
  const termWrap = el("div", { class: "cy-termwrap" }, termHost, lookup);
  const keyBar = createKeyBar(pad, (d) => socket.send({ t: "in", d }));
  const body = el("div", { class: "cy-body" }, notice.root, termWrap);
  // WB-4a 시트에 설명을 쓰는 동안 터미널이 숨으므로 출력 끝 몇 줄을 시트 위쪽에 고정해 보여 준다
  const tail = el("div", { class: "cy-tail" });
  sheet.root.insertBefore(tail, sheet.root.children[1] ?? null);
  // WB-4d 전체 화면. 휴대폰 브라우저의 주소 표시줄과 아래 바를 걷어 낸다. 지원하지 않는 브라우저에서는 숨긴다
  const fsBtn = el("button", { class: "cy-fs", type: "button", "aria-label": S.fullscreenOn, hidden: !document.fullscreenEnabled }, "⛶");
  const syncFs = (): void => {
    const on = document.fullscreenElement !== null;
    fsBtn.setAttribute("aria-label", on ? S.fullscreenOff : S.fullscreenOn);
    fsBtn.classList.toggle("is-on", on);
  };
  fsBtn.addEventListener("click", () => {
    if (document.fullscreenElement) void document.exitFullscreen().catch(() => undefined);
    else void document.documentElement.requestFullscreen({ navigationUI: "hide" }).catch(() => store.pushNote(S.fullscreenFail));
  });
  document.addEventListener("fullscreenchange", syncFs);
  header.root.append(fsBtn);
  // WB-32 디렉터리 지도. 시트 자리에 보이며 시트 손잡이 규칙(WB-4c)을 그대로 따른다
  const dirmap = createDirMap({ onClose: () => setMap(false) });
  sheet.root.append(dirmap.root);
  // WB-39 학습 칸과 기록 칸. 기록 칸이 열리면 학습 칸 요소는 CSS로 가린다(지도와 같은 방식)
  let pane: Pane = "learn";
  let hist: HistoryReply | null = null;
  let histSeq = 0;
  // 묶음의 form으로 sql 감싸개를 정한다(IF-38). 화면에서 추측하지 않는다.
  const histPane = createHistoryPane({ onInsert: (cmd, form) => term.insert(historyInsert(cmd, form === "sql")) });
  const paneBar = createPaneBar((p) => setPane(p));
  sheet.handle.after(paneBar.dots, paneBar.segment);
  sheet.root.append(histPane.root);
  const loadHistory = (): void => {
    const my = ++histSeq;
    void deps.api.history(deps.subject, deps.mode).then((r) => {
      if (my !== histSeq) return;
      if (r.ok) {
        hist = r.value;
        histPane.render(hist, Date.now());
      } else if (r.error === "E_AUTH") deps.onAuthLost();
    });
  };
  const setPane = (p: Pane): void => {
    pane = p;
    sheet.root.classList.toggle("is-history", p === "history");
    paneBar.sync(p);
    if (p === "history") {
      histPane.render(hist, Date.now());
      loadHistory();
    }
  };
  // WB-40 휴대폰은 시트 본문을 가로로 밀어 칸을 바꾼다. 손잡이와 터미널에는 걸지 않는다
  let swipe: { id: number; x: number; y: number; locked: boolean } | null = null;
  sheet.root.addEventListener("pointerdown", (e) => {
    if (isWide(window.innerWidth) || !e.isPrimary || e.button > 0) return;
    if ((e.target as Element).closest(SWIPE_BLOCK_SELECTOR)) return;
    if ((window.getSelection()?.toString() ?? "") !== "") return;
    swipe = { id: e.pointerId, x: e.clientX, y: e.clientY, locked: false };
  });
  sheet.root.addEventListener("pointermove", (e) => {
    if (!swipe || e.pointerId !== swipe.id || swipe.locked) return;
    const dx = e.clientX - swipe.x;
    const dy = e.clientY - swipe.y;
    if (swipeLocks(dx, dy)) {
      swipe.locked = true;
      sheet.root.setPointerCapture(e.pointerId);
    } else if (Math.abs(dy) >= 10) swipe = null;
  });
  sheet.root.addEventListener("pointerup", (e) => {
    const s = swipe;
    swipe = null;
    if (!s || !s.locked || e.pointerId !== s.id) return;
    const next = paneAfterSwipe(pane, e.clientX - s.x, e.clientY - s.y);
    if (next !== pane) setPane(next);
  });
  sheet.root.addEventListener("pointercancel", () => {
    swipe = null;
  });
  header.mapBtn.hidden = deps.dirMap.length === 0;
  header.mapBtn.addEventListener("click", () => setMap(!mapOpen));
  const frame = el("div", { class: "cy-frame" }, header.root, body, keyBar.root, sheet.root);
  root.replaceChildren(frame);

  const term = mountTerminal(termHost, { fontSize: fontSizeFor(isWide(window.innerWidth)) });
  // WB-17a 다시 붙은 직후 다시 보낸 출력에 대한 자동 응답은 셸로 보내지 않는다
  let resetAt: number | null = null;
  term.onData((d) => {
    if (dropReplayReport(d, Date.now(), resetAt)) return;
    socket.send({ t: "in", d: pad.filter(d) });
  });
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
    mode: deps.mode,
    timers,
    handlers: {
      onOpen: () => {
        store.beginConnection();
        // 서버가 최근 출력을 다시 보내므로 비우고 받는다(SV-7). 연결 전 resize는 버려졌으니 크기를 다시 알린다.
        term.reset();
        resetAt = Date.now();
        term.fit();
      },
      onDown: () => store.pushNote(S.socketDown),
      onMessage: (m) => {
        switch (m.t) {
          case "out": return term.write(m.d);
          case "state": store.applyState(m.s, m.rev); return;
          case "run":
            store.addRun(m.r);
            // WB-39 기록 칸이 열려 있으면 새 실행마다 다시 불러온다
            if (pane === "history") loadHistory();
            return;
          case "vm": return store.setVm(m.v, m.detail);
          case "note": store.pushNote(m.d); return;
        }
      },
    },
  });

  // 시트 접힘과 펼침(WB-4)
  let open = false;
  // WB-4c 손잡이로 끌어 정한 높이. null이면 WB-4 기본 높이
  let userPx: number | null = null;
  let dragging = false;
  let vp: ViewportInfo = { keyboardUp: false, input: null, visibleHeight: window.innerHeight, windowHeight: window.innerHeight };
  let prev: CycleState | null = null;
  let mapOpen = false;
  const setMap = (on: boolean): void => {
    mapOpen = on;
    sheet.root.classList.toggle("is-map", on);
    dirmap.root.hidden = !on;
    header.mapBtn.classList.toggle("is-on", on);
    if (on) {
      dirmap.render(deps.dirMap, store.get().state?.dirs_seen ?? []);
      open = true;
    }
    layout();
  };

  const layout = (): void => {
    const wide = isWide(window.innerWidth);
    frame.classList.toggle("is-wide", wide);
    const base = sheetHeightPx({ open, keyboardUp: vp.keyboardUp, windowHeight: vp.windowHeight, visibleHeight: vp.visibleHeight });
    // 키보드가 올라와 있으면 끌어 정한 높이 대신 WB-4a를 따른다
    const h = open && !vp.keyboardUp && userPx !== null ? userPx : base;
    frame.style.setProperty("--sheet-h", wide ? "auto" : `${h}px`);
    sheet.root.classList.toggle("is-open", open || wide);
    // WB-4c 터미널 자리가 너무 좁아지면 시트를 터미널 위에 얹는다. 머리는 가리지 않는다
    const over = !wide && !vp.keyboardUp && sheetOverlays(h, availPx());
    sheet.root.classList.toggle("is-over", over);
    // WB-4a 보조 키는 터미널에 칠 때만 보인다
    keyBar.root.hidden = !(vp.keyboardUp && !wide && vp.input !== "sheet");
    // 터미널은 남은 높이를 쓰므로 레이아웃이 자리를 잡은 뒤 크기를 맞춘다. 시트 입력 중에는 터미널이 숨어 있어 맞추지 않는다
    // 끄는 동안과 시트를 얹은 동안에는 터미널 크기를 그대로 둔다(줄이 계속 흔들리지 않게). 손을 떼면 한 번 맞춘다
    if (dragging || over) return;
    if (vp.input !== "sheet") requestAnimationFrame(() => term.fit());
    else renderTail();
  };

  // WB-4a 출력 끝 보기. 마지막 실행이 SQL 표면 앞 몇 행을 표로, 아니면 터미널 끝 몇 줄을 글자로 둔다(WB-37)
  function renderTail(): void {
    const runs = store.get().state?.runs ?? [];
    const t = runs.length > 0 ? parseSqlTable(runs[runs.length - 1].output) : null;
    if (t) tail.replaceChildren(tableEl(previewTable(t, false).table));
    else tail.textContent = term.tailLines(TAIL_LINES).join("\n");
  }

  const setOpen = (ev: Parameters<typeof nextOpen>[1]): void => {
    open = nextOpen(open, ev);
    layout();
  };
  // 머리 아래 전체 높이. 시트는 이 높이까지 끌어 올릴 수 있다
  const availPx = (): number => frame.clientHeight - header.root.offsetHeight;

  // WB-4c 손잡이를 위아래로 끌어 시트 높이를 바꾼다. 조금만 움직이면 탭으로 보고 열고 닫는다
  let startY = 0;
  let startPx = 0;
  let moved = false;
  sheet.handle.addEventListener("pointerdown", (e) => {
    if (isWide(window.innerWidth)) return;
    sheet.handle.setPointerCapture(e.pointerId);
    startY = e.clientY;
    startPx = sheet.root.offsetHeight;
    moved = false;
    dragging = true;
  });
  sheet.handle.addEventListener("pointermove", (e) => {
    if (!dragging) return;
    const dy = e.clientY - startY;
    if (!moved && Math.abs(dy) < DRAG_TAP_PX) return;
    moved = true;
    open = true;
    userPx = dragHeight({ startPx, dy, minPx: SHEET_COLLAPSED_PX, maxPx: availPx() - SHEET_TOP_GAP_PX });
    layout();
  });
  const endDrag = (): void => {
    if (!dragging) return;
    dragging = false;
    if (!moved) {
      open = !open;
    } else if (userPx !== null && userPx < SHEET_COLLAPSED_PX + DRAG_SNAP_PX) {
      open = false;
      userPx = null;
    }
    layout();
  };
  // 키보드로 누른 click(detail 0)만 받는다. 손가락과 마우스는 위의 pointer 처리가 맡는다
  sheet.handle.addEventListener("click", (e) => {
    if (e.detail !== 0) return;
    open = !open;
    layout();
  });
  sheet.handle.addEventListener("pointerup", endDrag);
  sheet.handle.addEventListener("pointercancel", endDrag);
  sheet.textarea.addEventListener("focus", () => setOpen("focus_input"));

  const renderAll = (): void => {
    const snap = store.get();
    notice.render(snap);
    if (!snap.state) return;
    header.render(snap.state);
    sheet.render(snap.state);
    if (mapOpen) dirmap.render(deps.dirMap, snap.state.dirs_seen ?? []);
    keyBar.sync();
    if (challengePresented(prev, snap.state)) {
      setOpen("challenge_presented");
      if (paneOnEvent(pane, "challenge_presented") !== pane) setPane("learn");
    } else if (arrivalArrived(prev, snap.state)) setOpen("arrival_arrived");
    else if (verdictArrived(prev, snap.state)) {
      setOpen("verdict_arrived");
      if (paneOnEvent(pane, "verdict_arrived") !== pane) setPane("learn");
    }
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
