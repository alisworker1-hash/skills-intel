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
import re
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


# \b boundaries so a token like "2023-2033" can't be misread as a "23-2033" code
_SOC_RE = re.compile(r"\b\d{2}-\d{4}\b")


def _map_columns(headers: list[str]) -> dict[str, int | None]:
    """Map each field to a column index by header text — collision-proof.

    BLS headers are full of shared words ("2023 National Employment Matrix
    title", "Median annual wage, 2023", "Occupational openings...") so naive
    substring matching mis-maps columns. This claims each column once, assigns
    the most specific fields first, and supports require-ALL + exclude terms.
    """
    H = [str(h).strip().upper() for h in headers]
    used: set[int] = set()

    def col(*groups: object, exclude: tuple[str, ...] = ()) -> int | None:
        for group in groups:
            terms = (group,) if isinstance(group, str) else tuple(group)  # type: ignore[arg-type]
            for i, h in enumerate(H):
                if i in used:
                    continue
                if all(t in h for t in terms) and not any(x in h for x in exclude):
                    used.add(i)
                    return i
        return None

    # Order matters: claim title/code (they contain "EMPLOYMENT"/"2023") before
    # the employment columns try to match those same words.
    idx: dict[str, int | None] = {}
    idx["title"] = col("TITLE", exclude=("CODE",))
    idx["emp_2023"] = col("2023", exclude=("MATRIX", "WAGE", "CHANGE", "OPENINGS", "SELF", "TITLE", "CODE"))
    idx["emp_2033"] = col("2033", "PROJECTED", exclude=("MATRIX", "CHANGE"))
    idx["change_num"] = col(("CHANGE", "NUMERIC"), ("CHANGE", "NUMBER"), ("CHANGE", "NUM"))
    idx["change_pct"] = col(("CHANGE", "PERCENT"), "PERCENT", exclude=("SELF",))
    idx["openings"] = col("OPENINGS")
    idx["wage"] = col("WAGE", "MEDIAN")
    idx["education"] = col("EDUCATION")
    idx["experience"] = col("EXPERIENCE")
    idx["training"] = col("TRAINING")
    return idx


def _extract_code(cells: list[str]) -> str | None:
    """Find an SOC code anywhere in a row (re.search, so it works when the code
    is merged into the title cell, e.g. 'Accountants and auditors 13-2011')."""
    for c in cells:
        m = _SOC_RE.search(str(c))
        if m:
            return m.group(0)
    return None


def _build_record(cells: list[str], idx: dict[str, int | None]) -> dict | None:
    code = _extract_code(cells)
    if not code:
        return None

    def get(key: str) -> str | None:
        i = idx.get(key)
        return cells[i] if i is not None and i < len(cells) else None

    def integer(key: str) -> int | None:
        value = _num(get(key))
        return int(value) if value is not None else None

    title = (get("title") or "").strip()
    title = _SOC_RE.sub("", title).strip()       # drop merged code from the title
    return {
        "occ_code": code,
        "occ_title": title,
        "emp_2023": integer("emp_2023"),
        "emp_2033": integer("emp_2033"),
        "change_num": integer("change_num"),
        "change_pct": _num(get("change_pct")),
        "openings_avg": integer("openings"),
        "median_wage": integer("wage"),
        "education": (get("education") or "").strip(),
        "work_experience": (get("experience") or "").strip(),
        "training": (get("training") or "").strip(),
    }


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

        if force and len(records) < 100:
            return {"new": 0, "existing": existing}

        if force:
            self._con.execute("DELETE FROM bls_projections")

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

        # Find header row (has a year or "Employment" in it)
        header_idx = 0
        for i, row in enumerate(rows[:10]):
            joined = " ".join(str(c) for c in row if c)
            if "2023" in joined or "Employment" in joined:
                header_idx = i
                break
        idx = _map_columns([str(c) if c is not None else "" for c in rows[header_idx]])

        records = []
        for row in rows[header_idx + 1:]:
            cells = [str(c).strip() if c is not None else "" for c in row]
            rec = _build_record(cells, idx)
            if rec:
                records.append(rec)
        return records

    def _scrape_html(self) -> list[dict]:
        """Fallback: scrape the BLS projections HTML table.

        Header-DRIVEN via the shared _map_columns/_build_record helpers, not
        positional: the previous version hardcoded cols[2]=2023, cols[3]=2033,
        which silently misaligned every field (the cause of the scrambled
        bls_projections data).
        """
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
        if len(rows) < 2:
            return []

        header_cells = [c.get_text(" ", strip=True) for c in rows[0].find_all(["th", "td"])]
        idx = _map_columns(header_cells)

        records = []
        for row in rows[1:]:
            cols = [td.get_text(" ", strip=True) for td in row.find_all(["td", "th"])]
            if len(cols) < 4:
                continue
            rec = _build_record(cols, idx)
            if rec:
                records.append(rec)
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
