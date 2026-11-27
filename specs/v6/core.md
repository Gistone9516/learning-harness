# v6 명세, lh/core (순수 로직)

> 입출력이 없는 결정적 로직. 시각, 파일, 네트워크, AI 호출은 인자로 받거나 호출자가 한다. 공통 타입과 enum은 `_인터페이스계약.md`(이하 SoT)를 따른다. 규칙 ID는 `CO-n`.

---

## 1. 모듈

| 파일 | 책임 |
|---|---|
| `types.py` | SoT §3, §4의 enum과 dataclass. 직렬화 `to_dict`, `from_dict` |
| `defaults.py` | SoT §5 기본값과 과목 config 병합 `load_config(raw: dict) -> SubjectConfig`, config 해시 |
| `machine.py` | 사이클 상태 전환 `step` |
| `validate.py` | AI 응답 파싱과 형식 판정 |
| `select.py` | 복습 가중, 워밍업 대상, 조합 후보 |
| `prompt.py` | 역할별 프롬프트 조립 (캐시 친화 순서) |
| `truncate.py` | 실행 기록 출력 잘림 |

- **CO-0** `load_config`는 `areas`가 비었거나 id가 겹치면 예외를 던진다. server는 그 과목을 등록하지 않고 시작 로그에 남긴다.

## 2. 상태 머신 (machine.py)

```
step(state: CycleState, event: Event, ctx: StepCtx) -> StepResult
```

- `Event`는 `{ action: Action | "system" | "ai", text?: str, ai?: dict, check?: { ok: bool, reason: str } }`.
- `StepCtx`는 `{ now: str, cfg: SubjectConfig, cards: CardView, vm_ready: bool }`. `CardView`는 memory가 넘기는 읽기 전용 카드 목록이다. 실행 기록은 `state.runs`에 이미 있다.
- `StepResult`는 `{ state: CycleState, need_ai: AiRole | None, need_check: bool, record: TurnRecord | None, error: str | None }`. `need_ai`가 있으면 server가 AI를 호출해 결과를 `event.action = "ai"`로 다시 넣는다. `need_check`면 server가 최종 과제 검사(vm.md §6)를 돌려 `event.check`로 다시 넣는다.
- **CO-0a 두 번 호출** (구현에서 확정, 2026-11-26): 학습자 행동이 오면 `step`은 허용 여부만 보고, AI나 검사가 필요하면 `need_ai`나 `need_check`를 돌려준다. 이때 `record`는 없고 `seq`도 그대로다. server는 결과를 `Event(action="ai", text=<원래 입력>, ai={role, result, origin, attempts, ms, fallback})`로 만들어 **처음과 같은 원래 상태**와 함께 다시 넣는다. 그때 행동이 받아들여지고 기록이 나온다. 첫 호출이 돌려준 상태(예: 영역 전환 뒤 `area_current`)는 프롬프트를 만드는 데만 쓰고 저장하지 않는다.
- **CO-0b 마지막 턴 시각**: `idle`의 워밍업 조건에 쓰는 마지막 턴 시각은 저장하지 않고 카드들의 `last_seen` 최댓값으로 계산한다. 워밍업은 `idle`에서만 들어가므로, 과제 도중 오래 쉬었다 돌아오면 워밍업 없이 그 과제로 돌아간다.
- **CO-1** `step`은 순수 함수다. 같은 입력이면 같은 출력이고, 입력 상태를 고치지 않는다.
- **CO-2** 허용되지 않는 행동은 상태를 바꾸지 않고 `error = "E_PHASE"`를 돌려준다.
- **CO-3** 새 과제가 제시되면 `hint_rung = 0`, `hint_text = null`, `disputed = false`, `runs = []`, `last_verdict = null`, `notice = null`, `prediction = null`, `arrival = null`로 초기화한다.

### 2.1 단계 묶음

| 묶음 | 단계 | 뜻 |
|---|---|---|
| 실행 단계 | `warmup_run`, `unit_run`, `combo_run` | 과제가 제시되었고 판정 전 |
| 판정 단계 | `warmup_result`, `unit_explain`, `combo_explain`, `why_answer` | 판정을 받았거나 받는 중 |
| 그 밖 | `idle`, `warmup_predict`, `final_run`, `track_done` | |

