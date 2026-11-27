# v6 명세, lh/vm (실습 VM)

> 학습자의 실행은 VMware 리눅스 VM에서 일어난다. 키트 서버는 SSH로 붙어 터미널을 중계하고, 셸 통합 신호로 실행 기록을 수집한다. 규칙 ID는 `VM-n`.

---

## 1. 모듈

| 파일 | 책임 |
|---|---|
| `ssh.py` | asyncssh 연결, PTY 세션, 재연결 |
| `capture.py` | 셸 통합 신호 파싱과 RunRecord 생성 |
| `probe.py` | 단위 존재 확인과 기준 자료 꺼내기 (별도 비대화 채널) |
| `snapshot.py` | `vmrun` 호출, 스냅숏 되돌리기, 전원 |
| `lab.py` | 과목 config의 가상 네트워크 구성과 최종 과제 |
| `provision/` | VM에 설치할 셸 통합 스크립트와 준비 안내 |

## 2. 과목 config `vm`

```
"vm": {
  "vmrun": "D:\\VM\\vmrun.exe",
  "vmx": "D:\\LH\\lh-lab\\lh-lab.vmx",
  "snapshot": "clean",
  "host": "192.168.xx.xx",
  "port": 22,
  "user": "learner",
  "probe_user": "probe",
  "lab": { "setup": "lab/setup.sh", "teardown": "lab/teardown.sh" },
  "exists_cmd": "command -v -- {token}",
  "reference_cmds": [
    "MANWIDTH=80 man {token}-{sub} 2>/dev/null | col -b",
    "MANWIDTH=80 man {token} 2>/dev/null | col -b",
    "{token} --help 2>&1 | head -n 60"
  ]
}
```

- `{token}`은 단위의 첫 토큰, `{sub}`는 둘째 토큰이다(없으면 그 명령은 건너뛴다). 둘 다 VM-9의 토큰 형식을 통과한 값만 들어간다. 명령 내용은 과목 config에 있고 키트는 자리 채우기와 실행만 한다(IF-1).

