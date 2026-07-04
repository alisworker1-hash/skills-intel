"""
SMB Automation Intelligence — powered by skills-intel data.

Cross-references O*NET occupation data + job market demand + automation risk
to identify the highest-ROI automation opportunities for small businesses.

Use cases:
1. Which admin/office tasks are most automatable with AI tools?
2. Which occupations have the most job postings in SMB-relevant categories?
3. What are the most common tool/software stacks that SMBs use?
4. Which occupations are growing fast but hard to hire (automation opportunity)?

Target: Ali's SMB automation consulting business — identifies WHERE to build automations.
"""
from __future__ import annotations

import sqlite3
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path

from ._onet.models import Occupation
from .automation import score_occupation


# SOC major group codes for SMB-relevant occupations
SMB_SOC_GROUPS = {
    "11": "Management",
    "13": "Business & Financial",
    "15": "Computer & Math",
    "23": "Legal",
    "27": "Arts, Design, Media",
    "41": "Sales",
    "43": "Office & Administrative Support",
}

# SMB-relevant automation categories by technology
SMB_AUTOMATION_TAGS = {
    "document_processing": ["documentation", "recording", "transcribing", "filing", "forms"],
    "scheduling": ["scheduling", "calendaring", "appointments", "booking"],
    "data_entry": ["data entry", "entering", "typing", "input"],
    "customer_comms": ["customer service", "email", "phone", "chat", "support"],
    "reporting": ["reporting", "analytics", "metrics", "dashboards", "monitoring"],
    "invoicing": ["billing", "invoicing", "accounts receivable", "payroll"],
    "hr_admin": ["onboarding", "recruiting", "hr admin", "benefits", "compliance"],
}


@dataclass
class SMBAutomationOpportunity:
    soc_code: str
    title: str
    automation_risk: float
    automation_level: str
    wage_annual: float | None
    job_market_demand: int          # job postings matching this occupation
    top_tools: list[str]            # tools employers mention
    automation_tags: list[str]      # which SMB automation categories apply
    growth_pct: float | None
    bright_outlook: bool
    opportunity_score: float        # composite 0-10 score
    reasoning: str


def _load_job_market(db_path: Path) -> dict:
    """Load aggregated job market data from postings DB."""
    if not db_path.exists():
        return {}
    with closing(sqlite3.connect(db_path)) as con:
        con.row_factory = sqlite3.Row
        try:
            postings = con.execute(
                "SELECT title, tech_tools, onet_skills FROM postings"
            ).fetchall()
        except sqlite3.OperationalError as exc:
            if "no such table" not in str(exc):
                raise
            return {}
    # Build title → count + tools map
    title_data: dict[str, dict] = {}
    for p in postings:
        title = (p["title"] or "").lower()
        for word in title.split():
            if len(word) >= 5:
                if word not in title_data:
                    title_data[word] = {"count": 0, "tools": {}}
                title_data[word]["count"] += 1

    return title_data


def _get_job_market_demand(db_path: Path, title: str) -> tuple[int, list[str]]:
    """Count postings and top tools for an occupation title."""
    if not db_path.exists():
        return 0, []
    # Match on key words from the occupation title
    keywords = [w.lower() for w in title.split() if len(w) >= 5][:3]
    if not keywords:
        return 0, []

    clauses = " AND ".join("lower(title) LIKE ?" for kw in keywords)
    params = [f"%{kw}%" for kw in keywords]

    with closing(sqlite3.connect(db_path)) as con:
        tables = {
            row[0] for row in con.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )
        }
        if "postings" not in tables:
            return 0, []

        total = con.execute(
            f"SELECT COUNT(*) FROM postings WHERE {clauses}", params
        ).fetchone()[0]

        if total == 0:
            # Fall back to first keyword only
            total = con.execute(
                "SELECT COUNT(*) FROM postings WHERE lower(title) LIKE ?",
                (f"%{keywords[0]}%",)
            ).fetchone()[0]
            params = [f"%{keywords[0]}%"]
            clauses = "lower(title) LIKE ?"

        tools = con.execute(f"""
            WITH t AS (
                SELECT json_each.value tool FROM postings, json_each(tech_tools)
                WHERE {clauses}
            )
            SELECT tool, COUNT(*) c FROM t GROUP BY tool ORDER BY c DESC LIMIT 5
        """, params).fetchall()

    return total, [r[0] for r in tools]


