from __future__ import annotations

import csv
import io
import zipfile
from collections import defaultdict
from pathlib import Path
from typing import Any

import requests
from diskcache import Cache
from rich.progress import BarColumn, Progress, SpinnerColumn, TextColumn, TimeElapsedColumn

from .models import Ability, Occupation, Skill, Knowledge, WorkActivity, Task, TechSkill

DB_URL = "https://www.onetcenter.org/dl_files/database/db_29_0_text.zip"


def _text(value: Any) -> str:
    return "" if value is None else str(value).strip()


def _float(value: Any, default: float = 0.0) -> float:
    try:
        if value is None:
            return default
        text = str(value).strip()
        if not text:
            return default
        return float(text)
    except ValueError:
        return default


def _bool(value: Any) -> bool:
    return str(value).strip().lower() in {"y", "yes", "true", "1"}


def _parse_version_from_name(name: str) -> str:
    stem = Path(name).stem
    if stem.startswith("db_") and stem.endswith("_text"):
        return stem[3:-5].replace("_", ".")
    return stem


def _read_rows(zf: zipfile.ZipFile, member: str) -> list[dict[str, str]]:
    with zf.open(member) as fh:
        wrapper = io.TextIOWrapper(fh, encoding="utf-8-sig", newline="")
        reader = csv.reader(wrapper, delimiter="\t")
        rows = list(reader)
    if not rows:
        return []
    headers = rows[0]
    return [dict(zip(headers, row)) for row in rows[1:] if any(cell.strip() for cell in row)]


