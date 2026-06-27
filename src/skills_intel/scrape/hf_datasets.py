"""
HuggingFace Datasets discovery scraper.

Finds open datasets relevant to:
- Occupational intelligence (O*NET, BLS, labor markets)
- Agent training data (tool use, dialogues, task completion)
- Business communication (emails, customer service, proposals)
- Skill extraction from job postings

Uses the public HuggingFace Hub API (no auth required for metadata).
"""
from __future__ import annotations

import json
import re
import sqlite3
import time
from pathlib import Path

import requests

_SESSION = requests.Session()
_SESSION.headers.update({"User-Agent": "SkillsIntelBot/1.0"})

_HF_API = "https://huggingface.co/api"

DB_SCHEMA = """
CREATE TABLE IF NOT EXISTS hf_datasets (
    dataset_id  TEXT PRIMARY KEY,
    author      TEXT,
    category    TEXT,
    description TEXT,
    downloads   INTEGER,
    likes       INTEGER,
    tags        TEXT,
    url         TEXT,
    relevance   TEXT
);
"""

# Search queries → category label
SEARCH_QUERIES = [
    # Single-word searches that HF API supports
    ("occupation", "occupational-intel"),
    ("salary", "occupational-intel"),
    ("jobs", "job-market"),
    ("resume", "job-market"),
    ("hiring", "job-market"),
    ("tool", "agent-training"),
    ("agent", "agent-training"),
    ("email", "business-comms"),
    ("customer", "business-comms"),
    ("invoice", "business-comms"),
    ("business", "business-comms"),
    ("support", "business-comms"),
    ("automation", "economics"),
    ("workforce", "economics"),
    ("skills", "economics"),
]


def _search_datasets(query: str, category: str, limit: int = 20) -> list[dict]:
    try:
        r = _SESSION.get(
            f"{_HF_API}/datasets",
            params={"search": query, "limit": limit, "full": True},
            timeout=15,
        )
        if r.status_code != 200:
            return []
        items = r.json()
        results = []
        for item in items:
            # Per-item guard: HF's full=True payload is loosely typed, so one
            # malformed record (non-str tags, non-dict cardData, int id, ...)
            # must skip THAT item only — never discard the whole query's batch.
            try:
                if not isinstance(item, dict):
                    continue
                ds_id = item.get("id") or ""
                if not isinstance(ds_id, str):
                    continue
                card = item.get("cardData")
                card = card if isinstance(card, dict) else {}
                tags = item.get("tags")
                tags = [t for t in tags if isinstance(t, str)] if isinstance(tags, list) else []
                # Build a USABLE description: prefer the human pretty_name, then a
                # whitespace-cleaned card description (HF returns raw markdown
                # boilerplate full of newlines/tabs), then fall back to the task type.
                pretty = str(card.get("pretty_name") or "").strip()
                raw = re.sub(r"\s+", " ", str(item.get("description") or "")).strip()
                task_tag = next(
                    (t.replace("task_categories:", "") for t in tags if t.startswith("task_categories:")),
                    "",
                )
                description = pretty or (raw if len(raw) >= 15 else "") or (
                    f"Task: {task_tag}" if task_tag else ""
                )
                results.append({
                    "dataset_id": ds_id,
                    "author": ds_id.split("/")[0] if "/" in ds_id else "unknown",
                    "category": category,
                    "description": description[:300],
                    "downloads": int(item.get("downloads") or 0) if str(item.get("downloads") or 0).isdigit() else 0,
                    "likes": int(item.get("likes") or 0) if str(item.get("likes") or 0).isdigit() else 0,
                    "tags": json.dumps(tags[:15]),
                    "url": f"https://huggingface.co/datasets/{ds_id}",
                    "relevance": query,
                })
            except Exception:
                continue
        return results
    except Exception:
        return []


