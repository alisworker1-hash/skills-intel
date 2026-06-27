"""
n8n Community Workflow Templates scraper.

Public API: api.n8n.io/api/templates — no auth required.
10,290+ total workflows. Pulls business-relevant categories: AI agents,
customer support, sales, HR, document ops, marketing.

These workflow templates are gold for building dispatch agents — they
describe real-world automation patterns with step-by-step node structures.
"""
from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path

import requests

_SESSION = requests.Session()
_SESSION.headers.update({"User-Agent": "SkillsIntelBot/1.0"})

# n8n category IDs for business/agent automation
# Keyword → category label (n8n categories param doesn't filter, use search instead)
KEYWORD_CATEGORIES = {
    "email": "email-automation",
    "invoice": "invoice-processing",
    "CRM": "sales-crm",
    "customer support": "customer-support",
    "HR onboarding": "hr-workflow",
    "chatbot": "ai-chatbot",
    "AI agent": "ai-agent",
    "RAG": "ai-rag",
    "lead generation": "lead-generation",
    "document": "document-ops",
    "slack notification": "notifications",
    "Google Sheets": "data-sync",
    "scheduling appointment": "scheduling",
    "ticket triage": "support-triage",
    "sales pipeline": "sales",
    "marketing automation": "marketing",
    "report": "reporting",
    "data extraction": "data-extraction",
    "content creation": "content",
    "project management": "project-management",
}

DB_SCHEMA = """
CREATE TABLE IF NOT EXISTS n8n_workflows (
    id          INTEGER PRIMARY KEY,
    name        TEXT NOT NULL,
    category    TEXT,
    description TEXT,
    views       INTEGER,
    price       REAL,
    nodes_json  TEXT,
    url         TEXT,
    author      TEXT
);
"""


def _fetch_by_keyword(keyword: str, category: str, pages: int = 4) -> list[dict]:
    workflows = []
    fails = 0
    for page in range(1, pages + 1):
        try:
            r = _SESSION.get(
                "https://api.n8n.io/api/templates/search",
                params={"search": keyword, "page": page, "pageSize": 25},
                timeout=15,
            )
            if r.status_code != 200:
                fails += 1
                if fails >= 2:           # likely rate-limited/down — stop this keyword
                    break
                time.sleep(0.5)
                continue                 # one bad page shouldn't abort the rest
            data = r.json()
            items = data.get("workflows", [])
            if not items:
                break                    # genuine end of results
            fails = 0
            for w in items:
                workflows.append({
                    "id": w["id"],
                    "name": w.get("name", ""),
                    "category": category,
                    "description": w.get("description", "") or "",
                    "views": w.get("totalViews", 0),
                    "price": w.get("price", 0) or 0,
                    "nodes_json": json.dumps(w.get("nodes", [])),
                    "url": f"https://n8n.io/workflows/{w['id']}",
                    "author": (w.get("user") or {}).get("name", ""),
                })
        except Exception:
            fails += 1
            if fails >= 2:
                break
        time.sleep(0.25)
    return workflows


def _fetch_paginated(pages: int = 20) -> list[dict]:
    """Fallback: paginate through the global catalog."""
    workflows = []
    for page in range(1, pages + 1):
        try:
            r = _SESSION.get(
                "https://api.n8n.io/api/templates/search",
                params={"page": page, "pageSize": 50},
                timeout=15,
            )
            if r.status_code != 200:
                break
            data = r.json()
            items = data.get("workflows", [])
            if not items:
                break
            for w in items:
                workflows.append({
                    "id": w["id"],
                    "name": w.get("name", ""),
                    "category": "general",
                    "description": w.get("description", "") or "",
                    "views": w.get("totalViews", 0),
                    "price": w.get("price", 0) or 0,
                    "nodes_json": json.dumps(w.get("nodes", [])),
                    "url": f"https://n8n.io/workflows/{w['id']}",
                    "author": (w.get("user") or {}).get("name", ""),
                })
        except Exception:
            break
        time.sleep(0.25)
    return workflows


def scrape_n8n(db_path: Path, pages_per_category: int = 4) -> dict:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(db_path))
    con.executescript(DB_SCHEMA)
    con.commit()

    counts: dict[str, int] = {}

    # Keyword-based search (actually differentiates results)
    for keyword, cat_name in KEYWORD_CATEGORIES.items():
        items = _fetch_by_keyword(keyword, cat_name, pages=pages_per_category)
        n = 0
        for w in items:
            try:
                cur = con.execute("""
                    INSERT OR IGNORE INTO n8n_workflows
                    (id, name, category, description, views, price, nodes_json, url, author)
                    VALUES (?,?,?,?,?,?,?,?,?)
                """, (w["id"], w["name"], w["category"], w["description"],
                      w["views"], w["price"], w["nodes_json"], w["url"], w["author"]))
                if cur.rowcount == 1:
                    n += 1
            except sqlite3.Error:
                pass
        con.commit()
        counts[cat_name] = n
        time.sleep(0.3)

    # Also paginate global catalog for coverage
    global_items = _fetch_paginated(pages=10)
    n_global = 0
    for w in global_items:
        try:
            cur = con.execute("""
                INSERT OR IGNORE INTO n8n_workflows
                (id, name, category, description, views, price, nodes_json, url, author)
                VALUES (?,?,?,?,?,?,?,?,?)
            """, (w["id"], w["name"], w["category"], w["description"],
                  w["views"], w["price"], w["nodes_json"], w["url"], w["author"]))
            if cur.rowcount == 1:
                n_global += 1
        except sqlite3.Error:
            pass
    con.commit()
    counts["global-paginated"] = n_global

    total = con.execute("SELECT COUNT(*) FROM n8n_workflows").fetchone()[0]
    return {"total": total, "by_category": counts}


def query_workflows(
    db_path: Path,
    category: str | None = None,
    keyword: str | None = None,
    free_only: bool = True,
    top_n: int = 20,
) -> list[dict]:
    if not db_path.exists():
        return []
    con = sqlite3.connect(str(db_path))
    con.row_factory = sqlite3.Row
    where = []
    params = []
    if category:
        where.append("category LIKE ?")
        params.append(f"%{category}%")
    if keyword:
        where.append("(lower(name) LIKE ? OR lower(description) LIKE ?)")
        params.extend([f"%{keyword.lower()}%"] * 2)
    if free_only:
        where.append("price = 0")
    sql = "SELECT id, name, category, description, views, url, author FROM n8n_workflows"
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " ORDER BY views DESC LIMIT ?"
    params.append(top_n)
    return [dict(r) for r in con.execute(sql, params).fetchall()]


def workflow_stats(db_path: Path) -> list[dict]:
    if not db_path.exists():
        return []
    con = sqlite3.connect(str(db_path))
    rows = con.execute("""
        SELECT category, COUNT(*) n, SUM(CASE WHEN price=0 THEN 1 ELSE 0 END) free
        FROM n8n_workflows GROUP BY category ORDER BY n DESC
    """).fetchall()
    return [{"category": r[0], "total": r[1], "free": r[2]} for r in rows]