class OnetDatabase:
    def __init__(self, cache_dir: Path):
        self.cache_dir = Path(cache_dir)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.cache = Cache(self.cache_dir)

    def version(self) -> str:
        version = self.cache.get("db_version")
        return version or ""

    def download(self, force: bool = False) -> None:
        if not force and self.cache.get("occupations"):
            return

        response = requests.get(DB_URL, stream=True, timeout=120)
        response.raise_for_status()
        total = int(response.headers.get("content-length") or 0)
        buffer = io.BytesIO()

        with Progress(
            SpinnerColumn(),
            TextColumn("[progress.description]{task.description}"),
            BarColumn(),
            TextColumn("{task.completed}/{task.total} bytes"),
            TimeElapsedColumn(),
        ) as progress:
            task = progress.add_task("Downloading O*NET database", total=total or None)
            for chunk in response.iter_content(chunk_size=1024 * 256):
                if not chunk:
                    continue
                buffer.write(chunk)
                progress.update(task, advance=len(chunk))

        buffer.seek(0)
        version = _parse_version_from_name(Path(response.url).name or Path(DB_URL).name)
        occupations = []
        skill_rows: dict[str, list[dict[str, str]]] = defaultdict(list)
        knowledge_rows: dict[str, list[dict[str, str]]] = defaultdict(list)
        ability_rows: dict[str, list[dict[str, str]]] = defaultdict(list)
        work_rows: dict[str, list[dict[str, str]]] = defaultdict(list)
        tasks: dict[str, list[dict[str, str]]] = defaultdict(list)
        tech_rows: dict[str, list[dict[str, str]]] = defaultdict(list)
        bright_rows: set[str] = set()

        with zipfile.ZipFile(buffer) as zf:
            with Progress(
                SpinnerColumn(),
                TextColumn("[progress.description]{task.description}"),
                BarColumn(),
                TimeElapsedColumn(),
            ) as progress:
                members = [name for name in zf.namelist() if name.endswith(".txt")]
                task = progress.add_task("Parsing O*NET files", total=len(members))
                for member in members:
                    basename = Path(member).name
                    rows = _read_rows(zf, member)
                    if basename == "Occupation Data.txt":
                        occupations = rows
                    elif basename == "Skills.txt":
                        for row in rows:
                            skill_rows[_text(row.get("O*NET-SOC Code"))].append(row)
                    elif basename == "Knowledge.txt":
                        for row in rows:
                            knowledge_rows[_text(row.get("O*NET-SOC Code"))].append(row)
                    elif basename == "Abilities.txt":
                        for row in rows:
                            ability_rows[_text(row.get("O*NET-SOC Code"))].append(row)
                    elif basename == "Work Activities.txt":
                        for row in rows:
                            work_rows[_text(row.get("O*NET-SOC Code"))].append(row)
                    elif basename == "Task Statements.txt":
                        for row in rows:
                            tasks[_text(row.get("O*NET-SOC Code"))].append(row)
                    elif basename == "Technology Skills.txt":
                        for row in rows:
                            tech_rows[_text(row.get("O*NET-SOC Code"))].append(row)
                    elif basename == "Bright Outlook Occupations.txt":
                        for row in rows:
                            bright_rows.add(_text(row.get("O*NET-SOC Code")))
                    progress.advance(task)

        occupations_by_code: dict[str, Occupation] = {}
        for row in occupations:
            code = _text(row.get("O*NET-SOC Code") or row.get("SOC Code"))
            title = _text(
                row.get("Occupation") or row.get("Occupation Title") or row.get("Title")
            )
            occupations_by_code[code] = Occupation(
                code=code,
                title=title,
                description=_text(row.get("Description")),
                bright_outlook=code in bright_rows,
            )

        def attach_scored(
            items: dict[str, list[dict[str, str]]],
            occ_map: dict[str, "Occupation"],
            kind: str,
        ) -> None:
            """Attach rated elements (skills/knowledge/abilities/work_activities).
            O*NET has two rows per element per occupation: one for IM (importance)
            and one for LV (level). We merge them into a single object.
            """
            cls_map = {"skills": Skill, "knowledge": Knowledge,
                       "abilities": Ability, "work_activities": WorkActivity}
            list_attr = {"skills": "skills", "knowledge": "knowledge",
                         "abilities": "abilities", "work_activities": "work_activities"}
            for code, rows in items.items():
                occ = occ_map.get(code)
                if occ is None:
                    continue
                merged: dict[str, dict] = {}
                for row in rows:
                    eid = _text(row.get("Element ID"))
                    if eid not in merged:
                        merged[eid] = {
                            "element_id": eid,
                            "name": _text(row.get("Element Name")),
                            "importance": 0.0,
                            "level": 0.0,
                        }
                    scale = _text(row.get("Scale ID"))
                    val = _float(row.get("Data Value"))
                    if scale == "IM":
                        merged[eid]["importance"] = val
                    elif scale == "LV":
                        merged[eid]["level"] = val
                cls = cls_map[kind]
                target = getattr(occ, list_attr[kind])
                for m in merged.values():
                    if kind in ("skills", "knowledge", "abilities"):
                        target.append(cls(**m, description=""))
                    else:
                        target.append(cls(**m))

        def attach_tasks(
            items: dict[str, list[dict[str, str]]],
            occ_map: dict[str, "Occupation"],
        ) -> None:
            for code, rows in items.items():
                occ = occ_map.get(code)
                if occ is None:
                    continue
                for row in rows:
                    occ.tasks.append(Task(
                        task_id=_text(row.get("Task ID")),
                        description=_text(row.get("Task")),
                        task_type=_text(row.get("Task Type")),
                        incumbents_responding=_float(row.get("Incumbents Responding")),
                    ))

        def attach_tech(
            items: dict[str, list[dict[str, str]]],
            occ_map: dict[str, "Occupation"],
        ) -> None:
            for code, rows in items.items():
                occ = occ_map.get(code)
                if occ is None:
                    continue
                seen: set[str] = set()
                for row in rows:
                    key = _text(row.get("Commodity Code")) + _text(row.get("Example"))
                    if key in seen:
                        continue
                    seen.add(key)
                    occ.tech_skills.append(TechSkill(
                        commodity_code=_text(row.get("Commodity Code")),
                        commodity_title=_text(row.get("Commodity Title")),
                        example=_text(row.get("Example")),
                        hot_tech=_bool(row.get("Hot Technology")),
                    ))

        attach_scored(skill_rows, occupations_by_code, "skills")
        attach_scored(knowledge_rows, occupations_by_code, "knowledge")
        attach_scored(ability_rows, occupations_by_code, "abilities")
        attach_scored(work_rows, occupations_by_code, "work_activities")
        attach_tasks(tasks, occupations_by_code)
        attach_tech(tech_rows, occupations_by_code)

        self.cache.clear()
        self.cache.set("occupations", list(occupations_by_code.values()))
        self.cache.set("skills", skill_rows)
        self.cache.set("knowledge", knowledge_rows)
        self.cache.set("abilities", ability_rows)
        self.cache.set("work_activities", work_rows)
        self.cache.set("tasks", tasks)
        self.cache.set("tech_skills", tech_rows)
        self.cache.set("bright_outlook", bright_rows)
        self.cache.set("db_version", version)

    def get_all_occupations(self) -> list[Occupation]:
        occupations = self.cache.get("occupations") or []
        return list(occupations)

    def get_occupation(self, code: str) -> Occupation | None:
        for occupation in self.get_all_occupations():
            if occupation.code == code:
                return occupation
        return None
