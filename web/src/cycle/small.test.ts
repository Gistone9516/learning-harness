import { readFileSync } from "node:fs";
import { lastNonEmpty } from "../parts/terminal/port";
import { createTouchScroller } from "../parts/terminal/touch-scroll";
import { describe, expect, it } from "vitest";
import { createApi, parseStateBody } from "./api";
import { BUBBLE_MS, dots, isSubmitKey, NOTE_MS, taskLine, vmBand } from "./chrome-model";
import { createDraftStore } from "./draft";
import { inputMode, isKeyboardUp, isWide, sheetHeightPx, SHEET_COLLAPSED_PX } from "./keyboard";
import { applyCtrl, createKeyPad, KEY_ROW } from "./keypad";
import { createSession, orderSubjects, pickSubject } from "./session";
import { dragHeight, MIN_TERM_PX, nextOpen, sheetOverlays, verdictArrived } from "./sheet-open";
import { backoffMs, wsUrl } from "./socket";
import { S } from "./strings.ko";
import { fakeTimers, makeState, memStorage } from "./test-fixtures";
import { fontSizeFor } from "../parts/terminal/port";

describe("WB-2 토큰 보관과 인증", () => {
  it("WB-2 토큰은 localStorage에 한 번 두고 E_AUTH 때 지운다", () => {
    const mem = memStorage();
    const s = createSession(mem);
    expect(s.getToken()).toBeNull();
    s.setToken("  tok  ");
    expect(s.getToken()).toBe("tok");
    s.clearToken();
    expect(s.getToken()).toBeNull();
  });

  it("SV-1 요청은 Authorization Bearer 헤더로만 토큰을 보내고 URL에는 넣지 않는다", async () => {
    let seen: { url: string; headers: Record<string, string> } | null = null;
    const api = createApi({
      getToken: () => "tok",
      fetchImpl: (async (url: string, init: RequestInit) => {
        seen = { url, headers: init.headers as Record<string, string> };
        return new Response(JSON.stringify([]), { status: 200 });
      }) as unknown as typeof fetch,
    });
    await api.subjects();
    expect(seen!.headers.Authorization).toBe("Bearer tok");
    expect(seen!.url).not.toContain("tok");
  });

  it("IF-23 오류 본문은 코드와 함께 온 상태를 돌려준다", async () => {
    const state = makeState({ seq: 8 });
    const api = createApi({
      getToken: () => "t",
      fetchImpl: (async () =>
        new Response(JSON.stringify({ error: "E_STALE", detail: "x", state, rev: 4 }), { status: 409 })) as unknown as typeof fetch,
    });
    const r = await api.act("s1", { seq: 1, action: "next" });
    expect(r).toMatchObject({ ok: false, error: "E_STALE", rev: 4 });
    expect(r.ok === false && r.state?.seq).toBe(8);
  });

  it("act 응답 본문은 rev가 붙은 상태와 { state, rev } 두 모양을 모두 읽는다", () => {
    const s = makeState({ seq: 3 });
    expect(parseStateBody({ ...s, rev: 7 })).toMatchObject({ rev: 7, state: { seq: 3 } });
    expect(parseStateBody({ state: s, rev: 8 })).toMatchObject({ rev: 8, state: { seq: 3 } });
    expect(parseStateBody({ foo: 1 })).toBeNull();
  });

  it("연결 실패는 E_NETWORK다", async () => {
    const api = createApi({
      getToken: () => "t",
      fetchImpl: (async () => {
        throw new Error("down");
      }) as unknown as typeof fetch,
    });
    expect(await api.state("s1")).toMatchObject({ ok: false, error: "E_NETWORK" });
  });
});

describe("화면 흐름 과목 선택", () => {
  it("과목이 하나면 선택을 건너뛰고 둘 이상이면 선택 화면이다", () => {
    expect(pickSubject(["a"])).toBe("a");
    expect(pickSubject(["a", "b"])).toBeNull();
    expect(pickSubject([])).toBeNull();
  });

  it("마지막으로 연 과목을 목록 맨 앞에 둔다", () => {
    const items = [{ id: "a" }, { id: "b" }, { id: "c" }];
    expect(orderSubjects(items, "c").map((x) => x.id)).toEqual(["c", "a", "b"]);
    expect(orderSubjects(items, "zz").map((x) => x.id)).toEqual(["a", "b", "c"]);
  });

  it("마지막 과목을 기억한다", () => {
    const s = createSession(memStorage());
    s.setLastSubject("b");
    expect(s.getLastSubject()).toBe("b");
  });
});

