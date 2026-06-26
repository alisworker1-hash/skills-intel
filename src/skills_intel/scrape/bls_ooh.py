"""
BLS Occupational Outlook Handbook scraper.
Scrapes every OOH occupation page for: duties, work environment, education,
median pay, job outlook, growth rate, projected openings — plus the printer-
friendly HTML (which we also save as a downloadable text artifact).

Data stored in SQLite table `bls_ooh` alongside the jobs postings DB.
"""
from __future__ import annotations

import re
import sqlite3
import time
from pathlib import Path

import requests
from bs4 import BeautifulSoup
from rich.console import Console
from rich.progress import Progress, SpinnerColumn, TextColumn, BarColumn

console = Console()

_SESSION = requests.Session()
_SESSION.headers.update({
    "User-Agent": ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                   "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
    "Accept-Encoding": "gzip, deflate, br",
})

OOH_BASE = "https://www.bls.gov"
OOH_AZ = "https://www.bls.gov/ooh/a-z-index.htm"

DB_SCHEMA = """
CREATE TABLE IF NOT EXISTS bls_ooh (
    url             TEXT PRIMARY KEY,
    slug            TEXT,
    category        TEXT,
    title           TEXT,
    summary         TEXT,
    duties          TEXT,
    work_env        TEXT,
    education       TEXT,
    pay_median      TEXT,
    pay_annual_usd  INTEGER,
    growth_pct      REAL,
    outlook_label   TEXT,
    projected_openings TEXT,
    full_text       TEXT,
    pdf_text        TEXT,
    scraped_at      TEXT DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS ooh_alternate_titles (
    url     TEXT,
    title   TEXT,
    PRIMARY KEY (url, title)
);
"""


def _discover_ooh_urls() -> dict[str, str]:
    """Return {url: canonical_title} for every unique OOH occupation page."""
    r = _SESSION.get(OOH_AZ, timeout=20)
    r.raise_for_status()
    soup = BeautifulSoup(r.text, "html.parser")
    seen: dict[str, str] = {}
    for a in soup.find_all("a", href=True):
        href = a["href"]
        if "/ooh/" not in href or not href.endswith(".htm"):
            continue
        skip = ("index", "home", "faq", "map", "print", "about", "finder", "how-to", "site")
        if any(s in href for s in skip):
            continue
        full = OOH_BASE + href if href.startswith("/") else href
        text = a.get_text(strip=True)
        # Keep first (canonical) title per URL
        if full not in seen and text:
            seen[full] = text
    return seen


def _parse_ooh_page(url: str, title: str) -> dict:
    """Scrape a single OOH occupation page and return structured data."""
    try:
        r = _SESSION.get(url, timeout=20)
        r.raise_for_status()
    except Exception:
        return {}

    soup = BeautifulSoup(r.text, "html.parser")

    def _section(heading_text: str) -> str:
        for tag in soup.find_all(["h2", "h3"]):
            if heading_text.lower() in tag.get_text(strip=True).lower():
                parts = []
                for sib in tag.find_next_siblings():
                    if sib.name in ("h2", "h3"):
                        break
                    parts.append(sib.get_text(" ", strip=True))
                return " ".join(parts)[:3000]
        return ""

    # Median pay — look for the quickfacts table
    pay_text = ""
    pay_usd = None
    for td in soup.select("table.qf-table td, div.bls-ooh-summary td"):
        t = td.get_text(strip=True)
        if "$" in t and "," in t:
            pay_text = t
            m = re.search(r"\$([\d,]+)", t.replace(" ", ""))
            if m:
                try:
                    pay_usd = int(m.group(1).replace(",", ""))
                except ValueError:
                    pass
            break

    # Growth and outlook — look for "X% (faster/slower than average)"
    growth_pct = None
    outlook_label = ""
    growth_text = _section("Job Outlook")
    if not growth_text:
        growth_text = _section("Employment")
    m = re.search(r"([\-\+]?\d+(?:\.\d+)?)\s*%", growth_text)
    if m:
        try:
            growth_pct = float(m.group(1))
        except ValueError:
            pass
    for label in ["Much faster than average", "Faster than average", "As fast as average",
                  "Slower than average", "Little or no change", "Decline"]:
        if label.lower() in growth_text.lower():
            outlook_label = label
            break

    # Projected openings
    openings = ""
    m2 = re.search(r"([\d,]+)\s*openings", growth_text, re.IGNORECASE)
    if m2:
        openings = m2.group(1)

    # Full page text
    body = soup.find("div", id="bodytext") or soup.find("main") or soup.body
    full_text = body.get_text(" ", strip=True)[:8000] if body else ""

    # Slug and category from URL
    parts = url.rstrip("/").split("/ooh/")[-1].rstrip(".htm").split("/")
    category = parts[0] if len(parts) > 1 else ""
    slug = parts[-1].replace(".htm", "") if parts else ""

    # Summary — first paragraph after the title
    summary = ""
    for p in soup.select("p"):
        t = p.get_text(strip=True)
        if len(t) > 80:
            summary = t[:500]
            break

    return {
        "url": url,
        "slug": slug,
        "category": category,
        "title": title,
        "summary": summary,
        "duties": _section("What") or _section("Duties"),
        "work_env": _section("Work Environment"),
        "education": _section("How to Become") or _section("Education"),
        "pay_median": pay_text,
        "pay_annual_usd": pay_usd,
        "growth_pct": growth_pct,
        "outlook_label": outlook_label,
        "projected_openings": openings,
        "full_text": full_text,
        "pdf_text": "",
    }


