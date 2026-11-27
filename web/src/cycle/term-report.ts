// WB-17a 다시 보낸 출력에 대한 터미널 자동 응답 거르기.
// 다시 붙으면 서버가 최근 출력을 다시 보낸다(SV-7). 그 안에 nano 같은 프로그램이 터미널에 보낸 질문
// (기기 종류, 색, 모드 조회)이 들어 있으면 xterm이 지금 다시 답하고, 그 답이 셸 입력줄에 글자로 찍혔다
// (2026-11-27, "2RR0;276;0c10;rgb:..."가 접속할 때마다 늘어남). 그래서 다시 붙은 직후 잠깐은 자동 응답만 버린다.
// 학습자가 친 글자는 자동 응답 모양이 아니라 그대로 보낸다.

/** 다시 붙은 뒤 자동 응답을 버리는 시간 */
export const REPLAY_GUARD_MS = 2500;

// 기기 속성(CSI ? c, CSI > c), 커서 위치(CSI R), 상태(CSI n), 모드 조회(CSI $y), 색(OSC 10~19, 4), DCS 응답
const REPORT = /^(?:\x1b\[[?>]?[\d;]*[cRn]|\x1b\[[?]?[\d;]*\$y|\x1b\](?:1\d|4;\d+);rgb:[0-9a-fA-F/]+(?:\x07|\x1b\\)|\x1bP[\s\S]*?\x1b\\)+$/;

export function isTerminalReport(d: string): boolean {
  return REPORT.test(d);
}

/** 다시 붙은 시각(resetAt)부터 정해진 시간 안의 자동 응답이면 버린다 */
export function dropReplayReport(d: string, now: number, resetAt: number | null): boolean {
  return resetAt !== null && now - resetAt < REPLAY_GUARD_MS && isTerminalReport(d);
}
