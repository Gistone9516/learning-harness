# v6 명세, lh/server (HTTP, WebSocket, AI 호출, 조립)

> 하나의 프로세스가 여러 과목을 맡는다. core, memory, vm을 조립하고, 화면과는 HTTP와 WebSocket으로 말한다. 공통 타입과 오류 코드는 SoT를 따른다. 규칙 ID는 `SV-n`.

---

## 1. 모듈

| 파일 | 책임 |
|---|---|
| `__main__.py` | 환경 변수 읽기(IF-25), 과목 등록, aiohttp 앱 시작 |
| `registry.py` | 과목 폴더 읽기, config 병합, 과목별 런타임 묶음 |
| `auth.py` | 토큰 검사, CORS |
| `api.py` | HTTP 엔드포인트 |
| `ws.py` | WebSocket 채널 |
| `turn.py` | 턴 처리 루프 (core.step, AI 호출, 기록) |
| `ai.py` | `claude -p` 호출 (기존 `bot/ai.py`에서 옮김) |
| `jobs.py` | 배경 작업 대기열 (카드 기록, 색인) |
| `metrics.py` | 턴 측정 기록 |

의존 라이브러리: `aiohttp`, `asyncssh`, `numpy`, `sentence-transformers`, `kiwipiepy`, `python-dotenv`.

## 2. 인증과 노출

- **SV-1** 모든 요청은 `Authorization: Bearer <LH_TOKEN>`을 요구한다. WebSocket은 연결 직후 첫 메시지 `{ "t": "auth", "token": ... }`로 받고, 2초 안에 오지 않거나 틀리면 닫는다. 토큰을 URL에 넣지 않는다. `LH_TOKEN`은 쉼표로 여러 개를 나열할 수 있고(기기마다 하나), 모든 토큰과 상수 시간으로 비교한다. 한 기기만 막으려면 그 토큰만 지우고 다시 시작한다(2026-11-26 추가).
- **SV-2** `LH_BIND`에 지정한 주소 하나에서만 연다. 휴대폰 원격 접속은 이 PC의 Tailscale 주소를 지정한다. `0.0.0.0`은 거부하고 시작하지 않는다.
- **SV-3** 화면은 같은 서버가 `LH_STATIC`에서 내려준다. 그래서 CORS를 열지 않는다(같은 출처).
- 토큰 비교는 상수 시간 비교를 쓴다.

## 3. HTTP API

모든 경로는 `/api/` 아래다. 응답 본문은 JSON이다.

| 메서드와 경로 | 본문 | 응답 |
|---|---|---|
| `GET /api/health` | | `{ ok: true }` (토큰 불필요) |
| `GET /api/subjects` | | `{ id, label }[]` |
| `GET /api/s/{id}/state` | | CycleState |
| `POST /api/s/{id}/act` | `{ seq, action, text? }` | `{ state: CycleState, rev }` 또는 오류 |

| `POST /api/s/{id}/term` | `{ term, context? }` | TermReply (IF-13b) |

- **SV-17 용어 뜻** (기획 @v5 0.2): `term`은 `term_chars` 이하, `context`(그 용어가 나온 출력 한 줄이나 판정 문장)는 200자 이하. 용어집(ME-24)에 있으면 바로 돌려준다. 없으면 `term` 역할로 AI를 부르고(CO-14b 검증, 재생성 상한 SV-9와 같음) 용어집에 넣는다. 사이클 상태와 `seq`를 바꾸지 않고 과목 잠금도 쥐지 않는다. 기본 문구로 끝나면 `{ term, meaning: prompts.fallback, cached: false }`를 돌려주고 용어집에 넣지 않는다.
- `GET /api/s/{id}/state`도 `{ state, rev }`로 돌려준다. `E_STALE` 오류 본문은 `{ error, detail, state, rev }`이다(web 구현에서 확정, 2026-11-26).

- **SV-4** 과목마다 직전에 받아들인 요청(`seq`를 올린 요청)의 (`seq`, `action`, `text`)와 그 응답을 기억한다. 오류나 기본 문구로 끝난 응답은 기억하지 않으므로, 같은 요청을 다시 보내면 새로 처리된다. 같은 세 값이 다시 오면(두 번 누름, 재전송) 처리하지 않고 그 응답을 그대로 돌려준다. 이 검사를 먼저 하고, 그다음 `seq`가 현재 `state.seq`와 다르면 `E_STALE`과 현재 상태를 함께 돌려준다.
- **SV-4a** `reset_vm`은 `core.step`에 넣지 않고 `vm.snapshot.reset()`을 배경으로 시작한 뒤 현재 상태를 돌려준다. 실행 단계의 `submit`은 VmState가 `ready`가 아니면 `core.step` 전에 `E_VM`을 돌려준다.
- **SV-5** 과목마다 `asyncio.Lock` 하나. `act`는 잠금을 쥔 채 처리한다. 잠금이 이미 쥐어져 있으면 기다리지 않고 `E_BUSY`.
- **SV-6** `text`는 `limits.learner_chars` 이하여야 한다. 넘으면 `E_BAD_INPUT`.

