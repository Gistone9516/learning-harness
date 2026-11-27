// 과목 확장(web.md 8a, WB-28..WB-36) 시험. 기존 휴대폰 규칙(WB-29)의 시험은 small.test.ts와 term-model.test.ts에 그대로 있다.

import { readFileSync } from "node:fs";
import { describe, expect, it, vi } from "vitest";
import type { ActRequest, ApiResult } from "./api";
import { createApi } from "./api";
import { hasDetails } from "./arrival-model";
import { insertText, lsInsert, starsLine, taskLine } from "./chrome-model";
import { createController } from "./controller";
import { createDraftStore } from "./draft";
import { labelFor, mapRows } from "./dir-map-model";
import { otherModeUrl, parseRoute, resolveRoute, routeUrl, subjectPath } from "./route-model";
import { allowsTopic, blockedForNoRun, deriveSheet, menuItems, type SheetUi } from "./sheet-model";
import { createSocket } from "./socket";
import { createStore } from "./store";
import { S } from "./strings.ko";
import { fakeTimers, makeRun, makeState, memStorage } from "./test-fixtures";
import type { Challenge, CycleState, SubjectItem, UnitMeta } from "./types";

const ui: SheetUi = { disputing: false, confirmReveal: false };
const meta = (over: Partial<UnitMeta> = {}): UnitMeta => ({ stars: 2, usage: "u", files: [], predict: false, source: "catalog", ...over });
const unit = (over: Partial<Challenge> = {}): Challenge => ({ kind: "unit", text: "ls -l", card_key: "k", area: "a1", uses: [], ...over });

describe("WB-28 경로로 들어오기", () => {
  const items: SubjectItem[] = [
    { id: "linux-net", label: "L", path: "linux" },
    { id: "mysql", label: "M" },
  ];

  it("/{path}/practice 와 /{path}/sandbox 를 읽는다", () => {
    expect(parseRoute("/linux/practice")).toEqual({ path: "linux", mode: "practice" });
    expect(parseRoute("/my-sql2/sandbox/")).toEqual({ path: "my-sql2", mode: "sandbox" });
  });

  it("형식이 맞지 않는 주소는 과목 주소가 아니다", () => {
    for (const p of ["/", "/cycle.html", "/linux", "/linux/other", "/Linux/practice", "/a/b/practice", "/x".repeat(13) + "/practice"]) {
      expect(parseRoute(p)).toBeNull();
    }
  });

  it("path로 과목을 찾고, path가 없는 과목은 id를 쓴다(IF-27)", () => {
    expect(subjectPath(items[1])).toBe("mysql");
    expect(resolveRoute("/linux/sandbox", items)).toEqual({ kind: "open", item: items[0], mode: "sandbox" });
    expect(resolveRoute("/mysql/practice", items)).toMatchObject({ kind: "open", mode: "practice" });
  });

  it("목록에 없는 path는 unknown, 과목 주소가 아니면 none", () => {
    expect(resolveRoute("/nope/practice", items)).toEqual({ kind: "unknown" });
    expect(resolveRoute("/", items)).toEqual({ kind: "none" });
  });

  it("routeUrl은 parseRoute와 서로 되돌린다", () => {
    expect(parseRoute(routeUrl(items[0], "sandbox"))).toEqual({ path: "linux", mode: "sandbox" });
  });

  it("IF-28 mode는 state와 act의 ?mode= 와 소켓 auth에 실린다", async () => {
    const urls: string[] = [];
    const api = createApi({
      getToken: () => "t",
      mode: "sandbox",
      fetchImpl: (async (url: string) => {
        urls.push(url);
        return new Response(JSON.stringify(makeState()), { status: 200 });
      }) as unknown as typeof fetch,
    });
    await api.state("s1");
    await api.act("s1", { seq: 1, action: "review" });
    expect(urls).toEqual(["/api/s/s1/state?mode=sandbox", "/api/s/s1/act?mode=sandbox"]);

    const sent: string[] = [];
    const fake = { readyState: 1, send: (d: string) => sent.push(d), close() {} } as unknown as WebSocket;
    createSocket({
      url: "ws://x",
      getToken: () => "t",
      mode: "sandbox",
      timers: fakeTimers(),
      handlers: { onOpen() {}, onMessage() {}, onDown() {} },
      create: () => fake,
    });
    (fake as unknown as { onopen: () => void }).onopen();
    expect(JSON.parse(sent[0])).toEqual({ t: "auth", token: "t", mode: "sandbox" });
  });

  it("mode를 정하지 않으면 쿼리와 auth에 mode를 싣지 않는다", async () => {
    const urls: string[] = [];
    const api = createApi({
      getToken: () => "t",
      fetchImpl: (async (url: string) => {
        urls.push(url);
        return new Response(JSON.stringify(makeState()), { status: 200 });
      }) as unknown as typeof fetch,
    });
    await api.state("s1");
    expect(urls).toEqual(["/api/s/s1/state"]);
  });

  it("vite base는 cycle 묶음만 절대 경로 /이고 v5 묶음은 상대 경로다(중첩 경로 에셋, /study 게이트웨이)", () => {
    const cfg = readFileSync(new URL("../../vite.config.ts", import.meta.url), "utf8");
    expect(cfg).toContain('base: cycle ? "/" : "./"');
  });
});

