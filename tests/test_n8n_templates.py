from skills_intel.scrape import n8n_templates
from skills_intel.scrape.n8n_templates import scrape_n8n


def make_workflow(wid):
    return {
        "id": wid,
        "name": f"workflow-{wid}",
        "category": "x",
        "description": "",
        "views": 0,
        "price": 0,
        "nodes_json": "[]",
        "url": f"https://n8n.io/workflows/{wid}",
        "author": "",
    }


def test_per_category_counts_only_genuinely_new_rows(tmp_path, monkeypatch):
    """Counts must reflect rows actually inserted, not cumulative connection changes.

    sqlite3.Connection.total_changes is cumulative since the connection opened, so
    the previous `if con.total_changes > 0` check counted every INSERT OR IGNORE
    (including ignored duplicates) once any row existed. The per-statement
    cur.rowcount must instead count only rows that were genuinely inserted.
    """
    monkeypatch.setattr(n8n_templates, "KEYWORD_CATEGORIES", {"k1": "cat-a", "k2": "cat-b"})

    by_keyword = {
        # ids 1 and 2 are new (the second id-2 is a duplicate within the batch) -> 2 new
        "cat-a": [make_workflow(1), make_workflow(2), make_workflow(2)],
        # id 2 already inserted by cat-a; only id 3 is new -> 1 new
        "cat-b": [make_workflow(2), make_workflow(3)],
    }
    monkeypatch.setattr(
        n8n_templates, "_fetch_by_keyword",
        lambda keyword, category, pages=4: by_keyword[category],
    )
    # ids 3 and 1 already exist; only id 4 is new -> 1 new
    monkeypatch.setattr(
        n8n_templates, "_fetch_paginated",
        lambda pages=20: [make_workflow(3), make_workflow(4), make_workflow(1)],
    )

    result = scrape_n8n(tmp_path / "n8n.db", pages_per_category=1)

    assert result["by_category"]["cat-a"] == 2
    assert result["by_category"]["cat-b"] == 1
    assert result["by_category"]["global-paginated"] == 1
    # four distinct ids total (1, 2, 3, 4)
    assert result["total"] == 4
    # the per-category insert counts sum to the number of distinct rows
    assert sum(result["by_category"].values()) == result["total"]
