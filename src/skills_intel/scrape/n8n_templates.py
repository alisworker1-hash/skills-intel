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
from contextlib import closing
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
    description TEXT,
    views       INTEGER,
    price       REAL,
    nodes_json  TEXT,
    url         TEXT,
    author      TEXT
);
CREATE TABLE IF NOT EXISTS n8n_workflow_categories (
    workflow_id INTEGER NOT NULL,
    category    TEXT NOT NULL,
    PRIMARY KEY (workflow_id, category),
    FOREIGN KEY (workflow_id) REFERENCES n8n_workflows(id)
);
"""


def _migrate_categories(con: sqlite3.Connection) -> None:
    """Copy categories from databases created before the association table."""
    columns = {row[1] for row in con.execute("PRAGMA table_info(n8n_workflows)")}
    if "category" in columns:
        con.execute("""
            INSERT OR IGNORE INTO n8n_workflow_categories (workflow_id, category)
            SELECT id, category FROM n8n_workflows
            WHERE category IS NOT NULL AND category != ''
        """)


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
    _migrate_categories(con)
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
                    (id, name, description, views, price, nodes_json, url, author)
                    VALUES (?,?,?,?,?,?,?,?)
                """, (w["id"], w["name"], w["description"],
                      w["views"], w["price"], w["nodes_json"], w["url"], w["author"]))
                con.execute(
                    "INSERT OR IGNORE INTO n8n_workflow_categories VALUES (?,?)",
                    (w["id"], w["category"]),
                )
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
                (id, name, description, views, price, nodes_json, url, author)
                VALUES (?,?,?,?,?,?,?,?)
            """, (w["id"], w["name"], w["description"],
                  w["views"], w["price"], w["nodes_json"], w["url"], w["author"]))
            con.execute(
                "INSERT OR IGNORE INTO n8n_workflow_categories VALUES (?,?)",
                (w["id"], w["category"]),
            )
            if cur.rowcount == 1:
                n_global += 1
        except sqlite3.Error:
            pass
    con.commit()
    counts["global-paginated"] = n_global

    total = con.execute("SELECT COUNT(*) FROM n8n_workflows").fetchone()[0]
    con.close()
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
    con.executescript(DB_SCHEMA)
    _migrate_categories(con)
    con.commit()
    where = []
    params = []
    if category:
        where.append("EXISTS (SELECT 1 FROM n8n_workflow_categories c "
                     "WHERE c.workflow_id = w.id AND c.category LIKE ?)")
        params.append(f"%{category}%")
    if keyword:
        where.append("(lower(name) LIKE ? OR lower(description) LIKE ?)")
        params.extend([f"%{keyword.lower()}%"] * 2)
    if free_only:
        where.append("price = 0")
    sql = ("SELECT w.id, w.name, GROUP_CONCAT(c.category) AS category, "
           "w.description, w.views, w.url, w.author FROM n8n_workflows w "
           "LEFT JOIN n8n_workflow_categories c ON c.workflow_id = w.id")
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " GROUP BY w.id ORDER BY w.views DESC LIMIT ?"
    params.append(top_n)
    rows = [dict(r) for r in con.execute(sql, params).fetchall()]
    con.close()
    return rows


def workflow_stats(db_path: Path) -> list[dict]:
    if not db_path.exists():
        return []
    with closing(sqlite3.connect(db_path)) as con:
        con.executescript(DB_SCHEMA)
        _migrate_categories(con)
        con.commit()
        rows = con.execute("""
            SELECT c.category, COUNT(*) n,
                   SUM(CASE WHEN w.price=0 THEN 1 ELSE 0 END) free
            FROM n8n_workflow_categories c
            JOIN n8n_workflows w ON w.id = c.workflow_id
            GROUP BY c.category ORDER BY n DESC
        """).fetchall()
    return [{"category": r[0], "total": r[1], "free": r[2]} for r in rows]