describe("WB-30 중요도 별", () => {
  it("meta.stars만큼의 별과 한 줄 뜻", () => {
    expect(starsLine(unit({ meta: meta({ stars: 3 }) }))).toEqual({ count: 3, label: S.starsLabel[3] });
    expect(starsLine(unit({ meta: meta({ stars: 1 }) }))?.label).toBe("알아 두면 좋다");
  });

  it("meta가 없거나 과제가 없으면 아무것도 두지 않는다", () => {
    expect(starsLine(unit())).toBeNull();
    expect(starsLine(unit({ meta: null }))).toBeNull();
    expect(starsLine(null)).toBeNull();
  });
});

describe("WB-31 도착지 고정 칸", () => {
  const base = { summary: "s", sections: [], terms: [] };
  it("sections가 없어도 usage나 files가 있으면 자세히가 있다", () => {
    expect(hasDetails({ ...base, usage: "현업" })).toBe(true);
    expect(hasDetails({ ...base, files: [{ path: "/etc", about: "설정" }] })).toBe(true);
  });
  it("값이 없는 칸만 있으면 자세히를 두지 않는다", () => {
    expect(hasDetails(base)).toBe(false);
    expect(hasDetails({ ...base, usage: null, files: [] })).toBe(false);
  });
  it("경로를 탭하면 ls -l 경로가 들어간다", () => {
    expect(lsInsert("/etc/hosts")).toBe("ls -l /etc/hosts");
  });
});

describe("WB-32 디렉터리 지도", () => {
  const map = [
    { path: "/etc/ssh", label: "ssh 설정" },
    { path: "/", label: "루트" },
    { path: "/etc", label: "설정 모음" },
  ];

  it("경로 순으로 윗길이 먼저 오고 깊이가 붙는다", () => {
    const rows = mapRows(map, []);
    expect(rows.map((r) => r.path)).toEqual(["/", "/etc", "/etc/ssh"]);
    expect(rows.map((r) => r.depth)).toEqual([0, 1, 2]);
    expect(rows.map((r) => r.name)).toEqual(["/", "etc", "ssh"]);
  });

  it("dirs_seen에 든 경로만 진하다", () => {
    const rows = mapRows(map, ["/etc"]);
    expect(rows.map((r) => r.seen)).toEqual([false, true, false]);
  });

  it("본 경로를 누르면 뜻, 안 본 경로는 아무것도 없다", () => {
    expect(labelFor(map, ["/etc"], "/etc")).toBe("설정 모음");
    expect(labelFor(map, ["/etc"], "/etc/ssh")).toBeNull();
    expect(labelFor(map, [], "/")).toBeNull();
  });

  it("지도 안에 윗길이 없는 경로는 이름이 경로 전체다", () => {
    expect(mapRows([{ path: "~/lab/data", label: "x" }], [])[0].name).toBe("~/lab/data");
  });
});

