"""
Data models for O*NET occupational data.
All scores are 0-7 scale (O*NET standard) unless noted.
"""

from __future__ import annotations
from dataclasses import dataclass, field
from typing import Optional


@dataclass
class ScoreItem:
    """A rated element (skill, knowledge, ability, etc.) for an occupation."""
    element_id: str
    element_name: str
    scale: str              # "IM" = importance, "LV" = level
    score: float
    suppress: str = "N"

    @property
    def importance(self) -> Optional[float]:
        return self.score if self.scale == "IM" else None

    @property
    def level(self) -> Optional[float]:
        return self.score if self.scale == "LV" else None


@dataclass
class Skill:
    element_id: str
    name: str
    description: str = ""
    importance: float = 0.0
    level: float = 0.0


@dataclass
class Knowledge:
    element_id: str
    name: str
    description: str = ""
    importance: float = 0.0
    level: float = 0.0


@dataclass
class Ability:
    element_id: str
    name: str
    description: str = ""
    importance: float = 0.0
    level: float = 0.0


@dataclass
class WorkActivity:
    element_id: str
    name: str
    importance: float = 0.0
    level: float = 0.0


@dataclass
class Task:
    task_id: str
    description: str
    task_type: str = ""         # "Core" | "Supplemental"
    incumbents_responding: float = 0.0


@dataclass
class TechSkill:
    """Software/technology tool associated with an occupation."""
    commodity_code: str
    commodity_title: str
    example: str = ""
    hot_tech: bool = False


@dataclass
class Occupation:
    """Full O*NET occupation record with all associated skill data."""
    code: str                           # SOC code e.g. "43-9061.00"
    title: str
    description: str = ""
    # Bright Outlook / Green job flags
    bright_outlook: bool = False
    green: bool = False

    skills: list[Skill] = field(default_factory=list)
    knowledge: list[Knowledge] = field(default_factory=list)
    abilities: list[Ability] = field(default_factory=list)
    work_activities: list[WorkActivity] = field(default_factory=list)
    tasks: list[Task] = field(default_factory=list)
    tech_skills: list[TechSkill] = field(default_factory=list)

    @property
    def top_skills(self) -> list[Skill]:
        return sorted(self.skills, key=lambda s: s.importance, reverse=True)[:10]

    @property
    def top_knowledge(self) -> list[Knowledge]:
        return sorted(self.knowledge, key=lambda k: k.importance, reverse=True)[:10]

    @property
    def soc_major_group(self) -> str:
        """Two-digit major group code, e.g. '43' for Office & Admin Support."""
        return self.code[:2]

    def to_dict(self) -> dict:
        return {
            "code": self.code,
            "title": self.title,
            "description": self.description,
            "bright_outlook": self.bright_outlook,
            "skills": [
                {"id": s.element_id, "name": s.name,
                 "importance": s.importance, "level": s.level}
                for s in self.skills
            ],
            "knowledge": [
                {"id": k.element_id, "name": k.name,
                 "importance": k.importance, "level": k.level}
                for k in self.knowledge
            ],
            "abilities": [
                {"id": a.element_id, "name": a.name,
                 "importance": a.importance, "level": a.level}
                for a in self.abilities
            ],
            "work_activities": [
                {"id": w.element_id, "name": w.name, "importance": w.importance}
                for w in self.work_activities
            ],
            "tasks": [
                {"id": t.task_id, "description": t.description,
                 "type": t.task_type}
                for t in self.tasks
            ],
            "tech_skills": [
                {"code": t.commodity_code, "title": t.commodity_title,
                 "example": t.example, "hot_tech": t.hot_tech}
                for t in self.tech_skills
            ],
        }
