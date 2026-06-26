"""
Tech job skill signals from GitHub Jobs-adjacent sources:
1. Remotive.com API (free, no key) — remote tech jobs with salary ranges
2. Himalayas.app API (free, no key) — remote jobs with comp data
3. No-BS Jobs (free JSON feed)

Cross-references against O*NET skills taxonomy to find which O*NET skills
appear in tech job postings and at what frequency.
"""
from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path

import requests
from rich.console import Console
from rich.progress import BarColumn, Progress, SpinnerColumn, TextColumn

from .extract import extract_skills
from .scraper import DB_SCHEMA, Posting, _clean_html

console = Console()

_SESSION = requests.Session()
_SESSION.headers.update({"User-Agent": "SkillsIntelBot/1.0"})


def _remotive(pages: int = 5) -> list[Posting]:
    """Fetch from Remotive.com free API (no key, tech + operations jobs)."""
    categories = ["software-dev", "devops-sysadmin", "product", "marketing",
                  "business", "data", "hr", "finance", "qa", "other"]
    postings = []
    for cat in categories:
        try:
            r = _SESSION.get(f"https://remotive.com/api/remote-jobs",
                             params={"category": cat, "limit": 100}, timeout=15)
            r.raise_for_status()
            jobs = r.json().get("jobs", [])
            for job in jobs:
                desc = _clean_html(job.get("description", ""))
                skills = extract_skills(desc)
                salary = job.get("salary", "")
                postings.append(Posting(
                    id=f"remotive::{job.get('id','')}",
                    title=job.get("title", ""),
                    company=job.get("company_name", ""),
                    location=job.get("candidate_required_location", "Remote"),
                    posted_date=job.get("publication_date", ""),
                    source=f"remotive::{cat}",
                    url=job.get("url", ""),
                    description=(desc[:1500] + (f" [Salary: {salary}]" if salary else "")),
                    query_title=cat,
                    **skills,
                ))
        except Exception:
            pass
        time.sleep(0.3)
    return postings


def _himalayas(pages: int = 3) -> list[Posting]:
    """Fetch from Himalayas.app API (free, has salary ranges)."""
    postings = []
    for page in range(1, pages + 1):
        try:
            r = _SESSION.get("https://himalayas.app/jobs/api",
                             params={"limit": 100, "offset": (page - 1) * 100}, timeout=15)
            r.raise_for_status()
            jobs = r.json().get("jobs", [])
            if not jobs:
                break
            for job in jobs:
                desc = _clean_html(job.get("description", ""))
                skills = extract_skills(desc)
                sal_min = job.get("salaryMin", "")
                sal_max = job.get("salaryMax", "")
                salary_note = f"[Salary: ${sal_min}-${sal_max}]" if sal_min and sal_max else ""
                postings.append(Posting(
                    id=f"himalayas::{job.get('id', job.get('slug',''))}",
                    title=job.get("title", ""),
                    company=job.get("companyName", ""),
                    location=job.get("locationRestrictions", ["Remote"])[0] if job.get("locationRestrictions") else "Remote",
                    posted_date=job.get("createdAt", ""),
                    source="himalayas",
                    url=job.get("applicationLink", ""),
                    description=(desc[:1500] + salary_note),
                    query_title=job.get("department", "other"),
                    **skills,
                ))
        except Exception:
            break
        time.sleep(0.5)
    return postings


class TechJobScraper:
    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        db_path.parent.mkdir(parents=True, exist_ok=True)
        self._con = sqlite3.connect(str(db_path))
        self._con.executescript(DB_SCHEMA)
        self._con.commit()

    def _save(self, posting: Posting) -> bool:
        try:
            self._con.execute("""
                INSERT OR IGNORE INTO postings
                (id,title,company,location,posted_date,source,url,description,
                 onet_skills,tech_tools,soft_skills,certifications,education,
                 min_years_exp,query_title)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            """, (posting.id, posting.title, posting.company, posting.location,
                  posting.posted_date, posting.source, posting.url, posting.description,
                  json.dumps(posting.onet_skills), json.dumps(posting.tech_tools),
                  json.dumps(posting.soft_skills), json.dumps(posting.certifications),
                  posting.education, posting.min_years_exp, posting.query_title))
            self._con.commit()
            return self._con.total_changes > 0
        except sqlite3.Error:
            return False

    def run(self) -> dict:
        new_count = 0
        with Progress(SpinnerColumn(), TextColumn("[progress.description]{task.description}"),
                      BarColumn()) as progress:
            t1 = progress.add_task("Remotive.com", total=None)
            postings = _remotive()
            progress.update(t1, completed=1, total=1)
            for p in postings:
                if self._save(p):
                    new_count += 1

            t2 = progress.add_task("Himalayas.app", total=None)
            postings2 = _himalayas()
            progress.update(t2, completed=1, total=1)
            for p in postings2:
                if self._save(p):
                    new_count += 1

        return {"new": new_count}
