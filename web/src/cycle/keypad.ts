// 보조 키 줄(WB-18). Esc Tab Ctrl | - / ~ 와 화살표. Ctrl은 다음 글자 하나에만 붙는 토글이다.
// 키 입력을 터미널 입력 문자열로 바꾸는 순수 로직이다.

export type KeyId = "esc" | "tab" | "ctrl" | "pipe" | "dash" | "slash" | "tilde" | "left" | "up" | "down" | "right";

export interface KeyDef {
  id: KeyId;
  label: string;
}

/** 줄에 나오는 순서 그대로다 */
export const KEY_ROW: readonly KeyDef[] = [
  { id: "esc", label: "Esc" },
  { id: "tab", label: "Tab" },
  { id: "ctrl", label: "Ctrl" },
  { id: "pipe", label: "|" },
  { id: "dash", label: "-" },
  { id: "slash", label: "/" },
  { id: "tilde", label: "~" },
  { id: "left", label: "←" },
  { id: "up", label: "↑" },
  { id: "down", label: "↓" },
  { id: "right", label: "→" },
];

const SEQ: Record<Exclude<KeyId, "ctrl">, string> = {
  esc: "\x1b",
  tab: "\t",
  pipe: "|",
  dash: "-",
  slash: "/",
  tilde: "~",
  left: "\x1b[D",
  up: "\x1b[A",
  down: "\x1b[B",
  right: "\x1b[C",
};

/** Ctrl이 붙은 글자 하나를 제어 문자로 바꾼다. 바꿀 수 없으면 그대로 둔다 */
export function applyCtrl(ch: string): string {
  if (ch.length !== 1) return ch;
  const c = ch.toLowerCase().charCodeAt(0);
  if (c >= 97 && c <= 122) return String.fromCharCode(c - 96); // a부터 z
  if (ch === "[") return "\x1b";
  if (ch === "\\") return "\x1c";
  if (ch === "]") return "\x1d";
  if (ch === " ") return "\x00";
  return ch;
}

export interface KeyPad {
  /** 보조 키를 눌렀을 때 터미널로 보낼 문자열. Ctrl 토글이면 빈 문자열 */
  press(id: KeyId): string;
  /** 터미널에서 직접 들어온 입력. Ctrl이 켜져 있으면 한 글자에만 붙이고 끈다 */
  filter(data: string): string;
  isCtrlArmed(): boolean;
}

export function createKeyPad(): KeyPad {
  let armed = false;
  return {
    press(id) {
      if (id === "ctrl") {
        armed = !armed;
        return "";
      }
      const out = SEQ[id];
      // 방향키와 Esc 같은 이어진 신호에는 Ctrl을 붙이지 않고 토글만 끈다
      const result = armed && out.length === 1 ? applyCtrl(out) : out;
      armed = false;
      return result;
    },
    filter(data) {
      if (!armed) return data;
      armed = false;
      return data.length === 1 ? applyCtrl(data) : data;
    },
    isCtrlArmed: () => armed,
  };
}
