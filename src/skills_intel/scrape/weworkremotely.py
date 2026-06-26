"""
We Work Remotely RSS scraper — free, no API key required.
Categories: Business/Management, Customer Service, Finance/Legal, Marketing,
             HR/Recruiting, Operations, Sales, Writing/Editorial.
"""
from __future__ import annotations

import json
import sqlite3
import time
import xml.etree.ElementTree as ET
from pathlib import Path

import requests

from .extract import extract_skills
from .scraper import DB_SCHEMA, Posting, _clean_html

_SESSION = requests.Session()
_SESSION.headers.update({
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
})

# WWR category keywords for filtering the main RSS feed
CATEGORIES = {
    "business-management": ["Management and Finance", "Business", "Operations"],
    "customer-service": ["Customer Service", "Support"],
    "finance-legal": ["Finance", "Legal"],
    "hr-recruiting": ["HR", "Human Resources", "Recruiting"],
    "marketing": ["Marketing"],
    "sales": ["Sales"],
    "writing": ["Writing", "Editorial", "Content"],
    "project-management": ["Project Management", "Program Management"],
}

_MAIN_RSS = "https://weworkremotely.com/remote-jobs.rss"


def _parse_rss(category: str, url: str) -> list[Posting]:
    try:
        r = _SESSION.get(url, timeout=20)
        if r.status_code != 200:
            return []
        root = ET.fromstring(r.content)
        ns = {"content": "http://purl.org/rss/1.0/modules/content/"}
        items = root.findall(".//item")
        postings = []
        for item in items:
            title = item.findtext("title", "").strip()
            company = item.findtext("company", "").strip()
            if not company:
                # Title usually has format "Company: Role"
                if ": " in title:
                    company, title = title.split(": ", 1)
            link = item.findtext("link", "")
            pub_date = item.findtext("pubDate", "")
            desc_raw = (
                item.find("content:encoded", ns) is not None
                and item.find("content:encoded", ns).text
                or item.findtext("description", "")
            )
            desc = _clean_html(desc_raw or "")
            skills = extract_skills(desc)
            postings.append(Posting(
                id=f"wwr::{link}",
                title=title,
                company=company,
                location="Remote",
                posted_date=pub_date,
                source=f"weworkremotely::{category}",
                url=link,
                description=desc[:2000],
                query_title=category,
                **skills,
            ))
        return postings
    except Exception:
        return []


def scrape_weworkremotely(db_path: Path) -> dict:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(db_path))
    con.executescript(DB_SCHEMA)
    con.commit()

    # Fetch full RSS feed once (838KB, ~500+ jobs)
    try:
        r = _SESSION.get(_MAIN_RSS, timeout=30)
        if r.status_code != 200:
            return {"new": 0, "error": f"HTTP {r.status_code}"}
        root = ET.fromstring(r.content)
    except Exception as e:
        return {"new": 0, "error": str(e)}

    ns = {"content": "http://purl.org/rss/1.0/modules/content/"}
    items = root.findall(".//item")

    new_count = 0
    for item in items:
        title = item.findtext("title", "").strip()
        cat_elem = item.findtext("category", "")
        region = item.findtext("region", "Anywhere")
        link = item.findtext("link", "")
        pub_date = item.findtext("pubDate", "")

        # Parse "Company: Role" format
        company = ""
        if ": " in title:
            company, title = title.split(": ", 1)

        # Map to our category labels
        matched_cat = "other"
        for cat, keywords in CATEGORIES.items():
            if any(kw.lower() in cat_elem.lower() for kw in keywords):
                matched_cat = cat
                break

        desc_raw = (
            item.find("content:encoded", ns) is not None
            and item.find("content:encoded", ns).text
            or item.findtext("description", "")
        )
        desc = _clean_html(desc_raw or "")
        skills = extract_skills(desc)

        p = Posting(
            id=f"wwr::{link}",
            title=title,
            company=company,
            location=region,
            posted_date=pub_date,
            source=f"weworkremotely::{matched_cat}",
            url=link,
            description=desc[:2000],
            query_title=matched_cat,
            **skills,
        )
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

    return {"new": new_count, "total_parsed": len(items), "categories": len(CATEGORIES)}
