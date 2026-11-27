// 화면 흐름: 토큰 입력, 과목 선택, 사이클 화면(web.md 2절). 과목이 하나면 선택을 건너뛰고 마지막으로 연 과목을 기억한다.
// 주소가 /{path}/practice 나 /{path}/sandbox 면 토큰 확인 뒤 과목 선택 없이 그 과목과 모드를 연다(WB-28).

import { createApi } from "./api";
import { resolveRoute, routeUrl } from "./route-model";
import { createSession, orderSubjects, pickSubject } from "./session";
import { createStore } from "./store";
import { realTimers } from "./timers";
import type { Mode, SubjectItem } from "./types";
import { renderGate } from "./view/gate";
import { mountScreen } from "./view/screen";
import { renderSubjects } from "./view/subjects";
import { S } from "./strings.ko";

export function startApp(root: HTMLElement): void {
  const session = createSession(localStorage);
  const store = createStore();
  let dispose: (() => void) | null = null;

  const leave = (): void => {
    dispose?.();
    dispose = null;
  };

  const showGate = (bad: boolean): void => {
    leave();
    renderGate(root, {
      bad,
      onSubmit: (t) => {
        session.setToken(t);
        void showSubjects();
      },
    });
  };

  const openSubject = (item: SubjectItem, mode: Mode): void => {
    session.setLastSubject(item.id);
    leave();
    // 새로 고침해도 같은 화면으로 돌아오게 주소를 맞춘다
    history.replaceState(null, "", routeUrl(item, mode));
    // REST는 모드마다 ?mode= 를 붙이는 api를 따로 만든다(IF-28)
    const api = createApi({ getToken: () => session.getToken(), mode });
    dispose = mountScreen(root, {
      subject: item.id,
      mode,
      dirMap: item.dir_map ?? [],
      api,
      store,
      timers: realTimers,
      getToken: () => session.getToken(),
      onAuthLost: () => {
        session.clearToken();
        showGate(true);
      },
    });
  };

  async function showSubjects(): Promise<void> {
    leave();
    root.textContent = S.loading;
    const r = await createApi({ getToken: () => session.getToken() }).subjects();
    if (!r.ok) {
      if (r.error === "E_AUTH") {
        session.clearToken();
        showGate(true);
      } else {
        root.textContent = S.networkError;
      }
      return;
    }
    const routed = resolveRoute(location.pathname, r.value);
    if (routed.kind === "open") {
      openSubject(routed.item, routed.mode);
      return;
    }
    const onPick = (item: SubjectItem, mode: Mode): void => openSubject(item, mode);
    const ordered = orderSubjects(r.value, session.getLastSubject());
    // 형식은 맞는데 목록에 없는 주소는 과목이 하나여도 목록과 한 줄 안내를 보인다(WB-28)
    if (routed.kind === "unknown") {
      renderSubjects(root, ordered, onPick, S.routeUnknown);
      return;
    }
    if (pickSubject(r.value.map((x) => x.id))) openSubject(r.value[0], "practice");
    else renderSubjects(root, ordered, onPick);
  }

  if (session.getToken()) void showSubjects();
  else showGate(false);
}
