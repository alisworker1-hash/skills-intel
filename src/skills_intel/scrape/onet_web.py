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
    occ_code        TEXT PRIMARY KEY,
    personality     TEXT,
    riasec          TEXT,
    automation_risk TEXT,
    work_context    TEXT,
    sample_job_titles TEXT,
    updated_year    TEXT,
    scraped_at      TEXT DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS onet_work_context (
    occ_code    TEXT,
    element     TEXT,
    category    TEXT,
    pct         REAL,
    PRIMARY KEY (occ_code, element, category)
);
"""


def _parse_summary(code: str, html: str) -> dict:
    soup = BeautifulSoup(html, "html.parser")

    # Personality description (usually under "Personality" or intro paragraph)
    personality = ""
    for h in soup.find_all(["h2", "h3"]):
        if "personality" in h.get_text(strip=True).lower():
            sib = h.find_next_sibling()
            if sib:
                personality = sib.get_text(" ", strip=True)[:600]
            break
    if not personality:
        # Fall back to first descriptive paragraph
        for p in soup.select("p"):
            t = p.get_text(strip=True)
            if len(t) > 100 and not t.startswith("O*NET"):
                personality = t[:600]
                break

    # RIASEC codes from interest section
    riasec = ""
    for span in soup.select(".riasec-letter, .interest-code, [class*='riasec']"):
        riasec += span.get_text(strip=True)
    if not riasec:
        # Try text pattern: "Investigative — Enterprising — Conventional"
        m = re.search(r"([A-Z][a-z]+\s*[—–-]\s*[A-Z][a-z]+\s*[—–-]\s*[A-Z][a-z]+)", html)
        if m:
            riasec = m.group(1)

    # Automation / "Bright Outlook" / "Green Occupation" tags
    auto_text = ""
    for tag in soup.select(".bright-outlook, .green-occupation, [class*='outlook']"):
        auto_text += tag.get_text(" ", strip=True) + " "

    # Sample job titles / also called
    sample_titles = []
    for section in soup.find_all(["h2", "h3", "h4"]):
        if "also called" in section.get_text(strip=True).lower() or \
           "sample" in section.get_text(strip=True).lower():
            for li in section.find_next_sibling("ul", limit=1).find_all("li") if section.find_next_sibling("ul") else []:
                sample_titles.append(li.get_text(strip=True))
            break

    # Updated year
    updated = ""
    m2 = re.search(r"Updated\s+(\d{4})", html)
    if m2:
        updated = m2.group(1)

    return {
        "occ_code": code,
        "personality": personality,
        "riasec": riasec,
        "automation_risk": auto_text.strip()[:200],
        "sample_job_titles": "|".join(sample_titles[:10]),
        "updated_year": updated,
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
            (occ_code, personality, riasec, automation_risk, work_context, sample_job_titles, updated_year)
            VALUES (?,?,?,?,?,?,?)
        """, (data["occ_code"], data["personality"], data["riasec"], data["automation_risk"],
              "", data["sample_job_titles"], data["updated_year"]))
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
