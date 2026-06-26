"""
BLS Employment Projections scraper (10-year outlook).
Downloads from BLS Employment Projections program:
  https://www.bls.gov/emp/tables/emp-by-detailed-occupation.htm

The flat data file at https://www.bls.gov/emp/ind-occ-matrix/occupation_xls.xlsx
has: SOC code, occupation, 2023 employment, 2033 projected employment,
change (number + percent), median annual wage.
"""
from __future__ import annotations

import io
import sqlite3
from pathlib import Path

import requests
from rich.console import Console

console = Console()

PROJ_URL = "https://www.bls.gov/emp/ind-occ-matrix/occupation_xls.xlsx"
FALLBACK_CSV = "https://www.bls.gov/emp/tables/occupation-xls.csv"

_SESSION = requests.Session()
_SESSION.headers.update({"User-Agent": "SkillsIntelBot/1.0"})

DB_SCHEMA = """
CREATE TABLE IF NOT EXISTS bls_projections (
    occ_code        TEXT PRIMARY KEY,
    occ_title       TEXT,
    emp_2023        INTEGER,
    emp_2033        INTEGER,
    change_num      INTEGER,
    change_pct      REAL,
    openings_avg    INTEGER,
    median_wage     INTEGER,
    education       TEXT,
    work_experience TEXT,
    training        TEXT,
    scraped_at      TEXT DEFAULT (datetime('now'))
);
"""


def _num(v: str | None) -> float | None:
    if not v:
        return None
    v = str(v).strip().replace(",", "").replace("%", "")
    try:
        return float(v)
    except ValueError:
        return None


class ProjectionsScraper:
    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        db_path.parent.mkdir(parents=True, exist_ok=True)
        self._con = sqlite3.connect(str(db_path))
        self._con.executescript(DB_SCHEMA)
        self._con.commit()

    def run(self, force: bool = False) -> dict:
        existing = self._con.execute("SELECT COUNT(*) FROM bls_projections").fetchone()[0]
        if existing > 100 and not force:
            return {"new": 0, "existing": existing}

        console.print("Downloading BLS Employment Projections...")
        records = []

        # Try Excel first
        try:
            r = _SESSION.get(PROJ_URL, timeout=60)
            r.raise_for_status()
            records = self._parse_xlsx(r.content)
        except Exception as e:
            console.print(f"[yellow]xlsx failed ({e}), trying alternate source[/]")
            records = self._scrape_html()

        saved = 0
        for rec in records:
            try:
                self._con.execute("""
                    INSERT OR REPLACE INTO bls_projections
                    (occ_code, occ_title, emp_2023, emp_2033, change_num, change_pct,
                     openings_avg, median_wage, education, work_experience, training)
                    VALUES (?,?,?,?,?,?,?,?,?,?,?)
                """, (rec["occ_code"], rec["occ_title"], rec["emp_2023"], rec["emp_2033"],
                      rec["change_num"], rec["change_pct"], rec["openings_avg"],
                      rec["median_wage"], rec["education"], rec["work_experience"], rec["training"]))
                saved += 1
            except sqlite3.Error:
                pass
        self._con.commit()
        return {"new": saved}

    def _parse_xlsx(self, data: bytes) -> list[dict]:
        try:
            import openpyxl
        except ImportError:
            return []
        wb = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        ws = wb.active
        rows = list(ws.iter_rows(values_only=True))
        if not rows:
            return []

        # Find header row (has "2023" or "Occupation" in it)
        header_idx = 0
        for i, row in enumerate(rows[:10]):
            joined = " ".join(str(c) for c in row if c)
            if "2023" in joined or "Employment" in joined:
                header_idx = i
                break
        headers = [str(c).strip().upper() if c else "" for c in rows[header_idx]]

        def get(row: tuple, *names: str) -> str | None:
            for name in names:
                for h in headers:
                    if name in h:
                        idx = headers.index(h)
                        try:
                            val = row[idx]
                            return str(val).strip() if val is not None else None
                        except IndexError:
                            pass
            return None

        records = []
        for row in rows[header_idx + 1:]:
            code = get(row, "SOC CODE", "OCC CODE", "CODE")
            if not code or "-" not in str(code):
                continue
            records.append({
                "occ_code": str(code).strip(),
                "occ_title": get(row, "OCCUPATION", "TITLE") or "",
                "emp_2023": int(_num(get(row, "2023")) or 0) or None,
                "emp_2033": int(_num(get(row, "2033")) or 0) or None,
                "change_num": int(_num(get(row, "CHANGE", "NUMBER")) or 0) or None,
                "change_pct": _num(get(row, "PERCENT")),
                "openings_avg": int(_num(get(row, "OPENINGS")) or 0) or None,
                "median_wage": int(_num(get(row, "MEDIAN", "WAGE")) or 0) or None,
                "education": get(row, "EDUCATION") or "",
                "work_experience": get(row, "WORK EXPERIENCE", "EXPERIENCE") or "",
                "training": get(row, "TRAINING") or "",
            })
        return records

    def _scrape_html(self) -> list[dict]:
        """Fallback: scrape the BLS projections HTML table."""
        import re
        try:
            from bs4 import BeautifulSoup
        except ImportError:
            return []
        url = "https://www.bls.gov/emp/tables/emp-by-detailed-occupation.htm"
        r = _SESSION.get(url, timeout=30)
        r.raise_for_status()
        soup = BeautifulSoup(r.text, "html.parser")
        table = soup.find("table")
        if not table:
            return []
        rows = table.find_all("tr")
        records = []
        for row in rows[1:]:
            cols = [td.get_text(strip=True) for td in row.find_all(["td", "th"])]
            if len(cols) < 5:
                continue
            # SOC code typically in first or second column
            for cell in cols[:3]:
                if re.match(r"\d{2}-\d{4}", cell):
                    records.append({
                        "occ_code": cell,
                        "occ_title": cols[1] if cols[1] != cell else (cols[0] if cols[0] != cell else ""),
                        "emp_2023": int(_num(cols[2]) or 0) or None,
                        "emp_2033": int(_num(cols[3]) or 0) or None,
                        "change_num": int(_num(cols[4]) or 0) or None,
                        "change_pct": _num(cols[5]) if len(cols) > 5 else None,
                        "openings_avg": int(_num(cols[6]) or 0) if len(cols) > 6 else None,
                        "median_wage": int(_num(cols[7]) or 0) if len(cols) > 7 else None,
                        "education": cols[8] if len(cols) > 8 else "",
                        "work_experience": cols[9] if len(cols) > 9 else "",
                        "training": cols[10] if len(cols) > 10 else "",
                    })
                    break
        return records

    def stats(self) -> dict:
        cur = self._con.cursor()
        r = cur.execute("""
            SELECT COUNT(*), AVG(change_pct), MIN(change_pct), MAX(change_pct)
            FROM bls_projections
        """).fetchone()
        fastest = cur.execute("""
            SELECT occ_title, change_pct, openings_avg FROM bls_projections
            WHERE change_pct IS NOT NULL ORDER BY change_pct DESC LIMIT 10
        """).fetchall()
        declining = cur.execute("""
            SELECT occ_title, change_pct FROM bls_projections
            WHERE change_pct IS NOT NULL ORDER BY change_pct ASC LIMIT 5
        """).fetchall()
        return {
            "total": r[0], "avg_growth_pct": round(r[1] or 0, 1),
            "fastest_growing": fastest, "declining": declining,
        }
