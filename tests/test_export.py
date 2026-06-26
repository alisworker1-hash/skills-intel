import csv
import json
from pathlib import Path

from skills_intel._onet.models import Occupation, Skill, Knowledge, Task
from skills_intel.export import Exporter


def make_occupation(idx: int) -> Occupation:
    skills = [Skill(str(i), f"Skill {idx}-{i}", importance=float(i), level=float(i) / 2) for i in range(1, 6)]
    knowledge = [Knowledge(f"k{idx}{i}", f"Knowledge {idx}-{i}", importance=float(i), level=float(i) / 2) for i in range(1, 3)]
    tasks = [Task(f"t{idx}{i}", f"Task {idx}-{i}") for i in range(1, 3)]
    return Occupation(code=f"43-10{idx}.00", title=f"Occupation {idx}", description=f"Desc {idx}", skills=skills, knowledge=knowledge, tasks=tasks)


def test_to_json_writes_valid_json(tmp_path: Path):
    exporter = Exporter([make_occupation(1)])
    out = tmp_path / "out.json"
    exporter.to_json(out)
    data = json.loads(out.read_text())
    assert data[0]["title"] == "Occupation 1"


def test_to_csv_has_expected_columns(tmp_path: Path):
    exporter = Exporter([make_occupation(1)])
    out = tmp_path / "out.csv"
    exporter.to_csv(out)
    with out.open(newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        row = next(reader)
    assert "code" in row and "skill_1_name" in row and "skill_10_importance" in row


def test_to_hermes_writes_yaml_files(tmp_path: Path):
    exporter = Exporter([make_occupation(1), make_occupation(2)])
    exporter.to_hermes(tmp_path)
    files = sorted(p.name for p in tmp_path.glob("*.yaml"))
    assert files == ["43-101.00.yaml", "43-102.00.yaml"]
