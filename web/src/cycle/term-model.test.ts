import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import {
  closeBubble,
  failBubble,
  openBubble,
  resolveBubble,
  selectionContext,
  selectionTerm,
  splitTerms,
} from "./term-model";

describe("WB-23 글을 용어와 나머지로 가른다", () => {
  it("용어가 없으면 한 조각, 빈 글이면 조각 없음", () => {
    expect(splitTerms("abc", [])).toEqual([{ text: "abc", term: false }]);
    expect(splitTerms("", ["a"])).toEqual([]);
  });

  it("용어를 글자 그대로 찾아 앞뒤를 나눈다", () => {
    expect(splitTerms("출력의 ARP 항목", ["ARP"])).toEqual([
      { text: "출력의 ", term: false },
      { text: "ARP", term: true },
      { text: " 항목", term: false },
    ]);
  });

  it("같은 용어가 여러 번 나오면 모두 표시한다", () => {
    const segs = splitTerms("ip와 ip", ["ip"]);
    expect(segs.filter((s) => s.term)).toHaveLength(2);
    expect(segs.map((s) => s.text).join("")).toBe("ip와 ip");
  });

  it("같은 자리에서 긴 용어를 먼저 잡는다", () => {
    expect(splitTerms("ip addr", ["ip", "ip addr"])).toEqual([{ text: "ip addr", term: true }]);
  });

  it("글에 없는 용어는 무시하고 조각을 이으면 원문이 된다", () => {
    const text = "열 두 번째의 상태를 보세요";
    const segs = splitTerms(text, ["없는말", "상태"]);
    expect(segs.map((s) => s.text).join("")).toBe(text);
    expect(segs.filter((s) => s.term).map((s) => s.text)).toEqual(["상태"]);
  });
});

describe("WB-23 말풍선은 한 번에 하나", () => {
  it("열면 기다림 상태, 뜻이 오면 준비됨", () => {
    const o = openBubble(null, "good:1", "ARP");
    expect(o).toEqual({ key: "good:1", term: "ARP", status: "loading", meaning: "" });
    expect(resolveBubble(o, "good:1", "뜻")).toMatchObject({ status: "ready", meaning: "뜻" });
  });

  it("다른 용어를 누르면 이전 것은 닫히고 새것 하나만 남는다", () => {
    const a = openBubble(null, "good:1", "A");
    const b = openBubble(a, "look:0", "B");
    expect(b).toMatchObject({ key: "look:0", term: "B", status: "loading" });
  });

  it("같은 용어를 다시 누르면 닫는다", () => {
    expect(openBubble(openBubble(null, "k", "A"), "k", "A")).toBeNull();
  });

  it("바깥을 눌러 닫은 뒤 늦게 온 뜻은 버리고, 옮긴 뒤 온 이전 응답은 새 말풍선을 덮지 않는다", () => {
    const a = openBubble(null, "k", "A");
    const closed = closeBubble();
    expect(resolveBubble(closed, "k", "뜻")).toBeNull();
    expect(failBubble(closed, "k")).toBeNull();
    const moved = openBubble(a, "k2", "B");
    expect(resolveBubble(moved, "k", "A의 뜻")).toBe(moved);
  });

  it("실패하면 실패 상태", () => {
    expect(failBubble(openBubble(null, "k", "A"), "k")).toMatchObject({ status: "failed" });
  });
});

describe("WB-24 터미널 선택 글자", () => {
  it("앞뒤 공백을 지우고 비면 null", () => {
    expect(selectionTerm("  eth0  ")).toBe("eth0");
    expect(selectionTerm("   \n ")).toBeNull();
    expect(selectionTerm("")).toBeNull();
  });

  it("24자로 자른다", () => {
    expect(selectionTerm("a".repeat(40))).toBe("a".repeat(24));
  });

  it("줄바꿈은 공백 하나로 합쳐 한 줄로 보낸다", () => {
    expect(selectionTerm("a\nb")).toBe("a b");
  });

  it("줄은 앞뒤 공백을 지우고 200자로 자르며 비면 undefined", () => {
    expect(selectionContext("  inet 10.0.0.2/24  ")).toBe("inet 10.0.0.2/24");
    expect(selectionContext("x".repeat(300))).toHaveLength(200);
    expect(selectionContext("   ")).toBeUndefined();
  });
});

describe("WB-9 WB-23 WB-25 스타일 규칙", () => {
  const css = readFileSync(new URL("./cycle.css", import.meta.url), "utf8");
  const rule = (sel: string): string => {
    const i = css.indexOf(sel + " {");
    expect(i).toBeGreaterThan(-1);
    return css.slice(i, css.indexOf("}", i));
  };

  it("WB-9 판정 줄 사이 간격은 줄 높이의 절반 이상", () => {
    const r = rule(".cy-top.cy-verdict");
    const lh = Number(/line-height:\s*([\d.]+)/.exec(r)?.[1]);
    const gap = Number(/row-gap:\s*([\d.]+)em/.exec(r)?.[1]);
    expect(gap).toBeGreaterThanOrEqual(lh / 2);
  });

  it("WB-25 판정 블록 위 여백은 본문 한 줄 높이 이상이고 PC 패널에서 지우지 않는다", () => {
    const r = rule(".cy-top.cy-verdict");
    const lh = Number(/line-height:\s*([\d.]+)/.exec(r)?.[1]);
    const mt = Number(/margin-top:\s*([\d.]+)em/.exec(r)?.[1]);
    expect(mt).toBeGreaterThanOrEqual(lh);
    expect(css).not.toMatch(/is-wide[^{]*cy-top[^{]*\{[^}]*margin-top:\s*0/);
  });

  it("WB-9 판정 문단은 flex가 아니어서 용어가 글 흐름 안에 남는다", () => {
    expect(rule(".cy-vtext")).not.toMatch(/display:\s*(flex|grid)/);
    const src = readFileSync(new URL("./view/sheet.ts", import.meta.url), "utf8");
    expect(src).not.toMatch(/el\("p", \{ class: "[^"]*cy-vrow/);
  });

  it("WB-23 용어는 점선 밑줄", () => {
    expect(rule(".cy-tw")).toMatch(/underline dotted/);
  });
});