describe("WB-33 예측 화면", () => {
  it("unit_predict는 워밍업 예측과 같은 시트다(제목 예측, 주 버튼 보내기, 실행 기록 줄 없음)", () => {
    const m = deriveSheet(makeState({ phase: "unit_predict" }), ui, "");
    expect(m.inputTitle).toBe(S.titlePredict);
    expect(m.primary).toMatchObject({ kind: "send", label: S.btnSend });
    expect(m.top).toEqual({ kind: "text", text: S.predictPrompt });
    expect(m.showRunsSummary).toBe(false);
  });

  it("빈 문장도 서버로 보낸다(실행 기록 차단이 없다)", () => {
    expect(blockedForNoRun(makeState({ phase: "unit_predict", runs: [] }), "submit")).toBe(false);
  });

  it("예측한 단위의 판정 뒤에는 예측과 실행 결과를 나란히 보인다", () => {
    const s = makeState({
      phase: "unit_explain",
      challenge: unit({ meta: meta({ predict: true }) }),
      prediction: "예측 글",
      runs: [makeRun("r1", "a\nb\nc\nd")],
      last_verdict: { verdict: "correct", good: "g", look: null, terms: [] },
    });
    expect(deriveSheet(s, ui, "").comparison).toEqual({ prediction: "예측 글", resultLines: ["a", "b", "c"] });
  });

  it("예측하지 않는 단위에는 비교가 없다", () => {
    const s = makeState({ phase: "unit_explain", challenge: unit({ meta: meta() }), prediction: "x" });
    expect(deriveSheet(s, ui, "").comparison).toBeNull();
  });
});

describe("WB-34 오늘 수업", () => {
  it("일반 모드의 더보기에 오늘 수업이 있고 샌드박스에는 없다", () => {
    const ids = menuItems(makeState(), allowsTopic(makeState())).map((i) => i.id);
    expect(ids).toEqual(["hint", "topic", "switch_mode", "reset_vm"]);
    expect(menuItems(makeState({ phase: "sandbox", challenge: null }), true).map((i) => i.id)).toEqual(["switch_mode"]);
  });

  it("topic 모드는 입력 칸 제목과 주 버튼을 바꾼다", () => {
    const m = deriveSheet(makeState(), { ...ui, topic: true }, "");
    expect(m.topic).toBe(true);
    expect(m.inputTitle).toBe(S.titleTopic);
    expect(m.primary).toMatchObject({ kind: "topic" });
    expect(m.showRunsSummary).toBe(false);
  });

  it("샌드박스에서는 topic 모드가 적용되지 않는다", () => {
    expect(deriveSheet(makeState({ phase: "sandbox", challenge: null }), { ...ui, topic: true }, "").topic).toBe(false);
  });

  type ActFn = (id: string, req: ActRequest) => Promise<ApiResult<CycleState>>;
  function setup(initial: CycleState, act: ActFn) {
    const store = createStore();
    store.applyState(initial, 1);
    const timers = fakeTimers();
    const drafts = createDraftStore(memStorage(), timers);
    const api = { act: vi.fn(act) };
    const ctrl = createController({ subject: "s1", api, store, drafts, timers, onAuthLost: vi.fn(), onMessage: () => undefined });
    return { api, ctrl, store };
  }
  const okState = (s: CycleState): ApiResult<CycleState> => ({ ok: true, value: s, rev: 2 });

  it("메뉴에서 열면 지금 값을 채우고, 보내면 60자로 잘라 topic 행동을 보내고 칸을 닫는다", async () => {
    const t = setup(makeState({ topic: { text: "어제 주제", date: "2026-11-27" } }), async () => okState(makeState()));
    await t.ctrl.pickMenu("topic");
    expect(t.ctrl.getUi().topic).toBe(true);
    expect(t.ctrl.getInput("topic")).toBe("어제 주제");
    t.ctrl.setInput("topic", "가".repeat(80));
    await t.ctrl.pressPrimary("topic");
    expect(t.api.act).toHaveBeenCalledWith("s1", { seq: 1, action: "topic", text: "가".repeat(60) });
    expect(t.ctrl.getUi().topic).toBe(false);
  });

  it("topic을 보내도 쓰던 설명 입력은 지우지 않는다", async () => {
    const t = setup(makeState(), async () => okState(makeState()));
    t.ctrl.setInput("main", "쓰던 설명");
    await t.ctrl.pickMenu("topic");
    await t.ctrl.pressPrimary("topic");
    expect(t.ctrl.getInput("main")).toBe("쓰던 설명");
  });

  it("빈 문장도 보낸다(지우기)", async () => {
    const t = setup(makeState({ topic: { text: "x", date: "d" } }), async () => okState(makeState()));
    await t.ctrl.pickMenu("topic");
    t.ctrl.setInput("topic", "  ");
    await t.ctrl.pressPrimary("topic");
    expect(t.api.act).toHaveBeenCalledWith("s1", { seq: 1, action: "topic", text: "" });
  });

  it("취소하면 칸이 닫힌다", async () => {
    const t = setup(makeState(), async () => okState(makeState()));
    await t.ctrl.pickMenu("topic");
    t.ctrl.cancel();
    expect(t.ctrl.getUi().topic).toBe(false);
  });

  it("오늘 수업 한 줄은 입력 모드에서 숨는다(WB-29)", () => {
    const css = readFileSync(new URL("./cycle.css", import.meta.url), "utf8");
    expect(css).toMatch(/:root\[data-input\] \.cy-map-btn,\s*:root\[data-input\] \.cy-topic \{ display: none; \}/);
  });
});

