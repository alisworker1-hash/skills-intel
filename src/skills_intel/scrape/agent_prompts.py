"""
GitHub Agent Prompts & Templates Scraper.

Pulls system prompts, agent templates, and business workflow examples from
high-quality public GitHub repos. Indexes them by task type for use in
building better dispatch agents.

Sources (all public, no auth required):
- f/awesome-chatgpt-prompts (prompts.csv — 188 prompts)
- dair-ai/Prompt-Engineering-Guide (technique examples)
- danielmiessler/fabric (system prompt patterns)
- n8n-io/n8n (workflow templates via community API)
- GoodAI-Lab/awesome-agents (agent templates)
"""
from __future__ import annotations

import csv
import io
import json
import re
import sqlite3
import time
from pathlib import Path

import requests

_SESSION = requests.Session()
_SESSION.headers.update({
    "User-Agent": "SkillsIntelBot/1.0",
    "Accept": "application/vnd.github.v3+json",
})

DB_SCHEMA = """
CREATE TABLE IF NOT EXISTS agent_prompts (
    id          TEXT PRIMARY KEY,
    title       TEXT NOT NULL,
    source_repo TEXT NOT NULL,
    task_type   TEXT,          -- email, scheduling, customer_service, data_analysis, etc.
    prompt_text TEXT NOT NULL,
    url         TEXT,
    tags        TEXT           -- JSON array of tags
);
"""

TASK_KEYWORDS = {
    "email": ["email", "write email", "reply", "draft", "inbox", "message", "respond"],
    "customer_service": ["customer", "support", "complaint", "refund", "client", "service"],
    "scheduling": ["schedule", "calendar", "appointment", "meeting", "booking", "availability"],
    "data_analysis": ["analyze", "data", "spreadsheet", "report", "metrics", "dashboard", "sql"],
    "content_writing": ["write", "blog", "article", "copywrite", "caption", "description"],
    "research": ["research", "summarize", "find", "search", "gather", "investigate"],
    "code": ["code", "python", "javascript", "debug", "function", "programming", "developer"],
    "hr_admin": ["hr", "onboard", "recruit", "hire", "employee", "benefits", "payroll"],
    "sales": ["sales", "pitch", "prospect", "lead", "crm", "follow up", "close deal"],
    "finance": ["invoice", "billing", "accounting", "budget", "expense", "payment"],
    "legal": ["contract", "legal", "nda", "compliance", "terms", "clause", "agreement"],
    "general_assistant": ["assistant", "help", "task", "todo", "plan", "organize"],
}


def _classify_task(text: str) -> str:
    text_lower = text.lower()
    scores = {}
    for task, keywords in TASK_KEYWORDS.items():
        # word-boundary match so 'reply' doesn't fire inside unrelated words
        scores[task] = sum(
            1 for kw in keywords
            if re.search(rf"\b{re.escape(kw)}\b", text_lower)
        )
    best = max(scores, key=scores.get)
    return best if scores[best] > 0 else "general_assistant"


def _gh_raw(owner: str, repo: str, path: str) -> str | None:
    url = f"https://raw.githubusercontent.com/{owner}/{repo}/main/{path}"
    try:
        r = _SESSION.get(url, timeout=15)
        if r.status_code == 200:
            return r.text
        # Try master branch
        url = url.replace("/main/", "/master/")
        r = _SESSION.get(url, timeout=15)
        return r.text if r.status_code == 200 else None
    except Exception:
        return None


def _gh_api_tree(owner: str, repo: str, branch: str = "main") -> list[dict]:
    url = f"https://api.github.com/repos/{owner}/{repo}/git/trees/{branch}?recursive=1"
    try:
        r = _SESSION.get(url, timeout=15)
        if r.status_code == 200:
            return r.json().get("tree", [])
    except Exception:
        pass
    return []


