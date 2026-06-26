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

from .models import (
    Ability,
    AlternateTitle,
    EducationLevel,
    Interest,
    Knowledge,
    Occupation,
    Skill,
    Task,
    TechSkill,
    WorkActivity,
    WorkContext,
    WorkStyle,
    WorkValue,
)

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

        import time as _time
        buffer = io.BytesIO()
        total = 0
        for attempt in range(5):
            downloaded = buffer.tell()
            hdrs = {"Range": f"bytes={downloaded}-"} if downloaded else {}
            try:
                response = requests.get(DB_URL, stream=True, timeout=120, headers=hdrs)
                if response.status_code == 416:
                    break  # already have everything
                response.raise_for_status()
                if not total:
                    cr = response.headers.get("Content-Range", "")
                    total = (int(cr.split("/")[-1]) if "/" in cr
                             else int(response.headers.get("content-length") or 0))
                with Progress(SpinnerColumn(), TextColumn("[progress.description]{task.description}"),
                              BarColumn(), TextColumn("{task.completed}/{task.total} bytes"),
                              TimeElapsedColumn()) as progress:
                    task = progress.add_task(
                        f"Downloading O*NET (attempt {attempt+1})",
                        total=total or None, completed=downloaded,
                    )
                    for chunk in response.iter_content(chunk_size=1024 * 256):
                        if not chunk:
                            continue
                        buffer.write(chunk)
                        progress.update(task, advance=len(chunk))
                break
            except Exception:
                if attempt == 4:
                    raise
                _time.sleep(4 * (attempt + 1))

        buffer.seek(0)
        version = _parse_version_from_name(Path(response.url).name or Path(DB_URL).name)
        occupations = []
        skill_rows: dict[str, list[dict[str, str]]] = defaultdict(list)
        knowledge_rows: dict[str, list[dict[str, str]]] = defaultdict(list)
        ability_rows: dict[str, list[dict[str, str]]] = defaultdict(list)
        work_rows: dict[str, list[dict[str, str]]] = defaultdict(list)
        tasks: dict[str, list[dict[str, str]]] = defaultdict(list)
        tech_rows: dict[str, list[dict[str, str]]] = defaultdict(list)
        work_style_rows: dict[str, list[dict[str, str]]] = defaultdict(list)
        work_value_rows: dict[str, list[dict[str, str]]] = defaultdict(list)
        interest_rows: dict[str, list[dict[str, str]]] = defaultdict(list)
        job_zones: dict[str, int] = {}
        alternate_title_rows: dict[str, list[dict[str, str]]] = defaultdict(list)
        tools_used_rows: dict[str, list[str]] = defaultdict(list)
        related_rows: dict[str, list[str]] = defaultdict(list)
        bright_rows: set[str] = set()
        work_context_rows: dict[str, list[dict]] = defaultdict(list)
        edu_rows: dict[str, list[dict]] = defaultdict(list)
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
                    elif basename == "Work Styles.txt":
                        for row in rows:
                            if _text(row.get("Scale ID")) == "IM":
                                work_style_rows[_text(row.get("O*NET-SOC Code"))].append(row)
                    elif basename == "Work Values.txt":
                        for row in rows:
                            if _text(row.get("Scale ID")) == "EX":
                                work_value_rows[_text(row.get("O*NET-SOC Code"))].append(row)
                    elif basename == "Interests.txt":
                        for row in rows:
                            if _text(row.get("Scale ID")) == "OI":
                                interest_rows[_text(row.get("O*NET-SOC Code"))].append(row)
                    elif basename == "Job Zones.txt":
                        for row in rows:
                            code = _text(row.get("O*NET-SOC Code"))
                            job_zones[code] = int(_float(row.get("Job Zone")))
                    elif basename == "Alternate Titles.txt":
                        for row in rows:
                            alternate_title_rows[_text(row.get("O*NET-SOC Code"))].append(row)
                    elif basename == "Tools Used.txt":
                        for row in rows:
                            tools_used_rows[_text(row.get("O*NET-SOC Code"))].append(_text(row.get("Example")))
                    elif basename == "Related Occupations.txt":
                        for row in rows:
                            related_rows[_text(row.get("O*NET-SOC Code"))].append(
                                _text(row.get("Related O*NET-SOC Code"))
                            )
                    elif basename == "Bright Outlook Occupations.txt":
                        for row in rows:
                            bright_rows.add(_text(row.get("O*NET-SOC Code")))
                    elif basename == "Work Context.txt":
                        for row in rows:
                            if _text(row.get("Scale ID")) in ("CX", "CT"):
                                work_context_rows[_text(row.get("O*NET-SOC Code"))].append(row)
                    elif basename in ("Education, Training, and Experience.txt",
                                      "Education, Training, and Experience Categories.txt"):
                        for row in rows:
                            edu_rows[_text(row.get("O*NET-SOC Code"))].append(row)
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

        def attach_simple_scored(
            items: dict[str, list[dict[str, str]]],
            occ_map: dict[str, "Occupation"],
            kind: str,
        ) -> None:
            cls_map = {
                "work_styles": WorkStyle,
                "work_values": WorkValue,
                "interests": Interest,
            }
            cls = cls_map[kind]
            for code, rows in items.items():
                occ = occ_map.get(code)
                if occ is None:
                    continue
                target = getattr(occ, kind)
                for row in rows:
                    score = _float(row.get("Data Value"))
                    if kind == "work_styles":
                        target.append(cls(
                            element_id=_text(row.get("Element ID")),
                            name=_text(row.get("Element Name")),
                            importance=score,
                        ))
                    else:
                        target.append(cls(
                            element_id=_text(row.get("Element ID")),
                            name=_text(row.get("Element Name")),
                            score=score,
                        ))

        def attach_job_zones(
            items: dict[str, int],
            occ_map: dict[str, "Occupation"],
        ) -> None:
            for code, zone in items.items():
                occ = occ_map.get(code)
                if occ is not None:
                    occ.job_zone = zone

        def attach_alternate_titles(
            items: dict[str, list[dict[str, str]]],
            occ_map: dict[str, "Occupation"],
        ) -> None:
            for code, rows in items.items():
                occ = occ_map.get(code)
                if occ is None:
                    continue
                for row in rows:
                    occ.alternate_titles.append(AlternateTitle(
                        title=_text(row.get("Alternate Title")),
                        short_title=_text(row.get("Short Title")),
                    ))

        def attach_tools_used(
            items: dict[str, list[str]],
            occ_map: dict[str, "Occupation"],
        ) -> None:
            for code, examples in items.items():
                occ = occ_map.get(code)
                if occ is None:
                    continue
                seen: set[str] = set()
                for example in examples:
                    if not example or example in seen:
                        continue
                    seen.add(example)
                    occ.tools_used.append(example)

        def attach_related_occupations(
            items: dict[str, list[str]],
            occ_map: dict[str, "Occupation"],
        ) -> None:
            for code, related_codes in items.items():
                occ = occ_map.get(code)
                if occ is None:
                    continue
                seen: set[str] = set()
                for related_code in related_codes:
                    if not related_code or related_code in seen:
                        continue
                    seen.add(related_code)
                    occ.related_soc_codes.append(related_code)

        attach_scored(skill_rows, occupations_by_code, "skills")
        attach_scored(knowledge_rows, occupations_by_code, "knowledge")
        attach_scored(ability_rows, occupations_by_code, "abilities")
        attach_scored(work_rows, occupations_by_code, "work_activities")
        attach_tasks(tasks, occupations_by_code)
        attach_tech(tech_rows, occupations_by_code)
        attach_simple_scored(work_style_rows, occupations_by_code, "work_styles")
        attach_simple_scored(work_value_rows, occupations_by_code, "work_values")
        attach_simple_scored(interest_rows, occupations_by_code, "interests")
        attach_job_zones(job_zones, occupations_by_code)
        attach_alternate_titles(alternate_title_rows, occupations_by_code)
        attach_tools_used(tools_used_rows, occupations_by_code)
        attach_related_occupations(related_rows, occupations_by_code)

        for code, rows in work_context_rows.items():
            occ = occupations_by_code.get(code)
            if occ:
                for row in rows:
                    occ.work_context.append(WorkContext(
                        element_id=_text(row.get("Element ID")),
                        name=_text(row.get("Element Name")),
                        score=_float(row.get("Data Value")),
                        scale_id=_text(row.get("Scale ID")),
                    ))

        for code, rows in edu_rows.items():
            occ = occupations_by_code.get(code)
            if occ:
                for row in rows:
                    cat = _text(row.get("Scale Name") or row.get("Scale ID"))
                    name = _text(row.get("Category") or row.get("Element Name"))
                    pct = _float(row.get("Data Value"))
                    if name:
                        occ.education_levels.append(EducationLevel(
                            category=cat, name=name, pct_responding=pct,
                        ))

        self.cache.clear()
        self.cache.set("occupations", list(occupations_by_code.values()))
        self.cache.set("skills", skill_rows)
        self.cache.set("knowledge", knowledge_rows)
        self.cache.set("abilities", ability_rows)
        self.cache.set("work_activities", work_rows)
        self.cache.set("tasks", tasks)
        self.cache.set("tech_skills", tech_rows)
        self.cache.set("work_styles", work_style_rows)
        self.cache.set("work_values", work_value_rows)
        self.cache.set("interests", interest_rows)
        self.cache.set("job_zones", job_zones)
        self.cache.set("alternate_titles", alternate_title_rows)
        self.cache.set("tools_used", tools_used_rows)
        self.cache.set("related_occupations", related_rows)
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
