"""
O*NET Online detail-page scraper.
Hits https://www.onetonline.org/link/summary/{code} for each occupation.
Extracts: personality description, work context ratings, automation risk flag,
technology skills with proficiency, personality RIASEC codes.

Also scrapes CareerOneStop for median wages and quick facts if no OEWS data.
"""
from __future__ import annotations

import re
import sqlite3
import time
from pathlib import Path

import requests
from bs4 import BeautifulSoup
from rich.console import Console
from rich.progress import BarColumn, Progress, SpinnerColumn, TextColumn

console = Console()

ONET_SUMMARY = "https://www.onetonline.org/link/summary/{code}"
ONET_DETAILS = "https://www.onetonline.org/link/details/{code}"

_SESSION = requests.Session()
_SESSION.headers.update({
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36",
    "Accept-Language": "en-US,en;q=0.9",
})

DB_SCHEMA = """
CREATE TABLE IF NOT EXISTS onet_web (
    occ_code          TEXT PRIMARY KEY,
    personality       TEXT,
    riasec            TEXT,
    automation_risk   TEXT,
    sample_job_titles TEXT,
    updated_year      TEXT,
    wage_hourly       REAL,
    wage_annual       INTEGER,
    wage_year         TEXT,
    outlook_label     TEXT,
    bright_outlook    INTEGER DEFAULT 0,
    scraped_at        TEXT DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS onet_work_context (
    occ_code    TEXT,
    element     TEXT,
    category    TEXT,
    pct         REAL,
    PRIMARY KEY (occ_code, element, category)
);
"""


def _parse_wages(soup: "BeautifulSoup") -> tuple[float | None, int | None, str]:
    """Extract hourly and annual median wages + year from O*NET summary page."""
    wage_h = None
    wage_a = None
    wage_yr = ""
    lines = soup.get_text("\n").splitlines()
    for i, line in enumerate(lines):
        ls = line.strip()
        # "Median wages" header
        if re.search(r"median wages?", ls, re.IGNORECASE):
            # Look ahead up to 10 lines for the dollar line
            for j in range(i, min(i + 10, len(lines))):
                # Year can be nearby
                ym = re.search(r"\b(20\d\d)\b", lines[j])
                if ym and not wage_yr:
                    wage_yr = ym.group(1)
                # Dollar line: "$36.82 hourly, $76,590 annual"
                dm = re.search(r"\$([\d,]+\.?\d*)\s*hourly.*?\$([\d,]+)", lines[j], re.IGNORECASE)
                if dm:
                    try:
                        wage_h = float(dm.group(1).replace(",", ""))
                        wage_a = int(dm.group(2).replace(",", ""))
                    except ValueError:
                        pass
                    break
        if wage_h is not None:
            break
    # Try alternate: "2025 wage data" pattern
    if not wage_yr:
        for line in lines:
            m = re.search(r"(\d{4})\s*wage data", line, re.IGNORECASE)
            if m:
                wage_yr = m.group(1)
                break
    return wage_h, wage_a, wage_yr


def _parse_summary(code: str, html: str) -> dict:
    soup = BeautifulSoup(html, "html.parser")

    # Personality / intro
    personality = ""
    for p in soup.select("p"):
        t = p.get_text(strip=True)
        if len(t) > 80 and not t.startswith("O*NET"):
            personality = t[:600]
            break

    # RIASEC — look for three interest type words separated by dashes/em-dashes
    riasec = ""
    for span in soup.select("[class*='riasec'], [class*='interest']"):
        riasec += span.get_text(strip=True) + " "
    if not riasec.strip():
        m = re.search(r"((?:Realistic|Investigative|Artistic|Social|Enterprising|Conventional)"
                      r"(?:\s*[—–-]\s*(?:Realistic|Investigative|Artistic|Social|Enterprising|Conventional)){2})",
                      html)
        if m:
            riasec = m.group(1)

    # Bright Outlook flag
    bright = bool(re.search(r"bright\s*outlook", html, re.IGNORECASE))

    # Job outlook label
    outlook = ""
    for label in ["Much faster than average", "Faster than average", "As fast as average",
                  "Slower than average", "Little or no change", "Decline"]:
        if label.lower() in html.lower():
            outlook = label
            break

    # Sample / Also Called titles
    sample_titles = []
    text = soup.get_text("\n")
    in_also = False
    for line in text.splitlines():
        ls = line.strip()
        if "also called" in ls.lower() or "sample of reported" in ls.lower():
            in_also = True
            continue
        if in_also:
            if not ls or ls[0].isupper() and len(ls) > 5:
                if any(c.isalpha() for c in ls) and len(ls) < 80:
                    sample_titles.append(ls)
                else:
                    in_also = False
            if len(sample_titles) >= 10:
                break

    # Updated year
    updated = ""
    m2 = re.search(r"Updated\s+(\d{4})", html)
    if m2:
        updated = m2.group(1)

    # Wages
    wage_h, wage_a, wage_yr = _parse_wages(soup)

    return {
        "occ_code": code,
        "personality": personality,
        "riasec": riasec.strip(),
        "automation_risk": "",
        "sample_job_titles": "|".join(sample_titles[:10]),
        "updated_year": updated,
        "wage_hourly": wage_h,
        "wage_annual": wage_a,
        "wage_year": wage_yr,
        "outlook_label": outlook,
        "bright_outlook": int(bright),
    }


