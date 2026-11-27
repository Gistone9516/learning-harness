// 기록 칸의 줄 모양(WB-41). 입출력이 없는 순수 모듈이다.

import { sqlWrap } from "./chrome-model";
import { S } from "./strings.ko";
import type { CycleState, HistoryReply, UnitForm } from "./types";

/** 몇 분 전인지 한 줄로. 시각을 읽지 못하면 빈 글자 */
export function relativeTime(ts: string, nowMs: number): string {
  const t = Date.parse(ts);
  if (Number.isNaN(t)) return "";
  const min = Math.floor(Math.max(0, nowMs - t) / 60000);
  if (min < 1) return S.relNow;
  if (min < 60) return S.relMin(min);
  const hour = Math.floor(min / 60);
  if (hour < 24) return S.relHour(hour);
  return S.relDay(Math.floor(hour / 24));
}

export interface HistoryItemRow {
  cmd: string;
  /** 2회 이상일 때만 ×n */
  countLabel: string;
  when: string;
}

export interface HistoryRow {
  key: string;
  /** 터미널에 넣을 때 sql 감싸개를 씌울지 정한다(IF-38) */
  form: UnitForm;
  countLabel: string;
  when: string;
  expanded: boolean;
  items: HistoryItemRow[];
}

const times = (n: number): string => (n >= 2 ? `×${n}` : "");

/** 묶음마다 줄 하나. 펼친 줄만 items를 가진다 */
export function historyRows(reply: HistoryReply | null, expanded: ReadonlySet<string>, nowMs: number): HistoryRow[] {
  if (!reply) return [];
  return reply.groups.map((g) => {
    const open = expanded.has(g.key);
    return {
      key: g.key,
      form: g.form,
      countLabel: times(g.count),
      when: relativeTime(g.last, nowMs),
      expanded: open,
      items: open ? g.items.map((i) => ({ cmd: i.cmd, countLabel: times(i.count), when: relativeTime(i.last, nowMs) })) : [],
    };
  });
}

/** sql 과목인가. 지금 과제가 sql이거나 이 화면에서 sql 명령을 친 적이 있다 */
export function isSqlSubject(s: CycleState | null): boolean {
  if (!s) return false;
  if (s.challenge?.form === "sql") return true;
  return s.runs.some((r) => /^sql[\s"']/.test(r.cmd));
}

/** WB-41 기록 한 건을 터미널 입력줄에 넣을 글자. Enter는 넣지 않는다 */
export function historyInsert(cmd: string, sql: boolean): string {
  return sql ? sqlWrap(cmd) : cmd;
}
