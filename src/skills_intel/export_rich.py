"""
Rich unified occupation profile exporter.
Merges O*NET data + scraped BLS wages + projections + O*NET web data
into one comprehensive JSON/YAML per occupation.
"""
from __future__ import annotations

import json
import re
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Any

from ._onet.models import Occupation
from .automation import score_occupation

TITLE_STOPWORDS = {"and", "the", "for", "with", "all", "other"}


def _fetchone(db_path: Path, sql: str, params: tuple[Any, ...]) -> tuple | None:
    """Run an optional-enrichment query, tolerating an uninitialized table."""
    try:
        with closing(sqlite3.connect(db_path)) as con:
            return con.execute(sql, params).fetchone()
    except sqlite3.OperationalError as exc:
        if "no such table" not in str(exc):
            raise
        return None


def _load_onet_web(db_path: Path, code: str) -> dict:
    if not db_path.exists():
        return {}
    row = _fetchone(db_path, """
        SELECT wage_hourly, wage_annual, wage_year, outlook_label, bright_outlook,
               personality, riasec, sample_job_titles
        FROM onet_web WHERE occ_code=?
    """, (code,))
    if not row:
        return {}
    return {
        "wage_hourly": row[0], "wage_annual": row[1], "wage_year": row[2],
        "outlook_label": row[3], "bright_outlook": bool(row[4]),
        "personality": row[5] or "", "riasec": row[6] or "",
        "sample_job_titles": [t for t in (row[7] or "").split("|") if t],
    }


def _load_projections(db_path: Path, code: str) -> dict:
    if not db_path.exists():
        return {}
    # Match on 5-digit group code (43-6011.00 → 43-6011)
    short = code[:7] if len(code) >= 7 else code
    row = _fetchone(db_path, """
        SELECT change_pct, openings_avg, education, training
        FROM bls_projections
        WHERE occ_code = ? OR occ_code = ?
        LIMIT 1
    """, (code, short))
    if not row:
        return {}
    return {
        "growth_pct_10yr": row[0], "avg_annual_openings": row[1],
        "typical_education": row[2] or "", "typical_training": row[3] or "",
    }


def _load_job_market(db_path: Path, title: str) -> dict:
    """Aggregate skill frequencies from scraped job postings for this occupation title."""
    if not db_path.exists():
        return {}
    keywords = [
        word for word in re.findall(r"[a-z0-9]+", title.lower())
        if len(word) >= 4 and word not in TITLE_STOPWORDS
    ][:3]
    if not keywords:
        return {}
    where = " AND ".join("lower(title) LIKE ?" for _ in keywords)
    params = tuple(f"%{word}%" for word in keywords)
    row = _fetchone(db_path, f"SELECT COUNT(*) FROM postings WHERE {where}", params)
    total = row[0] if row else 0
    if not total:
        return {}
    try:
        with closing(sqlite3.connect(db_path)) as con:
            top_tools = con.execute(f"""
        WITH t AS (
            SELECT json_each.value tool FROM postings, json_each(tech_tools)
            WHERE {where}
        )
        SELECT tool, COUNT(*) c FROM t GROUP BY tool ORDER BY c DESC LIMIT 10
            """, params).fetchall()
    except sqlite3.OperationalError as exc:
        if "no such table" not in str(exc):
            raise
        return {}
    return {
        "job_postings_matched": total,
        "top_tools_in_postings": [{"tool": t, "count": c} for t, c in top_tools],
    }