describe("WB-35 샌드박스 화면", () => {
  const sbx = (over: Partial<CycleState> = {}): CycleState => makeState({ phase: "sandbox", challenge: null, areas: [], area_current: "", ...over });

  it("과제 줄 자리에는 샌드박스 한 줄이고 탭 동작이 없다", () => {
    expect(taskLine(null, "sandbox")).toEqual({ text: S.sandboxTask, tappable: false });
  });

  it("시트에는 설명 칸과 주 버튼 방금 것 봐 줘(review) 하나뿐이다", () => {
    const m = deriveSheet(sbx(), ui, "");
    expect(m.inputTitle).toBe(S.titleSandbox);
    expect(m.primary).toMatchObject({ kind: "review", label: S.btnReview, locked: false });
    expect(m.hintText).toBeNull();
    expect(m.confirmReveal).toBe(false);
  });

  it("판정과 도착지 카드는 일반 모드와 같은 부품이다", () => {
    const arrival = { summary: "s", sections: [], terms: [] };
    const m = deriveSheet(sbx({ last_verdict: { verdict: "partial", good: "g", look: "l", terms: [] }, arrival }), ui, "내 설명");
    expect(m.top).toMatchObject({ kind: "verdict", verdict: "partial" });
    expect(m.arrival).toEqual(arrival);
    expect(m.primary?.kind).toBe("review");
  });

  it("busy면 주 버튼이 잠긴다", () => {
    expect(deriveSheet(sbx({ busy: true }), ui, "").primary?.locked).toBe(true);
  });

  it("더보기에는 연습으로 가는 항목만 있다(VM 되돌리기는 시트 위쪽 작은 버튼)", () => {
    expect(menuItems(sbx(), true).map((i) => i.id)).toEqual(["switch_mode"]);
  });

  it("WB-28a 다른 모드 주소", () => {
    expect(otherModeUrl("/linux/practice")).toBe("/linux/sandbox");
    expect(otherModeUrl("/db-python/sandbox")).toBe("/db-python/practice");
    expect(otherModeUrl("/cycle.html")).toBe(null);
  });

  it("실행 기록이 없으면 review도 서버까지 가지 않는다", () => {
    expect(blockedForNoRun(sbx({ runs: [] }), "review")).toBe(true);
    expect(blockedForNoRun(sbx({ runs: [makeRun("r1")] }), "review")).toBe(false);
  });

  it("review를 보내면 설명이 본문이고 받아들여지면 입력을 비운다", async () => {
    const store = createStore();
    store.applyState(sbx({ runs: [makeRun("r1")] }), 1);
    const timers = fakeTimers();
    const drafts = createDraftStore(memStorage(), timers);
    const api = { act: vi.fn(async () => ({ ok: true, value: sbx({ runs: [makeRun("r1")] }), rev: 2 }) as ApiResult<CycleState>) };
    const ctrl = createController({ subject: "s1", api, store, drafts, timers, onAuthLost: vi.fn(), onMessage: () => undefined });
    ctrl.setInput("main", "이건 ~입니다");
    await ctrl.pressPrimary("review");
    expect(api.act).toHaveBeenCalledWith("s1", { seq: 1, action: "review", text: "이건 ~입니다" });
    expect(ctrl.getInput("main")).toBe("");
  });

  it("샌드박스에는 진행률 점과 헤더 지도 외 요소 규칙이 css에 있다", () => {
    const css = readFileSync(new URL("./cycle.css", import.meta.url), "utf8");
    expect(css).toContain(".cy-sheet.is-map > :not(.cy-handle):not(.cy-dirmap)");
  });
});