## 4. WebSocket `/api/s/{id}/ws`

텍스트 프레임에 JSON 한 개씩. `t`가 종류다.

| 방향 | `t` | 필드 | 뜻 |
|---|---|---|---|
| 화면에서 | `auth` | `token` | 인증 (SV-1) |
| 화면에서 | `in` | `d` (str) | 터미널 입력 |
| 화면에서 | `resize` | `cols`, `rows` | 터미널 크기 |
| 서버에서 | `out` | `d` (str) | 터미널 출력 (셸 통합 신호 제거됨) |
| 서버에서 | `state` | `s` (CycleState) | 상태가 바뀔 때마다 전체 |
| 서버에서 | `run` | `r` (RunRecord) | 새 실행 기록 |
| 서버에서 | `vm` | `v` (VmState), `detail?` | VM 상태 변화 |
| 서버에서 | `note` | `d` (str) | 한 줄 안내 (VM-6, VM-16) |

- **SV-7** 연결이 붙으면 서버는 `state`, `vm`, 최근 터미널 출력 64KB를 차례로 보낸다. 화면을 새로 열어도 터미널이 비어 보이지 않게 하기 위해서다.
- **SV-8** 연결이 붙을 때 `phase == idle`이면 과목 잠금을 쥐고 `system` 이벤트를 넣는다(CO 전환표 `idle` 행). 그 밖의 단계면 아무 일도 하지 않는다. `idle`에서 `next`가 와도 같은 처리를 한다(AI가 첫 과제를 만들지 못한 뒤 다시 시도).
  - 과목 `_state/`에 턴 기록이 하나도 없으면(트랙 시작) 먼저 `vm.snapshot.reset()`을 끝까지 기다린다.
  - 워밍업 후보가 있어도 VmState가 `ready`가 아니면 워밍업 대신 단위 제시로 간다(`StepCtx`에 `vm_ready`를 넘긴다).
- 실행 기록이 생기면 과목의 `pending_runs`에 넣고 `run` 메시지를 보낸다. 잠금이 비어 있으면 곧바로 `state.runs`에 합쳐 `state`를 보내고, 턴이 도는 중이면 턴이 끝난 뒤 새 상태에 합친다. 새 과제가 제시된 턴이었다면 그 과제 제시 이전 시각의 실행 기록은 버린다.
- **SV-8a** 서버가 보내는 모든 `state`에는 과목별로 1씩 오르는 `rev`를 붙인다(`{ t: "state", s, rev }`, `act` 응답에도 `rev`). 화면은 `rev`가 가장 큰 상태를 쓴다. `seq`가 같아도 `busy`, `fallback`, `runs`가 바뀔 수 있기 때문이다.

## 5. 턴 처리 (turn.py)

```
handle(subject, seq, action, text) -> CycleState
```

1. `core.step`에 행동을 넣는다. 오류면 그대로 돌려준다.
2. `need_ai`가 있으면 `busy = true` 상태를 WebSocket으로 먼저 보낸다.
3. AI 루프(SV-9)를 돌고 결과를 `event=ai`로 다시 `core.step`에 넣는다. `need_check`면 `vm.lab`의 최종 과제 검사를 돌려 결과를 넣는다.
4. 턴 기록을 `memory.turnlog.append`로 남기고 `cycle.json`을 쓴다.
5. `memory.writer.enqueue`로 카드 작업을 넣는다.
6. 측정 기록(SV-14)을 남기고 새 상태를 돌려준다.

