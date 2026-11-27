// 주소로 과목과 모드를 가려내는 순수 규칙(WB-28, IF-27). 화면 주소는 /{path}/practice 와 /{path}/sandbox 다.

import type { Mode, SubjectItem } from "./types";

export interface Route {
  path: string;
  mode: Mode;
}

/** IF-27 path는 소문자, 숫자, 하이픈만 쓰는 1~24자다 */
const ROUTE_RE = /^\/([a-z0-9-]{1,24})\/(practice|sandbox)\/?$/;

export function parseRoute(pathname: string): Route | null {
  const m = ROUTE_RE.exec(pathname);
  return m ? { path: m[1], mode: m[2] as Mode } : null;
}

/** 과목의 화면 경로. path가 없는 과목은 id를 쓴다(IF-27) */
export const subjectPath = (it: SubjectItem): string => it.path ?? it.id;

export const routeUrl = (it: SubjectItem, mode: Mode): string => `/${subjectPath(it)}/${mode}`;

/** WB-28a 지금 주소의 다른 모드 주소. 과목 주소가 아니면 null */
export function otherModeUrl(pathname: string): string | null {
  const r = parseRoute(pathname);
  if (!r) return null;
  return `/${r.path}/${r.mode === "practice" ? "sandbox" : "practice"}`;
}

export type Resolved =
  | { kind: "open"; item: SubjectItem; mode: Mode }
  /** 주소 형식은 맞지만 목록에 없는 path */
  | { kind: "unknown" }
  /** 과목 주소가 아님(루트 등) */
  | { kind: "none" };

export function resolveRoute(pathname: string, items: SubjectItem[]): Resolved {
  const r = parseRoute(pathname);
  if (r === null) return { kind: "none" };
  const item = items.find((x) => subjectPath(x) === r.path);
  return item ? { kind: "open", item, mode: r.mode } : { kind: "unknown" };
}
