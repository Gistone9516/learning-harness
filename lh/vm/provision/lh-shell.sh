#!/usr/bin/env bash
# 학습 VM의 learner 계정이 .bashrc에서 불러오는 셸 통합 스크립트 (VM-4).
# 명령 실행 직전과 직후에 OSC 633 신호를 낸다.
#   ESC ] 633 ; A BEL             프롬프트 시작
#   ESC ] 633 ; E ; <명령> BEL    실행할 명령 (; 제어 문자 \ 는 \xHH로 이스케이프)
#   ESC ] 633 ; C BEL             출력 시작
#   ESC ] 633 ; D ; <종료코드> BEL  출력 끝

# 대화형 셸이 아니거나 이미 불러왔으면 아무것도 하지 않는다.
[[ $- == *i* ]] || return 0
[[ -n "${__LH_SHELL_LOADED:-}" ]] && return 0
__LH_SHELL_LOADED=1

__lh_running=0
__lh_in_prompt=0
__lh_last_hist=""
__LH_ESCAPED=""

# 인자 하나를 이스케이프해 __LH_ESCAPED에 담는다. 바이트 단위로 보므로 UTF-8 글자는 그대로 둔다.
__lh_escape() {
  local LC_ALL=C s="$1" out="" c i
  for (( i = 0; i < ${#s}; i++ )); do
    c="${s:i:1}"
    case "$c" in
      ';' | '\')
        printf -v c '\\x%02x' "'$c"
        ;;
      *)
        if [[ "$c" < " " || "$c" == $'\x7f' ]]; then
          printf -v c '\\x%02x' "'$c"
        fi
        ;;
    esac
    out+="$c"
  done
  __LH_ESCAPED="$out"
}

# 명령 실행 직전. DEBUG 트랩에서 불린다.
__lh_preexec() {
  [[ "$__lh_in_prompt" == 1 || "$__lh_running" == 1 ]] && return 0
  # 프롬프트용 함수 호출 자체는 명령으로 치지 않는다
  [[ "$BASH_COMMAND" == __lh_* ]] && return 0
  local h cmd
  h="$(HISTTIMEFORMAT='' builtin history 1)"
  if [[ "$h" =~ ^[[:space:]]*([0-9]+)[[:space:]]+(.*)$ ]] && [[ "${BASH_REMATCH[1]}" != "$__lh_last_hist" ]]; then
    __lh_last_hist="${BASH_REMATCH[1]}"
    cmd="${BASH_REMATCH[2]}"
  else
    # 기록되지 않는 명령(앞에 공백 등)은 지금 실행 중인 명령 이름만 알 수 있다
    cmd="$BASH_COMMAND"
  fi
  __lh_running=1
  __lh_escape "$cmd"
  printf '\033]633;E;%s\007\033]633;C\007' "$__LH_ESCAPED"
  return 0
}

# 프롬프트를 그리기 직전. 직전 명령의 종료 코드를 알린다.
__lh_precmd() {
  local rc=$?
  __lh_in_prompt=1
  if [[ "$__lh_running" == 1 ]]; then
    printf '\033]633;D;%s\007' "$rc"
    __lh_running=0
  fi
  return "$rc"
}

# 사용자의 PROMPT_COMMAND가 도는 동안에도 DEBUG 트랩이 끼어들지 않게 맨 끝에서 푼다.
__lh_prompt_end() {
  local rc=$?
  __lh_in_prompt=0
  return "$rc"
}

if [[ "$(declare -p PROMPT_COMMAND 2>/dev/null)" == "declare -a"* ]]; then
  PROMPT_COMMAND=("__lh_precmd" "${PROMPT_COMMAND[@]}" "__lh_prompt_end")
else
  PROMPT_COMMAND="__lh_precmd${PROMPT_COMMAND:+;$PROMPT_COMMAND};__lh_prompt_end"
fi

# 프롬프트 시작 신호. 출력하지 않는 글자라 \[ \] 로 감싼다.
PS1='\[\033]633;A\007\]'"${PS1-}"

trap '__lh_preexec' DEBUG
