// xterm.js를 감싼 터미널 파츠(WB-17). xterm 의존은 이 폴더 안에서만 가져온다.
// 글꼴은 시스템 고정폭이다. 색은 --lh-* 토큰에서 읽는다(WB-21).

import { FitAddon } from "@xterm/addon-fit";
import { Terminal } from "@xterm/xterm";
import "@xterm/xterm/css/xterm.css";
import type { TerminalOptions, TerminalPort } from "./port";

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
    focus: () => term.focus(),
    dispose: () => term.dispose(),
  };
}