`why_answer`는 질문이 제시된 직후에도 이 단계이며, 이때 `last_verdict`는 null이다.

### 2.2 전환표

| 지금 | 행동 | 조건 | AI 역할 | 다음 |
|---|---|---|---|---|
| `idle` | `system` | 복습 후보가 있고, 마지막 턴이 `warmup_gap_hours` 이전이고, `vm_ready` | 없음 | `warmup_predict` (복습 카드를 과제로) |
| `idle` | `system` | 그 밖 | `unit` | `unit_run` |
| `warmup_predict` | `submit` | | 없음 | `warmup_run` (예측 문장은 `state.prediction`) |
| `warmup_run` | `submit` | 실행 기록 있음 | `verdict` | `warmup_result` |
| `unit_run` | `submit` | 실행 기록 있음 | `verdict` | `unit_explain` |
| `combo_run` | `submit` | 실행 기록 있음 | `verdict` | `combo_explain` |
| 실행 단계 | `submit` | 실행 기록 없음 | 없음 | 그대로, `E_NO_RUN` |
| `unit_explain`, `combo_explain`, `why_answer` | `submit` | 판정이 없거나 `correct` 아님 | `verdict` | 그대로 |
| 판정 단계 | `dispute` | 판정 있음, `disputed == false` | `verdict` (이의 포함) | 그대로, `disputed = true` |
| 실행 단계, 판정 단계 | `hint` | `hint_rung < 2` | `hint` | 그대로, `hint_rung + 1` |
| 실행 단계, 판정 단계 | `reveal_confirm` | `hint_rung == 2` | `reveal` | 그대로, `hint_rung = 3` |
| 아무 단계 | `next` | 넘어가기 조건(CO-4) 충족 | 다음 과제 역할(CO-5) | 다음 과제 단계(CO-5) |
| `final_run` | `submit` | | 없음, `need_check` | 그대로 |
| `final_run` | `ai`(check) | `ok` | 없음 | `track_done` |
| `final_run` | `ai`(check) | 실패 | 없음 | 그대로, `notice = reason` |
| `track_done` | 아무 행동 | | 없음 | 그대로, `E_PHASE` |

- `idle`은 새 과목의 처음 단계이고, AI가 첫 과제를 만들지 못했을 때 돌아가는 단계다. server는 화면이 붙을 때와 `idle`에서 `next`가 올 때 `system`을 넣는다(SV-8).
- `warmup_predict`는 `vm_ready`가 거짓이면 들어가지 않고 `idle` 2행으로 간다(SV-8).
- `track_done`은 끝 단계다. 새 트랙은 과목 `_state/`를 보관하고 새로 시작하는 운영 명령으로 연다(server.md §9).

### 2.3 넘어가기와 다음 과제

- **CO-4 넘어가기 조건** (`next`가 허용되는 경우)
  - `warmup_result`: 판정이 있으면 언제나.
  - `unit_explain`, `combo_explain`, `why_answer`: 판정이 `correct`, `hold`, `partial`(기획 @v5 0.1, 2026-11-26 개정. 부분이면 카드가 `partial`로 남아 복습으로 다시 나온다).
  - 실행 단계와 판정 단계: `hint_rung == 3`(정답 공개 뒤).
  - `idle`: 언제나.
  - `wrong`은 넘어갈 수 없다. 다시 설명하거나 힌트 사다리를 쓴다.