describe("WB-15 입력 저장 주기", () => {
  it("WB-15 여러 번 바뀌어도 1초에 한 번, 마지막 글만 저장한다", () => {
    const mem = memStorage();
    const t = fakeTimers();
    const d = createDraftStore(mem, t);
    d.set("s", "main", "a");
    d.set("s", "main", "ab");
    t.advance(999);
    expect(mem.data.size).toBe(0);
    t.advance(1);
    expect(mem.getItem("lh:cycle:draft:s:main")).toBe("ab");
  });

  it("WB-15 비운 입력은 저장소에서 지운다", () => {
    const mem = memStorage();
    const t = fakeTimers();
    const d = createDraftStore(mem, t);
    d.set("s", "main", "a");
    t.advance(1000);
    d.set("s", "main", "");
    t.advance(1000);
    expect(mem.getItem("lh:cycle:draft:s:main")).toBeNull();
  });

  it("WB-15 flush는 화면이 닫히기 전에 모아 둔 글을 바로 저장한다", () => {
    const mem = memStorage();
    const d = createDraftStore(mem, fakeTimers());
    d.set("s", "dispute", "late");
    d.flush();
    expect(mem.getItem("lh:cycle:draft:s:dispute")).toBe("late");
  });
});

describe("WB-3 WB-4 WB-5 높이와 시트", () => {
  it("WB-3 키보드는 입력 칸 초점과 보이는 영역 높이를 함께 볼 때만 올라온 것이다", () => {
    expect(isKeyboardUp({ focused: true, viewportHeight: 400, windowHeight: 800 })).toBe(true);
    expect(isKeyboardUp({ focused: false, viewportHeight: 400, windowHeight: 800 })).toBe(false);
    expect(isKeyboardUp({ focused: true, viewportHeight: 760, windowHeight: 800 })).toBe(false);
  });

  it("WB-4 펼침 높이: 키보드가 없으면 화면의 40퍼센트", () => {
    expect(sheetHeightPx({ open: true, keyboardUp: false, windowHeight: 800, visibleHeight: 800 })).toBe(320);
  });

  it("WB-4 펼침 높이: 키보드가 있으면 키보드 위 남은 공간의 60퍼센트", () => {
    expect(sheetHeightPx({ open: true, keyboardUp: true, windowHeight: 800, visibleHeight: 450 })).toBe(270);
  });

  it("WB-4a 입력 모드는 키보드가 올라온 휴대폰에서만 켜진다", () => {
    expect(inputMode({ keyboardUp: true, wide: false, target: "term" })).toBe("term");
    expect(inputMode({ keyboardUp: true, wide: false, target: "sheet" })).toBe("sheet");
    expect(inputMode({ keyboardUp: false, wide: false, target: "sheet" })).toBe(null);
    expect(inputMode({ keyboardUp: true, wide: true, target: "term" })).toBe(null);
  });

  it("WB-4a 입력 모드에서 치지 않는 칸은 숨고, WB-4b 터미널은 세로 터치만 받는다", () => {
    const css = readFileSync(new URL("./cycle.css", import.meta.url), "utf8");
    expect(css).toMatch(/:root\[data-input="term"\] \.cy-sheet/);
    expect(css).toMatch(/:root\[data-input="sheet"\] \.cy-body/);
    expect(css).toMatch(/\.cy-term \{ overscroll-behavior: contain; \}/);
    expect(css).toMatch(/:root\[data-input="sheet"\] \.cy-tail/);
  });

  it("WB-4c 손잡이를 끈 만큼 높이가 바뀌고 범위를 넘지 않는다", () => {
    expect(dragHeight({ startPx: 300, dy: -100, minPx: 72, maxPx: 700 })).toBe(400);
    expect(dragHeight({ startPx: 300, dy: 100, minPx: 72, maxPx: 700 })).toBe(200);
    expect(dragHeight({ startPx: 300, dy: -900, minPx: 72, maxPx: 700 })).toBe(700);
    expect(dragHeight({ startPx: 300, dy: 900, minPx: 72, maxPx: 700 })).toBe(72);
  });

  it("WB-4c 터미널 자리가 너무 좁아질 때만 시트를 얹는다", () => {
    expect(sheetOverlays(300, 700)).toBe(false);
    expect(sheetOverlays(700 - MIN_TERM_PX + 1, 700)).toBe(true);
  });

  it("WB-4a 출력 끝은 뒤쪽 빈 줄을 떼고 마지막 n줄", () => {
    expect(lastNonEmpty(["a", "b", "c", "$ ", "", "  "], 2)).toEqual(["c", "$ "]);
    expect(lastNonEmpty(["", ""], 3)).toEqual([]);
  });

  it("WB-4b 터치: 조금 움직이면 탭, 끌면 줄 단위로 굴리고 남은 픽셀은 이어 붙인다", () => {
    const s = createTouchScroller(() => 10);
    s.start(100, 0);
    expect(s.move(96, 10)).toBe(null);
    expect(s.move(85, 20)).toBe(1);
    expect(s.move(80, 30)).toBe(1);
    expect(s.move(100, 40)).toBe(-2);
    expect(s.end()).not.toBe(0);
    expect(s.fling(0.01, 16)).toBe(null);
  });

  it("WB-4 접힘은 손잡이와 한 줄 높이", () => {
    expect(sheetHeightPx({ open: false, keyboardUp: false, windowHeight: 800, visibleHeight: 800 })).toBe(SHEET_COLLAPSED_PX);
  });

  it("WB-4 입력 칸 초점과 판정 도착은 펼침, 손잡이를 내리면 접힘", () => {
    expect(nextOpen(false, "focus_input")).toBe(true);
    expect(nextOpen(false, "verdict_arrived")).toBe(true);
    expect(nextOpen(true, "handle_down")).toBe(false);
  });

  it("WB-4 판정 도착은 턴이 진행되어 새 판정이 생겼을 때만이다", () => {
    const a = makeState({ seq: 1 });
    const b = makeState({ seq: 2, last_verdict: { verdict: "wrong", good: "g", look: "l", terms: [] } });
    expect(verdictArrived(a, b)).toBe(true);
    expect(verdictArrived(b, { ...b, busy: true })).toBe(false);
    expect(verdictArrived(a, a)).toBe(false);
  });

  it("WB-5 가로 900px 이상이면 PC", () => {
    expect(isWide(900)).toBe(true);
    expect(isWide(899)).toBe(false);
  });

  it("WB-5a 휴대폰을 가로로 돌려 폭이 900px을 넘어도 휴대폰 배치", () => {
    expect(isWide(915, 412)).toBe(false);
    expect(isWide(1280, 800)).toBe(true);
    expect(isWide(1100, 600)).toBe(true);
    // 세로로 든 태블릿은 폭이 900px을 넘어도 휴대폰 배치
    expect(isWide(924, 924, false)).toBe(false);
    expect(isWide(1480, 924, true)).toBe(true);
  });

  it("WB-17 터미널 글자 크기는 휴대폰 13, PC 14", () => {
    expect(fontSizeFor(false)).toBe(13);
    expect(fontSizeFor(true)).toBe(14);
  });
});

