// SQL 결과 표 그리기(WB-37). 출력이 mysql -t 표면 진짜 표로, 아니면 글자 그대로 둔다.
// 열이 많으면 표만 옆으로 밀린다(바깥 칸이 가로 스크롤을 맡는다).

import { parseSqlTable, type SqlTable } from "../sql-table-model";
import { el } from "./dom";

export function tableEl(t: SqlTable): HTMLElement {
  const head = el("tr", {}, ...t.cols.map((c) => el("th", {}, c)));
  const body = t.rows.map((r) => el("tr", {}, ...r.map((v) => el("td", { class: v === "NULL" ? "is-null" : "" }, v))));
  const box = el("div", { class: "cy-sqltab" });
  if (t.before) box.append(el("pre", { class: "cy-sqltab-note" }, t.before));
  box.append(el("div", { class: "cy-sqltab-scroll" }, el("table", {}, el("thead", {}, head), el("tbody", {}, ...body))));
  if (t.after) box.append(el("pre", { class: "cy-sqltab-note" }, t.after));
  return box;
}

/** 출력 하나를 표나 글자 칸으로 */
export function outputEl(text: string, preClass: string): HTMLElement {
  const t = parseSqlTable(text);
  return t ? tableEl(t) : el("pre", { class: preClass }, text);
}
