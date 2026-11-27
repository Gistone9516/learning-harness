// xterm.js를 감싼 터미널 파츠(WB-17). xterm 의존은 이 폴더 안에서만 가져온다.
// 글꼴은 시스템 고정폭이다. 색은 --lh-* 토큰에서 읽는다(WB-21).

import { FitAddon } from "@xterm/addon-fit";
import { Terminal } from "@xterm/xterm";
import "@xterm/xterm/css/xterm.css";
import { lastNonEmpty, type TerminalOptions, type TerminalPort } from "./port";
import { createTouchScroller } from "./touch-scroll";

export type { TerminalPort, TerminalOptions } from "./port";
export { fontSizeFor } from "./port";

function token(name: string, fallback: string): string {
  const v = getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  return v || fallback;
}

export function mountTerminal(host: HTMLElement, opts: TerminalOptions): TerminalPort {
  const mono = token("--lh-font-mono", "ui-monospace, Menlo, Consolas, monospace");
  const term = new Terminal({
    fontFamily: mono,
    fontSize: opts.fontSize,
    cursorBlink: true,
    allowProposedApi: false,
    scrollback: 2000,
    theme: {
      background: token("--lh-code-bg", "#12151a"),
      foreground: token("--lh-code-ink", "#d4dae3"),
      cursor: token("--lh-primary", "#2a6fdb"),
    },
  });
  const fit = new FitAddon();
  term.loadAddon(fit);
  term.open(host);

  let onResize: ((cols: number, rows: number) => void) | null = null;
  term.onResize(({ cols, rows }) => onResize?.(cols, rows));

  // WB-4b 터치 스크롤. 끌기로 넘어간 뒤에만 기본 동작을 막아, 탭으로 초점을 주는 것은 그대로 둔다
  const scroller = createTouchScroller(() => host.clientHeight / Math.max(1, term.rows));
  let flingFrame = 0;
  const stopFling = (): void => {
    if (flingFrame) cancelAnimationFrame(flingFrame);
    flingFrame = 0;
  };
  host.addEventListener("touchstart", (e) => {
    stopFling();
    if (e.touches.length === 1) scroller.start(e.touches[0].clientY, e.timeStamp);
  }, { passive: true });
  host.addEventListener("touchmove", (e) => {
    if (e.touches.length !== 1) return;
    const lines = scroller.move(e.touches[0].clientY, e.timeStamp);
    if (lines === null) return;
    e.preventDefault();
    if (lines) term.scrollLines(lines);
  }, { passive: false });
  host.addEventListener("touchend", () => {
    let v = scroller.end();
    let last = performance.now();
    const step = (now: number): void => {
      const r = scroller.fling(v, now - last);
      last = now;
      if (!r) return stopFling();
      if (r.lines) term.scrollLines(r.lines);
      v = r.v;
      flingFrame = requestAnimationFrame(step);
    };
    if (v) flingFrame = requestAnimationFrame(step);
  }, { passive: true });

  return {
    onData(fn) {
      term.onData(fn);
    },
    onResize(fn) {
      onResize = fn;
    },
    write: (d) => term.write(d),
    // paste는 Enter를 넣지 않고 입력줄에만 글자를 보낸다
    insert: (text) => term.paste(text),
    fit() {
      fit.fit();
      onResize?.(term.cols, term.rows);
    },
    reset: () => term.reset(),
    onSelectionChange(fn) {
      term.onSelectionChange(fn);
    },
    getSelection: () => term.getSelection(),
    getSelectionLine() {
      const pos = term.getSelectionPosition();
      if (!pos) return "";
      return term.buffer.active.getLine(pos.start.y)?.translateToString(true) ?? "";
    },
    tailLines(n) {
      const buf = term.buffer.active;
      const lines: string[] = [];
      for (let y = 0; y < buf.length; y++) lines.push(buf.getLine(y)?.translateToString(true) ?? "");
      return lastNonEmpty(lines, n);
    },
    focus: () => term.focus(),
    dispose: () => {
      stopFling();
      term.dispose();
    },
  };
}
