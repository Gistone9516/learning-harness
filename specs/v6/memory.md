# v6 명세, lh/memory (턴 로그, 카드, 색인, 검색)

> 클로아 기억 구조를 차용한다. 정본은 사람이 읽을 수 있는 파일이고, 색인은 언제든 다시 만들 수 있는 캐시다. 공통 타입은 SoT를 따른다. 규칙 ID는 `ME-n`.

---

## 1. 모듈과 파일 위치

| 파일 | 책임 |
|---|---|
| `turnlog.py` | 턴 로그 추가와 읽기 |
| `cards.py` | 카드 읽기, 쓰기, 결정적 필드 갱신 |
| `writer.py` | 배경 카드 기록 작업 |
| `embed.py` | 임베딩 모델 지연 적재와 벡터 캐시 |
| `index.py` | 색인 빌드, 서명, FTS5 대체 |
| `search.py` | 검색과 프롬프트용 결과 서식 |
| `atomic.py` | 원자적 쓰기 도우미 |

과목 폴더 `_state/` 아래:

```
_state/
  cycle.json            현재 CycleState
  turns.jsonl           턴 로그 (추가 전용)
  cards/<sha12>.md      카드
  index/vectors.npz     벡터 캐시
  index/fts.db          SQLite FTS5
  index/signature.json  색인 서명
  log/metrics.jsonl     턴 측정 기록 (server/metrics.py가 씀)
  refs/                 기준 자료 캐시 (vm.md VM-11)
  backup/               일별 사본
```

## 2. 턴 로그 (turnlog.py)

- **ME-1** `append(rec: TurnRecord)`는 JSON 한 줄을 쓰고 `flush`와 `os.fsync`까지 마친 뒤 돌아온다. 기존 줄은 절대 고치거나 지우지 않는다.
- **ME-2** 읽을 때 마지막 줄이 깨져 있으면(쓰는 중 전원 차단) 그 줄만 건너뛰고 경고를 로그에 남긴다.
- **ME-3** `cycle.json`은 `atomic.write`(임시 파일, `fsync`, `os.replace`)로만 쓴다. 턴 기록을 먼저 쓰고 `cycle.json`을 나중에 쓴다.
- **ME-3a 되살리기**: 서버 시작 때 `cycle.json`이 없거나 깨졌거나, 그 `seq`가 턴 로그 마지막 `seq`보다 작으면, 턴 로그 마지막 기록의 `phase_after`, `challenge`, `verdict`, `hint_rung`, `hint_text`, `disputed`, `prediction`으로 상태를 다시 만든다. `runs`는 비우고 `busy`는 false다. 이전 턴들을 `core.machine`에 재생하지 않는다(AI 응답이 필요해 재생할 수 없기 때문).

## 3. 카드 (cards.py)

### 3.1 형식

```
---
schema: 1
key: ip route
kind: unit
area: routing
status: verified
first_seen: 2026-11-26T14:03:00+09:00
last_seen: 2026-11-26T14:10:00+09:00
last_verified: 2026-11-26T14:10:00+09:00
fails: 0
neighbors: [ip addr]
---
gist: (AI가 쓴 학습자 이해의 요지, 학습자 언어)
missing:
- [2026-11-26] (빠진 점 한 줄)
```

- **ME-4** `---` 사이의 머리 필드는 키트 코드만 쓴다. 턴 로그에서 결정적으로 계산된다. `gist`와 `missing`은 배경 작업에서 AI가 채운다.
- **ME-5** 머리 필드 계산 규칙:
  - `status`: 마지막 판정이 정한다. `correct`는 `verified`, `partial`은 `partial`, `wrong`은 `explained`(설명은 했으나 틀림)이고 같은 카드의 `wrong` 누적이 2번째부터는 `failed`, `hold`는 `held`, 정답 공개는 `failed`. 제시만 되고 제출이 없으면 `presented`.
  - `fails`: 정답 공개와 `wrong` 판정의 누적 수.
  - `neighbors`: 이 카드를 `uses`에 담은 조합 카드의 다른 키들. 조합 카드는 자기 `uses`.
  - 조합 카드의 `status`는 `combo_explain` 판정만 정한다. `why_answer` 판정은 그 조합 카드의 `missing`과 `last_seen`만 바꾼다(CO-5a).
  - 워밍업 판정은 그 단위 카드에 일반 판정과 같은 규칙으로 반영한다.
