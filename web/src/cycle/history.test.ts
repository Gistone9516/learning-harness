import { describe, expect, it } from "vitest";
import { historyInsert, historyRows, isSqlSubject, relativeTime } from "./history-model";
import { paneAfterSwipe, paneOnEvent, swipeLocks, switchVisible } from "./pane-model";
import { createApi } from "./api";
import type { HistoryReply } from "./types";

const NOW = Date.parse("2026-11-27T12:00:00Z");

describe("WB-39 두 칸 시트", () => {
  it("WB-39 새 과제와 판정 도착은 학습 칸으로 돌린다", () => {
    expect(paneOnEvent("history", "challenge_presented")).toBe("learn");
    expect(paneOnEvent("history", "verdict_arrived")).toBe("learn");
  });
  it("WB-39 지도가 열려 있으면 전환을 숨긴다", () => {
    expect(switchVisible(true)).toBe(false);
    expect(switchVisible(false)).toBe(true);
  });
  it("WB-39 history API는 mode를 붙여 GET한다", async () => {
    const calls: { url: string; init: RequestInit }[] = [];
    const api = createApi({
      getToken: () => "tok",
      fetchImpl: (async (url: string, init: RequestInit) => {
        calls.push({ url, init });
        return new Response(JSON.stringify({ groups: [] }), { status: 200 });
      }) as unknown as typeof fetch,
    });
    const r = await api.history("net", "sandbox");
    expect(r).toEqual({ ok: true, value: { groups: [] } });
    expect(calls[0].url).toBe("/api/s/net/history?mode=sandbox");
    expect((calls[0].init.headers as Record<string, string>).Authorization).toBe("Bearer tok");
  });
});

describe("WB-40 전환", () => {
  it("WB-40 가로 60px 이상이고 세로의 1.5배 이상이면 바꾼다", () => {
    expect(paneAfterSwipe("learn", -60, 0)).toBe("history");
    expect(paneAfterSwipe("history", 80, 20)).toBe("learn");
  });
  it("WB-40 60px 미만이거나 비스듬하면 그대로", () => {
    expect(paneAfterSwipe("learn", -59, 0)).toBe("learn");
    expect(paneAfterSwipe("learn", -90, 61)).toBe("learn");
    expect(paneAfterSwipe("learn", -90, 60)).toBe("history");
  });
  it("WB-40 10px 이상 가로로 움직여야 잠근다", () => {
    expect(swipeLocks(9, 0)).toBe(false);
    expect(swipeLocks(10, 3)).toBe(true);
    expect(swipeLocks(12, 20)).toBe(false);
  });
});

describe("WB-41 기록 칸 목록", () => {
  const reply: HistoryReply = {
    groups: [
      { key: "ls", form: "cmd", count: 3, last: "2026-11-27T11:57:00Z", items: [{ cmd: "ls -l", count: 2, last: "2026-11-27T11:57:00Z" }, { cmd: "ls", count: 1, last: "2026-11-27T10:00:00Z" }] },
      { key: "SELECT", form: "sql", count: 1, last: "2026-11-25T12:00:00Z", items: [{ cmd: "SELECT 1", count: 1, last: "2026-11-25T12:00:00Z" }] },
    ],
  };
  it("WB-41 상대 시간", () => {
    expect(relativeTime("2026-11-27T11:57:00Z", NOW)).toBe("3분 전");
    expect(relativeTime("2026-11-27T11:59:50Z", NOW)).toBe("방금");
    expect(relativeTime("2026-11-27T09:00:00Z", NOW)).toBe("3시간 전");
    expect(relativeTime("2026-11-25T12:00:00Z", NOW)).toBe("2일 전");
    expect(relativeTime("not a date", NOW)).toBe("");
  });
  it("WB-41 줄은 묶음마다 하나이고 ×n은 2 이상일 때만", () => {
    const rows = historyRows(reply, new Set(), NOW);
    expect(rows.map((r) => [r.key, r.countLabel, r.when, r.items.length])).toEqual([
      ["ls", "×3", "3분 전", 0],
      ["SELECT", "", "2일 전", 0],
    ]);
  });
  it("WB-41 펼친 줄만 items를 가진다", () => {
    const rows = historyRows(reply, new Set(["ls"]), NOW);
    expect(rows[0].expanded).toBe(true);
    expect(rows[0].items.map((i) => [i.cmd, i.countLabel])).toEqual([["ls -l", "×2"], ["ls", ""]]);
    expect(historyRows(null, new Set(), NOW)).toEqual([]);
  });
  it("WB-41 sql 과목이면 sql 감싸개를 씌우고 아니면 그대로(WB-29와 같은 이스케이프)", () => {
    expect(historyInsert("ls -l", false)).toBe("ls -l");
    expect(historyInsert('SELECT "a" FROM t', true)).toBe('sql "SELECT \\"a\\" FROM t"');
  });
  it("WB-41 sql 과목 판별", () => {
    expect(isSqlSubject(null)).toBe(false);
  });
});

describe("WB-41 sql 감싸개는 묶음의 form으로", () => {
  it("WB-41 form이 sql인 묶음만 감싼다", () => {
    const rows = historyRows(
      { groups: [{ key: "SELECT", form: "sql", count: 1, last: "2026-11-27T11:57:00Z", items: [{ cmd: "SELECT 1", count: 1, last: "2026-11-27T11:57:00Z" }] }] },
      new Set(["SELECT"]),
      NOW,
    );
    expect(rows[0].form).toBe("sql");
    expect(historyInsert(rows[0].items[0].cmd, rows[0].form === "sql")).not.toBe("SELECT 1");
    expect(historyInsert("ls -l", false)).toBe("ls -l");
  });
});
