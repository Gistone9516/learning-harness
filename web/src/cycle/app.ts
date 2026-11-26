// 화면 흐름: 토큰 입력, 과목 선택, 사이클 화면(web.md 2절). 과목이 하나면 선택을 건너뛰고 마지막으로 연 과목을 기억한다.

import { createApi } from "./api";
import { createSession, orderSubjects, pickSubject } from "./session";
import { createStore } from "./store";
import { realTimers } from "./timers";
import { renderGate } from "./view/gate";
import { mountScreen } from "./view/screen";
import { renderSubjects } from "./view/subjects";
import { S } from "./strings.ko";

export function startApp(root: HTMLElement): void {
  const session = createSession(localStorage);
  const api = createApi({ getToken: () => session.getToken() });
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

  const openSubject = (id: string): void => {
    session.setLastSubject(id);
    leave();
    dispose = mountScreen(root, {
      subject: id,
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
    const r = await api.subjects();
    if (!r.ok) {
      if (r.error === "E_AUTH") {
        session.clearToken();
        showGate(true);
      } else {
        root.textContent = S.networkError;
      }
      return;
    }
    const only = pickSubject(r.value.map((x) => x.id));
    if (only) openSubject(only);
    else renderSubjects(root, orderSubjects(r.value, session.getLastSubject()), openSubject);
  }

  if (session.getToken()) void showSubjects();
  else showGate(false);
}
