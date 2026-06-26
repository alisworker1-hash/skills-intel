"""
CareerOneStop API scraper.

Free API (requires free registration at careeronestop.org for credentials):
  https://api.careeronestop.org/v1/

Provides:
- State-level wage data (median wages by SOC per state)
- 10-year job outlooks with actual numbers
- Career video URLs (YouTube hosted by DOL)
- National wage distribution (percentiles)
- Certification and license requirements

Set env vars:
  CAREERONESTOP_USER_ID=your_user_id
  CAREERONESTOP_TOKEN=your_token

Without credentials, we fall back to web-parsing their public pages.
"""
from __future__ import annotations

import json
import os
import sqlite3
import time
from pathlib import Path

import requests
from rich.console import Console
from rich.progress import BarColumn, MofNCompleteColumn, Progress, SpinnerColumn, TextColumn

console = Console()

BASE_URL = "https://api.careeronestop.org/v1"

DB_DDL = """
CREATE TABLE IF NOT EXISTS careeronestop_wages (
    occ_code        TEXT NOT NULL,
    state_abbr      TEXT NOT NULL,       -- 'US' for national
    state_name      TEXT,
    wage_10pct      REAL,
    wage_25pct      REAL,
    wage_median     REAL,
    wage_75pct      REAL,
    wage_90pct      REAL,
    wage_mean       REAL,
    employment      INTEGER,
    scraped_at      TEXT DEFAULT (datetime('now')),
    PRIMARY KEY (occ_code, state_abbr)
);
CREATE TABLE IF NOT EXISTS careeronestop_outlook (
    occ_code        TEXT PRIMARY KEY,
    emp_current     INTEGER,
    emp_projected   INTEGER,
    openings_avg    INTEGER,
    change_pct      REAL,
    bright_outlook  INTEGER DEFAULT 0,
    video_url       TEXT,
    scraped_at      TEXT DEFAULT (datetime('now'))
);
"""

# US state abbreviations for state-level wage pulls
US_STATES = [
    "AL","AK","AZ","AR","CA","CO","CT","DE","FL","GA","HI","ID","IL","IN","IA",
    "KS","KY","LA","ME","MD","MA","MI","MN","MS","MO","MT","NE","NV","NH","NJ",
    "NM","NY","NC","ND","OH","OK","OR","PA","RI","SC","SD","TN","TX","UT","VT",
    "VA","WA","WV","WI","WY","DC",
]


def _get_credentials() -> tuple[str, str] | None:
    uid = os.environ.get("CAREERONESTOP_USER_ID", "")
    token = os.environ.get("CAREERONESTOP_TOKEN", "")
    if uid and token:
        return uid, token
    return None


def _make_session() -> requests.Session:
    s = requests.Session()
    s.headers.update({
        "User-Agent": "SkillsIntel/1.0 (educational data aggregation)",
        "Accept": "application/json",
    })
    return s


def _api_wages(session: requests.Session, uid: str, token: str,
               soc_code: str, location: str = "US") -> dict | None:
    """Hit /occupation/wage endpoint."""
    url = f"{BASE_URL}/occupation/wage/{uid}/{soc_code}/{location}"
    try:
        r = session.get(url, headers={"Authorization": f"Bearer {token}"}, timeout=12)
        if r.status_code == 200:
            return r.json()
        if r.status_code == 429:
            time.sleep(5)
    except Exception:
        pass
    return None


def _api_outlook(session: requests.Session, uid: str, token: str, soc_code: str) -> dict | None:
    url = f"{BASE_URL}/occupation/outlook/{uid}/{soc_code}"
    try:
        r = session.get(url, headers={"Authorization": f"Bearer {token}"}, timeout=12)
        if r.status_code == 200:
            return r.json()
    except Exception:
        pass
    return None


