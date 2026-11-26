// VM 상태 띠와 한 줄 안내(WB-20). ready면 아무것도 보이지 않는다. note는 같은 띠에 4초 보인다.

import { NOTE_MS, vmBand } from "../chrome-model";
import type { Snapshot, Store } from "../store";
import { S } from "../strings.ko";
import type { Timers } from "../timers";
import { el } from "./dom";

export interface Notice {
  root: HTMLElement;
  render(snap: Snapshot): void;
}

export function createNotice(opts: { store: Store; timers: Timers; onRetryReset: () => void }): Notice {
  const text = el("span", { class: "cy-band-text" });
  const retry = el("button", { class: "cy-band-btn", type: "button" }, S.vmRetry);
  retry.addEventListener("click", opts.onRetryReset);
  const root = el("div", { class: "cy-band", hidden: true }, text, retry);
  let timedFor = 0;

  return {
    root,
    render(snap) {
      // note가 새로 생기면 4초 뒤에 지운다
      if (snap.note && snap.note.id !== timedFor) {
        const id = snap.note.id;
        timedFor = id;
        opts.timers.set(() => opts.store.clearNote(id), NOTE_MS);
      }
      const band = snap.state ? vmBand(snap.state.vm, snap.vmDetail) : null;
      if (snap.note) {
        text.textContent = snap.note.text;
        retry.hidden = true;
        root.hidden = false;
      } else if (band) {
        text.textContent = band.text;
        retry.hidden = !band.retry;
        root.hidden = false;
      } else {
        root.hidden = true;
      }
    },
  };
}