- **ME-6** 카드에는 `schema`를 둔다. 지금은 1뿐이라 변환기는 만들지 않는다. 읽은 카드의 `schema`가 키트가 아는 값보다 높으면 읽기 전용으로 다루고 쓰지 않는다.
- **ME-7** 카드가 없거나 깨지면 턴 로그에서 머리 필드를 다시 계산해 새로 만든다. `gist`와 `missing`은 비워두고 배경 작업 대기열에 넣는다.

## 4. 배경 기록 (writer.py)

- **ME-8** server는 턴을 기록한 직후 `writer.enqueue(subject, card_key, seq)`를 부른다. 대화 응답을 기다리게 하지 않는다. `writer`는 만들 때 server가 넘긴 `ai_call(role, prompt) -> str` 함수를 쓰고, 프롬프트는 `core.prompt.build("card", ...)`로 만든다. 대기열을 돌리는 곳은 `server/jobs.py`다.
- **ME-9** 작업 하나는 (1) 머리 필드 갱신 (2) 판정이 있었다면 AI `card` 역할 호출로 `gist`와 `missing` 갱신 (3) 색인 갱신 표시, 순서로 한다. (1)은 AI 없이 즉시 끝난다.
- **ME-10** `card` 역할 입력은 그 카드의 기존 `gist`, 최근 `missing` 3개, 이번 턴의 학습자 원문과 판정이다. `gist`는 덮어쓰고 `missing`은 새 항목이 있을 때만 날짜를 붙여 추가한다. 같은 문장이 이미 있으면 추가하지 않는다.
- **ME-11** 배경 작업은 작업자 하나가 차례로 처리한다. 실패하면 10초 뒤 한 번 다시 하고, 그래도 실패하면 `log/metrics.jsonl`에 남기고 버린다. 머리 필드는 이미 맞으므로 학습 흐름은 깨지지 않는다.

## 5. 색인과 검색

### 5.1 임베딩 (embed.py)

- **ME-12** 모델은 `intfloat/multilingual-e5-small`, CPU, torch 스레드 2개. 첫 검색 요청 때 별도 스레드에서 적재하고, 적재 중이면 검색은 FTS5만으로 답한다.
- **ME-13** 벡터 캐시는 텍스트의 sha1을 키로 하는 `vectors.npz`. 새 텍스트만 임베딩하고, 사라진 텍스트의 벡터는 빌드 때 지운다. 문서 앞에 `passage: `, 질의 앞에 `query: `를 붙인다(e5 규약).
- 서버 하나가 모델 하나를 모든 과목과 공유한다.

### 5.2 색인 (index.py)

- **ME-14** 색인 문서는 카드 한 장당 한 개. 텍스트는 `key`, `area`, `status`, `gist`, `missing`을 한 줄로 이은 것이다.
- **ME-15** `signature.json`에는 모델 이름, 카드 파일들의 (이름, 수정 시각, 크기) 해시를 둔다. 서명이 다르면 다시 빌드한다. 모델 이름이 바뀌면 벡터 캐시를 통째로 버린다.
- **ME-16** 배경 작업이 끝날 때마다 색인 갱신을 표시하고, 실제 빌드는 2초 동안 추가 표시가 없을 때 한 번 한다.
- FTS5 대체는 trigram 토크나이저로 같은 문서를 담는다.

### 5.3 검색 (search.py)

```
search(subject, query: str, k: int = 8, exclude: list[str] = []) -> list[Hit]
format_for_prompt(hits, budget_chars: int = 1600) -> str
```

- **ME-17** 점수 = 코사인 유사도 + 0.03 × 형태소 겹침(kiwi 명사와 동사, IDF 가중) + 0.05 × (`core.select.review_score` ÷ 8, 최대 1).
- **ME-18** 하한과 폭: 최고점에서 `band` 안이고 `floor` 이상인 것만 남긴다. 기본값 `floor 0.70`, `band 0.08`은 클로아의 긴 글 데이터 값에서 출발한 임시값이며, 시범 과목 카드 50장 이상이 쌓이면 실제 카드로 다시 맞춘다. 두 값은 과목 config `memory.floor`, `memory.band`로 바꿀 수 있다.
- **ME-19** 결과는 날짜 오름차순으로 정렬하고 한 줄 `- [MM-dd status] key: gist` 서식, 줄당 200자, 합계 `budget_chars` 이내로 자른다. 같은 결과면 같은 글자가 나오게 해 프롬프트 캐시를 지킨다.
- **ME-20 질의 구성**: unit과 goal 역할은 현재 영역 이름과 최근 검증 단위 3개, verdict 역할은 현재 과제 문장과 학습자 원문이다. 현재 과제 카드는 `exclude`에 넣고 상태 요약 쪽에 따로 싣는다.