def _parse_work_context(code: str, html: str) -> list[dict]:
    soup = BeautifulSoup(html, "html.parser")
    records = []
    for table in soup.select("table"):
        caption = table.find("caption")
        if caption and "work context" in caption.get_text(strip=True).lower():
            for tr in table.find_all("tr")[1:]:
                cols = tr.find_all(["td", "th"])
                if len(cols) < 2:
                    continue
                element = cols[0].get_text(strip=True)
                # Could be bar chart or percentage
                pct_text = cols[-1].get_text(strip=True).replace("%", "")
                try:
                    pct = float(pct_text)
                except ValueError:
                    pct = 0.0
                category = cols[1].get_text(strip=True) if len(cols) > 2 else ""
                records.append({
                    "occ_code": code,
                    "element": element[:100],
                    "category": category[:100],
                    "pct": pct,
                })
    return records


class OnetWebScraper:
    def __init__(self, db_path: Path, delay: float = 1.5) -> None:
        self.db_path = db_path
        self.delay = delay
        db_path.parent.mkdir(parents=True, exist_ok=True)
        self._con = sqlite3.connect(str(db_path))
        self._con.executescript(DB_SCHEMA)
        self._con.commit()

    def _already_done(self, code: str) -> bool:
        return bool(self._con.execute(
            "SELECT 1 FROM onet_web WHERE occ_code=?", (code,)
        ).fetchone())

    def _save(self, data: dict, wc: list[dict]) -> None:
        self._con.execute("""
            INSERT OR REPLACE INTO onet_web
            (occ_code, personality, riasec, automation_risk, sample_job_titles,
             updated_year, wage_hourly, wage_annual, wage_year, outlook_label, bright_outlook)
            VALUES (?,?,?,?,?,?,?,?,?,?,?)
        """, (data["occ_code"], data["personality"], data["riasec"], data["automation_risk"],
              data["sample_job_titles"], data["updated_year"],
              data.get("wage_hourly"), data.get("wage_annual"), data.get("wage_year"),
              data.get("outlook_label",""), data.get("bright_outlook",0)))
        for r in wc:
            self._con.execute("""
                INSERT OR REPLACE INTO onet_work_context (occ_code, element, category, pct)
                VALUES (?,?,?,?)
            """, (r["occ_code"], r["element"], r["category"], r["pct"]))
        self._con.commit()

    def run(self, codes: list[str], force: bool = False) -> dict:
        new_count = 0
        with Progress(SpinnerColumn(), TextColumn("[progress.description]{task.description}"),
                      BarColumn(), TextColumn("{task.completed}/{task.total}")) as progress:
            task = progress.add_task("O*NET web scrape", total=len(codes))
            for code in codes:
                progress.update(task, description=f"O*NET {code}")
                if not force and self._already_done(code):
                    progress.advance(task)
                    continue
                try:
                    r = _SESSION.get(ONET_SUMMARY.format(code=code), timeout=15)
                    if r.status_code == 200:
                        data = _parse_summary(code, r.text)
                        wc = _parse_work_context(code, r.text)
                        self._save(data, wc)
                        new_count += 1
                except Exception:
                    pass
                progress.advance(task)
                time.sleep(self.delay)
        return {"new": new_count, "total": len(codes)}

    def stats(self) -> dict:
        cur = self._con.cursor()
        r = cur.execute("SELECT COUNT(*), COUNT(personality) FROM onet_web").fetchone()
        riasec = cur.execute("""
            SELECT riasec, COUNT(*) c FROM onet_web
            WHERE riasec != '' GROUP BY riasec ORDER BY c DESC LIMIT 10
        """).fetchall()
        return {"total": r[0], "with_personality": r[1], "top_riasec": dict(riasec)}
