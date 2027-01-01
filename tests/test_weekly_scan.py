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


def test_weekly_scan_passes_the_checked_out_commit(monkeypatch, tmp_path: Path) -> None:
    weekly = _weekly()
    seen: dict[str, object] = {}

    def fake_clone(recipe, destination):
        destination.mkdir(parents=True)
        (destination / "SKILL.md").write_text("# demo\n", encoding="utf-8")

    def fake_git(args, cwd=None):
        assert args == ["rev-parse", "HEAD"]
        return "a" * 40

    def fake_inspect(recipe, checkout, commit=None, policy=None):
        seen["commit"] = commit

        class Report:
            ok = True
            findings = ()

        return Report()

    monkeypatch.setattr(weekly, "_clone_recipe", fake_clone)
    monkeypatch.setattr(weekly, "git_stdout", fake_git)
    monkeypatch.setattr(weekly, "inspect_material", fake_inspect)
    monkeypatch.setattr(weekly.shutil, "which", lambda _name: None)
    recipe = weekly.catalog_skills()[0]
    row = weekly.scan_skill(recipe, tmp_path / "clone", tmp_path)
    assert seen["commit"] == "a" * 40
    assert row["abom_check"] == "pass"