# High-value datasets to always include (manually curated + verified)
PINNED_DATASETS = [
    {
        "dataset_id": "Anthropic/EconomicIndex",
        "author": "Anthropic",
        "category": "occupational-intel",
        "description": "Claude conversation logs mapped to O*NET occupational taxonomy. 1M+ conversations with occupation codes and task assignments.",
        "downloads": 5000,
        "likes": 200,
        "tags": json.dumps(["O*NET", "occupation", "AI-exposure", "labor-market", "Claude"]),
        "url": "https://huggingface.co/datasets/Anthropic/EconomicIndex",
        "relevance": "pinned",
    },
    {
        "dataset_id": "gpriday/job-titles",
        "author": "gpriday",
        "category": "occupational-intel",
        "description": "O*NET v29.3 occupation titles and codes — all 1,016 occupations.",
        "downloads": 1000,
        "likes": 45,
        "tags": json.dumps(["O*NET", "job-titles", "occupation", "SOC"]),
        "url": "https://huggingface.co/datasets/gpriday/job-titles",
        "relevance": "pinned",
    },
    {
        "dataset_id": "gretelai/synthetic-text-to-sql",
        "author": "gretelai",
        "category": "agent-training",
        "description": "100K+ SQL query pairs for training agents to convert natural language to SQL. Business reporting use case.",
        "downloads": 50000,
        "likes": 300,
        "tags": json.dumps(["sql", "text-to-sql", "NLP", "agent"]),
        "url": "https://huggingface.co/datasets/gretelai/synthetic-text-to-sql",
        "relevance": "pinned",
    },
    {
        "dataset_id": "EdinburghNLP/xsum",
        "author": "EdinburghNLP",
        "category": "business-comms",
        "description": "BBC article + single-sentence summary pairs — abstractive summarization for email/document digest agents.",
        "downloads": 80000,
        "likes": 500,
        "tags": json.dumps(["summarization", "NLP", "abstractive"]),
        "url": "https://huggingface.co/datasets/EdinburghNLP/xsum",
        "relevance": "pinned",
    },
    {
        "dataset_id": "bitext/Bitext-customer-support-llm-chatbot-training-dataset",
        "author": "bitext",
        "category": "business-comms",
        "description": "27K customer support dialogues across 27 intents. Fine-tuning data for support agents.",
        "downloads": 30000,
        "likes": 180,
        "tags": json.dumps(["customer-service", "chatbot", "intent-classification", "agent"]),
        "url": "https://huggingface.co/datasets/bitext/Bitext-customer-support-llm-chatbot-training-dataset",
        "relevance": "pinned",
    },
    {
        "dataset_id": "NousResearch/hermes-function-calling-v1",
        "author": "NousResearch",
        "category": "agent-training",
        "description": "Function calling / tool-use training data. Essential for dispatch agents that call APIs and tools.",
        "downloads": 15000,
        "likes": 120,
        "tags": json.dumps(["function-calling", "tool-use", "agent", "fine-tuning"]),
        "url": "https://huggingface.co/datasets/NousResearch/hermes-function-calling-v1",
        "relevance": "pinned",
    },
    {
        "dataset_id": "Minuet-AI/business-email-dataset",
        "author": "Minuet-AI",
        "category": "business-comms",
        "description": "Business email dataset for training email-writing and response agents.",
        "downloads": 5000,
        "likes": 50,
        "tags": json.dumps(["email", "business", "NLP", "generation"]),
        "url": "https://huggingface.co/datasets/Minuet-AI/business-email-dataset",
        "relevance": "pinned",
    },
    {
        "dataset_id": "argilla/distilabel-capybara-dpo-7k-binarized",
        "author": "argilla",
        "category": "agent-training",
        "description": "DPO preference data for training agents to give better, more helpful responses to complex tasks.",
        "downloads": 12000,
        "likes": 90,
        "tags": json.dumps(["DPO", "RLHF", "preference-data", "fine-tuning"]),
        "url": "https://huggingface.co/datasets/argilla/distilabel-capybara-dpo-7k-binarized",
        "relevance": "pinned",
    },
    # Tool-use / agent action datasets (critical for dispatch agents)
    {
        "dataset_id": "lockon/ToolACE",
        "author": "lockon",
        "category": "agent-training",
        "description": "ToolACE: 26K tool-use trajectories across 16K APIs. Best open dataset for training agents to call real APIs and tools.",
        "downloads": 26151,
        "likes": 200,
        "tags": json.dumps(["tool-use", "function-calling", "agent", "API", "trajectories"]),
        "url": "https://huggingface.co/datasets/lockon/ToolACE",
        "relevance": "pinned",
    },
    {
        "dataset_id": "lockon/glaive_toolcall_en",
        "author": "lockon",
        "category": "agent-training",
        "description": "Glaive tool-call dataset — function calling training data (19K English examples).",
        "downloads": 19673,
        "likes": 150,
        "tags": json.dumps(["tool-use", "function-calling", "agent", "fine-tuning"]),
        "url": "https://huggingface.co/datasets/lockon/glaive_toolcall_en",
        "relevance": "pinned",
    },
    {
        "dataset_id": "mcp-tools/discover-tools",
        "author": "mcp-tools",
        "category": "agent-training",
        "description": "MCP tool discovery dataset — real-world MCP server tools and descriptions. Gold for building tool-aware agents.",
        "downloads": 4846,
        "likes": 80,
        "tags": json.dumps(["MCP", "tool-use", "agent", "function-calling"]),
        "url": "https://huggingface.co/datasets/mcp-tools/discover-tools",
        "relevance": "pinned",
    },
    {
        "dataset_id": "hkust-nlp/Toolathlon-Trajectories",
        "author": "hkust-nlp",
        "category": "agent-training",
        "description": "Multi-step tool-use trajectories from Toolathlon benchmark. Shows how agents chain tool calls for complex tasks.",
        "downloads": 3836,
        "likes": 60,
        "tags": json.dumps(["tool-use", "multi-step", "agent", "trajectories", "benchmark"]),
        "url": "https://huggingface.co/datasets/hkust-nlp/Toolathlon-Trajectories",
        "relevance": "pinned",
    },
    # Job market datasets
    {
        "dataset_id": "lukebarousse/data_jobs",
        "author": "lukebarousse",
        "category": "job-market",
        "description": "787K real data science/analyst job postings with salary, skills, and location data. Complements skills-intel job scraping.",
        "downloads": 9274,
        "likes": 300,
        "tags": json.dumps(["jobs", "data-science", "salary", "skills", "postings"]),
        "url": "https://huggingface.co/datasets/lukebarousse/data_jobs",
        "relevance": "pinned",
    },
    {
        "dataset_id": "fdaudens/ai-jobs-news-articles",
        "author": "fdaudens",
        "category": "job-market",
        "description": "AI jobs news articles — tracks AI/ML hiring trends and emerging job requirements.",
        "downloads": 4487,
        "likes": 80,
        "tags": json.dumps(["AI", "jobs", "hiring", "trends", "NLP"]),
        "url": "https://huggingface.co/datasets/fdaudens/ai-jobs-news-articles",
        "relevance": "pinned",
    },
    # Business communication
    {
        "dataset_id": "LLM-PBE/enron-email",
        "author": "LLM-PBE",
        "category": "business-comms",
        "description": "Enron email corpus — 500K+ real business emails. Training data for email writing, classification, and summarization agents.",
        "downloads": 6580,
        "likes": 100,
        "tags": json.dumps(["email", "business", "Enron", "corpus", "NLP"]),
        "url": "https://huggingface.co/datasets/LLM-PBE/enron-email",
        "relevance": "pinned",
    },
    {
        "dataset_id": "Tobi-Bueck/customer-support-tickets",
        "author": "Tobi-Bueck",
        "category": "business-comms",
        "description": "Customer support tickets with categories and responses — training data for triage and auto-response agents.",
        "downloads": 2905,
        "likes": 60,
        "tags": json.dumps(["customer-service", "support", "tickets", "triage", "agent"]),
        "url": "https://huggingface.co/datasets/Tobi-Bueck/customer-support-tickets",
        "relevance": "pinned",
    },
]