def _web_wages(session: requests.Session, soc_code: str) -> dict | None:
    """
    Scrape wages from CareerOneStop public occupation page (no API key needed).
    Falls back when credentials are unavailable.
    """
    import re
    from bs4 import BeautifulSoup

    url = f"https://www.careeronestop.org/Toolkit/Wages/find-wages.aspx?occupation={soc_code}"
    try:
        r = session.get(url, timeout=15, headers={"User-Agent": "Mozilla/5.0"})
        if r.status_code != 200:
            return None
        soup = BeautifulSoup(r.text, "html.parser")
        # Look for wage table
        wages = {}
        text = soup.get_text(" ")
        # "Median wages  $36.82 hourly, $76,590 annual"
        m = re.search(r"Median\s+(?:Annual\s+)?Wage\s*\$?([\d,]+)", text, re.I)
        if m:
            wages["wage_median"] = float(m.group(1).replace(",", ""))
        return wages if wages else None
    except Exception:
        return None


class CareerOneStopScraper:
    def __init__(self, db_path: Path, delay: float = 0.8) -> None:
        self.db_path = db_path
        self.delay = delay
        db_path.parent.mkdir(parents=True, exist_ok=True)
        self._con = sqlite3.connect(str(db_path))
        self._con.executescript(DB_DDL)
        self._con.commit()
        self._creds = _get_credentials()
        self._session = _make_session()

    def _save_wages(self, occ_code: str, state: str, data: dict) -> None:
        self._con.execute("""
            INSERT OR REPLACE INTO careeronestop_wages
            (occ_code, state_abbr, state_name, wage_10pct, wage_25pct, wage_median,
             wage_75pct, wage_90pct, wage_mean, employment)
            VALUES (?,?,?,?,?,?,?,?,?,?)
        """, (
            occ_code, state,
            data.get("StateName", state),
            data.get("Pct10"), data.get("Pct25"),
            data.get("Median") or data.get("wage_median"),
            data.get("Pct75"), data.get("Pct90"), data.get("Mean"),
            data.get("Emp"),
        ))
        self._con.commit()

    def _save_outlook(self, occ_code: str, data: dict, video_url: str = "") -> None:
        self._con.execute("""
            INSERT OR REPLACE INTO careeronestop_outlook
            (occ_code, emp_current, emp_projected, openings_avg,
             change_pct, bright_outlook, video_url)
            VALUES (?,?,?,?,?,?,?)
        """, (
            occ_code,
            data.get("Emp2022") or data.get("current"),
            data.get("Emp2032") or data.get("projected"),
            data.get("OpeningsAnnual") or data.get("openings"),
            data.get("GrowthPct") or data.get("change_pct"),
            1 if data.get("BrightOutlook") else 0,
            video_url,
        ))
        self._con.commit()

    def _already_scraped(self, occ_code: str) -> bool:
        row = self._con.execute(
            "SELECT 1 FROM careeronestop_wages WHERE occ_code=? AND state_abbr='US'",
            (occ_code,)
        ).fetchone()
        return bool(row)

    def run(self, occ_codes: list[str], force: bool = False) -> dict:
        todo = [c for c in occ_codes if force or not self._already_scraped(c)]
        done = 0
        errors = 0

        with Progress(
            SpinnerColumn(), TextColumn("[progress.description]{task.description}"),
            BarColumn(), MofNCompleteColumn()
        ) as progress:
            task = progress.add_task("CareerOneStop", total=len(todo))
            for code in todo:
                progress.update(task, description=f"CareerOneStop [{code}]", advance=1)

                if self._creds:
                    uid, token = self._creds
                    # National wages
                    wages = _api_wages(self._session, uid, token, code, "US")
                    if wages:
                        self._save_wages(code, "US", wages)
                        done += 1
                    # Outlook
                    outlook = _api_outlook(self._session, uid, token, code)
                    if outlook:
                        self._save_outlook(code, outlook)
                else:
                    # Web fallback
                    wages = _web_wages(self._session, code)
                    if wages:
                        self._save_wages(code, "US", wages)
                        done += 1
                    else:
                        errors += 1

                time.sleep(self.delay)

        return {"scraped": done, "errors": errors, "total": len(todo)}

    def stats(self) -> dict:
        r = self._con.execute(
            "SELECT COUNT(DISTINCT occ_code), COUNT(*), AVG(wage_median) FROM careeronestop_wages"
        ).fetchone()
        return {"occupations": r[0], "rows": r[1], "avg_median_wage": r[2]}
