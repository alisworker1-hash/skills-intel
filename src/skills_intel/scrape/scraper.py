"""
Job board scraper — Arbeit Now + RemoteOK (free, no key) + JSearch (optional).
Collects live job postings for clerical/office titles and extracts skills.
"""
from __future__ import annotations

import csv
import json
import os
import re
import sqlite3
import time
from dataclasses import dataclass, field
from pathlib import Path

import requests
from bs4 import BeautifulSoup
from rich.console import Console
from rich.progress import Progress, SpinnerColumn, TextColumn, BarColumn

from .extract import extract_skills
from .titles import TITLES

# RemoteOK tags that map to office/clerical work
REMOTEOK_TAGS = [
    "admin", "accounting", "customer-support", "operations",
    "finance", "hr", "legal", "bookkeeping", "payroll",
    "executive", "coordinator", "data-entry", "assistant",
    "receptionist", "scheduling",
]

console = Console()

DB_SCHEMA = """
CREATE TABLE IF NOT EXISTS postings (
    id          TEXT PRIMARY KEY,
    title       TEXT,
    company     TEXT,
    location    TEXT,
    posted_date TEXT,
    source      TEXT,
    url         TEXT,
    description TEXT,
    onet_skills TEXT,   -- JSON list
    tech_tools  TEXT,   -- JSON list
    soft_skills TEXT,   -- JSON list
    certifications TEXT,
    education   TEXT,
    min_years_exp INTEGER,
    query_title TEXT,
    scraped_at  TEXT DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_title ON postings(query_title);
CREATE INDEX IF NOT EXISTS idx_source ON postings(source);
"""

_SESSION = requests.Session()
_SESSION.headers.update({
    "User-Agent": (
        "Mozilla/5.0 (compatible; SkillsIntelBot/1.0; "
        "+https://github.com/alisworker1-hash/skills-intel)"
    )
})


@dataclass
class Posting:
    id: str
    title: str
    company: str
    location: str
    posted_date: str
    source: str
    url: str
    description: str
    query_title: str
    onet_skills: list[str] = field(default_factory=list)
    tech_tools: list[str] = field(default_factory=list)
    soft_skills: list[str] = field(default_factory=list)
    certifications: list[str] = field(default_factory=list)
    education: str | None = None
    min_years_exp: int | None = None


def _clean_html(html: str) -> str:
    try:
        return BeautifulSoup(html, "html.parser").get_text(" ", strip=True)
    except Exception:
        return re.sub(r"<[^>]+>", " ", html)


def _title_matches(title: str) -> bool:
    """Check if a job title matches any clerical/office keyword."""
    t = title.lower()
    keywords = [
        "admin", "office", "clerk", "assistant", "secretary", "receptionist",
        "coordinator", "scheduler", "bookkeep", "payroll", "billing", "accounts",
        "data entry", "customer service", "customer support", "teller", "processor",
        "specialist", "analyst", "operator", "manager", "supervisor",
        "legal", "medical", "hr ", "human resource", "finance", "accounting",
        "executive", "dispatcher", "planner", "purchasing", "procurement",
    ]
    return any(k in t for k in keywords)


def _arbeitnow(pages: int = 5) -> list[Posting]:
    """Fetch from Arbeit Now free API (no key, ~100 jobs/page)."""
    postings = []
    for page in range(1, pages + 1):
        try:
            r = _SESSION.get(
                f"https://arbeitnow.com/api/job-board-api?page={page}",
                timeout=15,
            )
            r.raise_for_status()
            data = r.json().get("data", [])
            if not data:
                break
            for job in data:
                title = job.get("title", "")
                if not _title_matches(title):
                    continue
                desc = _clean_html(job.get("description", ""))
                skills = extract_skills(desc)
                slug = job.get("slug", str(job.get("created_at", "")))
                postings.append(Posting(
                    id=f"arbeitnow::{slug[:120]}",
                    title=title,
                    company=job.get("company_name", ""),
                    location=job.get("location", ""),
                    posted_date=str(job.get("created_at", "")),
                    source="arbeitnow",
                    url=job.get("url", ""),
                    description=desc[:2000],
                    query_title=title.lower(),
                    **skills,
                ))
        except Exception:
            break
        time.sleep(1.0)
    return postings


def _remoteok(tags: list[str] | None = None) -> list[Posting]:
    """Fetch from RemoteOK free API by tag."""
    postings = []
    for tag in (tags or REMOTEOK_TAGS):
        try:
            r = _SESSION.get(
                f"https://remoteok.com/api?tag={tag}",
                timeout=15,
            )
            r.raise_for_status()
            jobs = [j for j in r.json() if isinstance(j, dict) and j.get("position")]
            for job in jobs:
                title = job.get("position", "")
                desc = _clean_html(job.get("description", ""))
                skills = extract_skills(desc)
                remote_id = job.get("id") or job.get("url")
                postings.append(Posting(
                    id=f"remoteok::{remote_id}",
                    title=title,
                    company=job.get("company", ""),
                    location="Remote",
                    posted_date=str(job.get("date", "")),
                    source="remoteok",
                    url=job.get("url", ""),
                    description=desc[:2000],
                    query_title=tag,
                    **skills,
                ))
        except Exception:
            pass
        time.sleep(1.5)
    return postings


