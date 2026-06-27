"""Regression tests for the 2026-06-26 bug-fix pass (38-agent review findings)."""
from __future__ import annotations

import csv
import io

import pytest

from skills_intel.ai_exposure import lookup, _title_sim
from skills_intel.scrape.agent_prompts import _classify_task
from skills_intel.scrape.projections import _map_columns, _build_record
from skills_intel.scrape.hf_datasets import _search_datasets  # noqa: F401  (import-safety)

_BLS_HEADERS = [
    "2023 National Employment Matrix title",
    "2023 National Employment Matrix code",
    "Employment, 2023",
    "Employment, 2033",
    "Employment change, numeric, 2023–33",
    "Employment change, percent, 2023–33",
    "Occupational openings, 2023–33 annual average",
    "Median annual wage, 2023",
    "Typical education needed for entry",
    "Work experience in a related occupation",
    "Typical on-the-job training needed",
]


# --- ai_exposure.lookup(): the fuzzy matcher used to return wrong occupations ---

@pytest.mark.parametrize("query", ["Dancers", "Barbers", "Welders", "Legislators", "Tailors"])
def test_lookup_never_returns_unrelated_occupation(query):
    """Old bug: 'Dancers'->'Drafters', 'Barbers'->'Bakers'. A match must now
    share a real content word with the query (or be None)."""
    hit = lookup(query)
    if hit is not None:
        q_words = set(query.lower().rstrip("s").split())
        # the returned title must contain the query's root word
        assert any(w[:5] in hit.title.lower() for w in q_words), \
            f"{query} wrongly matched {hit.title}"


def test_lookup_exact_match_is_confident():
    hit = lookup("Accountants and auditors")
    assert hit is not None
    assert hit.match_similarity == 1.0
    assert hit.title == "Accountants and auditors"


def test_lookup_subphrase_resolves():
    """'Software developers' must resolve to the long compound title."""
    hit = lookup("Software developers")
    assert hit is not None
    assert "Software developers" in hit.title


def test_title_sim_rejects_zero_word_overlap():
    assert _title_sim("Dancers", "Drafters") == 0.0
    assert _title_sim("Barbers", "Bakers") == 0.0


# --- agent_prompts CSV parsing: must keep multi-line quoted fields intact ---

def test_csv_module_handles_embedded_newlines():
    """The old line-split+regex parser shattered multi-line prompts into blanks.
    csv.DictReader keeps them whole."""
    csv.field_size_limit(10_000_000)
    sample = 'act,prompt\n"Translator","Line one\nLine two, with comma"\n'
    rows = list(csv.DictReader(io.StringIO(sample)))
    assert len(rows) == 1
    assert rows[0]["act"] == "Translator"
    assert "Line two" in rows[0]["prompt"]


def test_classify_task_word_boundary():
    """'reply' must not fire inside unrelated words."""
    assert _classify_task("draft an email reply to the customer") == "email"
    # no email keywords as whole words -> not 'email'
    assert _classify_task("act as a linux terminal and run commands") != "email"


# --- projections: header-driven column mapping (the misalignment fix) ---

def test_bls_columns_map_without_collision():
    idx = _map_columns(_BLS_HEADERS)
    assert idx["title"] == 0          # not 'Occupational openings'
    assert idx["emp_2023"] == 2       # 'Employment, 2023' — not the title/wage col
    assert idx["emp_2033"] == 3
    assert idx["change_num"] == 4     # matches 'numeric'
    assert idx["change_pct"] == 5
    assert idx["openings"] == 6
    assert idx["wage"] == 7
    # every assigned column is unique (no two fields share an index)
    assigned = [i for i in idx.values() if i is not None]
    assert len(assigned) == len(set(assigned))


def test_bls_row_values_align():
    idx = _map_columns(_BLS_HEADERS)
    row = ["Accountants and auditors", "13-2011", "1538.4", "1612.0",
           "73.6", "4.8", "130.8", "79880", "Bachelor's", "None", "None"]
    rec = _build_record(row, idx)
    assert rec["occ_code"] == "13-2011"
    assert rec["occ_title"] == "Accountants and auditors"
    assert rec["emp_2023"] == 1538
    assert rec["median_wage"] == 79880   # used to land in the wrong column


def test_bls_merged_code_in_title_cell():
    """re.search (not re.match) must extract a code merged into the title cell."""
    headers = [_BLS_HEADERS[0]] + _BLS_HEADERS[2:]   # no separate code column
    idx = _map_columns(headers)
    row = ["Accountants and auditors 13-2011", "1538", "1612",
           "73", "4.8", "130", "79880", "Bachelor", "None", "None"]
    rec = _build_record(row, idx)
    assert rec is not None
    assert rec["occ_code"] == "13-2011"
    assert rec["occ_title"] == "Accountants and auditors"   # code stripped out
