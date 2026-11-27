// 공통 계약(specs/v6/_인터페이스계약.md)의 타입을 그대로 옮긴 파일이다(IF-3).
// 필드 이름과 enum 값은 lh/core/types.py와 글자까지 같아야 한다. 여기서만 정의하고 다른 곳에서 다시 정의하지 않는다.

/** IF-4 사이클 단계 */
export type Phase =
  | "idle"
  | "warmup_predict"
  | "warmup_run"
  | "warmup_result"
  | "unit_run"
  | "unit_explain"
  | "combo_run"
  | "combo_explain"
  | "why_answer"
  | "final_run"
  | "track_done"
  | "unit_predict"
  | "sandbox";

/** IF-5 */
export type Verdict = "correct" | "partial" | "wrong" | "hold";
/** IF-6 */
export type CardStatus = "presented" | "explained" | "partial" | "verified" | "failed" | "held";
/** IF-7 */
export type CardKind = "unit" | "combo";
/** IF-8 학습자가 보낼 수 있는 행동 */
export type Action = "submit" | "hint" | "dispute" | "next" | "reveal_confirm" | "giveup" | "reset_vm" | "topic" | "review";
/** IF-28 화면 모드 */
export type Mode = "practice" | "sandbox";
/** IF-29 단위 형식과 변형 */
export type UnitForm = "cmd" | "sql" | "path" | "script";
export type UnitVariant = "normal" | "error";
/** IF-9 */
export type VmState = "connecting" | "ready" | "disconnected" | "resetting" | "reset_failed" | "absent";
/** IF-10 */
export type HintRung = 0 | 1 | 2 | 3;

/** IF-11 */
export interface RunRecord {
  id: string;
  cmd: string;
  output: string;
  truncated: boolean;
  exit: number | null;
  ts: string;
}

/** IF-30 관련 기본 파일과 한 줄 해설 */
export interface FileNote {
  path: string;
  about: string;
}

/** IF-30 단위 정보 */
export interface UnitMeta {
  stars: 1 | 2 | 3;
  usage: string;
  files: FileNote[];
  predict: boolean;
  source: "catalog" | "ai";
}

/** IF-12 지금 학습자 앞에 놓인 과제 */
export interface Challenge {
  kind: "warmup" | "unit" | "combo" | "why" | "final";
  text: string;
  card_key: string | null;
  area: string;
  uses: string[];
  /** IF-29, IF-30. 옛 상태에는 없을 수 있어 화면은 없으면 cmd, normal, null로 본다 */
  form?: UnitForm;
  variant?: UnitVariant;
  meta?: UnitMeta | null;
}

/** IF-35 오늘 수업 */
export interface Topic {
  text: string;
  date: string;
}

/** IF-13a 판정을 좋았던 점, 더 볼 곳, 누를 수 있는 용어로 나눈 모양 */
export interface VerdictReply {
  verdict: Verdict;
  good: string;
  look: string | null;
  terms: string[];
}

/** IF-13b 용어 뜻 */
export interface TermReply {
  term: string;
  meaning: string;
  cached: boolean;
}

/** IF-38 HistoryReply. 오류 없이 끝난 명령을 첫 낱말로 묶은 것. last 내림차순 */
export interface HistoryItem {
  cmd: string;
  count: number;
  last: string;
}
export interface HistoryGroup {
  key: string;
  form: UnitForm;
  count: number;
  last: string;
  items: HistoryItem[];
}
export interface HistoryReply {
  groups: HistoryGroup[];
}

/** IF-13c 도착지 설명. summary는 바로 보이고 sections는 자세히를 눌러야 펼쳐진다 */
export interface Arrival {
  summary: string;
  sections: { title: string; body: string }[];
  /** summary와 body에 글자 그대로 나오는 누를 수 있는 용어 */
  terms: string[];
  /** IF-33 고정 칸. 키트가 단위 정보에서 채운다 */
  usage?: string | null;
  files?: FileNote[];
}

export interface AreaProgress {
  id: string;
  label: string;
  done: boolean;
}

/** IF-13 서버가 화면에 내려주는 상태 전부 */
export interface CycleState {
  schema: 1;
  subject: string;
  config_hash: string;
  seq: number;
  phase: Phase;
  challenge: Challenge | null;
  prediction: string | null;
  last_verdict: VerdictReply | null;
  arrival: Arrival | null;
  notice: string | null;
  hint_rung: HintRung;
  hint_text: string | null;
  hint_terms: string[];
  disputed: boolean;
  runs: RunRecord[];
  areas: AreaProgress[];
  area_current: string;
  busy: boolean;
  fallback: string | null;
  vm: VmState;
  /** SoT 9절. 옛 서버 응답에는 없을 수 있다 */
  mode?: Mode;
  topic?: Topic | null;
  dirs_seen?: string[];
}

/** IF-23 오류 코드 */
export type ErrorCode =
  | "E_AUTH"
  | "E_SUBJECT"
  | "E_STALE"
  | "E_BUSY"
  | "E_PHASE"
  | "E_NO_RUN"
  | "E_BAD_INPUT"
  | "E_VM"
  | "E_INTERNAL";

/** server.md 3절 과목 목록 한 항목 */
export interface SubjectItem {
  id: string;
  label: string;
  /** IF-27 화면 경로. 없으면 id를 쓴다 */
  path?: string;
  /** IF-37 디렉터리 지도 */
  dir_map?: { path: string; label: string }[];
}

/** server.md 4절 WebSocket 메시지. 화면에서 보내는 것 */
export type ClientMessage =
  | { t: "auth"; token: string; mode?: Mode }
  | { t: "in"; d: string }
  | { t: "resize"; cols: number; rows: number };

/** server.md 4절, 서버에서 오는 것. SV-8a에 따라 state에는 rev가 붙는다 */
export type ServerMessage =
  | { t: "out"; d: string }
  | { t: "state"; s: CycleState; rev: number }
  | { t: "run"; r: RunRecord }
  | { t: "vm"; v: VmState; detail?: string }
  | { t: "note"; d: string };
