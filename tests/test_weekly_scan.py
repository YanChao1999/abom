from __future__ import annotations

import importlib.util
from pathlib import Path


def _weekly():
    path = Path(__file__).resolve().parents[1] / "scripts" / "weekly_skillspector.py"
    spec = importlib.util.spec_from_file_location("weekly_skillspector", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_weekly_catalog_lists_only_skills() -> None:
    weekly = _weekly()
    names = [recipe.name for recipe in weekly.catalog_skills()]
    assert "abom-skill" in names
    assert "yanchao-mulation" in names
    assert "abom-mcp" not in names
    assert "f-prompts" not in names


def test_weekly_markdown_includes_check_and_scanner_columns() -> None:
    weekly = _weekly()
    text = weekly.render_markdown(
        "2026-12-30",
        [
            {
                "name": "abom-skill",
                "abom_check": "pass",
                "abom_findings": [],
                "skillspector": {"risk_score": 4, "findings": []},
                "error": None,
            }
        ],
    )
    assert "Weekly SkillSpector report 2026-12-30" in text
    assert "`abom-skill`" in text
    assert "pass" in text
    assert "4" in text