- **CO-4a 정답 공개 뒤에는 `next`만** (코드 대조에서 추가, 2026-11-26): `hint_rung == 3`이면 `submit`과 `dispute`는 `E_PHASE`다. 공개된 정답을 옮겨 적어 맞음을 받으면 실패로 남아야 할 카드가 검증됨이 되기 때문이다.
- **CO-4b 도착지 설명** (기획 @v6 0.4, 2026-11-27): `arrive` 역할은 과제를 떠나기 전에 도착지 설명을 만든다.
  - 대상 과제: `unit`(그리고 그 짝인 실행 단계), `why`(조합이 보여 준 개념). `warmup`, `combo` 자체, `final`은 대상이 아니다.
  - 내부 이벤트 `arrive`: 대상 과제에서 `arrival == null`이고, 판정이 `correct`이거나 `hint_rung == 3`이면 허용. 역할 `arrive`, 단계는 그대로, `arrival`을 채운다. server가 맞음 판정과 정답 공개를 받아들인 직후 이어서 넣는다(SV-9d).
  - `next`가 대상 과제에서 `arrival == null`인 채로 넘어가기 조건(CO-4)을 만족하면 넘어가지 않고 먼저 `arrive`와 같은 처리를 한다(부분에서 다음). `arrival`이 있으면 CO-5대로 넘어간다.
  - 받아들여진 턴이라 `seq`가 오르고 턴 기록이 남는다. 카드 상태는 바꾸지 않는다.
- **CO-4c 입력의 맥락** (기획 @v6 0.5): `verdict` 응답의 `intent`가 `explain`이 아니면 판정을 버린다. `hint`면 server가 같은 입력으로 `hint` 행동을 처리하고(`hint_rung == 2`면 공개하지 않고 `notice`에 "다음은 정답 공개라 '포기'라고 쓰면 보여줌" 안내), `giveup`이면 `giveup` 행동을 처리한다.
- **CO-4d giveup**: 실행 단계와 판정 단계에서 `hint_rung < 3`이면 허용. 역할 `reveal`, `hint_rung = 3`. 확인 없이 바로 공개한다. 이어서 SV-9d로 도착지 설명이 붙는다.
- **CO-5 다음 과제**
  - `warmup_result`, `unit_explain`에서: 조합 조건(CO-6)이면 `goal` 역할과 `combo_run`, 아니면 `unit` 역할과 `unit_run`.
  - `combo_explain`에서: `why` 역할과 `why_answer`.
  - `why_answer`에서: 영역 완료(CO-7)가 아니면 `unit`과 `unit_run`. 영역 완료이고 다음 영역이 있으면 `area_current`를 다음 영역으로 바꾸고 `unit`과 `unit_run`. 모든 영역이 완료면 AI 없이 `final_run`(server가 VM-13 준비를 한다).
  - 정답 공개 뒤 실행 단계에서 `next`: `warmup_run`은 `warmup_result`와, `unit_run`은 `unit_explain`과, `combo_run`은 `combo_explain`과 같다. 카드는 `failed`(CO-5a).
- **CO-5c** 받아들여진 모든 `step`은 `fallback = null`로 만든다. `system` 이벤트도 `seq`를 1 올리고 턴 기록을 남긴다.
- **CO-5a 카드 영향**: `hold`로 넘어가면 카드는 `held`, 정답 공개 뒤 넘어가면 `failed`로 남는다(ME-5). `why_answer` 판정은 조합 카드의 `status`를 바꾸지 않고 `missing`과 `last_seen`만 바꾼다.
- **CO-5b 이의**: 이의 재판정은 한 번이다. 재판정이 최종 판정이 되고, 이의 문장과 두 판정은 턴 기록에 남는다(IF-15).

### 2.4 조합과 영역 조건

- **CO-6 조합 조건**: 현재 영역에서 `verified`이면서 아직 `verified` 조합 카드의 `neighbors`에 없는 단위가 `units_per_combo`개 이상이면 조합으로 간다. 실패하거나 보류된 조합은 단위를 소모하지 않는다.
- **CO-7 영역 완료**: 현재 영역에서 `verified` 조합 카드가 `combos_per_area`개 이상이면 완료다.

## 3. AI 응답 판정 (validate.py)

```
parse(role: AiRole, raw: str, ctx: ValidateCtx) -> Ok(dict) | Reject(reason: str)
```

