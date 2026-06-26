"""
O*NET Online details page scraper — no API key required.
Scrapes https://www.onetonline.org/link/details/{code} to get:

Tables present on every page:
  [0] Tasks (importance + category + description)
  [1] Work Activities (importance + name)
  [2] Essential Skills (importance + name)
  [3] Transferable Skills (importance + name)
  [4] Knowledge (importance + name)
  [5] Abilities (importance + name)
  [6] Career Interest Types (Holland codes with description)
  [7] Specific Interest Areas
  [8] Work Styles (impact + name)

This is richer than the summary page — adds full abilities data + interest types.
"""
from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path

import requests
from bs4 import BeautifulSoup
from rich.console import Console
from rich.progress import BarColumn, MofNCompleteColumn, Progress, SpinnerColumn, TextColumn

console = Console()

BASE = "https://www.onetonline.org/link/details"

DB_DDL = """
CREATE TABLE IF NOT EXISTS onet_details (
    occ_code        TEXT PRIMARY KEY,
    tasks           TEXT,           -- JSON [{importance, category, task}]
    essential_skills TEXT,          -- JSON [{importance, name}]
    transferable_skills TEXT,       -- JSON [{importance, name}]
    abilities       TEXT,           -- JSON [{importance, name}]
    career_interest_types TEXT,     -- JSON [{interest, type_name, description}]
    work_styles_detail TEXT,        -- JSON [{impact, name}]
    scraped_at      TEXT DEFAULT (datetime('now'))
);
"""

_SESSION = requests.Session()
_SESSION.headers.update({
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml",
    "Accept-Language": "en-US,en;q=0.9",
})


def _parse_importance_table(table) -> list[dict]:
    rows = table.find_all("tr")[1:]  # skip header
    results = []
    for row in rows:
        cells = row.find_all("td")
        if len(cells) >= 2:
            importance_text = cells[0].get_text(strip=True)
            try:
                importance = float(importance_text.rstrip("%")) if importance_text else 0.0
            except ValueError:
                importance = 0.0
            name = cells[-1].get_text(strip=True)
            if name:
                entry: dict = {"importance": importance, "name": name}
                if len(cells) >= 3:
                    entry["category"] = cells[1].get_text(strip=True)
                results.append(entry)
    return results


def _parse_interest_table(table) -> list[dict]:
    rows = table.find_all("tr")[1:]
    results = []
    for row in rows:
        cells = row.find_all("td")
        if len(cells) >= 2:
            results.append({
                "interest": cells[0].get_text(strip=True),
                "type_name": cells[1].get_text(strip=True),
                "description": cells[2].get_text(strip=True) if len(cells) > 2 else "",
            })
    return results


def scrape_details(code: str) -> dict | None:
    url = f"{BASE}/{code}"
    try:
        r = _SESSION.get(url, timeout=15)
        if r.status_code != 200:
            return None
    except Exception:
        return None

    soup = BeautifulSoup(r.text, "html.parser")
    tables = soup.find_all("table")
    if len(tables) < 6:
        return None

    try:
        tasks = _parse_importance_table(tables[0])             # Table 0
        essential_skills = _parse_importance_table(tables[2])  # Table 2
        transferable_skills = _parse_importance_table(tables[3]) # Table 3
        abilities = _parse_importance_table(tables[5])          # Table 5
        career_interests = _parse_interest_table(tables[6]) if len(tables) > 6 else []
        work_styles = _parse_importance_table(tables[8]) if len(tables) > 8 else []
    except (IndexError, AttributeError):
        return None

    return {
        "tasks": tasks,
        "essential_skills": essential_skills,
        "transferable_skills": transferable_skills,
        "abilities": abilities,
        "career_interest_types": career_interests,
        "work_styles_detail": work_styles,
    }


class OnetDetailsScraper:
    def __init__(self, db_path: Path, delay: float = 1.0) -> None:
        self.db_path = db_path
        self.delay = delay
        db_path.parent.mkdir(parents=True, exist_ok=True)
        self._con = sqlite3.connect(str(db_path))
        self._con.executescript(DB_DDL)
        self._con.commit()

    def _already(self, code: str) -> bool:
        return bool(self._con.execute(
            "SELECT 1 FROM onet_details WHERE occ_code=?", (code,)
        ).fetchone())

    def _save(self, code: str, data: dict) -> None:
        self._con.execute("""
            INSERT OR REPLACE INTO onet_details
            (occ_code, tasks, essential_skills, transferable_skills,
             abilities, career_interest_types, work_styles_detail)
            VALUES (?,?,?,?,?,?,?)
        """, (
            code,
            json.dumps(data.get("tasks", [])[:20]),
            json.dumps(data.get("essential_skills", [])[:15]),
            json.dumps(data.get("transferable_skills", [])[:20]),
            json.dumps(data.get("abilities", [])[:20]),
            json.dumps(data.get("career_interest_types", [])),
            json.dumps(data.get("work_styles_detail", [])[:20]),
        ))
        self._con.commit()

    def run(self, occ_codes: list[str], force: bool = False) -> dict:
        todo = [c for c in occ_codes if force or not self._already(c)]
        done = 0
        errors = 0

        with Progress(
            SpinnerColumn(), TextColumn("[progress.description]{task.description}"),
            BarColumn(), MofNCompleteColumn()
        ) as progress:
            t = progress.add_task("O*NET Details", total=len(todo))
            for code in todo:
                progress.update(t, description=f"O*NET details [{code}]", advance=1)
                data = scrape_details(code)
                if data:
                    self._save(code, data)
                    done += 1
                else:
                    errors += 1
                time.sleep(self.delay)

        return {"scraped": done, "errors": errors, "total": len(todo)}

    def stats(self) -> dict:
        row = self._con.execute(
            "SELECT COUNT(*), COUNT(abilities) FROM onet_details WHERE abilities != '[]'"
        ).fetchone()
        return {"occupations": row[0], "with_abilities": row[1]}
