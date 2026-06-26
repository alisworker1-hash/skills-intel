"""
BLS Occupational Employment and Wage Statistics (OEWS) scraper.
Downloads the national flat-file ZIP from BLS, parses employment + wage data
for all SOC codes, and stores in SQLite.

National file: https://www.bls.gov/oes/special.requests/oesm24nat.zip
State file:    https://www.bls.gov/oes/special.requests/oesm24st.zip
"""
from __future__ import annotations

import io
import sqlite3
import zipfile
from pathlib import Path

import requests
from rich.console import Console
from rich.progress import BarColumn, Progress, SpinnerColumn, TextColumn

console = Console()

_YEAR = "24"
NATIONAL_URL = f"https://www.bls.gov/oes/special.requests/oesm{_YEAR}nat.zip"
STATE_URL = f"https://www.bls.gov/oes/special.requests/oesm{_YEAR}st.zip"

_SESSION = requests.Session()
_SESSION.headers.update({"User-Agent": "SkillsIntelBot/1.0"})

DB_SCHEMA = """
CREATE TABLE IF NOT EXISTS oews_wages (
    occ_code    TEXT,
    area_code   TEXT DEFAULT 'NATIONAL',
    area_title  TEXT DEFAULT 'National',
    occ_title   TEXT,
    tot_emp     INTEGER,
    emp_pct_rse REAL,
    h_mean      REAL,
    a_mean      INTEGER,
    mean_prse   REAL,
    h_pct10     REAL,
    h_pct25     REAL,
    h_median    REAL,
    h_pct75     REAL,
    h_pct90     REAL,
    a_pct10     INTEGER,
    a_pct25     INTEGER,
    a_median    INTEGER,
    a_pct75     INTEGER,
    a_pct90     INTEGER,
    PRIMARY KEY (occ_code, area_code)
);
CREATE INDEX IF NOT EXISTS idx_oews_code ON oews_wages(occ_code);
"""


def _num(val: str | None) -> float | None:
    if not val or val.strip() in ("", "#", "*", "**", "***"):
        return None
    try:
        return float(val.replace(",", "").strip())
    except ValueError:
        return None


def _int(val: str | None) -> int | None:
    r = _num(val)
    return int(r) if r is not None else None


def _parse_oews_file(data: bytes, area_code: str = "NATIONAL", area_title: str = "National") -> list[dict]:
    """Parse an OEWS flat TSV/CSV file from in-memory bytes."""
    text = data.decode("latin-1")
    lines = text.splitlines()
    if not lines:
        return []

    # Detect delimiter
    header = lines[0]
    delim = "\t" if "\t" in header else ","
    cols = [c.strip().strip('"').upper() for c in header.split(delim)]

    def get(row: list[str], *names: str) -> str | None:
        for name in names:
            try:
                idx = cols.index(name)
                return row[idx].strip().strip('"')
            except (ValueError, IndexError):
                pass
        return None

    records = []
    for line in lines[1:]:
        if not line.strip():
            continue
        parts = line.split(delim)
        occ_code = get(parts, "OCC_CODE", "OCC CODE")
        if not occ_code or not occ_code[2:3] == "-":
            continue
        records.append({
            "occ_code": occ_code,
            "area_code": area_code,
            "area_title": area_title,
            "occ_title": get(parts, "OCC_TITLE", "OCC TITLE") or "",
            "tot_emp": _int(get(parts, "TOT_EMP", "TOT EMP")),
            "emp_pct_rse": _num(get(parts, "EMP_PRSE", "EMP PRSE")),
            "h_mean": _num(get(parts, "H_MEAN", "HOURLY MEAN")),
            "a_mean": _int(get(parts, "A_MEAN", "ANNUAL MEAN")),
            "mean_prse": _num(get(parts, "MEAN_PRSE")),
            "h_pct10": _num(get(parts, "H_PCT10")),
            "h_pct25": _num(get(parts, "H_PCT25")),
            "h_median": _num(get(parts, "H_MEDIAN")),
            "h_pct75": _num(get(parts, "H_PCT75")),
            "h_pct90": _num(get(parts, "H_PCT90")),
            "a_pct10": _int(get(parts, "A_PCT10")),
            "a_pct25": _int(get(parts, "A_PCT25")),
            "a_median": _int(get(parts, "A_MEDIAN")),
            "a_pct75": _int(get(parts, "A_PCT75")),
            "a_pct90": _int(get(parts, "A_PCT90")),
        })
    return records