def _scrape_awesome_chatgpt_prompts() -> list[dict]:
    """f/awesome-chatgpt-prompts — prompts.csv (role-based prompts).

    Parsed with the csv module (NOT line-split + regex): the prompt column
    contains embedded newlines and commas inside quoted fields, so naive
    splitting shatters each prompt into blank fragments. csv.DictReader honors
    RFC-4180 quoting and keeps each prompt intact.
    """
    content = _gh_raw("f", "awesome-chatgpt-prompts", "prompts.csv")
    if not content:
        return []
    # Prompts can be many KB of multi-paragraph text — lift csv's default field cap.
    csv.field_size_limit(10_000_000)
    prompts = []
    reader = csv.DictReader(io.StringIO(content))
    for i, row in enumerate(reader, 1):
        act = (row.get("act") or "").strip()
        prompt = (row.get("prompt") or "").strip()
        if not act or len(prompt) < 20:        # drop blanks / fragments
            continue
        prompts.append({
            "id": f"awesome-chatgpt::{i}",
            "title": act,                       # role name -> title
            "source_repo": "f/awesome-chatgpt-prompts",
            "task_type": _classify_task(f"{act} {prompt}"),
            "prompt_text": prompt,              # full prompt -> prompt_text
            "url": "https://github.com/f/awesome-chatgpt-prompts",
            "tags": json.dumps(["system-prompt", "role-play", "chatgpt"]),
        })
    return prompts


def _scrape_fabric_patterns() -> list[dict]:
    """danielmiessler/fabric — /patterns/ directory with named system prompts."""
    tree = _gh_api_tree("danielmiessler", "fabric")
    prompts = []
    for node in tree:
        path = node.get("path", "")
        if path.startswith("patterns/") and path.endswith("/system.md"):
            pattern_name = path.split("/")[1]
            content = _gh_raw("danielmiessler", "fabric", path)
            if content and len(content) > 50:
                prompts.append({
                    "id": f"fabric::{pattern_name}",
                    "title": pattern_name.replace("_", " ").title(),
                    "source_repo": "danielmiessler/fabric",
                    "task_type": _classify_task(f"{pattern_name} {content[:500]}"),
                    "prompt_text": content[:3000],
                    "url": f"https://github.com/danielmiessler/fabric/tree/main/patterns/{pattern_name}",
                    "tags": json.dumps(["fabric", "system-prompt", "pattern"]),
                })
            time.sleep(0.1)  # polite crawl
    return prompts


def _scrape_n8n_templates() -> list[dict]:
    """n8n community workflow templates — free public API."""
    prompts = []
    page = 1
    categories = [
        "customer-success", "support", "sales", "marketing",
        "hr", "finance", "productivity", "communication",
    ]
    for cat in categories:
        try:
            url = f"https://api.n8n.io/api/templates/search?categories={cat}&page={page}&pageSize=25"
            r = _SESSION.get(url, timeout=15)
            if r.status_code != 200:
                continue
            data = r.json()
            items = data.get("workflows", data.get("data", []))
            for item in items:
                name = item.get("name", "")
                desc = item.get("description", "") or ""
                workflow_id = item.get("id", "")
                nodes = item.get("totalViews", 0)  # proxy for quality
                if name and desc:
                    prompts.append({
                        "id": f"n8n::{workflow_id}",
                        "title": name,
                        "source_repo": "n8n-io/n8n",
                        "task_type": _classify_task(f"{name} {desc} {cat}"),
                        "prompt_text": f"Workflow: {name}\n\nDescription: {desc}\n\nCategory: {cat}\nViews: {nodes}",
                        "url": f"https://n8n.io/workflows/{workflow_id}",
                        "tags": json.dumps(["n8n", "workflow", "automation", cat]),
                    })
        except Exception:
            pass
        time.sleep(0.3)
    return prompts


def _scrape_business_email_templates() -> list[dict]:
    """nicedoc/english-email-templates — common business email templates."""
    content = _gh_raw("nicedoc", "english-email-templates", "README.md")
    if not content:
        # Try alternative repos
        content = _gh_raw("czhujer", "email-templates", "README.md")
    if not content:
        return []

    # Parse markdown sections as individual templates
    prompts = []
    sections = re.split(r"\n#{1,3} ", content)
    for i, section in enumerate(sections[1:], 1):
        lines = section.strip().split("\n")
        if not lines:
            continue
        title = lines[0].strip("#").strip()
        body = "\n".join(lines[1:]).strip()
        if len(body) > 100 and "email" in f"{title} {body}".lower():
            prompts.append({
                "id": f"email-templates::{i}",
                "title": title,
                "source_repo": "email-templates",
                "task_type": "email",
                "prompt_text": body[:2000],
                "url": "",
                "tags": json.dumps(["email", "business", "template"]),
            })
    return prompts


