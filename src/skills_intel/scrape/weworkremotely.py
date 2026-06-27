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

# Exact map from WWR's own <category> values to clean labels.
# (Verified against the live feed — these are the canonical WWR categories.)
CATEGORY_MAP = {
    "Management and Finance": "business-finance",
    "Sales and Marketing": "sales-marketing",
    "Customer Support": "customer-support",
    "Product": "product",
    "Design": "design",
    "DevOps and Sysadmin": "devops",
    "Full-Stack Programming": "engineering",
    "Front-End Programming": "engineering",
    "Back-End Programming": "engineering",
    "All Other Remote": "other",
}

_MAIN_RSS = "https://weworkremotely.com/remote-jobs.rss"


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

        # Map WWR's own category value directly (exact, not keyword-guessing)
        matched_cat = CATEGORY_MAP.get(cat_elem.strip(), "other")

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
            cur = con.execute("""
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
            if cur.rowcount == 1:          # 1 = actually inserted, 0 = ignored dup
                new_count += 1
            con.commit()
        except sqlite3.Error:
            pass

    return {"new": new_count, "total_parsed": len(items), "categories": len(CATEGORY_MAP)}
