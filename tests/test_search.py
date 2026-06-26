from skills_intel._onet.models import Occupation, Skill, Knowledge, Task
from skills_intel.search import SkillsSearch


def make_occupation(code, title, desc, skills, knowledge=None, tasks=None):
    return Occupation(
        code=code,
        title=title,
        description=desc,
        skills=skills,
        knowledge=knowledge or [],
        tasks=tasks or [],
    )


def test_search_ranks_results_by_field_matches():
    occupations = [
        make_occupation(
            "43-0000.00",
            "Office Manager",
            "Coordinates office operations",
            [Skill("1", "Active Listening", importance=4.0)],
            tasks=[Task("t1", "Manage office schedules")],
        ),
        make_occupation(
            "11-0000.00",
            "Operations Lead",
            "Oversees office workflows",
            [Skill("2", "Project Management", importance=4.0)],
            tasks=[Task("t2", "Handle customer issues")],
        ),
        make_occupation(
            "15-0000.00",
            "Data Analyst",
            "Analyzes data",
            [Skill("3", "Office Tools", importance=4.0)],
            knowledge=[Knowledge("k1", "Office Administration", importance=4.0)],
        ),
    ]
    search = SkillsSearch(occupations)
    result = search.search("office", top_n=3)
    # Office Manager: phrase in title(6) + phrase in desc(2) + word in title(3) + word in desc(1) + word in task(1) = 13pts
    # Operations Lead: phrase in desc(2) + word in desc(1) = 3pts
    # Data Analyst: word in skill_names(2) = 2pts
    assert result[0].title == "Office Manager"
    assert result[1].title == "Operations Lead"
    assert result[2].title == "Data Analyst"


def test_by_skill_filters_on_partial_match_and_threshold():
    occupations = [
        make_occupation("43-0000.00", "Office Manager", "", [Skill("1", "Active Listening", importance=4.0)]),
        make_occupation("43-1000.00", "Assistant", "", [Skill("2", "Active Listening", importance=2.0)]),
    ]
    search = SkillsSearch(occupations)
    result = search.by_skill("listen", min_importance=3.0)
    assert [occ.title for occ in result] == ["Office Manager"]


def test_by_soc_group_filters_by_prefix():
    occupations = [
        make_occupation("43-0000.00", "Office Manager", "", []),
        make_occupation("15-0000.00", "Data Analyst", "", []),
    ]
    search = SkillsSearch(occupations)
    result = search.by_soc_group("43")
    assert [occ.title for occ in result] == ["Office Manager"]
