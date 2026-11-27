// 터미널 파츠의 경계(WB-17). 화면 코드는 xterm을 모르고 이 인터페이스만 쓴다.

export interface TerminalPort {
  /** 사용자가 친 글자나 붙여넣은 글자. WebSocket in으로 보낸다 */
  onData(fn: (d: string) => void): void;
  /** 글자 칸 수가 바뀔 때. WebSocket resize로 보낸다 */
  onResize(fn: (cols: number, rows: number) => void): void;
  /** WebSocket out으로 온 출력을 그린다 */
  write(d: string): void;
  /** 입력줄에 글자를 넣는다. Enter는 넣지 않는다(WB-7) */
  insert(text: string): void;
  /** 컨테이너 크기에 맞추고 resize를 알린다(WB-4) */
  fit(): void;
  /** 화면을 비운다. 다시 붙을 때 서버가 최근 출력을 다시 보내므로 겹치지 않게 먼저 비운다(SV-7) */
  reset(): void;
  /** 글자 선택이 바뀔 때(WB-24). 선택이 사라져도 불린다 */
  onSelectionChange(fn: () => void): void;
  /** 지금 고른 글자. 고른 것이 없으면 빈 문자열 */
  getSelection(): string;
  /** 고른 글자가 시작한 줄의 글자(WB-24 context). 고른 것이 없으면 빈 문자열 */
  getSelectionLine(): string;
  /** 화면 끝쪽의 빈 줄이 아닌 마지막 n줄(WB-4a 시트 입력 중 출력 보기) */
  tailLines(n: number): string[];
  focus(): void;
  dispose(): void;
}

/** 끝의 빈 줄(프롬프트 아래 남은 칸)을 떼고 마지막 n줄을 돌려준다 */
export function lastNonEmpty(lines: string[], n: number): string[] {
  let end = lines.length;
  while (end > 0 && lines[end - 1].trim() === "") end--;
  return lines.slice(Math.max(0, end - n), end);
}

export interface TerminalOptions {
  /** 휴대폰 13, PC 14(WB-17) */
  fontSize: number;
}

/** WB-17 글자 크기. 가로 900px 이상이면 PC */
export const fontSizeFor = (wide: boolean): number => (wide ? 14 : 13);