describe("WB-6 WB-7 상단 줄", () => {
  it("WB-6 영역마다 점 하나: 현재 진한, 완료 옅은, 나머지 테두리", () => {
    const d = dots(
      [
        { id: "a", label: "A", done: true },
        { id: "b", label: "B", done: false },
        { id: "c", label: "C", done: false },
      ],
      "b",
    );
    expect(d.map((x) => x.kind)).toEqual(["done", "current", "todo"]);
    expect(BUBBLE_MS).toBe(2000);
  });

  it.each([
    ["unit", true],
    ["warmup", true],
    ["combo", false],
    ["why", false],
    ["final", false],
  ] as const)("WB-7 %s 과제의 탭 동작 있음은 %s", (kind, tappable) => {
    const t = taskLine({ kind, text: "x", card_key: null, area: "a", uses: [] });
    expect(t).toEqual({ text: "x", tappable });
  });

  it("WB-7 과제가 없으면 한 줄도 없다", () => {
    expect(taskLine(null)).toBeNull();
  });
});

describe("WB-19 한글 조합 Enter", () => {
  it("WB-19 조합 중의 Enter는 보내기가 아니다", () => {
    expect(isSubmitKey({ key: "Enter", isComposing: true })).toBe(false);
    expect(isSubmitKey({ key: "Enter", isComposing: false })).toBe(true);
    expect(isSubmitKey({ key: "Enter", isComposing: false, shiftKey: true })).toBe(false);
    expect(isSubmitKey({ key: "a", isComposing: false })).toBe(false);
  });
});

describe("WB-20 VM 띠", () => {
  it("WB-20 ready면 아무것도 보이지 않는다", () => {
    expect(vmBand("ready", null)).toBeNull();
  });

  it("WB-20 connecting과 resetting은 연결 중, disconnected는 다시 연결 중", () => {
    expect(vmBand("connecting", null)).toEqual({ text: S.vmConnecting, retry: false });
    expect(vmBand("resetting", null)).toEqual({ text: S.vmConnecting, retry: false });
    expect(vmBand("disconnected", null)).toEqual({ text: S.vmReconnecting, retry: false });
  });

  it("WB-20 reset_failed는 단계와 다시 시도, absent는 실습 VM 없음", () => {
    expect(vmBand("reset_failed", "step2")).toEqual({ text: "되돌리기 실패: step2", retry: true });
    expect(vmBand("absent", null)).toEqual({ text: S.vmAbsent, retry: false });
  });

  it("WB-20 note는 4초 보인다", () => {
    expect(NOTE_MS).toBe(4000);
  });
});