def _scrape_system_prompts_repo() -> list[dict]:
    """mustvlad/ChatGPT-System-Prompts — business-focused system prompts."""
    content = _gh_raw("mustvlad", "ChatGPT-System-Prompts", "README.md")
    if not content:
        return []
    prompts = []
    # Each prompt is in a markdown code block preceded by a heading
    pattern = re.compile(r"### (.+?)\n+(?:.*?\n)*?```\n(.*?)```", re.DOTALL)
    for i, m in enumerate(pattern.finditer(content), 1):
        title = m.group(1).strip()
        prompt = m.group(2).strip()
        if len(prompt) > 50:
            prompts.append({
                "id": f"system-prompts::{i}",
                "title": title,
                "source_repo": "mustvlad/ChatGPT-System-Prompts",
                "task_type": _classify_task(f"{title} {prompt}"),
                "prompt_text": prompt,
                "url": "https://github.com/mustvlad/ChatGPT-System-Prompts",
                "tags": json.dumps(["system-prompt", "business"]),
            })
    return prompts


def scrape_agent_prompts(db_path: Path) -> dict:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(db_path))
    con.executescript(DB_SCHEMA)
    con.commit()

    sources = [
        ("awesome-chatgpt-prompts", _scrape_awesome_chatgpt_prompts),
        ("fabric-patterns", _scrape_fabric_patterns),
        ("n8n-templates", _scrape_n8n_templates),
        ("email-templates", _scrape_business_email_templates),
        ("system-prompts", _scrape_system_prompts_repo),
    ]

    counts = {}
    for name, fn in sources:
        try:
            items = fn()
            n = 0
            for item in items:
                try:
                    con.execute("""
                        INSERT OR REPLACE INTO agent_prompts
                        (id, title, source_repo, task_type, prompt_text, url, tags)
                        VALUES (?,?,?,?,?,?,?)
                    """, (item["id"], item["title"], item["source_repo"],
                          item["task_type"], item["prompt_text"],
                          item["url"], item["tags"]))
                    n += 1
                except sqlite3.Error:
                    pass
            con.commit()
            counts[name] = n
        except Exception as e:
            counts[name] = f"error: {e}"

    total = sum(v for v in counts.values() if isinstance(v, int))
    return {"total": total, "by_source": counts}


def query_prompts(
    db_path: Path,
    task_type: str | None = None,
    keyword: str | None = None,
    top_n: int = 20,
) -> list[dict]:
    """Query agent prompts from the DB by task type or keyword."""
    if not db_path.exists():
        return []
    con = sqlite3.connect(str(db_path))
    con.row_factory = sqlite3.Row

    where = []
    params = []
    if task_type:
        where.append("task_type = ?")
        params.append(task_type)
    if keyword:
        where.append("(lower(title) LIKE ? OR lower(prompt_text) LIKE ?)")
        params.extend([f"%{keyword.lower()}%", f"%{keyword.lower()}%"])

    sql = "SELECT id, title, source_repo, task_type, prompt_text, url FROM agent_prompts"
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += f" LIMIT {top_n}"

    try:
        rows = con.execute(sql, params).fetchall()
    except sqlite3.OperationalError:        # table dropped / never scraped
        return []
    return [dict(r) for r in rows]


def task_type_breakdown(db_path: Path) -> list[dict]:
    """Count prompts by task type. Returns [] if the table was never created."""
    if not db_path.exists():
        return []
    con = sqlite3.connect(str(db_path))
    try:
        rows = con.execute("""
            SELECT task_type, COUNT(*) n FROM agent_prompts
            GROUP BY task_type ORDER BY n DESC
        """).fetchall()
    except sqlite3.OperationalError:        # table dropped / never scraped
        return []
    return [{"task_type": r[0], "count": r[1]} for r in rows]
