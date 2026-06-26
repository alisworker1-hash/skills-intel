from __future__ import annotations

import csv
import json
from pathlib import Path

from ._onet.models import Occupation


def _yaml_quote(value: str) -> str:
    text = "" if value is None else str(value)
    if text == "":
        return '""'
    if any(ch in text for ch in [":", "#", "\n", '"', "'"] ) or text.strip() != text:
        return json.dumps(text)
    return text


class Exporter:
    def __init__(self, occupations: list[Occupation]):
        self.occupations = occupations

    def _selected(self, occupations: list[Occupation] | None = None) -> list[Occupation]:
        return self.occupations if occupations is None else occupations

    def to_json(self, path: Path, occupations: list[Occupation] | None = None) -> None:
        data = [occ.to_dict() for occ in self._selected(occupations)]
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, indent=2), encoding="utf-8")

    def to_csv(self, path: Path, occupations: list[Occupation] | None = None) -> None:
        rows = self._selected(occupations)
        headers = ["code", "title", "description"]
        for i in range(1, 11):
            headers += [f"skill_{i}_name", f"skill_{i}_importance"]
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(fh, fieldnames=headers)
            writer.writeheader()
            for occ in rows:
                row = {"code": occ.code, "title": occ.title, "description": occ.description}
                for idx, skill in enumerate(occ.top_skills[:10], start=1):
                    row[f"skill_{idx}_name"] = skill.name
                    row[f"skill_{idx}_importance"] = f"{skill.importance}"
                writer.writerow(row)

    def to_hermes(self, path: Path, occupations: list[Occupation] | None = None) -> None:
        path.mkdir(parents=True, exist_ok=True)
        for occ in self._selected(occupations):
            lines = [
                f"title: {_yaml_quote(occ.title)}",
                f"description: {_yaml_quote(occ.description)}",
                "skills:",
            ]
            for skill in occ.skills:
                lines.extend(
                    [
                        "  - name: " + _yaml_quote(skill.name),
                        f"    importance: {skill.importance}",
                        f"    level: {skill.level}",
                    ]
                )
            lines.append("knowledge:")
            for knowledge in occ.knowledge:
                lines.extend(
                    [
                        "  - name: " + _yaml_quote(knowledge.name),
                        f"    importance: {knowledge.importance}",
                        f"    level: {knowledge.level}",
                    ]
                )
            lines.append("tasks:")
            for task in occ.tasks:
                lines.append("  - " + _yaml_quote(task.description))
            (path / f"{occ.code}.yaml").write_text("\n".join(lines) + "\n", encoding="utf-8")

    def skill_matrix(self, path: Path) -> None:
        skills = sorted({skill.name for occ in self.occupations for skill in occ.skills})
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", newline="", encoding="utf-8") as fh:
            writer = csv.writer(fh)
            writer.writerow(["code", "title", *skills])
            for occ in self.occupations:
                importance = {skill.name: skill.importance for skill in occ.skills}
                writer.writerow([occ.code, occ.title, *[importance.get(name, 0) for name in skills]])