- **SV-9 AI 루프**: `core.prompt.build`로 프롬프트를 만들고 `ai.call`을 부른 뒤 `core.validate.parse`로 판정한다. unit 역할은 VM-9 존재 확인까지 거친다. 거부되면 이유를 붙여 다시 부르고, `ai.max_attempts`번 모두 거부되면 SoT IF-24의 기본 문구 상태를 돌려준다.
- **SV-9-ctx** `ValidateCtx.allowed_keys`는 goal 역할에는 CO-21 값을, hint와 why 역할에는 CO-21 값에 현재 과제의 카드 키와 `uses`를 더한 값을 넘긴다. 그렇지 않으면 지금 다루는 단위 이름이 든 힌트가 허용 밖 토큰으로 거부된다(코드 대조에서 확인, 2026-11-26).
- **SV-9d 도착지 설명 잇기** (2026-11-27): 받아들인 턴이 대상 과제(CO-4b)에서 `correct` 판정이나 정답 공개(`reveal_confirm`, `giveup`)였으면, 같은 잠금 안에서 곧바로 `arrive` 이벤트를 넣는다. 응답은 도착지 설명까지 붙은 상태다. `arrive`가 기본 문구로 끝나면 `arrival`은 null로 두고, 학습자가 다음을 누르면 CO-4b의 `next` 경로로 다시 시도된다. `arrive` 프롬프트의 입력은 이번 과제의 실행 기록, 학습자 설명들, 판정들, 기준 자료다.
- **SV-9e 입력 맥락** (CO-4c): `verdict` 결과의 `intent`가 `hint`나 `giveup`이면 그 결과를 받아들이지 않고 같은 잠금 안에서 해당 행동으로 다시 처리한다. 턴 기록의 `action`은 실제로 처리한 행동이고 `learner_text`는 학습자가 쓴 글이다.
- **SV-9a 기본 문구일 때**: 1번에서 받은 새 상태를 버리고, 행동 전 상태에 `fallback`만 채워 돌려준다. `seq`, `phase`, `hint_rung`은 그대로이고 턴 기록과 카드 작업은 없다.
- **SV-9b 끊김 보호**: 턴 처리 1~6은 요청 처리기와 분리된 작업(`asyncio.shield`)으로 돈다. 화면 연결이 끊겨도 AI 호출과 기록은 끝까지 가고, 결과는 다음 `state` 메시지로 전해진다.
- **SV-9c 스트리밍은 쓰지 않는다.** AI 응답은 검증을 통과해야 보여줄 수 있는 JSON 한 줄이라, 글자가 생기는 대로 보여줄 것이 없다. 대기는 WB-13의 표시로 처리한다.
- **SV-10** verdict 역할 전에 `vm.probe.reference`로 기준 자료를 얻는다. 시간이 3초를 넘으면 기준 자료 없이 진행한다.
- **SV-11** 과제 제시(unit, goal, why) 직후 다음 과제를 미리 만들지는 않는다. 학습 기록이 바뀌기 전에 만든 과제는 틀린 재료로 고른 것이 되기 때문이다.

## 6. AI 호출 (ai.py)

- **SV-12** 기존 `bot/ai.py`의 `claude -p` 호출부를 옮긴다. 바뀌는 점:
  - 세션 재개(`--resume`)를 쓰지 않는다. 매 턴 새 호출이고, 맥락은 프롬프트(CO-17)가 다 담는다.
  - `--model`은 config `ai.model_turn` 또는 `ai.model_background`, `--effort`도 같다.
  - `--tools ""`로 도구를 끄고, 출력은 `--output-format json`의 `result`만 쓴다.
  - 타임아웃은 `ai.timeout_s`. 넘으면 프로세스를 죽이고 거부 한 번으로 친다.
- **SV-13** 대화 턴과 배경 작업은 프로세스를 따로 띄운다. 동시에 도는 `claude` 프로세스는 과목마다 대화 1개와, 서버 전체에서 배경 1개(ME-11)까지다.

## 7. 측정과 로그

- **SV-14** 턴마다 과목 `_state/log/metrics.jsonl`에(배경 작업 실패 기록 ME-11과 같은 파일, 쓰는 곳은 `metrics.py` 하나) `{ ts, subject, seq, role, attempts, ms, fallback, reject_reasons[], verdict?, cache_read, cache_write }`를 남긴다. 캐시 값은 `claude` JSON 출력의 `usage`에서 읽는다. 학습자 원문, 실행 출력, 토큰은 남기지 않는다.
- 서버 로그는 표준 `logging`, 파일은 `LH_LOG_DIR`(기본 과목 폴더 밖 키트 `logs/`).

## 8. 과목 등록 (registry.py)

- **SV-15** 과목 config는 서버 시작 때 한 번 읽는다. 해시를 `cycle.json`의 `config_hash`와 비교해 다르면 경고를 로그에 남기고, `area_current`가 새 영역 목록에 없으면 첫 미완료 영역으로 바꾼다. 실행 중 config를 고쳤다면 서버를 다시 시작해야 반영된다.
- **SV-16** 등록을 거부하는 경우: `load_config` 예외(CO-0), 다른 과목과 같은 `vm.vmx`나 `vm.host`(VM-1), 폴더에 `config/subject.json`이 없음. 거부된 과목은 목록에 나오지 않고 이유가 시작 로그에 남는다. 등록된 과목이 하나도 없으면 시작하지 않는다.

## 8a. 과목 확장 (SoT §9, 2026-11-27)

