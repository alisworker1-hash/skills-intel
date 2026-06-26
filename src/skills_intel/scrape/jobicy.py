"""
Jobicy.com API scraper — free JSON API for remote jobs with salary data.
No API key required. Returns salaryMin/salaryMax when listed.

API: https://jobicy.com/api/v2/remote-jobs?count=50
"""
from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path

import requests
from bs4 import BeautifulSoup

from .extract import extract_skills
from .scraper import DB_SCHEMA, Posting, _clean_html

_SESSION = requests.Session()
_SESSION.headers.update({"User-Agent": "SkillsIntelBot/1.0"})

# Verified industry slugs from Jobicy docs
INDUSTRY_SLUGS = [
    "accounting", "customer-success", "data-analytics", "design",
    "devops-sysadmin", "education", "finance", "growth-marketing",
    "hr-recruiting", "legal", "management-consulting", "marketing",
    "product", "project-management", "quality-assurance", "recruiting",
    "sales", "software-development", "support", "ux-research",
    "writing", "operations", "business-development",
]


def _fetch_industry(slug: str, count: int = 50) -> list[Posting]:
    postings = []
    for tag in ["", "operations", "admin"]:
        params = {"count": count}
        if slug != "general":
            params["industry"] = slug
        if tag:
            params["tag"] = tag
        try:
            r = _SESSION.get("https://jobicy.com/api/v2/remote-jobs",
                             params=params, timeout=15)
            if r.status_code != 200:
                break
            jobs = r.json().get("jobs", [])
            for job in jobs:
                desc = _clean_html(job.get("jobDescription", ""))
                skills = extract_skills(desc)
                sal_min = job.get("salaryMin")
                sal_max = job.get("salaryMax")
                currency = job.get("salaryCurrency", "USD")
                period = job.get("salaryPeriod", "")
                salary_note = ""
                if sal_min or sal_max:
                    salary_note = f" [Salary: {currency} {sal_min}-{sal_max}/{period}]"
                postings.append(Posting(
                    id=f"jobicy::{job.get('id', job.get('jobSlug',''))}",
                    title=job.get("jobTitle", ""),
                    company=job.get("companyName", ""),
                    location=job.get("jobGeo", "Remote"),
                    posted_date=job.get("pubDate", ""),
                    source=f"jobicy::{slug}",
                    url=job.get("url", ""),
                    description=(desc[:1500] + salary_note),
                    query_title=slug,
                    **skills,
                ))
        except Exception:
            pass
        if tag:
            break  # only run tag loop if first call returns nothing
    return postings


def scrape_jobicy(db_path: Path) -> dict:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(db_path))
    con.executescript(DB_SCHEMA)
    con.commit()

    new_count = 0
    for slug in INDUSTRY_SLUGS:
        postings = _fetch_industry(slug)
        for p in postings:
            try:
                con.execute("""
                    INSERT OR IGNORE INTO postings
                    (id,title,company,location,posted_date,source,url,description,
                     onet_skills,tech_tools,soft_skills,certifications,education,
                     min_years_exp,query_title)
                    VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                """, (p.id, p.title, p.company, p.location, p.posted_date,
                      p.source, p.url, p.description,
                      json.dumps(p.onet_skills), json.dumps(p.tech_tools),
                      json.dumps(p.soft_skills), json.dumps(p.certifications),
                      p.education, p.min_years_exp, p.query_title))
                if con.total_changes > 0:
                    new_count += 1
                con.commit()
            except sqlite3.Error:
                pass
        time.sleep(0.4)

    return {"new": new_count}
