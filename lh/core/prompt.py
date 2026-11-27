"""역할별 프롬프트 조립 (CO-17, CO-18). 순수 함수다.

앞부분(1~4번)은 과목 config와 키트 버전이 같으면 역할과 상관없이 바이트 단위로 같다.
캐시가 맞으려면 이 부분에 역할이나 상태에 따라 달라지는 글자가 들어가면 안 된다.
"""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Optional

from . import select as sel
from .defaults import meta_limit
from .machine import active_topic
from .types import UNIT_FORMS, AiRole, CycleState, Phase, RunRecord, SubjectConfig, VerdictReply

VARIABLE_MARK = "=== VARIABLE ==="

# ME-25 상태 요약에 싣는 용어 수
GLOSSARY_RECENT_N = 20

_BASE_PATH = Path(__file__).with_name("prompts") / "base.txt"

# 2번 출력 계약. 키 순서와 타입은 SoT IF-14와 같다.
_CONTRACT = (
    (
        "unit",
        '{"unit": str, "area": str, "form"?: "cmd"|"sql"|"path"|"script", "variant"?: "normal"|"error", '
        '"from"?: str, "meta"?: {"stars": 1|2|3, "usage": str, "files": {"path": str, "about": str}[], "predict": bool}}',
        "unit_chars",
    ),
    (
        "verdict",
        '{"intent": "explain"|"hint"|"giveup", "verdict": "correct"|"partial"|"wrong"|"hold", "good": str, "look": str|null, "terms": str[]}',
        "good_chars",
    ),
    (
        "arrive",
        '{"summary": str, "sections": {"title": str, "body": str}[], "terms": str[]}',
        "summary_chars",
    ),
    ("goal", '{"goal": str, "uses": str[]}', "goal_chars"),
    ("why", '{"question": str}', "question_chars"),
    ("hint", '{"hint": str, "terms": str[]}', "hint_chars"),
    ("term", '{"meaning": str}', "meaning_chars"),
    ("reveal", '{"answer": str}', "answer_chars"),
    ("card", '{"gist": str, "missing": str|null}', "gist_chars"),
)

_HOLD_RULE = (
    "If neither the reference material nor the run output gives grounds to decide, "
    'answer "hold".'
)

# 역할 지시 한 줄 (CO-17 8번). 과목 문구는 3번에 있고 여기에는 키트 공통 지시만 둔다.
_INSTRUCTION: dict[str, str] = {
    "unit": (
        "Role unit: propose the next single executable unit for the current area. "
        "The more terms the learner has asked about, the easier the unit should be."
    ),
    "verdict": (
        "Role verdict: judge the learner's explanation against the run output and the "
        "reference material. " + _HOLD_RULE
    ),
    "verdict_warmup": (
        "Role verdict: this is a warm-up. Compare the learner's <prediction> with what "
        "actually happened in <run> and judge the prediction. " + _HOLD_RULE
    ),
    "verdict_dispute": (
        "Role verdict: the learner disputes the previous verdict in <dispute>. Judge again "
        "from the same evidence. " + _HOLD_RULE
    ),
    "verdict_unit_predict": (
        "Role verdict: judge the learner's explanation only, as in the normal verdict role. The <prediction> "
        "was written before running; it never lowers the verdict. If it differed from what the run showed, you may point "
        "at that once in look. " + _HOLD_RULE
    ),
    "goal": (
        "Role goal: state one outcome that needs several of the allowed keys together, "
        "and list those keys in uses."
    ),
    "why": "Role why: ask one short question about why the combined units worked.",
    "hint": "Role hint: give the next indirect hint for the current challenge.",
    "term": (
        "Role term: explain only the term in <term> in one plain sentence for a beginner. "
        "<context> shows where the learner saw it. Do not describe what the current unit does."
    ),
    "reveal": "Role reveal: give the answer to the current challenge.",
    "arrive": (
        "Role arrive: write the destination explanation for the current challenge, using the "
        "run output, the learner's explanations, the verdict history and the reference material below."
    ),
    "card": "Role card: summarize the learner's understanding as gist and list what is missing, "
        "using the verdict look in the history as the basis.",
}


# ME-26 이미 보여 준 용어 뜻을 싣는 역할과 한 뜻의 최대 글자 수
_MEANING_ROLES = frozenset({AiRole.VERDICT, AiRole.HINT, AiRole.REVEAL, AiRole.ARRIVE, AiRole.WHY})
MEANING_CHARS = 80