def _jsearch(query: str, api_key: str, max_results: int = 10) -> list[Posting]:
    """Scrape via JSearch RapidAPI (covers LinkedIn, Indeed, Glassdoor, ZipRecruiter)."""
    url = "https://jsearch.p.rapidapi.com/search"
    headers = {
        "X-RapidAPI-Key": api_key,
        "X-RapidAPI-Host": "jsearch.p.rapidapi.com",
    }
    params = {"query": query, "num_pages": 1, "date_posted": "week"}
    try:
        resp = _SESSION.get(url, headers=headers, params=params, timeout=15)
        resp.raise_for_status()
        data = resp.json()
    except Exception:
        return []

    postings = []
    for job in data.get("data", [])[:max_results]:
        desc = job.get("job_description", "")
        skills = extract_skills(desc)
        postings.append(Posting(
            id=f"jsearch::{job.get('job_id', '')[:120]}",
            title=job.get("job_title", ""),
            company=job.get("employer_name", ""),
            location=f"{job.get('job_city', '')}, {job.get('job_state', '')}",
            posted_date=job.get("job_posted_at_datetime_utc", ""),
            source=f"jsearch::{job.get('job_publisher', '')}",
            url=job.get("job_apply_link", "") or job.get("job_google_link", ""),
            description=desc[:2000],
            query_title=query,
            **skills,
        ))
    return postings


class JobScraper:
    def __init__(self, db_path: Path, delay: float = 1.5) -> None:
        self.db_path = db_path
        self.delay = delay
        self._jsearch_key = os.environ.get("JSEARCH_API_KEY", "")
        db_path.parent.mkdir(parents=True, exist_ok=True)
        self._con = sqlite3.connect(str(db_path))
        self._con.executescript(DB_SCHEMA)
        self._con.commit()

    def _save(self, posting: Posting) -> bool:
        """Insert posting; return False if duplicate."""
        try:
            cur = self._con.execute(
                """INSERT OR IGNORE INTO postings
                   (id, title, company, location, posted_date, source, url, description,
                    onet_skills, tech_tools, soft_skills, certifications, education,
                    min_years_exp, query_title)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    posting.id, posting.title, posting.company, posting.location,
                    posting.posted_date, posting.source, posting.url, posting.description,
                    json.dumps(posting.onet_skills), json.dumps(posting.tech_tools),
                    json.dumps(posting.soft_skills), json.dumps(posting.certifications),
                    posting.education, posting.min_years_exp, posting.query_title,
                ),
            )
            self._con.commit()
            return cur.rowcount == 1
        except sqlite3.Error:
            return False

    def run(self, arbeitnow_pages: int = 10, remoteok_tags: list[str] | None = None) -> dict:
        total_new = 0
        total_seen = 0

        with Progress(SpinnerColumn(), TextColumn("[progress.description]{task.description}"), BarColumn()) as progress:
            t1 = progress.add_task("Arbeit Now", total=arbeitnow_pages)
            console.print("Fetching Arbeit Now...")
            postings = _arbeitnow(pages=arbeitnow_pages)
            progress.update(t1, completed=arbeitnow_pages)
            for p in postings:
                inserted = self._save(p)
                total_new += int(inserted)
                total_seen += int(not inserted)

            tags = remoteok_tags or REMOTEOK_TAGS
            t2 = progress.add_task("RemoteOK", total=len(tags))
            console.print(f"Fetching RemoteOK ({len(tags)} tags)...")
            for tag in tags:
                progress.update(t2, description=f"RemoteOK: {tag}")
                for p in _remoteok([tag]):
                    total_new += 1 if self._save(p) else 0
                progress.advance(t2)

            if self._jsearch_key:
                for title in TITLES[:20]:
                    for p in _jsearch(title, self._jsearch_key, 10):
                        total_new += 1 if self._save(p) else 0

        return {"new": total_new, "duplicate": total_seen}

    def stats(self) -> dict:
        cur = self._con.cursor()
        row = cur.execute("SELECT COUNT(*), COUNT(DISTINCT query_title) FROM postings").fetchone()
        sources = dict(cur.execute(
            "SELECT source, COUNT(*) FROM postings GROUP BY source ORDER BY 2 DESC"
        ).fetchall())
        top_tools: list = cur.execute("""
            WITH t AS (SELECT json_each.value tool FROM postings, json_each(tech_tools))
            SELECT tool, COUNT(*) n FROM t GROUP BY tool ORDER BY n DESC LIMIT 20
        """).fetchall()
        top_skills: list = cur.execute("""
            WITH t AS (SELECT json_each.value skill FROM postings, json_each(onet_skills))
            SELECT skill, COUNT(*) n FROM t GROUP BY skill ORDER BY n DESC LIMIT 20
        """).fetchall()
        return {
            "total_postings": row[0],
            "titles_covered": row[1],
            "sources": sources,
            "top_tech_tools": top_tools,
            "top_onet_skills": top_skills,
        }

    def export_csv(self, path: Path) -> None:
        cur = self._con.cursor()
        rows = cur.execute("""
            SELECT title, company, location, source, posted_date,
                   onet_skills, tech_tools, soft_skills, certifications,
                   education, min_years_exp, query_title, url
            FROM postings ORDER BY scraped_at DESC
        """).fetchall()
        cols = [d[0] for d in cur.description]
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(cols)
            w.writerows(rows)
