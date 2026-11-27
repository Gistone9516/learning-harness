// 디렉터리 지도의 순수 규칙(WB-32, IF-37). 들여쓰기 나무로 보이고, 본 적 있는 경로만 진하게 둔다.
// 본 적 없는 경로는 이름이나 뜻을 먼저 알려주지 않으므로 눌러도 아무것도 보이지 않는다.

export interface DirMapItem {
  path: string;
  label: string;
}

export interface MapRow {
  path: string;
  /** 줄에 보일 이름. 지도 안에 윗길이 있으면 그 아래 이름만, 없으면 경로 전체 */
  name: string;
  depth: number;
  seen: boolean;
}

const segments = (p: string): string[] => p.split("/").filter((x) => x.length > 0);

/** 지도 안에서 가장 가까운 윗길을 찾는다. 없으면 null */
function nearestParent(path: string, all: ReadonlySet<string>): string | null {
  const segs = segments(path);
  const abs = path.startsWith("/");
  for (let n = segs.length - 1; n >= 1; n--) {
    const cand = (abs ? "/" : "") + segs.slice(0, n).join("/");
    if (all.has(cand)) return cand;
  }
  // 루트 "/" 자체가 지도에 있으면 모든 절대 경로의 윗길이다
  if (abs && path !== "/" && all.has("/")) return "/";
  return null;
}

/** 경로 순으로 정렬해 윗길이 아랫길보다 앞에 오게 하고 깊이와 본 적 여부를 붙인다 */
export function mapRows(map: readonly DirMapItem[], seen: readonly string[]): MapRow[] {
  const seenSet = new Set(seen);
  const all = new Set(map.map((m) => m.path));
  return [...map]
    .sort((a, b) => (a.path < b.path ? -1 : a.path > b.path ? 1 : 0))
    .map((m) => {
      const parent = nearestParent(m.path, all);
      const segs = segments(m.path);
      const name = parent === null ? m.path : segs[segs.length - 1] ?? m.path;
      return { path: m.path, name, depth: m.path === "/" ? 0 : segments(m.path).length, seen: seenSet.has(m.path) };
    });
}

/** 눌렀을 때 보일 한 줄. 본 적 없는 경로는 null이다(먼저 알려주지 않음) */
export function labelFor(map: readonly DirMapItem[], seen: readonly string[], path: string): string | null {
  if (!seen.includes(path)) return null;
  return map.find((m) => m.path === path)?.label ?? null;
}
