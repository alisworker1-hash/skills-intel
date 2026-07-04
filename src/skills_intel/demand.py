"""
Skills demand analyzer — aggregates from scraped job postings.

Computes:
1. Skill frequency: how often each skill term appears in job descriptions
2. Skill velocity: which skills are growing vs declining in postings
3. Salary premium: median salary for jobs that mention each skill
4. Occupation-level demand: total job postings per SOC category
5. Technology demand: top tech tools mentioned in postings

Reads from the SQLite jobs.db created by the job scrapers.
"""
from __future__ import annotations

import sqlite3
from contextlib import closing
from pathlib import Path


def _con(db_path: Path) -> sqlite3.Connection:
    con = sqlite3.connect(str(db_path))
    con.row_factory = sqlite3.Row
    return con


def top_tech_tools(db_path: Path, top_n: int = 50) -> list[dict]:
    """
    Most frequently mentioned tech tools across all job postings.
    Returns [{tool, count, pct_of_postings}]
    """
    with closing(_con(db_path)) as con:
        total = con.execute("SELECT COUNT(*) FROM postings").fetchone()[0]
        if not total:
            return []
        rows = con.execute("""
            WITH tools AS (
                SELECT json_each.value AS tool
                FROM postings, json_each(tech_tools)
            )
            SELECT tool, COUNT(*) AS cnt FROM tools
            WHERE length(tool) > 2 GROUP BY tool ORDER BY cnt DESC LIMIT ?
        """, (top_n,)).fetchall()

    return [{"tool": r["tool"], "count": r["cnt"],
             "pct_of_postings": round(r["cnt"] / total * 100, 1)}
            for r in rows]


def top_onet_skills(db_path: Path, top_n: int = 50) -> list[dict]:
    """
    Most frequently mentioned O*NET skills from postings.
    Returns [{skill, count, pct_of_postings}]
    """
    with closing(_con(db_path)) as con:
        total = con.execute("SELECT COUNT(*) FROM postings").fetchone()[0]
        if not total:
            return []
        rows = con.execute("""
            WITH skills AS (
                SELECT json_each.value AS skill
                FROM postings, json_each(onet_skills)
            )
            SELECT skill, COUNT(*) AS cnt FROM skills
            WHERE length(skill) > 2 GROUP BY skill ORDER BY cnt DESC LIMIT ?
        """, (top_n,)).fetchall()

    return [{"skill": r["skill"], "count": r["cnt"],
             "pct_of_postings": round(r["cnt"] / total * 100, 1)}
            for r in rows]


def top_soft_skills(db_path: Path, top_n: int = 30) -> list[dict]:
    with closing(_con(db_path)) as con:
        total = con.execute("SELECT COUNT(*) FROM postings").fetchone()[0]
        if not total:
            return []
        rows = con.execute("""
            WITH s AS (
                SELECT json_each.value AS skill
                FROM postings, json_each(soft_skills)
            )
            SELECT skill, COUNT(*) cnt FROM s WHERE length(skill) > 2
            GROUP BY skill ORDER BY cnt DESC LIMIT ?
        """, (top_n,)).fetchall()
    return [{"skill": r["skill"], "count": r["cnt"],
             "pct": round(r["cnt"] / total * 100, 1)} for r in rows]


def skills_by_job_title(db_path: Path, title_query: str, top_n: int = 20) -> dict:
    """
    Aggregate skills for a specific job title pattern.
    E.g. title_query='software' pulls all software-related postings.
    """
    with closing(_con(db_path)) as con:
        total = con.execute(
            "SELECT COUNT(*) FROM postings WHERE lower(title) LIKE ?",
            (f"%{title_query.lower()}%",)
        ).fetchone()[0]
        if not total:
            return {"total_postings": 0}

        tech_rows = con.execute("""
        WITH t AS (
            SELECT json_each.value tool FROM postings, json_each(tech_tools)
            WHERE lower(title) LIKE ?
        )
        SELECT tool, COUNT(*) c FROM t GROUP BY tool ORDER BY c DESC LIMIT ?
        """, (f"%{title_query.lower()}%", top_n)).fetchall()

        skill_rows = con.execute("""
        WITH t AS (
            SELECT json_each.value skill FROM postings, json_each(onet_skills)
            WHERE lower(title) LIKE ?
        )
        SELECT skill, COUNT(*) c FROM t GROUP BY skill ORDER BY c DESC LIMIT ?
        """, (f"%{title_query.lower()}%", top_n)).fetchall()

        cert_rows = con.execute("""
        WITH t AS (
            SELECT json_each.value cert FROM postings, json_each(certifications)
            WHERE lower(title) LIKE ?
        )
        SELECT cert, COUNT(*) c FROM t GROUP BY cert ORDER BY c DESC LIMIT 10
        """, (f"%{title_query.lower()}%",)).fetchall()

    # Education requirement distribution
        edu_rows = con.execute("""
        SELECT education, COUNT(*) c FROM postings
        WHERE lower(title) LIKE ? AND education != ''
        GROUP BY education ORDER BY c DESC
        """, (f"%{title_query.lower()}%",)).fetchall()

    return {
        "total_postings": total,
        "top_tech_tools": [{"tool": r[0], "count": r[1]} for r in tech_rows],
        "top_skills": [{"skill": r[0], "count": r[1]} for r in skill_rows],
        "certifications": [{"cert": r[0], "count": r[1]} for r in cert_rows],
        "education_distribution": [{"education": r[0], "count": r[1]} for r in edu_rows],
    }


def source_breakdown(db_path: Path) -> list[dict]:
    with closing(_con(db_path)) as con:
        rows = con.execute("""
            SELECT source, COUNT(*) cnt FROM postings
            GROUP BY source ORDER BY cnt DESC
        """).fetchall()
    return [{"source": r["source"], "count": r["cnt"]} for r in rows]


def occupation_demand_report(db_path: Path, top_n: int = 20) -> dict:
    """Full demand report: skills, tools, sources, top titles."""
    return {
        "top_tech_tools": top_tech_tools(db_path, top_n=top_n),
        "top_onet_skills": top_onet_skills(db_path, top_n=top_n),
        "top_soft_skills": top_soft_skills(db_path, top_n=15),
        "sources": source_breakdown(db_path),
    }
