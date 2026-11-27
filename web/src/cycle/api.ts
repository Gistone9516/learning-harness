// HTTP 호출(server.md 3절). 모든 요청은 Authorization: Bearer 토큰을 단다(SV-1). 토큰은 URL에 넣지 않는다.
// fetch와 토큰 공급 함수를 주입받는다.

import type { Action, CycleState, ErrorCode, HistoryReply, Mode, SubjectItem, TermReply } from "./types";

/** E_NETWORK는 서버가 아니라 화면에서 만든 값이다(연결 실패, 본문 해석 실패) */
export type ApiErrorCode = ErrorCode | "E_NETWORK";

export interface ApiFail {
  ok: false;
  error: ApiErrorCode;
  detail: string;
  /** E_STALE에 함께 오는 현재 상태(WB-16) */
  state?: CycleState;
  rev?: number;
}

export type ApiResult<T> = { ok: true; value: T; rev?: number } | ApiFail;

export interface ActRequest {
  seq: number;
  action: Action;
  text?: string;
}

export interface Api {
  subjects(): Promise<ApiResult<SubjectItem[]>>;
  state(id: string): Promise<ApiResult<CycleState>>;
  act(id: string, req: ActRequest): Promise<ApiResult<CycleState>>;
  /** WB-23, WB-24 용어 뜻. 사이클 상태를 바꾸지 않는다(SV-17) */
  term(id: string, term: string, context?: string): Promise<ApiResult<TermReply>>;
  /** WB-41 SV-24 사용한 명령 기록. 사이클 상태를 바꾸지 않는다 */
  history(id: string, mode: Mode): Promise<ApiResult<HistoryReply>>;
}

export interface ApiConfig {
  /** 같은 출처이므로 기본은 빈 문자열이다 */
  baseUrl?: string;
  /** IF-28 state와 act에 ?mode= 로 붙는다. 없으면 붙이지 않고 서버가 practice로 본다 */
  mode?: Mode;
  getToken: () => string | null;
  fetchImpl?: typeof fetch;
}

const KNOWN: readonly string[] = [
  "E_AUTH", "E_SUBJECT", "E_STALE", "E_BUSY", "E_PHASE", "E_NO_RUN", "E_BAD_INPUT", "E_VM", "E_INTERNAL",
];

function isObj(v: unknown): v is Record<string, unknown> {
  return typeof v === "object" && v !== null;
}

/** act 응답 본문에서 상태와 rev를 꺼낸다. { state, rev } 모양과 CycleState에 rev가 붙은 모양을 모두 받는다 */
export function parseStateBody(body: unknown): { state: CycleState; rev?: number } | null {
  if (!isObj(body)) return null;
  const rev = typeof body.rev === "number" ? body.rev : undefined;
  const inner = isObj(body.state) ? body.state : isObj(body.s) ? body.s : body;
  if (typeof inner.phase !== "string" || typeof inner.seq !== "number") return null;
  const { rev: _drop, ...rest } = inner as Record<string, unknown>;
  return { state: rest as unknown as CycleState, rev };
}

export function createApi(cfg: ApiConfig): Api {
  const doFetch = cfg.fetchImpl ?? ((...a: Parameters<typeof fetch>) => fetch(...a));
  const base = cfg.baseUrl ?? "";
  const modeQuery = cfg.mode ? `?mode=${cfg.mode}` : "";

  async function call(path: string, init: RequestInit): Promise<{ status: number; body: unknown } | ApiFail> {
    const headers: Record<string, string> = { ...(init.headers as Record<string, string> | undefined) };
    const token = cfg.getToken();
    if (token) headers.Authorization = `Bearer ${token}`;
    try {
      const res = await doFetch(base + path, { ...init, headers });
      let body: unknown = null;
      try {
        body = await res.json();
      } catch {
        body = null;
      }
      return { status: res.status, body };
    } catch (e) {
      return { ok: false, error: "E_NETWORK", detail: e instanceof Error ? e.message : "network" };
    }
  }

  function toFail(status: number, body: unknown): ApiFail {
    const o = isObj(body) ? body : {};
    const code = typeof o.error === "string" && KNOWN.includes(o.error) ? (o.error as ErrorCode) : "E_INTERNAL";
    const fail: ApiFail = { ok: false, error: code, detail: typeof o.detail === "string" ? o.detail : `HTTP ${status}` };
    const parsed = parseStateBody(o.state ?? o.s ?? null);
    if (parsed) fail.state = parsed.state;
    if (typeof o.rev === "number") fail.rev = o.rev;
    return fail;
  }

  async function stateCall(path: string, init: RequestInit): Promise<ApiResult<CycleState>> {
    const r = await call(path, init);
    if ("ok" in r) return r;
    if (r.status >= 400) return toFail(r.status, r.body);
    const parsed = parseStateBody(r.body);
    if (!parsed) return { ok: false, error: "E_NETWORK", detail: "bad body" };
    return { ok: true, value: parsed.state, rev: parsed.rev };
  }

  return {
    async subjects() {
      const r = await call("/api/subjects", { method: "GET" });
      if ("ok" in r) return r;
      if (r.status >= 400) return toFail(r.status, r.body);
      return Array.isArray(r.body)
        ? { ok: true, value: r.body as SubjectItem[] }
        : { ok: false, error: "E_NETWORK", detail: "bad body" };
    },
    state: (id) => stateCall(`/api/s/${encodeURIComponent(id)}/state${modeQuery}`, { method: "GET" }),
    act: (id, req) =>
      stateCall(`/api/s/${encodeURIComponent(id)}/act${modeQuery}`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(req),
      }),
    async history(id, mode) {
      const r = await call(`/api/s/${encodeURIComponent(id)}/history?mode=${mode}`, { method: "GET" });
      if ("ok" in r) return r;
      if (r.status >= 400) return toFail(r.status, r.body);
      const b = r.body;
      if (!isObj(b) || !Array.isArray(b.groups)) return { ok: false, error: "E_NETWORK", detail: "bad body" };
      return { ok: true, value: { groups: b.groups as HistoryReply["groups"] } };
    },
    async term(id, term, context) {
      const r = await call(`/api/s/${encodeURIComponent(id)}/term`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(context !== undefined ? { term, context } : { term }),
      });
      if ("ok" in r) return r;
      if (r.status >= 400) return toFail(r.status, r.body);
      const b = r.body;
      if (!isObj(b) || typeof b.meaning !== "string") return { ok: false, error: "E_NETWORK", detail: "bad body" };
      return {
        ok: true,
        value: { term: typeof b.term === "string" ? b.term : term, meaning: b.meaning, cached: b.cached === true },
      };
    },
  };
}
