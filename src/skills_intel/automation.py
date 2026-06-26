"""
Automation risk scoring computed from O*NET Work Activities.

Methodology derived from Autor, Levy & Murnane (2003) task framework +
McKinsey Global Institute (2017) activity-level automation analysis:
- HIGH automation risk: routine cognitive, routine manual, data collection/processing
- LOW automation risk: non-routine cognitive, social, creative, physical dexterity/precision

We map O*NET Work Activity element IDs to automation susceptibility weights.
Score = weighted avg of (activity importance * susceptibility) across all activities.
Range: 0.0 (not automatable) to 1.0 (highly automatable).
"""
from __future__ import annotations

from dataclasses import dataclass

from ._onet.models import Occupation

# O*NET Work Activity element IDs → automation susceptibility (0.0–1.0)
# All 41 element IDs verified against O*NET v29.0
# Calibrated to Acemoglu/Restrepo (2018) and McKinsey MGI (2017) task classifications
ACTIVITY_AUTOMATION_WEIGHTS: dict[str, float] = {
    # === INFORMATION INPUT (routine data) — HIGH to VERY HIGH ===
    "4.A.1.a.1": 0.78,   # Getting Information — search/retrieval, largely automatable
    "4.A.1.a.2": 0.72,   # Monitoring Processes, Materials, or Surroundings — sensors
    "4.A.1.b.1": 0.60,   # Identifying Objects, Actions, and Events — computer vision
    "4.A.1.b.2": 0.55,   # Inspecting Equipment, Structures, or Materials — AI inspection
    "4.A.1.b.3": 0.65,   # Estimating Quantifiable Characteristics — algorithms
    # === MENTAL PROCESSES ===
    "4.A.2.a.1": 0.45,   # Judging the Qualities of Objects/Services/People — partial
    "4.A.2.a.2": 0.88,   # Processing Information — core routine cognitive, high risk
    "4.A.2.a.3": 0.75,   # Evaluating Information (Compliance) — rule-based, high risk
    "4.A.2.a.4": 0.70,   # Analyzing Data or Information — partial, AI is good here
    "4.A.2.b.1": 0.20,   # Making Decisions and Solving Problems — judgment required
    "4.A.2.b.2": 0.08,   # Thinking Creatively — very hard to automate
    "4.A.2.b.3": 0.40,   # Updating and Using Relevant Knowledge — mixed
    "4.A.2.b.4": 0.15,   # Developing Objectives and Strategies — leadership
    "4.A.2.b.5": 0.72,   # Scheduling Work and Activities — calendaring AI
    "4.A.2.b.6": 0.68,   # Organizing, Planning, and Prioritizing Work — AI planning
    # === WORK OUTPUT ===
    "4.A.3.a.1": 0.50,   # Performing General Physical Activities — robotics dependent
    "4.A.3.a.2": 0.45,   # Handling and Moving Objects — partial robotics
    "4.A.3.a.3": 0.70,   # Controlling Machines and Processes — high automation
    "4.A.3.a.4": 0.65,   # Operating Vehicles/Mechanized Devices — autonomous vehicles
    "4.A.3.b.1": 0.82,   # Working with Computers — core of office automation
    "4.A.3.b.2": 0.55,   # Drafting, Laying Out Technical Devices — CAD/AI tools
    "4.A.3.b.4": 0.35,   # Repairing and Maintaining Mechanical Equipment — dexterity
    "4.A.3.b.5": 0.30,   # Repairing and Maintaining Electronic Equipment — dexterity
    "4.A.3.b.6": 0.92,   # Documenting/Recording Information — highest automation risk
    # === INTERACTING WITH OTHERS — LOW ===
    "4.A.4.a.1": 0.25,   # Interpreting the Meaning of Information for Others — nuanced
    "4.A.4.a.2": 0.18,   # Communicating with Supervisors/Peers — human relationship
    "4.A.4.a.3": 0.15,   # Communicating with People Outside Organization — external
    "4.A.4.a.4": 0.08,   # Establishing and Maintaining Interpersonal Relationships — very human
    "4.A.4.a.5": 0.05,   # Assisting and Caring for Others — empathy/physical care
    "4.A.4.a.6": 0.20,   # Selling or Influencing Others — negotiation
    "4.A.4.a.7": 0.12,   # Resolving Conflicts and Negotiating — high human
    "4.A.4.a.8": 0.10,   # Performing for/Working Directly with the Public — service
    "4.A.4.b.1": 0.15,   # Coordinating the Work and Activities of Others — management
    "4.A.4.b.2": 0.08,   # Developing and Building Teams — leadership
    "4.A.4.b.3": 0.10,   # Training and Teaching Others — pedagogy
    "4.A.4.b.4": 0.08,   # Guiding, Directing, and Motivating Subordinates — leadership
    "4.A.4.b.5": 0.10,   # Coaching and Developing Others — mentorship
    "4.A.4.b.6": 0.18,   # Providing Consultation and Advice — expertise
    # === ADMINISTRATIVE / RESOURCE CONTROL ===
    "4.A.4.c.1": 0.80,   # Performing Administrative Activities — scheduling, paperwork
    "4.A.4.c.2": 0.30,   # Staffing Organizational Units — HR judgment
    "4.A.4.c.3": 0.60,   # Monitoring and Controlling Resources — dashboards/AI
}


@dataclass
class AutomationScore:
    soc_code: str
    title: str
    score: float           # 0.0 to 1.0
    risk_level: str        # "Low", "Medium", "High", "Very High"
    top_automatable: list[str]  # activity names driving the score
    explanation: str


def _risk_level(score: float) -> str:
    if score >= 0.70:
        return "Very High"
    if score >= 0.50:
        return "High"
    if score >= 0.30:
        return "Medium"
    return "Low"


def score_occupation(occ: Occupation) -> AutomationScore:
    """Compute automation risk score for an occupation from its Work Activities."""
    if not occ.work_activities:
        return AutomationScore(
            soc_code=occ.code, title=occ.title,
            score=0.0, risk_level="Unknown",
            top_automatable=[], explanation="No work activity data available.",
        )

    weighted_sum = 0.0
    weight_total = 0.0
    automatable_activities = []

    # Only use activities with meaningful importance (≥3.5 on 7-point scale)
    # so that occasional low-importance social activities don't dilute the score
    core_activities = [a for a in occ.work_activities if a.importance >= 3.5]
    if not core_activities:
        core_activities = occ.work_activities  # fall back to all

    for act in core_activities:
        eid = act.element_id
        importance = act.importance
        susceptibility = ACTIVITY_AUTOMATION_WEIGHTS.get(eid, 0.40)

        # Square importance to further amplify dominant activities
        norm_imp = (importance / 7.0) ** 2
        weighted_sum += norm_imp * susceptibility
        weight_total += norm_imp

        if susceptibility >= 0.65:
            automatable_activities.append((act.name, susceptibility, importance))

    score = round(weighted_sum / weight_total, 3) if weight_total > 0 else 0.0
    top_auto = sorted(automatable_activities, key=lambda x: x[1] * x[2], reverse=True)
    top_names = [name for name, _, _ in top_auto[:5]]

    risk = _risk_level(score)
    explanation = (
        f"{risk} automation risk ({score:.1%}). "
        f"Primary automatable activities: {', '.join(top_names[:3]) or 'none identified'}."
    )

    return AutomationScore(
        soc_code=occ.code, title=occ.title,
        score=score, risk_level=risk,
        top_automatable=top_names,
        explanation=explanation,
    )


def score_all(occupations: list[Occupation]) -> list[AutomationScore]:
    return [score_occupation(occ) for occ in occupations]
