"""
AI Exposure scores — karpathy/jobs benchmark.

342 BLS OOH occupations scored 0-10 for AI exposure by Gemini Flash (March 2026).
0 = minimal AI impact, 10 = fully transformable by AI.

Cross-references with our O*NET automation risk scores for a dual-signal view.

Source: github.com/karpathy/jobs
"""
from __future__ import annotations

import json
import re
import sqlite3
from dataclasses import dataclass
from difflib import SequenceMatcher
from pathlib import Path

_DATA_FILE = Path(__file__).parent.parent.parent / "data" / "karpathy_ai_exposure.json"
_FALLBACK = Path.home() / "skills-intel" / "data" / "karpathy_ai_exposure.json"

# Filler words that carry no occupational meaning — ignored when comparing titles.
_STOP = {
    "and", "or", "the", "of", "all", "other", "including",
    "occupations", "workers", "specialists", "representatives",
}


def _load_scores() -> list[dict]:
    """Load + validate the karpathy AI-exposure records. Skips malformed rows
    rather than letting a bad record crash the import or corrupt the DB."""
    for p in (_DATA_FILE, _FALLBACK):
        if p.exists():
            raw = json.loads(p.read_text())
            clean = []
            for r in raw:
                try:
                    exp = int(r["exposure"])
                except (KeyError, TypeError, ValueError):
                    continue
                if not (0 <= exp <= 10):
                    continue
                if not r.get("title") or not r.get("slug"):
                    continue
                clean.append({
                    "slug": r["slug"],
                    "title": r["title"],
                    "exposure": exp,
                    "rationale": r.get("rationale", ""),
                })
            return clean
    raise FileNotFoundError("karpathy_ai_exposure.json not found. Run: skills-intel fetch-ai-exposure")


def _normalize(s: str) -> str:
    s = re.sub(r"[^a-z0-9 ]", " ", s.lower())
    return re.sub(r"\s+", " ", s).strip()


def _tokens(s: str) -> set[str]:
    return {w for w in _normalize(s).split() if w not in _STOP and len(w) > 2}


def _title_sim(a: str, b: str) -> float:
    """Title similarity that REQUIRES shared content words — not just letter overlap.

    The old version used a raw SequenceMatcher ratio, which let unrelated short
    titles match (Dancers->Drafters, Barbers->Bakers). This gates on word overlap
    first: zero shared meaningful words => 0.0 (reject), so cross-occupation false
    positives are impossible.
    """
    na, nb = _normalize(a), _normalize(b)
    if na == nb:
        return 1.0
    ta, tb = _tokens(a), _tokens(b)
    if not ta or not tb:
        return 0.0
    inter = len(ta & tb)
    if inter == 0:
        return 0.0                                  # no shared content word -> not a match
    jaccard = inter / len(ta | tb)                  # penalizes loosely-related titles
    contain = inter / min(len(ta), len(tb))         # rewards a full sub-phrase (e.g. "Software developers")
    overlap = max(jaccard, 0.85 * contain)
    seq = SequenceMatcher(None, na, nb).ratio()
    return round(0.6 * overlap + 0.4 * seq, 3)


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


def lookup(title: str, threshold: float = 0.5) -> AIExposureScore | None:
    """Find the best-matching AI exposure score for an occupation title.

    Returns None (not a wrong guess) when nothing clears the bar. An exact
    normalized-title match short-circuits to confidence 1.0.
    """
    scores = _load_scores()
    target = _normalize(title)
    best, best_sim = None, 0.0
    for s in scores:
        if _normalize(s["title"]) == target:        # exact-match fast path
            best, best_sim = s, 1.0
            break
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
