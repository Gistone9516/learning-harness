// SQL 결과 표 읽기(WB-37). sql 감싸개(VM-17)는 언제나 mysql -t 모양으로 낸다.
//   +----+------+
//   | id | name |
//   +----+------+
//   |  1 | 김하늘 |
//   +----+------+
// 한글은 두 칸 너비로 맞춰져 있어 + 위치로 자르면 어긋난다. 그래서 줄마다 앞뒤 "| "를 떼고 " | "로 나눈다.
// 칸 수가 머리글과 다르면(값 안에 " | "가 든 경우) 표로 보지 않고 글자 그대로 둔다.

export interface SqlTable {
  cols: string[];
  rows: string[][];
  /** 표 앞뒤에 있던 글자(경고, 행 수 안내 등). 없으면 빈 문자열 */
  before: string;
  after: string;
}

const BORDER = /^\+(-+\+)+$/;
const ROW = /^\| (.*) \|$/;

function cells(line: string): string[] | null {
  const m = ROW.exec(line.trimEnd());
  return m ? m[1].split(" | ").map((c) => c.trim()) : null;
}

/** 출력에서 첫 mysql -t 표를 찾는다. 표가 없거나 모양이 어긋나면 null */
export function parseSqlTable(output: string): SqlTable | null {
  const lines = output.split("\n").map((l) => l.replace(/\r$/, ""));
  const start = lines.findIndex((l) => BORDER.test(l.trim()));
  // 위 테두리, 머리글, 가운데 테두리가 차례로 있어야 한다
  if (start < 0 || start + 2 >= lines.length || !BORDER.test(lines[start + 2].trim())) return null;
  const cols = cells(lines[start + 1]);
  if (!cols) return null;
  const rows: string[][] = [];
  let i = start + 3;
  for (; i < lines.length; i++) {
    if (BORDER.test(lines[i].trim())) break;
    const r = cells(lines[i]);
    if (!r || r.length !== cols.length) return null;
    rows.push(r);
  }
  // 아래 테두리가 없으면 잘린 출력이라 표로 보지 않는다
  if (i >= lines.length) return null;
  return {
    cols,
    rows,
    before: lines.slice(0, start).join("\n").trim(),
    after: lines.slice(i + 1).join("\n").trim(),
  };
}

/** 휴대폰에서 접힌 표가 보이는 행 수 */
export const TABLE_PREVIEW_ROWS = 5;

/** 접혔으면 앞 몇 행만 남긴다 */
export function previewTable(t: SqlTable, open: boolean): { table: SqlTable; hasMore: boolean } {
  const hasMore = t.rows.length > TABLE_PREVIEW_ROWS;
  return { table: open || !hasMore ? t : { ...t, rows: t.rows.slice(0, TABLE_PREVIEW_ROWS) }, hasMore };
}
