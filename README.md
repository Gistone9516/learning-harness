# Learning Harness

AI가 설명하지 않고 학습자가 설명하는 학습 키트입니다. AI는 명령어 같은 단위를 하나만 주고, 학습자는 화면 안의 터미널에서 직접 실행한 뒤 무엇을 하는지 자기 말로 설명합니다. AI는 그 설명을 판정만 합니다. 키트에는 과목 내용이 없고, 과목은 데이터 폴더로 붙입니다.

지금 저장소에는 두 세대가 함께 있습니다. v6가 현재 방식이고, v5는 `/study` 학습 웹을 돌리는 엔진으로 남아 있습니다(아래 "현재 상태").

## 구조

```
lh/                   v6 Python 패키지
  core/               사이클 상태 전환, AI 응답 형식 검사, 복습 가중, 프롬프트 조립 (입출력 없음)
  memory/             턴 로그, 단위 카드, 임베딩 검색, 백업
  vm/                 SSH 터미널 중계, 실행 기록 수집, man 페이지 근거 자료, 스냅숏
    provision/        실습 VM 준비 스크립트와 안내
  server/             HTTP와 WebSocket, 인증, claude 호출, 배경 작업
  tests/              폴더별 테스트와 과목 무관 검사
web/src/cycle/        v6 사이클 화면 (Vite, vanilla TS)
web/src/parts/terminal/  xterm.js 터미널 부품
specs/v6/             v6 명세. _인터페이스계약.md가 다른 명세보다 앞섬
docs/기획_v6_사이클_@v7.md  v6 기획과 결정 이유
docs/기획_v6_과목확장_@v2.md  과목 경로, 샌드박스, 연습 보강 기획

bot/ engine/ tools/   v5 (Discord 봇, Leitner 엔진, /study 게이트웨이)
web/src/ 나머지       v5 웹 부품
specs/*.md docs/기획_*.md  v5 명세와 기획
```

의존 방향은 `server`에서 `core`, `memory`, `vm`으로만 흐르고, `core`는 아무것도 가져오지 않습니다(IF-2).

## 설계의 핵심

- **AI는 판정만 합니다.** 해설 금지를 프롬프트 부탁으로만 두지 않고 코드가 검사합니다. 단위에 설명이 섞이거나, 조합 목표에 명령어 잇는 방법이 들어가면 받지 않고 다시 생성합니다(CO-8..CO-15). 실제 sonnet 시험에서 단위에 한국어 설명이 붙어 나온 일이 있어 두 겹으로 막았습니다.
- **AI는 길잡이입니다.** 도착하기 전에는 길만 안내하고, 맞혔거나 넘어가거나 포기하면 도착지 설명(바로 보이는 요약과 펼쳐 보는 자세한 설명)을 줍니다. 판정은 본 것을 내 말로 말하면 맞음이고, 빠뜨린 부분은 판정을 낮추지 않고 다음에 볼 곳으로 안내합니다(기획 @v6 0절).
- **판정 지적은 다시 볼 곳만 가리킵니다.** 빠진 내용을 말하면 사실상 답을 주게 되기 때문입니다(CO-18a).
- **실행은 실습 VM에서 하고, 실행 기록은 키트가 직접 모읍니다.** 셸 연동 신호(OSC 633)로 명령과 출력을 잡으므로 붙여넣기가 없고, 실제로 실행했는지 의심할 이유도 없습니다(VM-4, VM-5).
- **판정 근거는 기억이 아니라 자료입니다.** VM에서 꺼낸 man 페이지와 실제 출력을 함께 주고, 근거가 없으면 보류합니다(CO-18).
- **매 턴 새로 호출하고 앞부분을 고정합니다.** 세션을 이어가는 데 기대지 않으므로 끊겨도 학습이 끊기지 않고, 고정된 앞부분 덕에 프롬프트 캐시가 맞습니다(측정: 반복 호출 때 입력 전부 캐시 적중).
- **원본 기록과 AI 재료를 나눕니다.** 학습자 원문과 판정은 고치지 않는 턴 로그에 남고, 카드는 그 로그에서 다시 만들 수 있는 AI용 재료입니다(ME-1, ME-3a).

## 실행 (v6)

준비는 한 번만 합니다.

```
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements-v6.txt
cd web && npm install && npm run build
```

실습 VM은 `lh/vm/provision/README.md`의 순서대로 만들고, 과목 폴더는 `config/subject.json`, `lab/*.sh`, `.env`(VM 개인 키 경로)로 이뤄집니다. 시범 과목은 `F:\SUAN\lh-subjects\linux-net`입니다.

서버는 **관리자 권한이 아닌** 터미널에서 띄웁니다. 관리자 권한의 vmrun은 VMware 화면이 쥐고 있는 VM을 되돌리거나 켜지 못합니다.

```
set LH_SUBJECTS=F:\SUAN\lh-subjects\linux-net
set LH_TOKEN=<기기별 토큰을 쉼표로>
set LH_BIND=<Tailscale 주소 또는 127.0.0.1>
.venv\Scripts\python.exe -m lh.server
```

브라우저에서 `http://<주소>:8790/`(과목 목록) 또는 `http://<주소>:8790/<과목 path>/practice`(일반), `/<과목 path>/sandbox`(샌드박스)를 열고 토큰을 넣습니다. 과목 path는 `subject.json`의 `path`이고 없으면 폴더 이름입니다. 단위 카탈로그는 과목의 `config/catalog.json`에 둡니다. VM과 AI 없이 화면만 보려면 `LH_VM_FAKE=1`, `LH_AI_FAKE=<역할별 응답 폴더>`를 함께 씁니다.

테스트는 `.venv\Scripts\python.exe -m pytest lh/tests -q`와 `web`에서 `npm test`입니다.

## 현재 상태

- v6는 실제 VMware VM과 실제 claude(sonnet)로 단위 제시, 실행 기록, 설명, 판정까지 한 바퀴 돌았습니다. 최종 과제와 조합 목표는 실제 환경에서 아직 끝까지 돌려보지 않았습니다.
- v5는 쓰지 않지만 `/study` 학습 웹(`F:\SUAN\claude\_study-gateway`)과 학습 주제 등록 도구가 아직 v5로 돌아서 지우지 않았습니다. v6로 옮긴 뒤 지울 예정이며, 다음 작업은 `docs/인계_다음작업_@v2.md`에 있습니다.
- v5 상태는 `v5-final` 태그로 고정해 두었습니다.
