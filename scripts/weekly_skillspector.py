#!/usr/bin/env python3
"""Scan public catalog skills locally and write a weekly report.

This is meant to run on a maintainer machine, not on every pull request.
Install NVIDIA SkillSpector first, then:

    python scripts/weekly_skillspector.py

The report is written under reports/weekly/<date>/. Open a GitHub issue with
the weekly-scan template and paste the summary. Confirmed compromises become
ABOM advisories; do not publish an advisory from the scan alone.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
from datetime import date
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_ROOT / "src"))

from abom.check import inspect_material
from abom.cli import AbomError, _clone_recipe, git_stdout
from abom.recipe import Recipe, load_catalog

CATALOG = _ROOT / "src" / "abom" / "recipes.json"
REPORT_ROOT = _ROOT / "reports" / "weekly"
_SCAN_TIMEOUT = 180


def catalog_skills() -> list[Recipe]:
    catalog = load_catalog(CATALOG)
    return [recipe for recipe in catalog.values() if recipe.kind == "skill"]


def scan_skill(recipe: Recipe, destination: Path, report_dir: Path) -> dict:
    _clone_recipe(recipe, destination)
    material = destination if recipe.path is None else destination / recipe.path
    commit = git_stdout(["rev-parse", "HEAD"], cwd=destination)
    check = inspect_material(recipe, destination, commit=commit)
    result: dict = {
        "name": recipe.name,
        "git": recipe.git,
        "ref": recipe.ref,
        "path": recipe.path,
        "abom_check": "pass" if check.ok else "fail",
        "abom_findings": list(check.findings),
        "skillspector": None,
        "error": None,
    }
    scanner = shutil.which("skillspector")
    if scanner is None:
        result["error"] = "skillspector is not installed"
        return result
    output = report_dir / f"{recipe.name}.json"
    completed = subprocess.run(
        [
            scanner,
            "scan",
            str(material),
            "--no-llm",
            "--format",
            "json",
            "--output",
            str(output),
        ],
        check=False,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        timeout=_SCAN_TIMEOUT,
    )
    if completed.returncode not in {0, 1}:
        detail = (completed.stderr or completed.stdout).strip()
        result["error"] = detail or f"skillspector exited {completed.returncode}"
        return result
    if output.is_file():
        try:
            result["skillspector"] = json.loads(output.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            result["error"] = f"skillspector JSON is invalid: {exc}"
    else:
        result["error"] = "skillspector did not write a JSON report"
    return result


def render_markdown(day: str, rows: list[dict]) -> str:
    lines = [
        f"# Weekly SkillSpector report {day}",
        "",
        "Local scan of public catalog skills. This is a report, not an advisory.",
        "Publish an `ABOM-YYYY-NNNN` record only after a finding is confirmed.",
        "",
        "| Recipe | abom check | SkillSpector | Notes |",
        "| --- | --- | --- | --- |",
    ]
    for row in rows:
        notes = row.get("error") or ""
        if not notes and row["abom_findings"]:
            notes = "; ".join(row["abom_findings"][:3])
        score = _skillspector_summary(row.get("skillspector"))
        lines.append(
            f"| `{row['name']}` | {row['abom_check']} | {score} | {notes.replace('|', '/')} |"
        )
    lines.append("")
    return "\n".join(lines)


def _skillspector_summary(payload: object) -> str:
    if not isinstance(payload, dict):
        return "not run"
    for key in ("risk_score", "score", "risk"):
        value = payload.get(key)
        if isinstance(value, (int, float, str)):
            return str(value)
    findings = payload.get("findings")
    if isinstance(findings, list):
        return f"{len(findings)} findings"
    recommendation = payload.get("recommendation") or payload.get("severity")
    if isinstance(recommendation, str) and recommendation.strip():
        return recommendation.strip()
    return "scanned"


def main() -> int:
    day = date.today().isoformat()
    report_dir = REPORT_ROOT / day
    report_dir.mkdir(parents=True, exist_ok=True)
    rows: list[dict] = []
    failed = False
    try:
        skills = catalog_skills()
    except Exception as exc:
        print(f"weekly scan failed: {exc}", file=sys.stderr)
        return 1
    with tempfile.TemporaryDirectory(prefix="abom-weekly-") as temporary:
        root = Path(temporary)
        for recipe in skills:
            print(f"scanning {recipe.name}")
            try:
                row = scan_skill(recipe, root / recipe.name, report_dir)
            except (AbomError, OSError, subprocess.TimeoutExpired) as exc:
                row = {
                    "name": recipe.name,
                    "git": recipe.git,
                    "ref": recipe.ref,
                    "path": recipe.path,
                    "abom_check": "fail",
                    "abom_findings": [str(exc)],
                    "skillspector": None,
                    "error": str(exc),
                }
            rows.append(row)
            if row["abom_check"] != "pass" or row.get("error"):
                failed = True
    payload = {"schema": "abom.weekly-scan/v1", "date": day, "skills": rows}
    (report_dir / "report.json").write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    markdown = render_markdown(day, rows)
    (report_dir / "report.md").write_text(markdown, encoding="utf-8")
    print(markdown)
    print(f"wrote {report_dir / 'report.md'}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
