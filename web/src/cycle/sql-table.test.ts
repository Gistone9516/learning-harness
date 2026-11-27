import { describe, expect, it } from "vitest";
import { runsView } from "./sheet-model";
import { parseSqlTable, previewTable, TABLE_PREVIEW_ROWS } from "./sql-table-model";
import { makeRun } from "./test-fixtures";

const OUT = [
  "+----+-----------+-------+",
  "| id | name      | email |",
  "+----+-----------+-------+",
  "|  1 | 김하늘    | a@b   |",
  "|  4 | 최민준    | NULL  |",
  "+----+-----------+-------+",
].join("\n");

describe("WB-37 SQL 결과 표", () => {
  it("mysql -t 표를 열과 행으로 읽고 한글 너비에 흔들리지 않는다", () => {
    const t = parseSqlTable(OUT);
    expect(t?.cols).toEqual(["id", "name", "email"]);
    expect(t?.rows).toEqual([["1", "김하늘", "a@b"], ["4", "최민준", "NULL"]]);
    expect(t?.before).toBe("");
  });

  it("표 앞뒤 글자는 따로 남긴다", () => {
    const t = parseSqlTable("Warning: x\n" + OUT + "\n2 rows");
    expect(t?.before).toBe("Warning: x");
    expect(t?.after).toBe("2 rows");
  });

  it("표가 아니거나 잘렸거나 칸 수가 어긋나면 null", () => {
    expect(parseSqlTable("ERROR 1064 (42000): syntax")).toBe(null);
    expect(parseSqlTable(OUT.split("\n").slice(0, 5).join("\n"))).toBe(null);
    expect(parseSqlTable(OUT.replace("| a@b   |", "| a | b |"))).toBe(null);
    expect(parseSqlTable("")).toBe(null);
  });

  it("빈 결과 표(행 0개)도 표다", () => {
    const t = parseSqlTable("+----+\n| id |\n+----+\n+----+");
    expect(t?.cols).toEqual(["id"]);
    expect(t?.rows).toEqual([]);
  });

  it("접힌 표는 앞 몇 행만, 펼치면 전부", () => {
    const rows = Array.from({ length: TABLE_PREVIEW_ROWS + 2 }, (_, i) => `| ${i} |`);
    const t = parseSqlTable(["+---+", "| n |", "+---+", ...rows, "+---+"].join("\n"))!;
    expect(previewTable(t, false).table.rows.length).toBe(TABLE_PREVIEW_ROWS);
    expect(previewTable(t, false).hasMore).toBe(true);
    expect(previewTable(t, true).table.rows.length).toBe(TABLE_PREVIEW_ROWS + 2);
  });

  it("실행 기록 보기는 SQL 결과면 table을, 아니면 글자 줄을 준다", () => {
    const [sql] = runsView([makeRun("a", OUT)], new Set());
    expect(sql.table?.rows.length).toBe(2);
    const [txt] = runsView([makeRun("b", "hello")], new Set());
    expect(txt.table).toBe(null);
    expect(txt.lines).toEqual(["hello"]);
  });
});
