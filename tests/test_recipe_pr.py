from __future__ import annotations

import json
from pathlib import Path

import pytest

from abom.recipe import RecipeError, recipe_changes, recipe_needs_copilot_review


def _catalog(entries: list[dict]) -> str:
    return json.dumps({"schema": "abom.catalog/v1", "recipes": entries})


def _entry(name: str, *, license_id: str = "MIT") -> dict:
    return {
        "name": name,
        "kind": "skill",
        "description": "Example skill.",
        "homepage": "https://example.com",
        "license": license_id,
        "source": {
            "git": "https://example.com/skill.git",
            "ref": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
            "path": "skills/demo",
        },
    }


def test_unchanged_catalog_has_no_recipe_changes() -> None:
    text = (Path(__file__).resolve().parents[1] / "src/abom/recipes.json").read_text(
        encoding="utf-8"
    )
    assert recipe_changes(text, text) == []


def test_added_recipe_is_reported() -> None:
    base = _catalog([])
    head = _catalog([_entry("abom-skill")])
    changes = recipe_changes(base, head)
    assert [action for action, _recipe in changes] == ["added"]
    assert changes[0][1].name == "abom-skill"
    assert changes[0][1].license == "MIT"


def test_pages_build_lists_catalog_recipes() -> None:
    import importlib.util

    path = Path(__file__).resolve().parents[1] / "scripts" / "build_pages.py"
    spec = importlib.util.spec_from_file_location("build_pages", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.main()
    page = (Path(__file__).resolve().parents[1] / "site" / "index.html").read_text(encoding="utf-8")
    assert "abom-skill" in page
    assert "pip install abom" in page
    assert "abom install abom-skill" in page
    assert "Agent materials as a supply chain" in page
    assert "abom init" in page
    assert "abom add abom-skill" in page
    assert "abom unuse abom-skill" in page
    assert "abom sync" in page
    assert "abom update" in page
    assert "abom tap add team" in page
    assert "abom lock [--check]" in page
    assert "abom report &lt;name&gt;" in page
    assert "abom advisories [query]" in page
    assert "Advisories" in page
    assert "advisories.json" in page
    assert "ABOM-2026-0001" in page
    assert "ABOM-2026-0002" in page
    feed = Path(__file__).resolve().parents[1] / "site" / "advisories.json"
    catalog = Path(__file__).resolve().parents[1] / "site" / "recipes.json"
    assert feed.is_file()
    assert catalog.is_file()
    assert "yanchao-mulation" in catalog.read_text(encoding="utf-8")
    assert "ABOM-2026-0001" in feed.read_text(encoding="utf-8")
    assert "Commands" in page


def test_new_recipe_with_an_unknown_license_fails() -> None:
    head = _catalog([_entry("abom-skill", license_id="proprietary")])
    with pytest.raises(RecipeError, match="proprietary"):
        recipe_changes(None, head)


def test_copilot_review_is_needed_for_added_recipes() -> None:
    entry = _entry("abom-skill")
    assert recipe_needs_copilot_review("added", None, entry) is True


def test_copilot_review_skips_a_commit_pin_only_update() -> None:
    base = _entry("abom-skill")
    head = {**base, "source": {**base["source"], "ref": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"}}
    assert recipe_needs_copilot_review("updated", base, head) is False


def test_copilot_review_is_needed_when_git_changes() -> None:
    base = _entry("abom-skill")
    head = {
        **base,
        "source": {
            **base["source"],
            "git": "https://example.com/other.git",
        },
    }
    assert recipe_needs_copilot_review("updated", base, head) is True