def _smb_tags(occ: Occupation) -> list[str]:
    """Identify which SMB automation categories this occupation falls into."""
    combined = (
        " ".join(t.description for t in occ.tasks[:10]).lower() + " " +
        " ".join(wa.name for wa in occ.work_activities).lower() + " " +
        occ.title.lower()
    )
    tags = []
    for tag, keywords in SMB_AUTOMATION_TAGS.items():
        if any(kw in combined for kw in keywords):
            tags.append(tag)
    return tags


def _opportunity_score(
    auto_risk: float,
    wage: float | None,
    demand: int,
    growth: float | None,
    n_tags: int,
    bright_outlook: bool,
) -> float:
    """
    Composite opportunity score (0-10) for SMB automation.
    High score = high priority automation target.

    Factors:
    - High automation risk = good (we can automate it)
    - Medium-low wage = more cost-efficient automation ROI
    - High job market demand = many businesses need this
    - High growth = future-proof opportunity
    - Multiple SMB tags = broader applicability
    """
    score = 0.0

    # Automation risk (0-10 range → 0-3 points)
    score += auto_risk * 3.0

    # Wage efficiency: sweet spot is $35k-$65k (most automatable office work)
    if wage:
        if 30000 <= wage <= 70000:
            score += 2.5
        elif 70001 <= wage <= 100000:
            score += 1.5
        else:
            score += 0.5

    # Job market demand (0-2 points)
    if demand >= 50:
        score += 2.0
    elif demand >= 20:
        score += 1.5
    elif demand >= 5:
        score += 1.0

    # SMB automation coverage breadth (0-1.5 points)
    score += min(1.5, n_tags * 0.5)

    # Growth trajectory (0-1 point)
    if growth and growth > 5:
        score += 1.0
    elif growth and growth > 0:
        score += 0.5

    # Bright outlook bonus
    if bright_outlook:
        score += 0.5

    return round(min(10.0, score), 2)


def find_smb_opportunities(
    occupations: list[Occupation],
    db_path: Path,
    top_n: int = 30,
    min_automation_risk: float = 0.35,
    soc_groups: list[str] | None = None,
) -> list[SMBAutomationOpportunity]:
    """
    Find the highest-ROI SMB automation opportunities.
    Returns occupations ranked by opportunity_score.
    """
    # Load projection and wage data from DB
    proj_data: dict[str, dict] = {}
    wage_data: dict[str, dict] = {}
    if db_path.exists():
        with closing(sqlite3.connect(db_path)) as con:
            tables = {
                row[0] for row in con.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                )
            }
            if "bls_projections" in tables:
                for row in con.execute(
                    "SELECT occ_code, change_pct, openings_avg FROM bls_projections"
                ):
                    proj_data[row[0]] = {"change_pct": row[1], "openings": row[2]}
            if "onet_web" in tables:
                for row in con.execute(
                    "SELECT occ_code, wage_annual, bright_outlook FROM onet_web "
                    "WHERE wage_annual IS NOT NULL"
                ):
                    wage_data[row[0]] = {
                        "wage_annual": row[1], "bright_outlook": bool(row[2])
                    }

    groups = set(soc_groups) if soc_groups else set(SMB_SOC_GROUPS.keys())
    candidates = [o for o in occupations
                  if o.soc_major_group in groups and o.work_activities]

    opportunities = []
    for occ in candidates:
        auto = score_occupation(occ)
        if auto.score < min_automation_risk:
            continue

        w = wage_data.get(occ.code, {})
        p = proj_data.get(occ.code[:7], {})  # match on 7-char group code
        demand, top_tools = _get_job_market_demand(db_path, occ.title)
        tags = _smb_tags(occ)

        wage = w.get("wage_annual")
        growth = p.get("change_pct")
        bright = w.get("bright_outlook", occ.bright_outlook)

        score = _opportunity_score(auto.score, wage, demand, growth, len(tags), bright)

        reasoning = (
            f"Auto risk {auto.score:.0%} ({auto.risk_level}). "
            f"Wage: ${wage:,.0f}/yr. " if wage else ""
        ) + (
            f"{demand} matching job posts. " if demand else ""
        ) + (
            f"Covers: {', '.join(tags[:3])}. " if tags else ""
        ) + (
            f"10yr growth: {growth:.1f}%." if growth is not None else ""
        )

        opportunities.append(SMBAutomationOpportunity(
            soc_code=occ.code,
            title=occ.title,
            automation_risk=auto.score,
            automation_level=auto.risk_level,
            wage_annual=wage,
            job_market_demand=demand,
            top_tools=top_tools,
            automation_tags=tags,
            growth_pct=growth,
            bright_outlook=bool(bright),
            opportunity_score=score,
            reasoning=reasoning,
        ))

    opportunities.sort(key=lambda o: o.opportunity_score, reverse=True)
    return opportunities[:top_n]