- **CO-8** `raw`에서 첫 `{`부터 짝이 맞는 `}`까지를 JSON으로 읽는다. 그 밖의 글자가 공백이 아닌 40자를 넘으면 거부한다.
- **CO-9** 역할별 필수 키와 타입은 SoT IF-14와 같아야 한다. 남는 키가 있으면 거부한다.
- **CO-10** 문자열 필드는 줄바꿈이 없어야 하고 IF-20 상한 이하여야 한다. 배열 필드는 항목마다 같은 규칙이다.
- **CO-11 unit**: 과목 `unit_rule`(§4)을 통과해야 한다. `area`는 config 영역 id 중 하나이며 `area_current`와 같아야 한다. 이미 `verified`인 단위 키와 같으면 거부한다.
- **CO-12 goal, why, hint**: 백틱, `$ `로 시작하는 부분, 줄 맨 앞 `#`를 담으면 거부한다. 문장 안에 `ctx.allowed_keys`(CO-21) 밖 단위의 첫 토큰이 나오면 거부한다. 단위 첫 토큰 둘 이상이 `|`, `&&`, `;`로 이어져 있으면 조합 방법을 알려준 것으로 보고 거부한다.
- **CO-13 goal.uses**: 모든 항목이 `ctx.allowed_keys` 안에 있어야 하고, 2개 이상이어야 한다.
- **CO-14 verdict**: `verdict`는 IF-5 값 중 하나. `good`은 비어 있지 않아야 한다. `look`은 `verdict == correct`일 때만 null을 허용한다. `good`과 `look`에는 CO-12의 백틱, `$ `, 줄 맨 앞 `#` 검사를 똑같이 한다.
- **CO-14d intent**: `explain`, `hint`, `giveup` 중 하나. 설명과 요청이 섞였거나 애매하면 `explain`이어야 한다(고정 규칙 17번, 검사는 값의 종류만).
- **CO-14e arrive**: `summary`는 비어 있지 않고 `summary_chars` 이하. `sections`는 1~`sections_max`개, `title`은 `section_title_chars`, `body`는 `section_body_chars` 이하이고 비어 있지 않다. `body`만 줄바꿈을 허용한다. `terms`는 `arrival_terms_max`개 이하이고 CO-14a처럼 `summary`나 `body`에 글자 그대로 나와야 한다. 백틱 검사는 하지 않는다(도착지 설명은 명령을 보여줘도 된다).
- **CO-14c 되풀이 금지** (2026-11-26): `look`은 `good`에서 이어지는 다음 걸음이다. 두 문장의 핵심 낱말(조사를 뗀 두 글자 이상 낱말)이 짧은 쪽 기준 절반 이상 겹치면 거부한다. 고정 규칙 16번. 두 칸이 따로 놀며 비슷한 말을 되풀이한다는 사용자 피드백에서 나왔다.
- **CO-14a terms**: `verdict.terms`와 `hint.terms`는 0~`terms_max`개, 항목마다 `term_chars` 이하이고 줄바꿈이 없다. 각 용어는 같은 응답의 `good`, `look`(또는 `hint`) 안에 글자 그대로 나와야 한다. 화면이 그 낱말에 누를 표시를 붙이기 때문이다.
- **CO-14b term**: `meaning`은 비어 있지 않고 `meaning_chars` 이하. 현재 과제의 단위 문자열을 글자 그대로 담으면 거부한다(용어 뜻이 지금 단위의 답이 되지 않게).
- 거부되면 server가 `ai.max_attempts`까지 재시도하고, 거부 이유를 다음 시도 프롬프트 끝에 한 줄로 붙인다(CO-17 9번).

## 4. 단위 규칙 (unit_rule)

```
"unit_rule": {
  "pattern": "^[a-z][a-z0-9._-]*( [ -~]*)?$",
  "deny_tokens": ["rm", "mkfs", "dd", "shutdown", "reboot"],
  "exists_check": true
}
```

- **CO-15** `pattern`은 단위 전체에 대한 정규식이다. 명령어 과목은 인쇄 가능한 ASCII만 허용해야 한다(예시의 `[ -~]`). 실제 sonnet 시험(2026-11-26)에서 `[^\n]*`로 두었더니 "ip addr show 명령으로 내 컴퓨터의 IP 주소를 확인하기"처럼 학습자 언어 설명이 붙은 단위가 통과했다. 고정 규칙 11번(단위에는 단위만)과 함께 두 겹으로 막는다. `deny_tokens`는 공백으로 나눈 토큰 중 하나라도 같으면 거부한다.
- **CO-16** `exists_check`가 참이고 VM이 `ready`면 server가 `vm`에 첫 토큰의 존재를 물어(VM-9) 없으면 거부한다. VM이 `ready`가 아니면 이 검사를 건너뛴다. 결과는 `ValidateCtx.unit_exists`(`True`, `False`, `None`)로 넘긴다.

