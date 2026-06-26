"""
The Muse job board scraper (free public API, no key required).
https://www.themuse.com/api/public/jobs
Returns JSON with job title, company, location, and content (HTML description).
Covers 89,000+ jobs across tech, business, operations, and admin roles.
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

MUSE_URL = "https://www.themuse.com/api/public/jobs"

# Level filters to target entry/mid-level admin/office work
LEVELS = ["Entry Level", "Mid Level", "Senior Level"]
CATEGORIES = [
    "Administrative", "Accounting & Finance", "Business & Strategy",
    "Customer Service", "Data & Analytics", "Human Resources",
    "Legal", "Operations & Logistics", "Project & Program Management",
]

_SESSION = requests.Session()
_SESSION.headers.update({"User-Agent": "SkillsIntelBot/1.0"})


def _scrape_category(category: str, pages: int = 5) -> list[Posting]:
    postings = []
    for page in range(pages):
        try:
            r = _SESSION.get(MUSE_URL, params={"category": category, "page": page},
                             timeout=15)
            r.raise_for_status()
            data = r.json()
            results = data.get("results", [])
            if not results:
                break
            for job in results:
                title = job.get("name", "")
                company = job.get("company", {}).get("name", "")
                locations = "|".join(
                    f"{l.get('name','')}" for l in job.get("locations", [])
                )
                levels_str = "|".join(l.get("name","") for l in job.get("levels",[]))
                # Content comes as HTML list
                contents = job.get("contents", "")
                desc = _clean_html(contents)
                skills = extract_skills(desc)
                postings.append(Posting(
                    id=f"muse::{job.get('id','')}",
                    title=title,
                    company=company,
                    location=locations or "US",
                    posted_date=job.get("publication_date",""),
                    source=f"muse::{category}",
                    url=job.get("refs",{}).get("landing_page",""),
                    description=desc[:2000],
                    query_title=category,
                    **skills,
                ))
        except Exception:
            break
        time.sleep(0.5)
    return postings


class MuseScraper:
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

    def run(self, pages_per_category: int = 10) -> dict:
        new_count = 0
        with Progress(SpinnerColumn(), TextColumn("[progress.description]{task.description}"),
                      BarColumn(), TextColumn("{task.completed}/{task.total}")) as progress:
            task = progress.add_task("The Muse", total=len(CATEGORIES))
            for cat in CATEGORIES:
                progress.update(task, description=f"Muse: {cat[:30]}")
                postings = _scrape_category(cat, pages=pages_per_category)
                for p in postings:
                    if self._save(p):
                        new_count += 1
                progress.advance(task)
        return {"new": new_count}
