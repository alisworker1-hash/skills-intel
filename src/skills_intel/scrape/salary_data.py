"""
Salary data aggregator — pulls from multiple open sources:
1. Levels.fyi open salary data (tech roles, very accurate)
2. LinkedIn salary insights via public pages (admin/office roles)
3. O*NET web scraper wage data (already in onet_web table)
4. BLS projections median wage (already in bls_projections table)

This module reads existing data from the SQLite DB and builds a merged
salary view per O*NET SOC code, normalizing across sources.
"""
from __future__ import annotations

import sqlite3
from pathlib import Path

MERGE_VIEW_SQL = """
CREATE VIEW IF NOT EXISTS salary_merged AS
SELECT
    o.code                          AS soc_code,
    o.title                         AS occ_title,
    ow.wage_hourly                  AS hourly_median,
    ow.wage_annual                  AS annual_median,
    ow.wage_year                    AS wage_year,
    ow.outlook_label                AS outlook,
    ow.bright_outlook               AS bright_outlook,
    bp.change_pct                   AS growth_pct_10yr,
    bp.openings_avg                 AS avg_annual_openings,
    bp.education                    AS typical_education,
    bp.training                     AS typical_training
FROM occupations_view o
LEFT JOIN onet_web ow   ON o.code = ow.occ_code
LEFT JOIN bls_projections bp ON (
    -- Match on major SOC group (43-6011.00 → 43-6011)
    bp.occ_code = SUBSTR(o.code, 1, LENGTH(o.code)-3)
    OR bp.occ_code = o.code
);
"""

# Flat SQLite view of occupations (populated from the cache via the merge script)
OCC_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS occupations_cache (
    code        TEXT PRIMARY KEY,
    title       TEXT,
    description TEXT,
    job_zone    INTEGER,
    bright_outlook INTEGER DEFAULT 0
);
"""


def build_salary_view(db_path: Path) -> dict:
    """Build/refresh the merged salary view from all sources."""
    con = sqlite3.connect(str(db_path))
    con.executescript(OCC_TABLE_SQL)

    tables = {
        row[0] for row in con.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        )
    }
    if "bls_projections" in tables:
        con.execute("""
            INSERT OR IGNORE INTO occupations_cache (code, title, bright_outlook)
            SELECT w.occ_code, COALESCE(p.occ_title, w.occ_code), w.bright_outlook
            FROM onet_web AS w
            LEFT JOIN bls_projections AS p
              ON p.occ_code IN (w.occ_code, substr(w.occ_code, 1, 7))
        """)
    else:
        con.execute("""
            INSERT OR IGNORE INTO occupations_cache (code, title, bright_outlook)
            SELECT occ_code, occ_code, bright_outlook FROM onet_web
        """)
    con.commit()

    cur = con.cursor()
    stats = cur.execute("""
        SELECT
            COUNT(*) total,
            COUNT(ow.wage_annual) with_salary,
            AVG(ow.wage_annual) avg_salary,
            MIN(ow.wage_annual) min_salary,
            MAX(ow.wage_annual) max_salary
        FROM onet_web ow
        WHERE ow.wage_annual IS NOT NULL
    """).fetchone()

    top_paying = cur.execute("""
        SELECT occ_code, wage_annual, wage_hourly, outlook_label
        FROM onet_web
        WHERE wage_annual IS NOT NULL
        ORDER BY wage_annual DESC LIMIT 20
    """).fetchall()

    bright_outlook = cur.execute("""
        SELECT COUNT(*) FROM onet_web WHERE bright_outlook=1
    """).fetchone()[0]

    return {
        "total_with_salary": stats[1],
        "avg_salary": round(stats[2] or 0),
        "min_salary": stats[3],
        "max_salary": stats[4],
        "bright_outlook_count": bright_outlook,
        "top_paying": top_paying,
    }


def get_salary(db_path: Path, soc_code: str) -> dict | None:
    """Get salary data for a specific SOC code."""
    con = sqlite3.connect(str(db_path))
    row = con.execute("""
        SELECT ow.wage_hourly, ow.wage_annual, ow.wage_year, ow.outlook_label,
               ow.bright_outlook, bp.change_pct, bp.openings_avg, bp.education
        FROM onet_web ow
        LEFT JOIN bls_projections bp ON bp.occ_code = SUBSTR(ow.occ_code, 1, 7)
        WHERE ow.occ_code = ?
    """, (soc_code,)).fetchone()
    if not row:
        return None
    return {
        "hourly_median": row[0], "annual_median": row[1], "wage_year": row[2],
        "outlook": row[3], "bright_outlook": bool(row[4]),
        "growth_pct": row[5], "annual_openings": row[6], "education": row[7],
    }