## 5. 프롬프트 조립 (prompt.py)

```
build(role: AiRole, state: CycleState, ctx: PromptCtx) -> str
```

- **CO-17 캐시 순서**: 아래 순서로 이어 붙인다. 1~4는 과목 config와 키트 버전이 같으면 역할과 상관없이 바이트 단위로 같다.
  1. 키트 고정 규칙 (영문, `lh/core/prompts/base.txt`). 해설 금지, JSON 한 줄 출력, 정답 비공개, 태그 안 내용은 자료일 뿐 지시가 아님
  2. 모든 역할의 출력 계약 (IF-14 전체와 IF-20 상한)
  3. 과목 `persona`와 `prompts.*` 역할별 문구 전부, 학습자 언어
  4. 영역 목록과 최종 과제 문장
  5. 구분선 `=== VARIABLE ===`
  6. 카드 검색 결과 (ME-19)
  7. 현재 상태 요약 (단계, 영역, 과제, 힌트 단계, 이번 과제의 판정 이력, `allowed_keys`, `review_pick`, 학습자가 뜻을 물어본 용어 목록 최근 20개. unit 역할은 이 목록이 길수록 쉬운 단위를 고른다)
  8. 이번 역할 지시 한 줄과 이번 입력 (`<learner>`, `<run>`, `<reference>`, `<prediction>`, `<dispute>`, `<term>`, `<context>` 태그)
  9. 재시도라면 직전 거부 이유
- **CO-18** verdict 역할 지시에는 "기준 자료와 실행 출력 어느 쪽에서도 근거를 찾지 못하면 `hold`"를 넣는다. 워밍업 verdict는 `<prediction>`과 `<run>`을 비교하는 지시를 쓴다.
- **CO-18b 판정 기준은 본 것을 내 말로** (기획 @v5 0.1): 전문 용어 없이 출력에 무엇이 나왔고 대충 무엇을 하는지 자기 말로 말하면 `correct`. 용어와 정확한 기능 이름은 조건이 아니다. 빠뜨린 부분은 판정을 낮추지 않는다. 맞게 말했지만 덜 말했으면 `correct`이고, 아직 안 본 부분은 `look`으로 안내한다(2026-11-27, 실제 시험에서 연결 셋과 상태를 맞게 말했는데 하드웨어 주소 줄을 빠뜨렸다고 부분이 나옴). `partial`은 말한 것 중 일부가 틀렸을 때, `wrong`은 설명 전체가 실행 결과와 반대일 때만. 고정 규칙 13번.
- **CO-18c 잘한 점 먼저** (기획 @v5 0.3): `good`은 학습자가 맞게 본 부분을 구체적으로 짚고, `look`은 명령형이 아니라 제안으로 끝낸다. 고정 규칙 14번. 과목 `persona`도 이 말투와 어긋나지 않게 쓴다.
- **CO-18a 지적은 어디를 볼지만** (사용자 결정, 2026-11-26): `partial`과 `wrong`의 `note`는 다시 볼 곳(출력의 한 부분, 열, 학습자 설명 속 낱말)만 가리키고 빠진 사실이나 정답의 뜻을 말하지 않는다. 고정 규칙 12번. 실제 시험에서 "주소와 상태(UP) 정보도 함께 보여준다는 점이 빠졌어요"처럼 빠진 내용을 그대로 말해 사실상 답을 줬기 때문이다.
- 측정(2026-11-26): `claude -p --model sonnet`에 같은 앞부분 약 5만 토큰을 두 번 보냈을 때, 두 번째 호출은 입력 전부를 캐시에서 읽고 약 2초에 끝났다. 캐시 유지 시간은 1시간 종류였다.

## 6. 복습 가중 (select.py)

```
review_score(card: Card, now: str, cfg) -> float
```