describe("WB-18 보조 키 줄", () => {
  it("WB-18 키 순서는 Esc Tab Ctrl | - / ~ 방향키", () => {
    expect(KEY_ROW.map((k) => k.label)).toEqual(["Esc", "Tab", "Ctrl", "|", "-", "/", "~", "←", "↑", "↓", "→"]);
  });

  it("WB-18 Ctrl은 다음 글자 하나에만 붙는다", () => {
    const p = createKeyPad();
    expect(p.press("ctrl")).toBe("");
    expect(p.isCtrlArmed()).toBe(true);
    expect(p.filter("c")).toBe("\x03");
    expect(p.isCtrlArmed()).toBe(false);
    expect(p.filter("c")).toBe("c");
  });

  it("WB-18 Ctrl을 한 번 더 누르면 해제", () => {
    const p = createKeyPad();
    p.press("ctrl");
    p.press("ctrl");
    expect(p.filter("c")).toBe("c");
  });

  it("WB-18 보조 키의 문자열: 방향키는 이스케이프 열, 나머지는 글자 그대로", () => {
    const p = createKeyPad();
    expect(p.press("up")).toBe("\x1b[A");
    expect(p.press("left")).toBe("\x1b[D");
    expect(p.press("pipe")).toBe("|");
    expect(p.press("tab")).toBe("\t");
    expect(p.press("esc")).toBe("\x1b");
  });

  it("WB-18 Ctrl이 켜진 채 보조 키 줄의 글자를 누르면 그 글자에 붙고 해제된다", () => {
    const p = createKeyPad();
    p.press("ctrl");
    expect(p.press("slash")).toBe("/");
    expect(p.isCtrlArmed()).toBe(false);
    expect(applyCtrl("a")).toBe("\x01");
  });
});

describe("WebSocket 연결", () => {
  it("재연결 대기는 1초에서 시작해 두 배씩 늘고 10초에서 멈춘다", () => {
    expect([0, 1, 2, 3, 4, 5].map(backoffMs)).toEqual([1000, 2000, 4000, 8000, 10000, 10000]);
  });

  it("SV-3 같은 출처 주소를 만들고 토큰은 URL에 넣지 않는다", () => {
    expect(wsUrl({ protocol: "https:", host: "h:1" }, "s 1")).toBe("wss://h:1/api/s/s%201/ws");
    expect(wsUrl({ protocol: "http:", host: "h:1" }, "s1")).toBe("ws://h:1/api/s/s1/ws");
  });
});

describe("WB-23 WB-24 용어 뜻 호출", () => {
  it("POST /api/s/{id}/term에 토큰을 달고 term과 context를 보낸다", async () => {
    const calls: { url: string; init: RequestInit }[] = [];
    const api = createApi({
      getToken: () => "tok",
      fetchImpl: (async (url: string, init: RequestInit) => {
        calls.push({ url, init });
        return new Response(JSON.stringify({ term: "ARP", meaning: "뜻", cached: true }), { status: 200 });
      }) as unknown as typeof fetch,
    });
    const r = await api.term("s 1", "ARP", "line");
    expect(r).toEqual({ ok: true, value: { term: "ARP", meaning: "뜻", cached: true } });
    expect(calls[0].url).toBe("/api/s/s%201/term");
    expect(calls[0].init.method).toBe("POST");
    expect((calls[0].init.headers as Record<string, string>).Authorization).toBe("Bearer tok");
    expect(JSON.parse(calls[0].init.body as string)).toEqual({ term: "ARP", context: "line" });
  });

  it("context가 없으면 본문에 넣지 않고, 오류 응답은 실패로 돌려준다", async () => {
    let body = "";
    const api = createApi({
      getToken: () => "t",
      fetchImpl: (async (_u: string, init: RequestInit) => {
        body = init.body as string;
        return new Response(JSON.stringify({ error: "E_BAD_INPUT", detail: "x" }), { status: 400 });
      }) as unknown as typeof fetch,
    });
    const r = await api.term("s", "ARP");
    expect(JSON.parse(body)).toEqual({ term: "ARP" });
    expect(r).toMatchObject({ ok: false, error: "E_BAD_INPUT" });
  });
});