def _get_printer_text(url: str) -> str:
    """Fetch the printer-friendly version and extract clean text (serves as PDF substitute)."""
    # BLS printer-friendly URL: same URL but with -print before .htm
    # e.g. .../secretaries-and-administrative-assistants.htm
    #    → .../secretaries-and-administrative-assistants-print.htm
    print_url = url.replace(".htm", "-print.htm")
    try:
        r = _SESSION.get(print_url, timeout=20)
        r.raise_for_status()
        soup = BeautifulSoup(r.text, "html.parser")
        body = soup.find("div", id="bodytext") or soup.body
        return body.get_text(" ", strip=True)[:12000] if body else ""
    except Exception:
        return ""


class BLSOOHScraper:
    def __init__(self, db_path: Path, delay: float = 1.2) -> None:
        self.db_path = db_path
        self.delay = delay
        db_path.parent.mkdir(parents=True, exist_ok=True)
        self._con = sqlite3.connect(str(db_path))
        self._con.executescript(DB_SCHEMA)
        self._con.commit()

    def _already_scraped(self, url: str) -> bool:
        row = self._con.execute("SELECT 1 FROM bls_ooh WHERE url=?", (url,)).fetchone()
        return row is not None

    def _save(self, data: dict) -> None:
        self._con.execute("""
            INSERT OR REPLACE INTO bls_ooh
            (url, slug, category, title, summary, duties, work_env, education,
             pay_median, pay_annual_usd, growth_pct, outlook_label,
             projected_openings, full_text, pdf_text)
            VALUES (:url,:slug,:category,:title,:summary,:duties,:work_env,
                    :education,:pay_median,:pay_annual_usd,:growth_pct,
                    :outlook_label,:projected_openings,:full_text,:pdf_text)
        """, data)
        self._con.commit()

    def run(self, force: bool = False) -> dict:
        console.print("Discovering OOH occupation URLs...")
        urls = _discover_ooh_urls()
        unique_urls = {url: title for url, title in urls.items()}
        console.print(f"Found [bold]{len(unique_urls)}[/] unique OOH occupation pages")

        new_count = 0
        skip_count = 0

        with Progress(SpinnerColumn(), TextColumn("[progress.description]{task.description}"), BarColumn(),
                      TextColumn("{task.completed}/{task.total}")) as progress:
            task = progress.add_task("Scraping BLS OOH", total=len(unique_urls))
            for url, title in unique_urls.items():
                progress.update(task, description=f"{title[:40]}")
                if not force and self._already_scraped(url):
                    skip_count += 1
                    progress.advance(task)
                    continue

                data = _parse_ooh_page(url, title)
                if not data:
                    progress.advance(task)
                    continue

                # Get printer-friendly text (rich full text, no images)
                time.sleep(self.delay * 0.5)
                data["pdf_text"] = _get_printer_text(url)

                self._save(data)
                new_count += 1
                progress.advance(task)
                time.sleep(self.delay)

        return {"new": new_count, "skipped": skip_count, "total": len(unique_urls)}

    def stats(self) -> dict:
        cur = self._con.cursor()
        row = cur.execute("SELECT COUNT(*), COUNT(pay_annual_usd), AVG(pay_annual_usd) FROM bls_ooh").fetchone()
        by_cat = cur.execute(
            "SELECT category, COUNT(*) FROM bls_ooh GROUP BY category ORDER BY 2 DESC LIMIT 10"
        ).fetchall()
        outlook = cur.execute(
            "SELECT outlook_label, COUNT(*) FROM bls_ooh WHERE outlook_label!='' GROUP BY outlook_label ORDER BY 2 DESC"
        ).fetchall()
        return {
            "total_pages": row[0],
            "with_pay": row[1],
            "avg_pay": round(row[2] or 0),
            "by_category": dict(by_cat),
            "by_outlook": dict(outlook),
        }

    def export_csv(self, path: Path) -> None:
        cur = self._con.cursor()
        rows = cur.execute("""
            SELECT slug, category, title, summary, pay_median, pay_annual_usd,
                   growth_pct, outlook_label, projected_openings
            FROM bls_ooh ORDER BY category, title
        """).fetchall()
        import csv
        cols = [d[0] for d in cur.description]
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(cols)
            w.writerows(rows)