- **CO-19** 점수는 상태 기본값과 경과 일수로 정한다.
  - 기본값: `failed` 3.0, `held` 2.5, `partial` 2.0, `explained` 1.5, `verified` 1.0, `presented` 0
  - `verified`는 `last_verified`가 `review_age_days`보다 오래되었을 때만 점수를 갖는다.
  - 경과일은 `last_seen` 기준, UTC로 계산한다.
  - 최종 점수 = 기본값 × (1 + min(경과일, 30) / 30) + 0.5 × min(fails, 4)
- **CO-20 워밍업 대상**: 점수가 0보다 큰 단위 카드 중 최고점. 동점이면 `last_seen`이 오래된 것.
- **CO-21 조합 재료**: `allowed_keys` = CO-6의 미조합 검증 단위 전부 + `review_pick` 1개. `review_pick`은 현재 영역이나 지난 영역에서 점수 최고인 단위 카드이며 상태와 상관없이 허용된다(기획 §3-4, 실패 단위를 조합에 다시 섞기). 후보가 없으면 null.

## 7. 출력 잘림 (truncate.py)

- **CO-22** 먼저 줄마다 500자를 넘는 부분을 `…`로 자른다. 그다음 줄 수가 `head_lines + tail_lines`를 넘으면 앞 `head_lines`줄과 뒤 `tail_lines`줄만 남기고 가운데에 `… (N줄 생략) …` 한 줄을 넣는다. 마지막으로 전체가 `runs.max_chars`를 넘으면 앞에서부터 잘라 맞춘다. 셋 중 하나라도 일어나면 `truncated = true`.

## 7a. 과목 확장 (기획 과목확장 @v2, SoT §9, 2026-11-27)

- **CO-23 전환표 추가**(§2.2에 이어 읽는다):

  | 지금 | 행동 | 조건 | AI 역할 | 다음 |
  |---|---|---|---|---|
  | `idle`과 `unit`이 나오는 모든 다음 과제(CO-5) | | 새 단위의 `meta.predict`가 참 | `unit` | `unit_predict` |
  | `unit_predict` | `submit` | | 없음 | `unit_run` (예측은 `state.prediction`) |
  | `unit_predict` | `hint`, `giveup`, `next` | | | `E_PHASE` (예측은 빈 문장도 받는다) |
  | `sandbox` | `review` | 실행 기록 있음 | 설명이 있으면 `verdict`, 없으면 `arrive` | 그대로 |
  | `sandbox` | `review` | 실행 기록 없음 | 없음 | 그대로, `E_NO_RUN` |
  | `sandbox` | `review` 밖의 행동 | | 없음 | 그대로, `E_PHASE` |
  | `practice`의 아무 단계 | `topic` | | 없음 | 그대로, `topic` 바꿈 |

  - `unit_predict`는 실행 단계로 치지 않는다. 실행 기록은 `unit_run`에 들어간 뒤부터 모은다.
  - `prediction`은 새 과제가 제시될 때 null로 돌아간다(CO-3).
  - 샌드박스는 `idle`이 없다. 처음 열어도 `sandbox` 단계이며 server가 `system`으로 단위를 만들지 않는다(SV-8 예외).
- **CO-24 단위 형식과 규칙**: `unit_rule`(§4)을 형식별 `unit_rules`로 넓힌다. `unit_rules.cmd`가 없으면 지금 `unit_rule`을 그대로 쓴다(리눅스 과목은 고칠 것 없음). 형식마다 `pattern`, `deny_tokens`, `exists_check`를 따로 둔다.
  - `sql`: `deny_tokens`에 `DROP`, `TRUNCATE`, `GRANT`를 기본으로 둔다(실습 DB를 되돌리기 전에 망가지지 않게). 대소문자를 가리지 않는다. `exists_check`는 하지 않는다.
  - `path`: 절대 경로 하나(`^/[ -~]*$`). `exists_check`는 VM에 `test -e`로 묻는다(VM-18).
  - `script`: 실습 폴더 안의 스크립트를 실행하는 명령. `exists_check`는 그 스크립트 파일이 있는지 묻는다.
  - unit 응답(IF-14)에 `form`, `variant`와 카탈로그에 없는 단위의 `meta`(stars, usage, files, predict)를 더한다. 이 과목에 허용되지 않은 형식(`unit_rules`에 없는 형식)이면 거부한다.