- 비밀번호나 키 경로는 `.env`의 `LH_VM_KEY`, `LH_VM_PASSWORD`에만 둔다(IF-25).
- **VM-1** 학습 전용 VM 한 대를 쓴다. 다른 용도의 VM(예: `D:\Ubuntu24.04\` 아래 수업용 VM)을 가리키지 않는다. 되돌리기가 그 VM의 작업을 지우기 때문이다. 두 과목이 같은 `vmx`나 같은 `host`를 가리키면 server의 과목 등록이 뒤 과목을 거부한다.
- **VM-2** VM 네트워크는 호스트 전용으로 둔다. 키트 서버(호스트 PC)에서만 SSH로 닿고, VM은 인터넷과 집 LAN으로 나가지 못한다. 패키지 설치가 필요하면 학습자가 직접 NAT로 바꿔 준비하고 `clean` 스냅숏을 다시 뜬다.

확인(2026-11-26): 이 PC에는 `D:\VM\vmrun.exe`(vmrun 1.17.0, VMware 26.0.0 build-25388281)가 있다.

## 3. 터미널과 실행 기록

- **VM-3** 과목마다 학습자 PTY 세션 하나를 유지한다. 화면이 여러 개 붙어도 같은 세션을 공유해 같은 출력을 본다. 터미널 입력은 어느 화면에서 오든 그대로 넘긴다. 이는 턴 처리의 과목 잠금(SV-5)과 무관하다.
- **VM-4 셸 통합**: `provision/lh-shell.sh`를 learner 계정의 `.bashrc`에서 불러온다. 이 스크립트는 명령 실행 직전과 직후에 OSC 633 계열 신호를 낸다.
  - `ESC ] 633 ; E ; <명령 문자열> BEL` 실행할 명령
  - `ESC ] 633 ; C BEL` 출력 시작
  - `ESC ] 633 ; D ; <종료 코드> BEL` 출력 끝
  - 신호 형식은 VS Code 셸 통합과 같은 모양이며, 명령 문자열의 `;`와 제어 문자는 `\x3b`처럼 이스케이프한다.
- **VM-5** `capture.py`는 PTY 출력 바이트를 UTF-8 점진 디코더(`errors="replace"`)로 읽어 조각 경계에서 글자가 깨지지 않게 하고, NUL을 지운다. 신호를 걸러내고, C와 D 사이 출력을 모아 RunRecord를 만든다. 화면으로 가는 스트림에서는 신호를 지운다. 기록용 출력은 ANSI 제어 문자를 지우고 `core.truncate`를 거친다. 수집 중 버퍼가 `runs.buffer_chars`를 넘으면 그 뒤로는 모으지 않고 마지막 `tail_lines`줄만 굴려서 남긴다.
- **VM-5a 첫 프롬프트 전은 기록하지 않는다** (2026-11-27): 세션이 열린 뒤 첫 A 신호가 오기 전의 E, C, D는 셸 시작 스크립트(`.profile`의 `[ -d "$HOME/bin" ]` 등)가 낸 것이라 실행 기록을 만들지 않는다. 실제 VM 시험에서 이 줄이 사용한 명령 기록(SV-24)에 섞였다.
- **VM-6** 신호가 보이지 않는 채로 출력이 오면(셸 통합이 빠진 셸, `sudo -s` 등) 실행 기록을 만들지 않고 VmState는 `ready`로 둔다. 화면에는 "이 셸에서는 실행 기록이 남지 않음" 한 줄을 띄운다.
- **VM-7** 전체화면 프로그램(`top`, `less`, `vim`)은 대체 화면 전환(`ESC [ ? 1049 h`) 동안의 출력을 기록하지 않고, 명령과 종료 코드만 남긴다.

## 4. 단위 존재 확인 (probe.py)

- **VM-8** 학습자 세션과 분리된 비대화 SSH 채널(`probe_user`)로 실행한다. 학습자 터미널에 흔적이 남지 않는다.
- **VM-9** `unit_exists(token) -> bool | None`: config `exists_cmd`의 종료 코드가 0이면 참. 토큰은 `^[A-Za-z0-9._+-]+$`만 받고, 아니면 false. VM이 `ready`가 아니면 None(CO-16에 따라 검사를 건너뜀).

## 5. 기준 자료 (probe.py)

- **VM-10** `reference(unit) -> str | None`: config `reference_cmds`를 차례로 실행해 처음으로 빈 출력이 아닌 결과를 쓴다. 모두 비면 None. 조합과 '왜' 과제는 그 조합 `uses`의 단위마다 기준 자료를 얻어 이어 붙이고, 합계 2500자 안에서 단위마다 같은 몫으로 자른다.
- **VM-11** 결과는 줄 맨 앞이 대문자로만 된 제목 줄(`NAME`, `SYNOPSIS`, `DESCRIPTION` 등)을 기준으로 나눠, 앞의 세 구획만 남기고 2500자 이내로 자른다. 제목 줄이 없으면 앞 2500자다. 같은 단위의 결과는 과목 `_state/refs/`에 캐시한다. 2500자와 3초 시간 제한(SV-10)은 키트 상수로 `lh/core/defaults.py`에 둔다.
- None이면 verdict 프롬프트에 기준 자료 칸이 비고, CO-18에 따라 근거가 부족하면 `hold`가 나온다.

## 6. 가상 네트워크와 최종 과제 (lab.py)

- **VM-12** 가상 호스트는 VM 안의 네트워크 네임스페이스와 veth로 만든다. 구성은 과목 폴더의 `lab/setup.sh`가 하고, 키트는 정해진 때에 그 스크립트를 root 권한 비대화 채널로 실행만 한다. 키트 코드에는 구체적인 토폴로지가 없다(IF-1).
- 실행 때: 스냅숏 되돌리기 직후(VM-14), 최종 과제 시작 시. 트랙 시작(과목 `_state/`에 턴 기록이 하나도 없는 상태에서 첫 `system` 이벤트)에는 server가 먼저 `reset()`을 부른다(기획 §6, 트랙 시작 때 되돌리기).
- **VM-13 최종 과제**: 과목 config `final_task`.
  ```
  "final_task": {
    "text": "(학습자에게 보일 상황 문장)",
    "setup": "lab/final-setup.sh",
    "check": "lab/final-check.sh"
  }
  ```
  `final_run`에 들어가면 스냅숏을 되돌리고 `setup`을 실행한다. 학습자가 `submit`하면 `check`를 실행하고, 종료 코드 0이면 통과다. 실패하면 `check` 출력의 마지막 비어 있지 않은 줄(120자 이내)이 `reason`이 되어 화면에 한 줄로 보인다. 판정에 AI를 쓰지 않고, 최종 과제에는 힌트 사다리가 없다.

## 7. 스냅숏과 전원 (snapshot.py)

- **VM-14** `reset(final: bool = False)`: `vmrun -T ws revertToSnapshot <vmx> <snapshot>`, 이어서 `vmrun -T ws start <vmx> nogui`, SSH가 열릴 때까지 2초 간격 최대 90초 대기, `lab.setup` 실행, `final`이면 이어서 `final_task.setup` 실행. server는 `final_run`에 들어갈 때와 `final_run` 중 `reset_vm` 때 `final=True`로 부른다. 단계마다 VmState를 `resetting`으로 알리고, 실패하면 `reset_failed`와 실패 단계 이름을 알린다.
- **VM-15** 서버 시작 때 VM이 꺼져 있으면 `start ... nogui`로 켠다. `vmrun`이나 `vmx`가 없으면 VmState는 `absent`이고, 사이클은 돌지만 `*_run` 단계의 `submit`은 `E_VM`을 돌려준다.
- **VM-16** 재연결: SSH가 끊기면 `disconnected`를 알리고 1, 2, 4, 8초 간격 뒤 이후 8초 간격으로 다시 붙는다. 다시 붙으면 새 PTY를 열고 화면에 "세션이 새로 시작됨" 한 줄을 보낸다.

## 8. VM 준비 (provision/)

`provision/README.md`에 학습자가 할 일을 순서대로 적는다. 키트가 VM을 대신 만들지는 않는다.

1. 학습 전용 VM 만들기(Ubuntu 24.04 서버, 2코어, 2GB), 네트워크는 준비 중에만 NAT.
2. `learner`와 `probe` 계정, 호스트 PC의 SSH 공개 키 등록. `probe`는 `lab/*.sh` 실행에 필요한 sudo만 비밀번호 없이 허용.
3. `lh-shell.sh` 설치와 `.bashrc` 연결.
4. 네트워크를 호스트 전용으로 바꾸고 `clean` 스냅숏 뜨기.

## 8a. 과목 확장 (SoT §9, 2026-11-27)

- **VM-17 SQL 실행**: DB 과목 VM에는 `sql` 감싸개 명령을 둔다(`provision/`에 스크립트, `sql "SELECT ..."`가 실습 DB에 대해 `mysql -t`로 실행). 셸 명령이라 지금 실행 기록 수집(VM-4)이 그대로 잡는다. `mysql` 대화형 클라이언트 안에서 친 문장은 실행 기록으로 잡히지 않는다. 화면이 sql 단위를 터미널에 넣을 때는 `sql "..."`로 감싸 넣는다.
- **VM-18 존재 확인 확장**(VM-9): 형식별 물음을 과목 `vm`에 둔다. `exists_cmd`(cmd, 지금 그대로), `exists_path_cmd`(기본 `test -e -- {token}`), `exists_script_cmd`(기본 `test -f -- {token}`).
- **VM-19 기준 자료 확장**(VM-10): `reference_cmds`를 형식별로 둘 수 있다. sql은 `sql "HELP '{token}'"`처럼 MySQL 도움말, script는 `pydoc3`, path는 `man 5 {basename}`을 먼저 묻고 없으면 건너뛴다. 기준 자료가 없으면 판정은 실행 출력만으로 한다(지금 규칙 그대로).
- **VM-20 DB 과목 VM**: `lh-lab`을 복제해 따로 둔다(VM-1에 따라 `vmx`와 `host`가 달라야 함). MySQL 서버, 파이썬 3, 작은 예제 DB(`lab` 데이터베이스)와 실습 스크립트 폴더를 넣고 `clean` 스냅숏을 뜬다. 되돌리면 데이터도 처음으로 돌아간다. `learner` 계정은 실습 DB 권한만 갖는다.

## 9. 테스트 기준

- capture: 녹화된 PTY 바이트 열 픽스처로 일반 명령, 파이프, 실패 종료, 대체 화면, 신호 누락, 명령 문자열의 이스케이프.
- probe: 토큰 형식 거부, man 축약 2500자 상한.
- snapshot: `vmrun` 호출을 가짜로 바꿔 단계별 실패가 `reset_failed`와 단계 이름으로 나오는지.
- 실제 VM 테스트는 표시를 달아 따로 돈다.
