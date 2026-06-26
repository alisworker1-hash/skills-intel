# skills-intel

Open-source occupational skills intelligence from the US Department of Labor O*NET database.

**1,016 occupations · 35 skill dimensions · Tasks, knowledge areas & tech tools · Zero credentials needed**

```bash
pip install skills-intel
```

---

## What it is

A Python library (and CLI) that downloads the full [O*NET](https://www.onetcenter.org/) occupational database, parses it into structured objects, and makes it queryable and exportable — for use in AI agents, career tools, HR systems, and business automation.

Every occupation includes:
- **Skills** — 35 cross-cutting dimensions (Active Listening, Critical Thinking, etc.) with importance + proficiency level scores
- **Knowledge areas** — 33 domains (Computers, Law, Customer Service, etc.)
- **Work activities** — what people actually do all day
- **Tasks** — specific task statements from real incumbents
- **Tech skills** — software and tools required
- **Bright Outlook** — fast-growing / in-demand flag

Data is cached locally after first download (~13 MB). No API key required.

---

## Quickstart

```python
from skills_intel import SkillsIntelligence

si = SkillsIntelligence()  # downloads O*NET on first run, cached thereafter

# Search across all 1,016 occupations
results = si.search.search("office manager", top_n=5)
for occ in results:
    print(occ.code, occ.title)
    for skill in occ.top_skills[:3]:
        print(f"  {skill.name}: {skill.importance:.1f} importance / {skill.level:.1f} level")

# Find all occupations that heavily require a skill
listeners = si.search.by_skill("Active Listening", min_importance=4.0)
print(f"{len(listeners)} occupations require Active Listening >= 4.0")

# Browse by SOC major group (group 43 = Office & Admin Support, 55 occupations)
admin = si.search.by_soc_group("43")

# Full skill taxonomy: skills ranked by how many occupations require them
taxonomy = si.search.skill_taxonomy()
# {'Active Listening': ['Accountants', 'Admin Assistants', ...], ...}

# Export for downstream use
from pathlib import Path
si.export().to_json(Path("skills.json"))         # full JSON
si.export().to_csv(Path("skills.csv"))            # flat CSV, top-10 skills per occupation
si.export().to_hermes(Path("./hermes-skills/"))   # one YAML file per occupation
si.export().skill_matrix(Path("matrix.csv"))      # occupation x skill importance matrix
```

---

## CLI

```bash
# First-time setup (auto-runs on any command if cache is empty)
skills-intel download

# Search
skills-intel search "receptionist"
skills-intel search "bookkeeper" --top 10
skills-intel search "plumber" --group 47

# Skill queries
skills-intel skills "Writing" --min-importance 4.0

# Occupation details
skills-intel info 43-6014.00

# Taxonomy: most cross-cutting skills
skills-intel taxonomy --top 20

# Export
skills-intel export --format json   --out skills.json
skills-intel export --format hermes --out ./hermes-skills/
skills-intel export --format matrix --out matrix.csv
skills-intel export --format hermes --out ./admin-skills/ --group 43

# List all SOC major groups
skills-intel groups
```

---

## Data model

```python
@dataclass
class Occupation:
    code: str              # SOC code e.g. "43-9061.00"
    title: str             # "Office Clerks, General"
    description: str
    bright_outlook: bool

    skills: list[Skill]           # 35 skills, importance + level 0-7
    knowledge: list[Knowledge]    # 33 knowledge areas
    abilities: list[Ability]
    work_activities: list[WorkActivity]
    tasks: list[Task]             # real task statements from incumbents
    tech_skills: list[TechSkill]  # software and tools

    @property
    def top_skills(self) -> list[Skill]: ...     # sorted by importance
    @property
    def soc_major_group(self) -> str: ...        # "43"
    def to_dict(self) -> dict: ...
```

---

## SOC Major Groups

| Code | Group |
|------|-------|
| 11 | Management |
| 13 | Business & Financial Operations |
| 15 | Computer & Mathematical |
| 17 | Architecture & Engineering |
| 19 | Life, Physical & Social Science |
| 21 | Community & Social Service |
| 23 | Legal |
| 25 | Education, Training & Library |
| 27 | Arts, Design, Entertainment |
| 29 | Healthcare Practitioners |
| 31 | Healthcare Support |
| 33 | Protective Service |
| 35 | Food Preparation & Serving |
| 37 | Building & Grounds Maintenance |
| 39 | Personal Care & Service |
| 41 | Sales & Related |
| **43** | **Office & Administrative Support** |
| 45 | Farming, Fishing & Forestry |
| 47 | Construction & Extraction |
| 49 | Installation, Maintenance & Repair |
| 51 | Production |
| 53 | Transportation & Material Moving |
| 55 | Military |

---

## Install options

```bash
pip install skills-intel                  # core
pip install "skills-intel[export]"        # + pandas for richer CSV/Excel
pip install "skills-intel[embed]"         # + sentence-transformers for semantic search
pip install "skills-intel[dev]"           # + pytest, ruff, mypy
```

---

## Data source & license

Occupational data from [O*NET OnLine](https://www.onetcenter.org/), produced by the U.S. Department of Labor, Employment and Training Administration. O*NET data is licensed under [CC BY 4.0](https://www.onetcenter.org/license_db.html).

This library is MIT licensed. See [LICENSE](LICENSE).

---

## Contributing

Issues and PRs welcome. Run tests with:

```bash
pip install -e ".[dev]"
pytest
```
