// 용어 누르기의 순수 논리(WB-23, WB-24). 글을 용어와 나머지로 가르고, 말풍선 상태와 터미널 선택 글자를 다듬는다.
// DOM과 네트워크를 모른다. 그리는 쪽(view/term-bubble.ts)이 이 결과를 그대로 쓴다.

/** 글 한 조각. term이 true면 누를 수 있는 용어다 */
export interface Segment {
  text: string;
  term: boolean;
}

/**
 * WB-23 글 안에서 terms에 든 낱말을 글자 그대로 찾아 조각으로 가른다.
 * 같은 자리에서 여러 용어가 맞으면 긴 것을 고른다. 용어가 겹치지 않게 앞에서부터 한 번씩만 잡는다.
 */
export function splitTerms(text: string, terms: readonly string[]): Segment[] {
  const list = [...new Set(terms.filter((t) => t.length > 0))].sort((a, b) => b.length - a.length);
  if (list.length === 0 || text.length === 0) return text.length > 0 ? [{ text, term: false }] : [];
  const out: Segment[] = [];
  let plain = "";
  let i = 0;
  while (i < text.length) {
    const hit = list.find((t) => text.startsWith(t, i));
    if (hit) {
      if (plain) out.push({ text: plain, term: false });
      plain = "";
      out.push({ text: hit, term: true });
      i += hit.length;
    } else {
      plain += text[i];
      i += 1;
    }
  }
  if (plain) out.push({ text: plain, term: false });
  return out;
}

// 말풍선 상태. 한 번에 하나만 열린다(WB-23).

export type BubbleState =
  | null
  | { key: string; term: string; status: "loading" | "ready" | "failed"; meaning: string };

/** 같은 자리를 다시 누르면 닫고, 다른 자리를 누르면 그쪽으로 옮겨 기다림 상태로 연다 */
export function openBubble(cur: BubbleState, key: string, term: string): BubbleState {
  if (cur && cur.key === key) return null;
  return { key, term, status: "loading", meaning: "" };
}

/** 뜻이 왔을 때. 그 사이 다른 말풍선으로 옮겼거나 닫았다면 늦게 온 응답은 버린다 */
export function resolveBubble(cur: BubbleState, key: string, meaning: string): BubbleState {
  if (!cur || cur.key !== key || cur.status !== "loading") return cur;
  return { ...cur, status: "ready", meaning };
}

export function failBubble(cur: BubbleState, key: string): BubbleState {
  if (!cur || cur.key !== key || cur.status !== "loading") return cur;
  return { ...cur, status: "failed" };
}

export const closeBubble = (): BubbleState => null;

// 터미널 선택(WB-24)

/** SV-17 term_chars와 같은 값(IF-20) */
export const TERM_CHARS = 24;
/** SV-17 context 상한 */
export const CONTEXT_CHARS = 200;

const cut = (s: string, n: number): string => Array.from(s).slice(0, n).join("");

/** 고른 글자를 앞뒤 공백을 지우고 24자로 자른다. 줄바꿈은 공백 하나로 합친다. 비면 null이다 */
export function selectionTerm(raw: string): string | null {
  const t = cut(raw.trim().replace(/\s+/g, " "), TERM_CHARS).trim();
  return t.length > 0 ? t : null;
}

/** 그 글자가 있던 줄. 앞뒤 공백을 지우고 200자로 자른다. 비면 undefined다 */
export function selectionContext(line: string): string | undefined {
  const t = cut(line.trim(), CONTEXT_CHARS);
  return t.length > 0 ? t : undefined;
}
