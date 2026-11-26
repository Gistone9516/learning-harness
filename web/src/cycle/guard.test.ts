// WB-1 WB-2와 IF-3을 코드에서 확인하는 검사.
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

const CYCLE = import.meta.dirname;

function sources(dir: string): string[] {
  const out: string[] = [];
  for (const name of readdirSync(dir)) {
    const p = join(dir, name);
    if (statSync(p).isDirectory()) out.push(...sources(p));
    else if (name.endsWith(".ts") && !name.endsWith(".test.ts")) out.push(p);
  }
  return out;
}

/** 한 줄에서 주석을 걷어 낸다. 줄 전체 주석과 줄 끝 주석을 모두 본다 */
function code(line: string): string {
  const t = line.trim();
  if (t.startsWith("//") || t.startsWith("/*") || t.startsWith("*")) return "";
  const i = line.indexOf(" //");
  return i >= 0 ? line.slice(0, i) : line;
}

describe("WB-1 문구는 strings.ko.ts 한 곳", () => {
  it("WB-1 strings.ko.ts 밖의 코드에는 문자열 안의 한글이 없다", () => {
    const hits: string[] = [];
    for (const f of sources(CYCLE)) {
      if (f.endsWith("strings.ko.ts")) continue;
      readFileSync(f, "utf-8")
        .split("\n")
        .forEach((line, i) => {
          if (/(["'`])[^"'`\n]*[가-힣][^"'`\n]*\1/.test(code(line))) hits.push(`${f}:${i + 1}`);
        });
    }
    expect(hits).toEqual([]);
  });

  it("WB-1 화면 코드에는 토큰이나 서버 주소 리터럴이 없다", () => {
    for (const f of sources(CYCLE)) {
      const text = readFileSync(f, "utf-8");
      expect(text, f).not.toMatch(/LH_TOKEN|Bearer [A-Za-z0-9]{8,}|https?:\/\/[a-z0-9.-]+:\d+/);
    }
  });
});

describe("IF-3 types.ts는 계약의 enum 값을 글자까지 같게 가진다", () => {
  const text = readFileSync(join(CYCLE, "types.ts"), "utf-8");
  const phases = [
    "idle", "warmup_predict", "warmup_run", "warmup_result", "unit_run", "unit_explain",
    "combo_run", "combo_explain", "why_answer", "final_run", "track_done",
  ];
  it.each(phases)("Phase %s", (p) => expect(text).toContain(`"${p}"`));
  it.each(["correct", "partial", "wrong", "hold"])("Verdict %s", (p) => expect(text).toContain(`"${p}"`));
  it.each(["submit", "hint", "dispute", "next", "reveal_confirm", "reset_vm"])("Action %s", (p) => expect(text).toContain(`"${p}"`));
  it.each(["connecting", "ready", "disconnected", "resetting", "reset_failed", "absent"])("VmState %s", (p) => expect(text).toContain(`"${p}"`));
  it.each(["schema", "config_hash", "seq", "challenge", "prediction", "last_verdict", "notice", "hint_rung", "hint_text", "disputed", "runs", "areas", "area_current", "busy", "fallback", "vm"])(
    "CycleState 필드 %s",
    (f) => expect(text).toMatch(new RegExp(`\\b${f}\\??:`)),
  );
  it("Challenge.uses가 있다", () => expect(text).toMatch(/uses: string\[\]/));
});
