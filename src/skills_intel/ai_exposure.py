"""
AI Exposure scores — karpathy/jobs benchmark.

342 BLS OOH occupations scored 0-10 for AI exposure by Gemini Flash (March 2026).
0 = minimal AI impact, 10 = fully transformable by AI.

Cross-references with our O*NET automation risk scores for a dual-signal view.

Source: github.com/karpathy/jobs
"""
from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from difflib import SequenceMatcher
from pathlib import Path

_DATA_FILE = Path(__file__).parent.parent.parent / "data" / "karpathy_ai_exposure.json"
_FALLBACK = Path.home() / "skills-intel" / "data" / "karpathy_ai_exposure.json"


def _load_scores() -> list[dict]:
    for p in (_DATA_FILE, _FALLBACK):
        if p.exists():
            return json.loads(p.read_text())
    raise FileNotFoundError("karpathy_ai_exposure.json not found. Run: skills-intel fetch-ai-exposure")


def _title_sim(a: str, b: str) -> float:
    return SequenceMatcher(None, a.lower(), b.lower()).ratio()


@dataclass
class AIExposureScore:
    title: str               # BLS OOH occupation title
    slug: str                # URL slug
    exposure: int            # 0-10 (karpathy/Gemini)
    rationale: str           # ~2-sentence explanation
    matched_onet_title: str | None = None
    match_similarity: float = 0.0


def all_scores() -> list[AIExposureScore]:
    raw = _load_scores()
    return [AIExposureScore(
        title=r["title"],
        slug=r["slug"],
        exposure=r["exposure"],
        rationale=r["rationale"],
    ) for r in raw]


def lookup(title: str, threshold: float = 0.6) -> AIExposureScore | None:
    """Find the best-matching AI exposure score for an occupation title."""
    scores = _load_scores()
    best, best_sim = None, 0.0
    for s in scores:
        sim = _title_sim(title, s["title"])
        if sim > best_sim:
            best_sim = sim
            best = s
    if best and best_sim >= threshold:
        return AIExposureScore(
            title=best["title"],
            slug=best["slug"],
            exposure=best["exposure"],
            rationale=best["rationale"],
            matched_onet_title=title,
            match_similarity=round(best_sim, 3),
        )
    return None


def save_to_db(db_path: Path) -> int:
    """Persist all AI exposure scores to the SQLite jobs DB."""
    raw = _load_scores()
    con = sqlite3.connect(str(db_path))
    con.execute("""
        CREATE TABLE IF NOT EXISTS ai_exposure (
            slug        TEXT PRIMARY KEY,
            title       TEXT NOT NULL,
            exposure    INTEGER NOT NULL,
            rationale   TEXT
        )
    """)
    n = 0
    for r in raw:
        con.execute(
            "INSERT OR REPLACE INTO ai_exposure (slug, title, exposure, rationale) VALUES (?,?,?,?)",
            (r["slug"], r["title"], r["exposure"], r["rationale"]),
        )
        n += 1
    con.commit()
    con.close()
    return n


def compare_with_automation(
    onet_title: str,
    onet_automation_score: float,
) -> dict | None:
    """
    Compare O*NET automation risk (0-1) with karpathy AI exposure (0-10).
    Returns a dict with both signals + interpretation, or None if no match.
    """
    hit = lookup(onet_title)
    if not hit:
        return None
    exposure_norm = hit.exposure / 10.0
    delta = exposure_norm - onet_automation_score
    if abs(delta) < 0.1:
        interpretation = "signals agree"
    elif delta > 0.1:
        interpretation = "AI more optimistic about disruption than task analysis"
    else:
        interpretation = "task analysis sees more automation risk than AI benchmark"
    return {
        "bls_title": hit.title,
        "onet_title": onet_title,
        "match_similarity": hit.match_similarity,
        "karpathy_exposure": hit.exposure,
        "karpathy_exposure_norm": round(exposure_norm, 3),
        "onet_automation_risk": round(onet_automation_score, 3),
        "delta": round(delta, 3),
        "interpretation": interpretation,
        "rationale": hit.rationale,
    }
