from __future__ import annotations

from collections import defaultdict

from ._onet.models import Occupation


SOC_GROUPS = {
    "11": "Management Occupations",
    "13": "Business and Financial Operations Occupations",
    "15": "Computer and Mathematical Occupations",
    "17": "Architecture and Engineering Occupations",
    "19": "Life, Physical, and Social Science Occupations",
    "21": "Community and Social Service Occupations",
    "23": "Legal Occupations",
    "25": "Education, Training, and Library Occupations",
    "27": "Arts, Design, Entertainment, Sports, and Media Occupations",
    "29": "Healthcare Practitioners and Technical Occupations",
    "31": "Healthcare Support Occupations",
    "33": "Protective Service Occupations",
    "35": "Food Preparation and Serving Related Occupations",
    "37": "Building and Grounds Cleaning and Maintenance Occupations",
    "39": "Personal Care and Service Occupations",
    "41": "Sales and Related Occupations",
    "43": "Office and Administrative Support Occupations",
    "45": "Farming, Fishing, and Forestry Occupations",
    "47": "Construction and Extraction Occupations",
    "49": "Installation, Maintenance, and Repair Occupations",
    "51": "Production Occupations",
    "53": "Transportation and Material Moving Occupations",
    "55": "Military Specific Occupations",
}


class SkillsSearch:
    def __init__(self, occupations: list[Occupation]):
        self.occupations = occupations

    def search(self, query: str, top_n: int = 20) -> list[Occupation]:
        """Score occupations by query relevance. Supports multi-word queries:
        exact-phrase matches score higher, plus each word is matched individually.
        """
        q = query.lower().strip()
        words = q.split()
        ranked: list[tuple[int, Occupation]] = []
        for occ in self.occupations:
            score = 0
            title = occ.title.lower()
            desc = occ.description.lower()
            skill_names = " ".join(s.name.lower() for s in occ.skills + occ.knowledge + occ.abilities)
            task_text = " ".join(t.description.lower() for t in occ.tasks)

            # Exact phrase bonuses
            if q in title:
                score += 6
            if q in desc:
                score += 2

            # Per-word scoring
            for word in words:
                if word in title:
                    score += 3
                if word in desc:
                    score += 1
                if word in skill_names:
                    score += 2
                if word in task_text:
                    score += 1

            if score:
                ranked.append((score, occ))
        ranked.sort(key=lambda item: (-item[0], item[1].title.lower(), item[1].code))
        return [occ for _, occ in ranked[:top_n]]

    def by_skill(self, skill_name: str, min_importance: float = 3.0) -> list[Occupation]:
        q = skill_name.lower().strip()
        result = []
        for occ in self.occupations:
            for skill in occ.skills:
                if q in skill.name.lower() and skill.importance >= min_importance:
                    result.append(occ)
                    break
        return result

    def by_soc_group(self, major_group: str) -> list[Occupation]:
        return [occ for occ in self.occupations if occ.soc_major_group == major_group]

    def soc_groups(self) -> dict[str, str]:
        present = sorted({occ.soc_major_group for occ in self.occupations if occ.soc_major_group in SOC_GROUPS})
        return {code: SOC_GROUPS[code] for code in present}

    def skill_taxonomy(self) -> dict[str, list[str]]:
        coverage: dict[str, set[str]] = defaultdict(set)
        for occ in self.occupations:
            for skill in occ.skills:
                if skill.importance >= 3:
                    coverage[skill.name].add(occ.title)
        ordered = sorted(coverage.items(), key=lambda item: (-len(item[1]), item[0].lower()))
        return {name: sorted(list(titles)) for name, titles in ordered}