@dataclass(frozen=True)
class PromptCtx:
    cfg: SubjectConfig
    allowed_keys: tuple[str, ...] = ()
    review_pick: Optional[str] = None
    # ME-19 카드 검색 결과. memory가 만든 문자열이다.
    card_results: str = ""
    # 이번 과제의 판정 이력 (오래된 순)
    verdict_history: tuple[VerdictReply, ...] = ()
    learner_text: Optional[str] = None
    reference: Optional[str] = None
    dispute_text: Optional[str] = None
    retry_reason: Optional[str] = None
    # ME-25 학습자가 뜻을 물어본 용어, 최근 순
    glossary_recent: tuple[str, ...] = ()
    # ME-26 이미 보여 준 용어 뜻. 같은 용어를 다른 비유로 설명하지 않게 한다
    glossary_meanings: tuple[tuple[str, str], ...] = ()
    # term 역할 입력 (CO-17 8번)
    term_text: Optional[str] = None
    term_context: Optional[str] = None
    # arrive 역할 입력 (CO-17 8번). 이번 과제의 실행 기록과 학습자 설명들
    arrive_runs: tuple[RunRecord, ...] = ()
    learner_texts: tuple[str, ...] = ()
    # CO-26 이미 verified인 단위 키. 카탈로그 힌트에서 뺀다.
    verified_keys: frozenset[str] = frozenset()
    # CO-27 오늘 수업이 오늘 것인지 가리는 시각. 없으면 오늘 수업이 없는 것으로 본다.
    now: Optional[str] = None


@lru_cache(maxsize=1)
def _base_text() -> str:
    return _BASE_PATH.read_text(encoding="utf-8").strip("\n")


def build_prefix(cfg: SubjectConfig) -> str:
    """1~4번과 구분선. 역할과 상태를 받지 않는다."""
    contract = ["Output contract, one JSON object per role (max chars per string field):"]
    for role, shape, limit in _CONTRACT:
        contract.append(f"- {role}: {shape} (max {getattr(cfg.limits, limit)})")
    contract.append(
        f"- unit and uses items: max {cfg.limits.unit_chars}; missing: max {cfg.limits.missing_chars}"
    )
    forms = ", ".join(f for f in UNIT_FORMS if cfg.rule_for(f) is not None)
    contract.append(
        f"- unit forms allowed in this subject: {forms}; meta.usage: max {meta_limit(cfg, 'usage_chars')}, "
        f"meta.files: at most 3 items, about max {meta_limit(cfg, 'about_chars')}"
    )
    contract.append(
        f"- verdict look: max {cfg.limits.look_chars}; terms: at most {cfg.limits.terms_max} items, "
        f"each max {cfg.limits.term_chars}"
    )

    contract.append(
        f"- arrive sections: 1 to {cfg.limits.sections_max} items, title max {cfg.limits.section_title_chars}, "
        f"body max {cfg.limits.section_body_chars} (line breaks allowed in body only); "
        f"terms: at most {cfg.limits.arrival_terms_max} items"
    )

    subject = [f"Learner language: {cfg.language}", f"Persona: {cfg.persona}"]
    for role in AiRole:
        subject.append(f"Role wording {role.value}: {cfg.prompts.get(role.value, '')}")

    areas = ["Areas, in order:"] + [f"- {a.id}: {a.label}" for a in cfg.areas]
    areas.append(f"Final task: {cfg.final_task.get('text', '')}")

    return "\n\n".join(
        [_base_text(), "\n".join(contract), "\n".join(subject), "\n".join(areas), VARIABLE_MARK]
    )


def _topic_text(state: CycleState, ctx: PromptCtx) -> Optional[str]:
    t = active_topic(state, ctx.now, ctx.cfg) if ctx.now is not None else None
    return t.text if t is not None else None


