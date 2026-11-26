// 타이머 주입점. 논리 모듈이 setTimeout을 직접 쓰지 않게 해서 테스트에서 시간을 직접 움직인다.

export interface Timers {
  set(fn: () => void, ms: number): unknown;
  clear(handle: unknown): void;
}

export const realTimers: Timers = {
  set: (fn, ms) => setTimeout(fn, ms),
  clear: (h) => clearTimeout(h as ReturnType<typeof setTimeout>),
};
