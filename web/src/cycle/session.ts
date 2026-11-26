// 토큰과 마지막으로 연 과목의 보관(WB-2). 토큰은 번들에 넣지 않고 학습자가 한 번 입력해 localStorage에 둔다.
// Storage를 받아 쓰므로 테스트에서 메모리 저장소를 넣을 수 있다.

const TOKEN_KEY = "lh:cycle:token";
const LAST_SUBJECT_KEY = "lh:cycle:last-subject";

export interface Session {
  getToken(): string | null;
  setToken(token: string): void;
  /** E_AUTH를 받았을 때 지우고 토큰 입력으로 돌아간다 */
  clearToken(): void;
  getLastSubject(): string | null;
  setLastSubject(id: string): void;
}

export function createSession(store: Pick<Storage, "getItem" | "setItem" | "removeItem">): Session {
  return {
    getToken: () => {
      const v = store.getItem(TOKEN_KEY);
      return v && v.length > 0 ? v : null;
    },
    setToken: (token) => store.setItem(TOKEN_KEY, token.trim()),
    clearToken: () => store.removeItem(TOKEN_KEY),
    getLastSubject: () => store.getItem(LAST_SUBJECT_KEY),
    setLastSubject: (id) => store.setItem(LAST_SUBJECT_KEY, id),
  };
}

/** 과목이 하나면 선택을 건너뛰고 그 과목을 연다. 둘 이상이면 선택 화면이며 null이다 */
export function pickSubject(ids: string[]): string | null {
  return ids.length === 1 ? ids[0] : null;
}

/** 선택 화면의 순서. 마지막으로 연 과목이 목록에 있으면 맨 앞에 둔다 */
export function orderSubjects<T extends { id: string }>(items: T[], last: string | null): T[] {
  const i = items.findIndex((x) => x.id === last);
  if (i <= 0) return items;
  return [items[i], ...items.slice(0, i), ...items.slice(i + 1)];
}
