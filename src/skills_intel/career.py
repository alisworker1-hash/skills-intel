"""
Career transition analyzer and skills gap calculator.

Given two SOC codes (current → target), computes:
- Shared skills (transferable)
- Missing skills (gap)
- Skill difficulty score (how hard the transition is)
- Related occupations closer to the target (stepping stones)
- Automation risk delta
"""
from __future__ import annotations

from dataclasses import dataclass, field

from ._onet.models import Occupation
from .automation import score_occupation


@dataclass
class SkillGap:
    element_id: str
    name: str
    required_importance: float  # in target
    current_importance: float   # in source (0 if absent)
    gap: float                  # required - current (positive = need to improve)


@dataclass
class CareerTransition:
    from_code: str
    from_title: str
    to_code: str
    to_title: str
    difficulty_score: float       # 0 (easy) to 10 (very hard)
    difficulty_label: str
    transferable_skills: list[str]
    skill_gaps: list[SkillGap]
    shared_knowledge: list[str]
    automation_delta: float       # positive = moving to safer job
    automation_from: float
    automation_to: float
    job_zone_delta: int
    typical_education: str        # target education requirement
    stepping_stones: list[str]    # intermediate SOC codes
    summary: str


def _skill_map(occ: Occupation) -> dict[str, float]:
    """Skill importance map; falls back to work_activities if skills is empty."""
    if occ.skills:
        return {s.element_id: s.importance for s in occ.skills}
    # Fallback: use work activities as proxy for skill profile
    return {wa.element_id: wa.importance for wa in occ.work_activities}


def _knowledge_map(occ: Occupation) -> dict[str, str]:
    return {k.element_id: k.name for k in occ.knowledge}


def _skill_name(occ: Occupation, eid: str) -> str:
    for s in occ.skills:
        if s.element_id == eid:
            return s.name
    for wa in occ.work_activities:
        if wa.element_id == eid:
            return wa.name
    return eid


def _difficulty(gaps: list[SkillGap], jz_delta: int) -> float:
    """Score 0-10 based on skill gap magnitude and job zone difference."""
    if not gaps:
        return max(0.0, jz_delta * 1.5)
    avg_gap = sum(g.gap for g in gaps) / len(gaps) if gaps else 0
    max_gap = max((g.gap for g in gaps), default=0)
    n_gaps = len([g for g in gaps if g.gap > 1.0])
    score = (avg_gap * 1.2) + (max_gap * 0.5) + (n_gaps * 0.3) + (jz_delta * 1.0)
    return round(min(10.0, max(0.0, score)), 1)


def _label(score: float) -> str:
    if score <= 2:
        return "Easy"
    if score <= 4:
        return "Moderate"
    if score <= 6:
        return "Challenging"
    if score <= 8:
        return "Difficult"
    return "Very Difficult"


def analyze_transition(
    source: Occupation,
    target: Occupation,
    all_occupations: list[Occupation] | None = None,
) -> CareerTransition:
    src_skills = _skill_map(source)
    tgt_skills = _skill_map(target)

    transferable = []
    gaps = []

    for eid, req_imp in tgt_skills.items():
        cur_imp = src_skills.get(eid, 0.0)
        if cur_imp >= req_imp * 0.75:
            # Close enough — transferable
            name = _skill_name(target, eid)
            transferable.append(name)
        elif req_imp >= 3.0:  # only track meaningful gaps
            name = _skill_name(target, eid)
            gaps.append(SkillGap(
                element_id=eid, name=name,
                required_importance=req_imp,
                current_importance=cur_imp,
                gap=req_imp - cur_imp,
            ))

    gaps.sort(key=lambda g: g.gap, reverse=True)

    src_know = set(_knowledge_map(source).values())
    tgt_know = set(_knowledge_map(target).values())
    shared_know = sorted(src_know & tgt_know)

    src_auto = score_occupation(source).score
    tgt_auto = score_occupation(target).score
    auto_delta = round(src_auto - tgt_auto, 3)

    jz_delta = (target.job_zone or 1) - (source.job_zone or 1)
    difficulty = _difficulty(gaps, jz_delta)

    # Stepping stones: occupations with same major group and middle job_zone
    stones = []
    if all_occupations and jz_delta > 1:
        mid_jz = (source.job_zone or 1) + 1
        candidates = [
            o for o in all_occupations
            if o.code not in (source.code, target.code)
            and (o.soc_major_group == source.soc_major_group
                 or o.soc_major_group == target.soc_major_group)
            and abs((o.job_zone or 0) - mid_jz) <= 1
            and o.related_soc_codes
            and (source.code in o.related_soc_codes or target.code in o.related_soc_codes)
        ]
        stones = [o.code for o in candidates[:5]]

    gap_names = [g.name for g in gaps[:3]]
    summary = (
        f"Transition from {source.title} to {target.title}: "
        f"{difficulty_label(_label(difficulty))} (difficulty {difficulty}/10). "
        f"{len(transferable)} transferable skills, {len(gaps)} skill gaps. "
        f"{'Moving to safer occupation. ' if auto_delta > 0.05 else ''}"
        f"{'HIGHER automation risk in target. ' if auto_delta < -0.05 else ''}"
        f"{'Top gaps: ' + ', '.join(gap_names) + '.' if gap_names else ''}"
    )

    return CareerTransition(
        from_code=source.code, from_title=source.title,
        to_code=target.code, to_title=target.title,
        difficulty_score=difficulty,
        difficulty_label=_label(difficulty),
        transferable_skills=transferable[:20],
        skill_gaps=gaps[:15],
        shared_knowledge=shared_know[:10],
        automation_delta=auto_delta,
        automation_from=src_auto,
        automation_to=tgt_auto,
        job_zone_delta=jz_delta,
        typical_education="",
        stepping_stones=stones,
        summary=summary,
    )


def difficulty_label(label: str) -> str:
    colors = {"Easy": "🟢", "Moderate": "🟡", "Challenging": "🟠",
              "Difficult": "🔴", "Very Difficult": "🔴🔴"}
    return f"{colors.get(label, '')} {label}"


def find_similar_occupations(
    occ: Occupation,
    all_occupations: list[Occupation],
    top_n: int = 10,
) -> list[tuple[Occupation, float]]:
    """Find most similar occupations using weighted cosine similarity on skill importance."""
    src_map = _skill_map(occ)
    if not src_map:
        return []

    src_norm = sum(v ** 2 for v in src_map.values()) ** 0.5
    results = []
    for other in all_occupations:
        if other.code == occ.code:
            continue
        tgt_map = _skill_map(other)
        if not tgt_map:
            continue
        # Dot product over shared element IDs
        dot = sum(src_map.get(eid, 0.0) * tgt_imp for eid, tgt_imp in tgt_map.items())
        tgt_norm = sum(v ** 2 for v in tgt_map.values()) ** 0.5
        if src_norm > 0 and tgt_norm > 0:
            similarity = dot / (src_norm * tgt_norm)
        else:
            similarity = 0.0
        results.append((other, round(similarity, 3)))
    results.sort(key=lambda x: x[1], reverse=True)
    return results[:top_n]
