// 휴대폰 터치로 터미널을 스크롤한다(WB-4b). xterm 6의 스크롤 영역은 브라우저 기본 스크롤이 아니라서
// 손가락 이동이 거의 먹지 않는다. 그래서 손가락 이동을 줄 수로 바꿔 직접 scrollLines를 부른다.
// 이 파일은 DOM을 모르는 계산 부분이고, 이벤트를 거는 것은 index.ts다.

/** 이만큼 움직이기 전에는 탭으로 본다(터미널에 초점을 주는 탭을 막지 않으려고) */
export const DRAG_START_PX = 8;
/** 손을 뗀 뒤 관성이 이 속도(px/ms) 아래로 떨어지면 멈춘다 */
export const MIN_FLING = 0.05;
/** 관성 감속. 한 프레임(약 16ms)마다 속도에 곱한다 */
export const FRICTION = 0.95;

export interface TouchScroller {
  start(y: number, t: number): void;
  /** 이번 이동으로 굴릴 줄 수. 아래로 끌면 음수(위 내용을 본다). 아직 탭이면 null */
  move(y: number, t: number): number | null;
  /** 손을 뗄 때의 속도(px/ms). 끌지 않았으면 0 */
  end(): number;
  /** 관성 한 프레임. 굴릴 줄 수와 다음 속도. 멈추면 null */
  fling(v: number, dtMs: number): { lines: number; v: number } | null;
}

export function createTouchScroller(lineHeightPx: () => number): TouchScroller {
  let startY = 0;
  let lastY = 0;
  let lastT = 0;
  let dragging = false;
  let rest = 0;
  let v = 0;

  // 남은 픽셀을 버리지 않고 다음 이동에 이어 붙여야 천천히 끌어도 움직인다
  const toLines = (dy: number): number => {
    const lh = Math.max(1, lineHeightPx());
    rest += dy;
    const lines = Math.trunc(rest / lh);
    rest -= lines * lh;
    return lines;
  };

  return {
    start(y, t) {
      startY = lastY = y;
      lastT = t;
      dragging = false;
      rest = 0;
      v = 0;
    },
    move(y, t) {
      if (!dragging && Math.abs(y - startY) < DRAG_START_PX) return null;
      dragging = true;
      const dy = lastY - y;
      const dt = Math.max(1, t - lastT);
      v = 0.8 * (dy / dt) + 0.2 * v;
      lastY = y;
      lastT = t;
      return toLines(dy);
    },
    end() {
      return dragging ? v : 0;
    },
    fling(speed, dtMs) {
      if (Math.abs(speed) < MIN_FLING) return null;
      const lines = toLines(speed * dtMs);
      return { lines, v: speed * Math.pow(FRICTION, dtMs / 16) };
    },
  };
}