def build_rich_profile(occ: Occupation, db_path: Path) -> dict:
    """Build a complete occupation profile merging all data sources."""
    base = occ.to_dict()
    web = _load_onet_web(db_path, occ.code)
    proj = _load_projections(db_path, occ.code)
    market = _load_job_market(db_path, occ.title)
    auto = score_occupation(occ)

    return {
        **base,
        "automation_risk_score": auto.score,
        "automation_risk_level": auto.risk_level,
        "automation_explanation": auto.explanation,
        # Salary & market data
        "wage_hourly_median": web.get("wage_hourly"),
        "wage_annual_median": web.get("wage_annual"),
        "wage_data_year": web.get("wage_year"),
        "outlook_label": web.get("outlook_label") or "",
        "bright_outlook": web.get("bright_outlook", occ.bright_outlook),
        # Personality & RIASEC
        "personality_description": web.get("personality", ""),
        "riasec_codes": web.get("riasec", ""),
        "sample_job_titles": web.get("sample_job_titles", [t.title for t in occ.alternate_titles[:5]]),
        # Growth projections
        "growth_pct_10yr": proj.get("growth_pct_10yr"),
        "avg_annual_openings": proj.get("avg_annual_openings"),
        "typical_education": proj.get("typical_education", ""),
        "typical_training": proj.get("typical_training", ""),
        # Live job market signals
        **market,
    }


class RichExporter:
    """Export occupation profiles enriched with all data sources."""

    def __init__(self, occupations: list[Occupation], db_path: Path) -> None:
        self.occupations = occupations
        self.db_path = db_path

    def to_json(self, path: Path) -> None:
        profiles = [build_rich_profile(occ, self.db_path) for occ in self.occupations]
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", encoding="utf-8") as fh:
            json.dump(profiles, fh, indent=2, ensure_ascii=False, default=str)

    def to_hermes(self, out_dir: Path) -> int:
        """Write one YAML file per occupation for Hermes agent consumption."""
        out_dir.mkdir(parents=True, exist_ok=True)
        count = 0
        for occ in self.occupations:
            p = build_rich_profile(occ, self.db_path)
            slug = occ.code.replace(".", "-").replace(" ", "_")
            path = out_dir / f"{slug}.yaml"

            def _scalar(value: Any) -> str:
                return json.dumps(value, ensure_ascii=False)

            lines = [
                f"soc_code: {_scalar(p['code'])}",
                f"title: {_scalar(p['title'])}",
                f"description: {_scalar(p['description'][:300])}",
                f"job_zone: {p['job_zone']}",
                f"bright_outlook: {str(p['bright_outlook']).lower()}",
                f"wage_annual_median: {_scalar(p.get('wage_annual_median'))}",
                f"wage_hourly_median: {_scalar(p.get('wage_hourly_median'))}",
                f"wage_data_year: {_scalar(p.get('wage_data_year', ''))}",
                f"outlook: {_scalar(p.get('outlook_label', ''))}",
                f"growth_pct_10yr: {_scalar(p.get('growth_pct_10yr'))}",
                f"avg_annual_openings: {_scalar(p.get('avg_annual_openings'))}",
                f"typical_education: {_scalar(p.get('typical_education', ''))}",
                f"riasec: {_scalar(p.get('riasec_codes', ''))}",
                "top_skills:",
            ]
            for s in p.get("skills", [])[:10]:
                lines.append(f"  - name: {_scalar(s['name'])}  # importance: {s['importance']:.1f}")
            lines.append("knowledge:")
            for k in p.get("knowledge", [])[:5]:
                lines.append(f"  - {_scalar(k['name'])}")
            lines.append("tools_used:")
            for t in p.get("tools_used", [])[:8]:
                lines.append(f"  - {_scalar(t)}")
            lines.append("alternate_titles:")
            for t in p.get("sample_job_titles", p.get("alternate_titles", []))[:5]:
                lines.append(f"  - {_scalar(t)}")
            lines.append("related_soc_codes:")
            for r in p.get("related_soc_codes", [])[:5]:
                lines.append(f"  - {_scalar(r)}")
            if p.get("job_postings_matched"):
                lines.append(f"job_postings_in_db: {p['job_postings_matched']}")
                lines.append("top_tools_in_postings:")
                for item in p.get("top_tools_in_postings", [])[:5]:
                    lines.append(f"  - tool: {_scalar(item['tool'])}  # count: {item['count']}")

            path.write_text("\n".join(lines) + "\n", encoding="utf-8")
            count += 1
        return count