def scrape_hf_datasets(db_path: Path) -> dict:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(db_path))
    con.executescript(DB_SCHEMA)
    con.commit()

    # Insert pinned datasets first
    for d in PINNED_DATASETS:
        try:
            con.execute("""
                INSERT OR REPLACE INTO hf_datasets
                (dataset_id, author, category, description, downloads, likes, tags, url, relevance)
                VALUES (?,?,?,?,?,?,?,?,?)
            """, (d["dataset_id"], d["author"], d["category"], d["description"],
                  d["downloads"], d["likes"], d["tags"], d["url"], d["relevance"]))
        except sqlite3.Error:
            pass
    con.commit()

    # Search HuggingFace for more
    discovered = 0
    for query, category in SEARCH_QUERIES:
        items = _search_datasets(query, category, limit=15)
        for item in items:
            try:
                cur = con.execute("""
                    INSERT OR IGNORE INTO hf_datasets
                    (dataset_id, author, category, description, downloads, likes, tags, url, relevance)
                    VALUES (?,?,?,?,?,?,?,?,?)
                """, (item["dataset_id"], item["author"], item["category"], item["description"],
                      item["downloads"], item["likes"], item["tags"], item["url"], item["relevance"]))
                if cur.rowcount == 1:        # actually inserted (not an ignored dup)
                    discovered += 1
            except sqlite3.Error:
                pass
        con.commit()
        time.sleep(0.3)

    total = con.execute("SELECT COUNT(*) FROM hf_datasets").fetchone()[0]
    return {"total": total, "pinned": len(PINNED_DATASETS), "discovered": discovered}


def query_datasets(
    db_path: Path,
    category: str | None = None,
    keyword: str | None = None,
    top_n: int = 30,
) -> list[dict]:
    if not db_path.exists():
        return []
    con = sqlite3.connect(str(db_path))
    con.row_factory = sqlite3.Row
    where, params = [], []
    if category:
        where.append("category = ?")
        params.append(category)
    if keyword:
        where.append("(lower(dataset_id) LIKE ? OR lower(description) LIKE ? OR lower(relevance) LIKE ?)")
        params.extend([f"%{keyword.lower()}%"] * 3)
    sql = "SELECT * FROM hf_datasets"
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " ORDER BY downloads DESC LIMIT ?"
    params.append(top_n)
    return [dict(r) for r in con.execute(sql, params).fetchall()]