def _state_summary(role: AiRole, state: CycleState, ctx: PromptCtx) -> str:
    ch = state.challenge
    lines = [
        f"Phase: {state.phase.value}",
        f"Current area: {state.area_current}",
        f"Challenge: {ch.kind + ': ' + ch.text if ch else 'none'}",
        f"Hint rung: {state.hint_rung}",
    ]
    if ctx.verdict_history:
        hist = "; ".join(
            f"{v.verdict.value}: {v.good}" + (f" / look: {v.look}" if v.look else "")
            for v in ctx.verdict_history
        )
        lines.append(f"Verdict history for this challenge: {hist}")
    else:
        lines.append("Verdict history for this challenge: none")
    lines.append("Allowed keys: " + (" | ".join(ctx.allowed_keys) if ctx.allowed_keys else "none"))
    lines.append(f"Review pick: {ctx.review_pick if ctx.review_pick else 'none'}")
    # CO-17 7번 학습자가 뜻을 물어본 용어. 길수록 unit 역할은 쉬운 단위를 고른다.
    lines.append(
        "Terms the learner asked about: "
        + (", ".join(ctx.glossary_recent[:GLOSSARY_RECENT_N]) if ctx.glossary_recent else "none")
    )
    if ctx.glossary_meanings and role in _MEANING_ROLES:
        # ME-26 학습자가 이미 읽은 뜻과 같은 말, 같은 비유를 쓰게 한다(2026-11-27, 인터페이스가 통로, 출입구, 문으로 바뀌었음)
        lines.append(
            "Term meanings the learner has already read; when one of these terms appears, reuse the same words and analogy: "
            + "; ".join(f"{k} = {m[:MEANING_CHARS]}" for k, m in ctx.glossary_meanings[:GLOSSARY_RECENT_N])
        )
    topic = _topic_text(state, ctx)
    if topic is not None and role in (AiRole.UNIT, AiRole.GOAL):
        # CO-27 오늘 수업이 있으면 그 안에서 고르고 영역 순서는 건너뛰어도 된다.
        lines.append(f"<topic>{topic}</topic>")
        lines.append(
            "Today's class topic is in <topic>. Choose inside this topic. You may skip the area order: "
            "the unit's area may be any listed area."
        )
    if role is AiRole.UNIT:
        picks = sel.catalog_picks(ctx.cfg, state.area_current, ctx.verified_keys)
        if picks:
            # CO-26 바뀌는 자료라 고정 앞부분(1~4번)이 아니라 7번에 싣는다.
            lines.append("Catalog units for the current area, not yet verified, most important first:")
            lines.extend(f"- {e.unit} (form {e.form}, stars {e.stars})" for e in picks)
            lines.append("Choose from this list when possible. A unit outside the list is also allowed.")
    return "\n".join(lines)


def _unit_prediction(state: CycleState) -> Optional[str]:
    """CO-28 unit 과제에서 학습자가 먼저 쓴 예측. 빈 문장이면 없는 것으로 본다."""
    if state.phase in (Phase.WARMUP_RUN, Phase.WARMUP_RESULT):
        return None
    return state.prediction if state.prediction and state.prediction.strip() else None


def _instruction(role: AiRole, state: CycleState, ctx: PromptCtx) -> str:
    if role is AiRole.VERDICT:
        if ctx.dispute_text is not None:
            return _INSTRUCTION["verdict_dispute"]
        if state.phase in (Phase.WARMUP_RUN, Phase.WARMUP_RESULT):
            return _INSTRUCTION["verdict_warmup"]
        if _unit_prediction(state) is not None:
            return _INSTRUCTION["verdict_unit_predict"]
    return _INSTRUCTION[role.value]


def _input(state: CycleState, ctx: PromptCtx) -> str:
    parts: list[str] = []
    if ctx.learner_text is not None:
        parts.append(f"<learner>{ctx.learner_text}</learner>")
    for t in ctx.learner_texts:
        parts.append(f"<learner>{t}</learner>")
    runs = state.runs or ctx.arrive_runs
    if runs:
        body = "\n".join(f"$ {r.cmd}\n{r.output}" for r in runs)
        parts.append(f"<run>\n{body}\n</run>")
    if ctx.reference:
        parts.append(f"<reference>\n{ctx.reference}\n</reference>")
    # 워밍업은 빈 예측도 비교 대상이라 싣는다. unit 과제는 예측이 있을 때만 싣는다 (CO-28).
    if state.phase in (Phase.WARMUP_RUN, Phase.WARMUP_RESULT):
        prediction = state.prediction
    else:
        prediction = _unit_prediction(state)
    if prediction is not None:
        parts.append(f"<prediction>{prediction}</prediction>")
    if ctx.dispute_text is not None:
        parts.append(f"<dispute>{ctx.dispute_text}</dispute>")
    if ctx.term_text is not None:
        parts.append(f"<term>{ctx.term_text}</term>")
    if ctx.term_context:
        parts.append(f"<context>{ctx.term_context}</context>")
    return "\n".join(parts)


def build(role: AiRole, state: CycleState, ctx: PromptCtx) -> str:
    """CO-17 순서로 프롬프트를 이어 붙인다."""
    sections = [build_prefix(ctx.cfg)]
    sections.append(
        f"Card search results:\n{ctx.card_results}" if ctx.card_results else "Card search results: none"
    )
    sections.append(_state_summary(role, state, ctx))
    tail = [_instruction(role, state, ctx)]
    inp = _input(state, ctx)
    if inp:
        tail.append(inp)
    sections.append("\n".join(tail))
    if ctx.retry_reason:
        sections.append(f"Previous answer rejected: {ctx.retry_reason}")
    return "\n\n".join(sections)