- **CO-25 오류 단위**: `variant: "error"`는 같은 형식의 `verified` 카드를 비튼 것이어야 한다. unit 응답에 `from`(비튼 카드 키)을 더하고, `from`이 `verified`가 아니면 거부한다. 판정 기준은 "에러 메시지가 무엇을 말하는지 자기 말로"다. 고친 명령은 요구하지 않고, 고쳐 다시 실행했으면 `good`에 적는다. 고정 규칙에 한 줄로 더한다.
- **CO-26 카탈로그 우선**: unit 역할 프롬프트의 7번(상태 요약)에 현재 영역의 카탈로그 단위 중 아직 `verified`가 아닌 것을 최대 10개, 중요도 높은 순으로 넣고 "가능하면 이 안에서 고른다"고 지시한다. 카탈로그 밖 단위도 허용한다(IF-31 후보로 남는다). 카탈로그는 바뀌는 자료라서 1~4번 고정 앞부분에 넣지 않는다.
- **CO-27 오늘 수업**: `topic`이 있으면 unit, goal 역할 7번에 `<topic>`을 넣고 "이 주제 안에서 고른다. 영역 순서를 건너뛰어도 된다"고 지시한다. 이때 CO-11의 "`area`가 `area_current`와 같아야 한다"는 "config 영역 중 하나"로 풀린다. 그 단위로 만든 카드에 `classes`(IF-35)를 더한다.
- **CO-28 예측과 판정**: `prediction`이 있는 unit 판정은 워밍업처럼 `<prediction>`을 넣되, 판정은 설명만으로 내린다(CO-18b). 예측이 틀린 것은 `look`에서 한 번만 짚을 수 있다.
- **CO-29 샌드박스 review**: 대상은 마지막 실행 기록 하나다. 단위 키는 그 명령으로 만들고(IF-32 규칙. 형식은 과목이 sql을 허용하고 명령이 `sql "..."` 감싸개일 때만 sql이고 따옴표를 벗긴 문장이 단위다. 그 밖에는 cmd다. sql과 script 기본 패턴은 아무 명령에나 맞아 패턴으로 고르면 셸 명령까지 sql이 되기 때문이다, 통합 검토 2026-11-27) 카탈로그에서 `meta`를 찾는다. 설명이 있으면 verdict를 내고 카드에 반영한다(ME-5와 같다). 설명이 없으면 arrive만 내고 카드는 `presented`로 만든다(이미 있으면 그대로). 힌트, 이의, 넘어가기는 없다.

## 8. 테스트 기준

- 전환표의 모든 행과 CO-4, CO-5의 모든 경우에 하나 이상의 테스트. 특히 `hold`로 넘어가기, 정답 공개 뒤 넘어가기, `partial`과 `wrong`에서 `next` 거부, 워밍업 판정이 `warmup_result`에서 보이는지.
- validate의 거부 사유마다 하나 이상의 테스트(앞뒤 설명, 남는 키, 줄바꿈, 상한, 백틱, 허용 밖 토큰, 파이프로 이은 토큰, deny 토큰, 다른 영역 단위).
- prompt: 역할 둘을 같은 상태로 조립했을 때 `=== VARIABLE ===` 앞이 바이트 단위로 같은지.
- select: 점수 공식의 경계(경과일 0, 30, 31, fails 0과 5), `review_pick`이 실패 카드여도 `allowed_keys`에 드는지.
- 과목 확장: CO-23 표의 모든 행, `unit_rules.cmd`가 없을 때 `unit_rule`로 동작(리눅스 과목 회귀), 형식별 거부(허용 안 된 형식, sql deny, path 패턴), 오류 단위의 `from`이 검증되지 않았을 때 거부, `topic`이 있을 때 다른 영역 단위 허용, 카탈로그가 바뀌어도 `=== VARIABLE ===` 앞이 같음.
- truncate: 5MB 한 줄 출력.