- **SV-18 화면 경로**: 정적 처리기 앞에 `GET /{path}/practice`와 `GET /{path}/sandbox`를 두고 `cycle.html`을 돌려준다(`path`는 등록된 과목의 IF-27 값만). `GET /`는 `cycle.html`(과목 목록). 지금 `/cycle.html`은 그대로 둔다. 모르는 경로는 v5 `index.html`로 넘기지 않고 404다(오타가 v5 화면으로 열리지 않게). 화면 번들은 중첩 경로에서도 읽히도록 절대 경로(`/assets/...`)로 빌드한다. 인증은 지금처럼 `/api/*`만 본다.
- **SV-19 모드별 상태**: 과목 실행체가 모드마다 CycleState를 하나씩 들고, 과목 잠금(SV-9)은 두 모드가 함께 쓴다(턴 로그와 카드가 하나라서). `state`와 `act`는 `?mode=`, WebSocket은 인증 메시지의 `mode`로 고른다. WebSocket은 고른 모드의 상태만 내려 보낸다. `seq`는 모드마다 따로 센다(E_STALE이 모드별 상태 기준이라서). 그래서 함께 쓰는 턴 로그에서 기록은 `(seq, mode)`로 찾는다. 터미널 실행 기록은 마지막으로 `in`을 보낸 연결의 모드 상태에 들어가고, `out`, `vm`, `note`는 모든 연결에 간다. `term`도 `?mode=`를 받는다(구현에서 확정, 2026-11-27).
- **SV-20 샌드박스 처리**: SV-8의 자동 `system`(첫 단위 만들기)은 `practice`에만 한다. `review`는 SV-9와 같은 잠금과 AI 호출 규칙을 따른다. 설명 없는 `review`는 `arrive` 한 번이다.
- **SV-21 단위 정보 채우기**: 단위가 받아들여지면 카탈로그(IF-31)에서 `meta`를 찾아 Challenge에 붙이고, 없으면 AI가 낸 값을 붙이고 후보 파일에 한 줄을 더한다. 도착지 설명을 만들면 `meta`의 `usage`, `files`를 Arrival 고정 칸(IF-33)에 키트가 채운다.
- **SV-22 등록 검사 추가**(SV-16): `path`가 다른 과목과 같거나 형식이 틀리면 거부한다. `catalog.json`이 있으면 읽어 형식을 검사하고, 틀리면 거부하지 않고 카탈로그 없이 등록하며 이유를 시작 로그에 남긴다.
- **SV-23 오늘 수업**: `topic` 행동은 AI 없이 상태만 바꾸며 `seq`를 올리고 턴 기록을 남긴다.

## 9. 운영 명령

- `python -m lh.server.admin new-track <과목 폴더>`: `_state/`를 `_state_archive/<yyyy-mm-dd>/`로 옮기고 빈 `_state/`를 만든다. 서버가 꺼져 있을 때만 실행한다.
- `python -m lh.server.admin reindex <과목 폴더>`: 색인을 지우고 다시 빌드한다.

## 10. 테스트 기준

- 가짜 AI: `LH_AI_FAKE=<픽스처 폴더>`이면 `ai.call`이 역할별 응답 파일을 차례로 돌려준다. 형식 위반 응답을 섞어 재시도와 기본 문구를 확인한다.
- 가짜 VM: `LH_VM_FAKE=1`이면 `vm` 대신 녹화된 실행 기록을 내보내는 가짜를 쓴다.
- `act` 두 번 누름(같은 seq, 같은 본문)이 직전 응답을 돌려주는지, 낡은 seq, 잠금 중 요청.
- 기본 문구로 끝난 턴에서 `seq`와 `phase`가 그대로인지.
- AI 호출 중 WebSocket을 끊어도 턴 기록이 남는지.
- 같은 `vmx`를 가리키는 두 번째 과목, 영역이 빈 과목의 등록 거부.
- WebSocket 인증 시간 초과, 연결 직후 메시지 순서(SV-7).
- `LH_BIND=0.0.0.0` 거부.

## 11. 사용한 명령 기록

- **SV-24** 실행 기록(RunRecord)이 잡힐 때마다(SoT 4절 `run` 프레임을 보내는 곳) `exit == 0`이고 `cmd`가 비어 있지 않으면 ME-29에 한 줄을 넣는다. 명령이 `sql` 감싸개 모양이면 과제의 form과 상관없이 form을 sql로 하고 감싸개를 벗겨 SQL 문장만 남긴다(과제 form만 보면 cmd 과제나 샌드박스에서 친 SQL이 `sql` 묶음 하나로 쌓였음, 2026-11-27). 그 밖에는 지금 과제의 form을 쓴다. 감싸개 모양은 과목 config가 아니라 키트의 sql 감싸개 규칙 한 곳에서 정한다.
- `GET /api/s/{id}/history?mode=practice|sandbox` 는 IF-38 HistoryReply를 돌려준다. 토큰이 필요하고(SV-1) 과목 잠금은 쥐지 않는다. mode를 빼면 둘 다 합친다.
- 기록 추가는 사이클 상태와 `seq`, `rev`를 바꾸지 않는다. 화면은 새 `run` 프레임을 받으면 기록을 다시 불러온다.