describe("WB-36 단위 넣기", () => {
  it("sql 단위는 sql \"...\"로 감싸고 안쪽 큰따옴표는 \\\"로 바꾼다", () => {
    expect(insertText(unit({ form: "sql", text: "SELECT 1" }))).toBe('sql "SELECT 1"');
    expect(insertText(unit({ form: "sql", text: 'SELECT "a" FROM t' }))).toBe('sql "SELECT \\"a\\" FROM t"');
    // bash가 큰따옴표 안에서 푸는 $, `, \도 막는다
    expect(insertText(unit({ form: "sql", text: "SELECT '$x' `y` \\n" }))).toBe("sql \"SELECT '\\$x' \\`y\\` \\\\n\"");
  });

  it("path 단위는 경로만, cmd와 script와 형식 없음은 글자 그대로", () => {
    expect(insertText(unit({ form: "path", text: "/etc/hosts" }))).toBe("/etc/hosts");
    expect(insertText(unit({ form: "cmd", text: "ip a" }))).toBe("ip a");
    expect(insertText(unit({ form: "script", text: "./run.sh" }))).toBe("./run.sh");
    expect(insertText(unit({ text: "ip a" }))).toBe("ip a");
  });
});

describe("WB-29 새 요소가 휴대폰 규칙을 지킨다", () => {
  const css = readFileSync(new URL("./cycle.css", import.meta.url), "utf8");

  it("지도 버튼은 전체 화면 버튼 왼쪽에 놓여 그 자리를 가리지 않는다", () => {
    const fs = /\.cy-fs \{[^}]*right: var\(--lh-s2\); width: 32px/.test(css);
    const map = /\.cy-map-btn \{[^}]*right: calc\(var\(--lh-s2\) \+ 32px \+ var\(--lh-s1\)\)/.test(css);
    expect(fs && map).toBe(true);
  });

  it("별은 굵게 쓰지 않는다(WB-22)", () => {
    const rule = /\.cy-stars \{[^}]*\}/.exec(css)?.[0] ?? "";
    expect(rule).not.toMatch(/font-weight:\s*(700|bold)/);
  });

  it("도착지 고정 칸은 flex가 아닌 블록이다(WB-9)", () => {
    expect(/\.cy-file \{ display: block;/.test(css)).toBe(true);
  });
});