class OEWSScraper:
    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        db_path.parent.mkdir(parents=True, exist_ok=True)
        self._con = sqlite3.connect(str(db_path))
        self._con.executescript(DB_SCHEMA)
        self._con.commit()

    def _save_batch(self, records: list[dict]) -> int:
        saved = 0
        for r in records:
            try:
                self._con.execute("""
                    INSERT OR REPLACE INTO oews_wages
                    (occ_code,area_code,area_title,occ_title,tot_emp,emp_pct_rse,
                     h_mean,a_mean,mean_prse,h_pct10,h_pct25,h_median,h_pct75,h_pct90,
                     a_pct10,a_pct25,a_median,a_pct75,a_pct90)
                    VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                """, (r["occ_code"], r["area_code"], r["area_title"], r["occ_title"],
                      r["tot_emp"], r["emp_pct_rse"], r["h_mean"], r["a_mean"], r["mean_prse"],
                      r["h_pct10"], r["h_pct25"], r["h_median"], r["h_pct75"], r["h_pct90"],
                      r["a_pct10"], r["a_pct25"], r["a_median"], r["a_pct75"], r["a_pct90"]))
                saved += 1
            except sqlite3.Error:
                pass
        self._con.commit()
        return saved

    def _download_zip(self, url: str, label: str) -> list[tuple[str, bytes]]:
        """Download a BLS OEWS zip, return list of (filename, bytes) for .xlsx/.csv/.txt files."""
        console.print(f"Downloading {label}...")
        r = _SESSION.get(url, timeout=120, stream=True)
        r.raise_for_status()
        buf = io.BytesIO(r.content)
        files = []
        with zipfile.ZipFile(buf) as zf:
            for name in zf.namelist():
                if name.endswith((".xlsx", ".csv", ".txt")) and not name.startswith("__"):
                    files.append((name, zf.read(name)))
        return files

    def run_national(self) -> dict:
        existing = self._con.execute(
            "SELECT COUNT(*) FROM oews_wages WHERE area_code='NATIONAL'"
        ).fetchone()[0]
        if existing > 100:
            console.print(f"National OEWS already loaded ({existing} rows), skipping")
            return {"new": 0, "existing": existing}

        files = self._download_zip(NATIONAL_URL, "OEWS national")
        total = 0
        for name, data in files:
            if name.endswith(".xlsx"):
                total += self._parse_xlsx(data, "NATIONAL", "National")
            elif name.lower().endswith((".csv", ".txt")):
                records = _parse_oews_file(data)
                total += self._save_batch(records)
        return {"new": total}

    def _parse_xlsx(self, data: bytes, area_code: str, area_title: str) -> int:
        try:
            import openpyxl
        except ImportError:
            console.print("[yellow]openpyxl not installed — skipping xlsx parse. pip install openpyxl[/]")
            return 0
        wb = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        ws = wb.active
        rows = list(ws.iter_rows(values_only=True))
        if not rows:
            return 0
        headers = [str(c).upper().strip() if c else "" for c in rows[0]]

        def get(row: tuple, *names: str) -> str | None:
            for name in names:
                try:
                    idx = headers.index(name)
                    val = row[idx]
                    return str(val).strip() if val is not None else None
                except (ValueError, IndexError):
                    pass
            return None

        records = []
        for row in rows[1:]:
            occ_code = get(row, "OCC_CODE", "OCC CODE")
            if not occ_code or "-" not in occ_code:
                continue
            records.append({
                "occ_code": occ_code,
                "area_code": area_code,
                "area_title": area_title,
                "occ_title": get(row, "OCC_TITLE", "OCC TITLE") or "",
                "tot_emp": _int(get(row, "TOT_EMP", "TOT EMP")),
                "emp_pct_rse": _num(get(row, "EMP_PRSE")),
                "h_mean": _num(get(row, "H_MEAN")),
                "a_mean": _int(get(row, "A_MEAN")),
                "mean_prse": _num(get(row, "MEAN_PRSE")),
                "h_pct10": _num(get(row, "H_PCT10")),
                "h_pct25": _num(get(row, "H_PCT25")),
                "h_median": _num(get(row, "H_MEDIAN")),
                "h_pct75": _num(get(row, "H_PCT75")),
                "h_pct90": _num(get(row, "H_PCT90")),
                "a_pct10": _int(get(row, "A_PCT10")),
                "a_pct25": _int(get(row, "A_PCT25")),
                "a_median": _int(get(row, "A_MEDIAN")),
                "a_pct75": _int(get(row, "A_PCT75")),
                "a_pct90": _int(get(row, "A_PCT90")),
            })
        return self._save_batch(records)

    def stats(self) -> dict:
        cur = self._con.cursor()
        r = cur.execute("""
            SELECT COUNT(*), COUNT(a_median), MIN(a_median), AVG(a_median), MAX(a_median)
            FROM oews_wages WHERE area_code='NATIONAL'
        """).fetchone()
        top = cur.execute("""
            SELECT occ_title, a_median FROM oews_wages
            WHERE area_code='NATIONAL' AND a_median IS NOT NULL
            ORDER BY a_median DESC LIMIT 10
        """).fetchall()
        bottom = cur.execute("""
            SELECT occ_title, a_median FROM oews_wages
            WHERE area_code='NATIONAL' AND a_median IS NOT NULL
            ORDER BY a_median ASC LIMIT 5
        """).fetchall()
        return {
            "total_occupations": r[0], "with_wage": r[1],
            "min_median": r[2], "avg_median": round(r[3] or 0), "max_median": r[4],
            "top_paying": top, "lowest_paying": bottom,
        }

    def get_wages(self, occ_code: str) -> dict | None:
        row = self._con.execute("""
            SELECT occ_title, tot_emp, h_median, a_median, a_pct10, a_pct90
            FROM oews_wages WHERE occ_code=? AND area_code='NATIONAL'
        """, (occ_code,)).fetchone()
        if not row:
            return None
        return {"title": row[0], "employment": row[1], "hourly_median": row[2],
                "annual_median": row[3], "annual_p10": row[4], "annual_p90": row[5]}
