// 디렉터리 지도 패널(WB-32). 시트 안에 놓이며 시트 손잡이 규칙(WB-4c)을 그대로 따른다.
// 진한 경로를 누르면 뜻 한 줄이 보이고, 옅은 경로는 눌러도 아무것도 보이지 않는다.

import { labelFor, mapRows, type DirMapItem } from "../dir-map-model";
import { S } from "../strings.ko";
import { clear, el } from "./dom";

export interface DirMap {
  root: HTMLElement;
  render(map: readonly DirMapItem[], seen: readonly string[]): void;
}

export function createDirMap(opts: { onClose: () => void }): DirMap {
  const list = el("div", { class: "cy-map-list" });
  const close = el("button", { class: "cy-more-link", type: "button" }, S.mapClose);
  close.addEventListener("click", opts.onClose);
  const head = el("div", { class: "cy-map-head" }, el("span", { class: "cy-label" }, S.mapTitle), close);
  const root = el("div", { class: "cy-dirmap", hidden: true }, head, list);
  // 뜻을 펼친 경로. 상태가 다시 그려져도 유지한다
  let shown: string | null = null;
  let last: { map: readonly DirMapItem[]; seen: readonly string[] } = { map: [], seen: [] };

  function render(map: readonly DirMapItem[], seen: readonly string[]): void {
    last = { map, seen };
    clear(list);
    for (const row of mapRows(map, seen)) {
      const style = `--d:${row.depth}`;
      if (!row.seen) {
        list.append(el("div", { class: "cy-map-row is-unseen", style }, row.name));
        continue;
      }
      const b = el("button", { class: "cy-map-row is-seen", type: "button", style }, row.name);
      b.addEventListener("click", () => {
        shown = shown === row.path ? null : row.path;
        render(last.map, last.seen);
      });
      list.append(b);
      const text = shown === row.path ? labelFor(map, seen, row.path) : null;
      if (text !== null) list.append(el("div", { class: "cy-map-label", style }, text));
    }
  }
  return { root, render };
}