## 5a. 용어집 (glossary.py, 기획 @v5 0.2)

- **ME-23** 과목 `_state/glossary.json`에 `{ 용어: { meaning, asked, first, last } }`를 둔다. 용어 키는 앞뒤 공백을 지우고 ASCII 글자는 소문자로 맞춘다. 쓰기는 `atomic.write`로 한다.
- **ME-24** `lookup(term)`이 있으면 `asked`를 1 올리고 그대로 돌려준다(AI 호출 없음, `cached = true`). 없으면 server가 `term` 역할로 뜻을 받아 `store(term, meaning)`로 넣는다.
- **ME-25** `recent(n=20)`은 `last` 내림차순 용어 목록이다. 프롬프트 상태 요약(CO-17 7번)에 들어간다.
- **ME-26** `recent_meanings(n=20)`은 같은 순서의 (용어, 뜻) 목록이다. verdict, hint, reveal, arrive, why 역할의 상태 요약에 "이미 읽은 뜻, 같은 말과 비유를 다시 쓸 것"으로 넣는다(뜻은 80자까지). 같은 용어가 턴마다 다른 비유(통로, 출입구, 문)로 설명되던 것을 막는다(사용자 요청 2026-11-27).
- **ME-10 보강**: 카드 `missing`에는 판정의 `look`을 쓴다(`note`가 `good`, `look`으로 나뉜 뒤, IF-13a).

## 5b. 과목 확장 (SoT §9, 2026-11-27)

- **ME-26 카드 필드 추가**: 카드 앞머리에 `form`, `variant`, `classes`(IF-35)를 둔다. 없으면 `cmd`, `normal`, 빈 목록으로 읽는다(지금 카드 그대로 읽힘). 키는 IF-32를 따른다.
- **ME-27 모드 기록**: 턴 로그에는 `mode`를 남긴다. 샌드박스 턴도 같은 파일에 쌓고 배경 기록(ME-8)도 같다. 일반 커리큘럼의 단위 선택은 샌드박스에서 `verified`가 된 카드도 이미 아는 단위로 본다.
- **ME-28 디렉터리 기록**: `dirs_seen`은 실행 기록이 들어올 때마다 키트가 갱신해 `_state/dirs_seen.json`에 쓴다. 줄어들지 않는다.

## 6. 보호

- **ME-21** 하루에 한 번(그날 첫 턴 때) `cards/`와 `turns.jsonl`을 `backup/<yyyy-mm-dd>/`로 복사한다. 날짜는 IF-22a를 따른다. 사본은 최근 7개만 남긴다.
- **ME-22** 과목 잠금(server)이 쥐어진 동안에만 `turns.jsonl`과 `cycle.json`을 쓴다. 카드 파일은 카드별 잠금으로 쓴다.

## 7. 테스트 기준

- 턴 로그 마지막 줄이 깨진 파일 읽기.
- `cycle.json` 삭제, 그리고 턴 로그보다 낮은 `seq`의 `cycle.json`에서 ME-3a로 마지막 상태가 나오는지.
- `why_answer`의 `wrong`이 조합 카드 `status`를 바꾸지 않는지.
- ME-5 상태 계산의 판정별 경우와 `wrong` 2회째 `failed`.
- 카드 삭제 후 재생성에서 머리 필드가 같고 `gist`가 대기열에 들어가는지.
- 색인 서명이 카드 한 장 수정으로 바뀌는지, 모델 이름 변경으로 벡터 캐시가 비는지.
- 같은 카드 집합에 같은 질의를 두 번 넣었을 때 `format_for_prompt` 결과가 바이트 단위로 같은지.
- 임베딩 테스트는 가짜 임베더(고정 벡터)로 하고, 실제 모델 테스트는 표시를 달아 따로 돈다.

## 8. 사용한 명령 기록 (commandlog.py)

- **ME-29** 과목 `_state/commands.jsonl`에 IF-38 CommandEntry를 한 줄씩 덧붙인다(ME-1과 같은 추가 전용, fsync). 출력과 학습자 설명은 넣지 않는다. 읽을 때 깨진 줄은 건너뛴다(ME-2). 묶음 계산(IF-38 HistoryReply)은 파일을 읽어 그때 만든다. 저장하지 않는다.
- 턴 로그를 재료로 쓰지 않는 이유: 턴 로그는 판정에 쓰인 최근 실행만 담아, 친 명령 전부를 담지 못한다.
