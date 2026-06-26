"""
Job preview video discovery.
Sources (in priority order):
1. CareerOneStop API (DOL) — requires free API key (CAREERONESTOP_USER_ID + CAREERONESTOP_TOKEN)
2. YouTube search metadata via yt-dlp (no API key, metadata only, no download)
"""
from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import time
from pathlib import Path

import requests
from rich.console import Console
from rich.progress import Progress, SpinnerColumn, TextColumn, BarColumn

console = Console()

DB_SCHEMA = """
CREATE TABLE IF NOT EXISTS job_videos (
    id          TEXT PRIMARY KEY,
    occ_title   TEXT,
    query       TEXT,
    source      TEXT,
    video_title TEXT,
    url         TEXT,
    thumbnail   TEXT,
    duration    TEXT,
    description TEXT,
    scraped_at  TEXT DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_vids_title ON job_videos(occ_title);
"""

_SESSION = requests.Session()
_SESSION.headers.update({"User-Agent": "SkillsIntelBot/1.0"})


def _careeronestop_videos(title: str, user_id: str, token: str) -> list[dict]:
    """Fetch job preview videos from the DOL CareerOneStop API (free with key)."""
    url = f"https://api.careeronestop.org/v1/jobvideos/{user_id}/{requests.utils.quote(title)}/0/0/0/5"
    try:
        r = _SESSION.get(url, headers={"Authorization": f"Bearer {token}"}, timeout=15)
        r.raise_for_status()
        data = r.json()
        videos = []
        for v in data.get("Videos", []):
            videos.append({
                "id": f"cos::{v.get('VideoId','')}",
                "source": "careeronestop",
                "video_title": v.get("VideoTitle", title),
                "url": v.get("VideoURL", ""),
                "thumbnail": v.get("ThumbnailURL", ""),
                "duration": str(v.get("Duration", "")),
                "description": v.get("VideoDescription", ""),
            })
        return videos
    except Exception:
        return []


def _youtube_search(query: str, max_results: int = 3) -> list[dict]:
    """
    Search YouTube for job preview videos using yt-dlp (metadata only, no download).
    Requires yt-dlp installed: pip install yt-dlp
    """
    try:
        result = subprocess.run(
            ["yt-dlp", "--dump-json", "--flat-playlist", "--no-warnings",
             f"ytsearch{max_results}:{query}"],
            capture_output=True, text=True, timeout=30,
        )
        if result.returncode != 0:
            return []
        videos = []
        for line in result.stdout.strip().splitlines():
            if not line:
                continue
            try:
                v = json.loads(line)
                videos.append({
                    "id": f"yt::{v.get('id','')}",
                    "source": "youtube",
                    "video_title": v.get("title", ""),
                    "url": f"https://www.youtube.com/watch?v={v.get('id','')}",
                    "thumbnail": v.get("thumbnail", ""),
                    "duration": str(v.get("duration", "")),
                    "description": v.get("description", "")[:500] if v.get("description") else "",
                })
            except json.JSONDecodeError:
                continue
        return videos
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return []


class VideoScraper:
    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self._cos_user = os.environ.get("CAREERONESTOP_USER_ID", "")
        self._cos_token = os.environ.get("CAREERONESTOP_TOKEN", "")
        db_path.parent.mkdir(parents=True, exist_ok=True)
        self._con = sqlite3.connect(str(db_path))
        self._con.executescript(DB_SCHEMA)
        self._con.commit()

    def _save(self, occ_title: str, query: str, video: dict) -> bool:
        try:
            self._con.execute("""
                INSERT OR IGNORE INTO job_videos
                (id, occ_title, query, source, video_title, url, thumbnail, duration, description)
                VALUES (?,?,?,?,?,?,?,?,?)
            """, (video["id"], occ_title, query, video["source"],
                  video["video_title"], video["url"], video["thumbnail"],
                  video["duration"], video["description"]))
            self._con.commit()
            return self._con.total_changes > 0
        except sqlite3.Error:
            return False

    def run(self, titles: list[str], delay: float = 2.0) -> dict:
        new_count = 0
        queries = [(t, f"{t} day in the life career") for t in titles]

        with Progress(SpinnerColumn(), TextColumn("[progress.description]{task.description}"),
                      BarColumn(), TextColumn("{task.completed}/{task.total}")) as progress:
            task = progress.add_task("Fetching videos", total=len(queries))
            for occ_title, query in queries:
                progress.update(task, description=f"Videos: {occ_title[:35]}")

                videos: list[dict] = []
                if self._cos_user and self._cos_token:
                    videos = _careeronestop_videos(occ_title, self._cos_user, self._cos_token)
                if not videos:
                    videos = _youtube_search(query, max_results=3)

                for v in videos:
                    if self._save(occ_title, query, v):
                        new_count += 1

                progress.advance(task)
                time.sleep(delay)

        return {"new": new_count, "total_titles": len(titles)}

    def stats(self) -> dict:
        cur = self._con.cursor()
        row = cur.execute("SELECT COUNT(*), COUNT(DISTINCT occ_title) FROM job_videos").fetchone()
        by_src = dict(cur.execute(
            "SELECT source, COUNT(*) FROM job_videos GROUP BY source"
        ).fetchall())
        return {"total_videos": row[0], "titles_covered": row[1], "by_source": by_src}
