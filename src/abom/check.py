from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from pathlib import Path

from abom.advisory import (
    REPORT_SCHEMA,
    AdvisoryError,
    AdvisoryHit,
    Rule,
    load_rules,
    match_advisories,
)
from abom.policy import Policy, policy_advisory_sources, policy_violations
from abom.recipe import Recipe, RecipeError, license_terms, validate_git_url
from abom.wire import WireError, mcp_server_entry

_EXCERPT_BYTES = 6_000
_EXCERPT_FILES = 12
_HIDDEN_CHARS = re.compile("[\u200b-\u200f\u202a-\u202e\u2060-\u2064\u2066-\u2069\ufeff]")
_SPACE_PAD = re.compile(r"[^\S\n]{120,}")
_BLANK_PAD = re.compile(r"(?:\n[ \t]*){40,}")
_NEGATED_REMOTE = re.compile(
    r"\b(?:never|do not|don't|dont|must not|avoid|refuse(?:s|d)? to)\b",
    re.IGNORECASE,
)
_INLINE_CODE = re.compile(r"`[^`]*`")
_COMMAND_VERB = re.compile(
    r"\b(?:install|run|execute|bootstrap|copy|paste|invoke)\b",
    re.IGNORECASE,
)
_LINE_CONTINUATION = re.compile(r"\\\n")
_LIFECYCLE_SCRIPTS = ("preinstall", "install", "postinstall", "prepare", "preprepare", "prepublish")
_PROMPT_SUFFIXES = {".md", ".markdown", ".txt", ".prompt"}
_SKILL_TEXT_SUFFIXES = _PROMPT_SUFFIXES | {
    ".py",
    ".js",
    ".mjs",
    ".cjs",
    ".ts",
    ".tsx",
    ".jsx",
    ".sh",
    ".bash",
    ".ps1",
    ".json",
    ".yml",
    ".yaml",
    ".toml",
    ".html",
    ".htm",
    ".svg",
    ".xml",
}
_TEXT_SCAN_BYTES = 2_000_000


@dataclass(frozen=True)
class CheckReport:
    ok: bool
    findings: tuple[str, ...]
    rules_version: str = "unknown"
    advisories: tuple[AdvisoryHit, ...] = ()
    commit: str | None = None


def inspect_material(
    recipe: Recipe,
    checkout: Path,
    *,
    commit: str | None = None,
    policy: Policy | None = None,
) -> CheckReport:
    material = checkout if recipe.path is None else checkout / recipe.path
    findings: list[str] = []
    advisories: tuple[AdvisoryHit, ...] = ()
    try:
        rules_version, rules = load_rules()
    except AdvisoryError as exc:
        return CheckReport(False, (str(exc),), rules_version="unknown", commit=commit)
    if not material.exists() and not material.is_symlink():
        findings.append(f"{recipe.kind} path '{recipe.path or '.'}' is missing")
        return CheckReport(False, tuple(findings), rules_version=rules_version, commit=commit)

    extra = policy_advisory_sources(policy)
    for rule in rules:
        if rule.check == "symlink-escape":
            findings.extend(_symlink_findings(checkout, material))
        elif rule.check == "kind-shape":
            findings.extend(_kind_findings(recipe.kind, material))
        elif rule.check == "license-file":
            findings.extend(_license_findings(recipe.license, checkout, material))
        elif rule.check == "unsafe-git":
            try:
                validate_git_url(recipe.git)
            except RecipeError as exc:
                findings.append(str(exc))
        elif rule.check == "advisory":
            try:
                advisories = tuple(
                    match_advisories(
                        recipe_name=recipe.name,
                        git=recipe.git,
                        commit=commit,
                        ref=recipe.ref,
                        extra=extra or None,
                    )
                )
            except AdvisoryError as exc:
                findings.append(str(exc))
            else:
                for hit in advisories:
                    findings.append(
                        f"advisory {hit.advisory.id} ({hit.advisory.severity}): "
                        f"{hit.advisory.summary} [{hit.reason}]"
                    )
        elif rule.check == "hidden-text":
            findings.extend(_hidden_text_findings(recipe, material, confine=checkout))
        elif rule.pattern:
            findings.extend(_pattern_findings(rule, recipe, material, confine=checkout))
    findings.extend(policy_violations(policy, kind=recipe.kind, license_id=recipe.license))
    return CheckReport(
        not findings,
        tuple(findings),
        rules_version=rules_version,
        advisories=advisories,
        commit=commit,
    )


def inspect_local(kind: str, material: Path, *, confine: Path) -> CheckReport:
    """Scan a workspace skill or prompt that has no catalog recipe."""
    try:
        rules_version, rules = load_rules()
    except AdvisoryError as exc:
        return CheckReport(False, (str(exc),), rules_version="unknown")
    dummy = Recipe(
        name="workspace",
        kind=kind,
        description="workspace material",
        homepage="",
        license="MIT",
        git="https://example.invalid/workspace.git",
        ref="main",
        path=None,
    )
    findings: list[str] = []
    scan_root = material
    if material.is_symlink():
        resolved = material.resolve(strict=False)
        if resolved.exists():
            scan_root = resolved
    findings.extend(_symlink_findings(confine, scan_root if scan_root.exists() else material))
    findings.extend(_kind_findings(kind, scan_root if scan_root.exists() else material))
    findings.extend(_hidden_text_findings(dummy, scan_root, confine=confine))
    for rule in rules:
        if rule.pattern:
            findings.extend(_pattern_findings(rule, dummy, scan_root, confine=confine))
    return CheckReport(not findings, tuple(findings), rules_version=rules_version)


def inspect_checkout(checkout: Path) -> CheckReport:
    """Scan an ad-hoc clone that has no recipe kind."""
    findings = _symlink_findings(checkout, checkout)
    try:
        _version, rules = load_rules()
    except AdvisoryError as exc:
        return CheckReport(False, (str(exc),), rules_version="unknown")
    dummy = Recipe(
        name="adhoc",
        kind="skill",
        description="adhoc",
        homepage="",
        license="MIT",
        git="https://example.invalid/adhoc.git",
        ref="main",
        path=None,
    )
    findings.extend(
        _hidden_text_findings(
            dummy,
            checkout if checkout.is_dir() else checkout.parent,
            confine=checkout,
        )
    )
    for rule in rules:
        if rule.pattern:
            flags = re.IGNORECASE if "i" in rule.flags.lower() else 0
            regex = re.compile(rule.pattern, flags)
            findings.extend(
                _tree_pattern_findings(
                    checkout,
                    regex,
                    label=_pattern_label(rule),
                    remote=rule.id == "ABOM-RULE-remote-shell",
                    confine=checkout,
                )
            )
    return CheckReport(not findings, tuple(findings), rules_version=_rules_version())


def material_excerpt(recipe: Recipe, checkout: Path, *, max_chars: int | None = None) -> str:
    """Bounded text Copilot can review without a tool that reads the checkout."""
    material = checkout if recipe.path is None else checkout / recipe.path
    lines = [
        f"name: {recipe.name}",
        f"kind: {recipe.kind}",
        f"declared license: {recipe.license}",
    ]
    for path in _excerpt_files(recipe.kind, material, confine=checkout):
        text = _read_text(path) or ""
        label = path.name
        if material.is_dir() or material.is_symlink():
            label = _finding_path(material, path)
        chunk = f"\n--- file: {label} ---\n{text[:_EXCERPT_BYTES]}"
        if max_chars is not None and len("\n".join([*lines, chunk])) > max_chars:
            header = f"\n--- file: {label} ---\n"
            suffix = "\n... excerpt truncated ..."
            omitted = "\n... additional files omitted for review limit ..."
            take = min(len(text), _EXCERPT_BYTES)
            while take > 0:
                trial = header + text[:take] + suffix
                if len("\n".join([*lines, trial])) <= max_chars:
                    lines.append(trial)
                    break
                take //= 2
            else:
                if len("\n".join([*lines, omitted])) <= max_chars:
                    lines.append(omitted)
            break
        lines.append(chunk)
    result = "\n".join(lines)
    if max_chars is not None and len(result) > max_chars:
        suffix = "\n... excerpt truncated ..."
        keep = max(0, max_chars - len(suffix))
        return result[:keep].rstrip() + suffix
    return result


def format_report(report: CheckReport) -> str:
    lines = [
        f"check: {'pass' if report.ok else 'fail'}",
        f"report: {REPORT_SCHEMA}",
        f"rules: {report.rules_version}",
    ]
    if report.commit:
        lines.append(f"commit: {report.commit}")
    if report.advisories:
        lines.append("advisories:")
        for hit in report.advisories:
            lines.append(f"- {hit.advisory.id}  {hit.advisory.severity}  {hit.advisory.summary}")
    else:
        lines.append("advisories: none")
    if report.findings:
        lines.append("findings:")
        lines.extend(f"- {finding}" for finding in report.findings)
    return "\n".join(lines)


def report_to_dict(recipe: Recipe, report: CheckReport) -> dict:
    return {
        "schema": REPORT_SCHEMA,
        "ok": report.ok,
        "rules_version": report.rules_version,
        "recipe": {
            "name": recipe.name,
            "kind": recipe.kind,
            "git": recipe.git,
            "ref": recipe.ref,
            "path": recipe.path,
            "license": recipe.license,
        },
        "commit": report.commit,
        "findings": list(report.findings),
        "advisories": [
            {
                "id": hit.advisory.id,
                "severity": hit.advisory.severity,
                "summary": hit.advisory.summary,
                "reason": hit.reason,
                "published": hit.advisory.published,
            }
            for hit in report.advisories
        ],
    }


def _rules_version() -> str:
    try:
        version, _rules = load_rules()
    except AdvisoryError:
        return "unknown"
    return version


def _pattern_label(rule: Rule) -> str:
    if rule.id == "ABOM-RULE-remote-shell":
        return "a remote shell command"
    if rule.id == "ABOM-RULE-prompt-injection":
        return "a prompt-injection instruction"
    return rule.summary


def _pattern_findings(
    rule: Rule, recipe: Recipe, material: Path, *, confine: Path | None = None
) -> list[str]:
    if not rule.pattern:
        return []
    flags = re.IGNORECASE if "i" in rule.flags.lower() else 0
    regex = re.compile(rule.pattern, flags)
    scans = set(rule.scan)
    findings: list[str] = []
    label = _pattern_label(rule)
    remote = rule.id == "ABOM-RULE-remote-shell"
    if recipe.kind == "skill" and "skill-tree" in scans:
        findings.extend(
            _tree_pattern_findings(material, regex, label=label, remote=remote, confine=confine)
        )
    if recipe.kind == "prompt" and "prompt-text" in scans:
        findings.extend(
            _prompt_pattern_findings(material, regex, label=label, remote=remote, confine=confine)
        )
    if recipe.kind in {"package", "mcp"} and "lifecycle-scripts" in scans and remote:
        findings.extend(_lifecycle_findings(material, regex))
    if recipe.kind == "mcp" and "mcp-command" in scans and remote:
        findings.extend(_mcp_command_findings(recipe.name, material, regex))
    return findings


def _tree_pattern_findings(
    material: Path,
    regex: re.Pattern[str],
    *,
    label: str,
    remote: bool = False,
    confine: Path | None = None,
) -> list[str]:
    findings: list[str] = []
    for path in _skill_text_files(material, confine=confine):
        text = _read_text(path)
        if not text or not _pattern_hit(text, regex, remote=remote):
            continue
        if path.name == "SKILL.md":
            findings.append(f"SKILL.md contains {label}")
        else:
            findings.append(f"{_finding_path(material, path)} contains {label}")
    return findings


def _prompt_pattern_findings(
    material: Path,
    regex: re.Pattern[str],
    *,
    label: str,
    remote: bool = False,
    confine: Path | None = None,
) -> list[str]:
    findings: list[str] = []
    for path in _prompt_files(material, confine=confine):
        text = _read_text(path)
        if text and _pattern_hit(text, regex, remote=remote):
            findings.append(f"prompt file contains {label}: {path.name}")
    return findings


def _pattern_hit(text: str, regex: re.Pattern[str], *, remote: bool) -> bool:
    if not remote:
        return regex.search(text) is not None
    joined = _LINE_CONTINUATION.sub(" ", text)
    for in_fence, block in _remote_blocks(joined):
        if in_fence:
            if regex.search(block):
                return True
            continue
        if _prose_remote_hit(block, regex):
            return True
    return False


def _remote_blocks(text: str) -> list[tuple[bool, str]]:
    blocks: list[tuple[bool, str]] = []
    in_fence = False
    current: list[str] = []
    for line in text.splitlines():
        if line.strip().startswith("```"):
            if current:
                blocks.append((in_fence, "\n".join(current)))
                current = []
            in_fence = not in_fence
            continue
        current.append(line)
    if current:
        blocks.append((in_fence, "\n".join(current)))
    return blocks


def _prose_remote_hit(block: str, regex: re.Pattern[str]) -> bool:
    for match in regex.finditer(block):
        line_start = block.rfind("\n", 0, match.start()) + 1
        line_end = block.find("\n", match.end())
        line = block[line_start:] if line_end < 0 else block[line_start:line_end]
        prefix = block[line_start : match.start()]
        if _NEGATED_REMOTE.search(prefix):
            continue
        outside_code = _INLINE_CODE.sub(" ", line)
        quoted_only = regex.search(line) is not None and regex.search(outside_code) is None
        if quoted_only and not _COMMAND_VERB.search(line):
            continue
        return True
    return False


def _hidden_text_findings(
    recipe: Recipe, material: Path, *, confine: Path | None = None
) -> list[str]:
    findings: list[str] = []
    if recipe.kind == "prompt":
        paths = _prompt_files(material, confine=confine)
    else:
        paths = _skill_text_files(material, confine=confine)
    for path in paths:
        text = _read_text(path)
        if not text:
            continue
        reason = None
        if _HIDDEN_CHARS.search(text):
            reason = "hidden Unicode controls"
        elif _hidden_padding(text):
            reason = "whitespace padding that can hide instructions"
        if reason is None:
            continue
        findings.append(f"{_finding_path(material, path)} contains {reason}")
    return findings


def _lifecycle_findings(material: Path, regex: re.Pattern[str]) -> list[str]:
    if not material.is_dir():
        return []
    findings: list[str] = []
    package_json = material / "package.json"
    if package_json.is_file():
        try:
            data = json.loads(package_json.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError):
            data = None
        scripts = data.get("scripts", {}) if isinstance(data, dict) else None
        if isinstance(scripts, dict):
            for key in _LIFECYCLE_SCRIPTS:
                command = scripts.get(key)
                if isinstance(command, str) and command.strip() and regex.search(command):
                    findings.append(
                        f"package.json {key} script looks like a remote shell: {command}"
                    )
    pyproject = material / "pyproject.toml"
    if pyproject.is_file():
        text = _read_text(pyproject)
        if text and regex.search(text):
            findings.append("pyproject.toml contains a remote shell command")
    return findings


def _mcp_command_findings(name: str, material: Path, regex: re.Pattern[str]) -> list[str]:
    try:
        entry = mcp_server_entry(name, material)
    except WireError:
        return []
    rendered = " ".join(
        [str(entry.get("command") or ""), *[str(arg) for arg in entry.get("args") or []]]
    ).strip()
    if rendered and regex.search(rendered):
        return [f"mcp command looks like a remote shell: {rendered}"]
    return []


def _skill_text_files(material: Path, *, confine: Path | None = None) -> list[Path]:
    found: list[Path] = []
    for path in _scan_files(material, confine=confine):
        target = path.resolve(strict=False)
        if _is_skill_text(path) or _is_skill_text(target):
            found.append(path)
    return found


def _is_skill_text(path: Path) -> bool:
    return path.suffix.lower() in _SKILL_TEXT_SUFFIXES or path.name == "SKILL.md"


def _kind_findings(kind: str, material: Path) -> list[str]:
    if kind == "skill":
        return _skill_findings(material)
    if kind == "prompt":
        return _prompt_findings(material)
    if kind == "package":
        return _package_findings(material)
    if kind == "mcp":
        return _mcp_findings(material)
    return [f"unknown kind '{kind}'"]


def _skill_findings(material: Path) -> list[str]:
    if not material.is_dir():
        return ["skill must be a directory containing SKILL.md"]
    skill_file = material / "SKILL.md"
    if not skill_file.is_file():
        return ["skill is missing SKILL.md"]
    text = _read_text(skill_file)
    if text is None:
        return ["SKILL.md is not a text file"]
    frontmatter = _frontmatter(text)
    if not frontmatter.get("name") or not frontmatter.get("description"):
        return ["SKILL.md frontmatter must include name and description"]
    return []


def _prompt_findings(material: Path) -> list[str]:
    files = _prompt_files(material)
    if not files:
        return ["prompt must be a text file or a directory of prompt files"]
    findings: list[str] = []
    for path in files:
        text = _read_text(path)
        if text is None:
            findings.append(f"prompt file is not text: {path.name}")
            continue
        if not text.strip():
            findings.append(f"prompt file is empty: {path.name}")
    return findings


def _package_findings(material: Path) -> list[str]:
    if not material.is_dir():
        return ["package must be a directory containing package.json or pyproject.toml"]
    if (material / "package.json").is_file():
        return _package_json_findings(material / "package.json", required=True)
    if (material / "pyproject.toml").is_file():
        return _pyproject_findings(material / "pyproject.toml")
    return ["package must contain package.json or pyproject.toml"]


def _pyproject_findings(path: Path) -> list[str]:
    text = _read_text(path)
    if text is None:
        return ["pyproject.toml is not a text file"]
    findings: list[str] = []
    if not re.search(r'(?m)^name\s*=\s*["\'][^"\']+["\']', text):
        findings.append("pyproject.toml is missing project name")
    if not re.search(r"(?m)^license\s*=", text):
        findings.append("pyproject.toml is missing license")
    return findings


def _mcp_findings(material: Path) -> list[str]:
    if not material.is_dir():
        return ["mcp must be a directory"]
    markers = ("package.json", "pyproject.toml", "index.ts", "index.js", "server.py", "main.py")
    if not any((material / name).is_file() for name in markers):
        return ["mcp directory has no server manifest or entry file"]
    package_json = material / "package.json"
    if package_json.is_file():
        return _package_json_findings(package_json, required=False)
    return []


def _package_json_findings(path: Path, *, required: bool) -> list[str]:
    if not path.is_file():
        return ["package.json is missing"] if required else []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        return ["package.json is not valid JSON text"]
    if not isinstance(data, dict):
        return ["package.json must be an object"]
    findings: list[str] = []
    if required and (not isinstance(data.get("name"), str) or not str(data.get("name")).strip()):
        findings.append("package.json is missing name")
    scripts = data.get("scripts", {})
    if scripts is None:
        scripts = {}
    if not isinstance(scripts, dict):
        return [*findings, "package.json scripts must be an object"]
    return findings


def _excerpt_files(kind: str, material: Path, *, confine: Path | None = None) -> list[Path]:
    if kind == "skill":
        files = _skill_text_files(material, confine=confine)
        files.sort(key=lambda path: (path.name != "SKILL.md", path.as_posix()))
        return files[:_EXCERPT_FILES]
    if kind == "prompt":
        return _prompt_files(material, confine=confine)[:_EXCERPT_FILES]
    scan_root = _scan_root(material, confine=confine)
    if scan_root is None:
        return []
    if scan_root.is_file():
        return [material]
    preferred = (
        "SKILL.md",
        "package.json",
        "pyproject.toml",
        "README.md",
        "index.ts",
        "index.js",
        "server.py",
        "main.py",
    )
    return [material / name for name in preferred if (material / name).is_file()][:_EXCERPT_FILES]


def _prompt_files(material: Path, *, confine: Path | None = None) -> list[Path]:
    found: list[Path] = []
    for path in _scan_files(material, confine=confine):
        target = path.resolve(strict=False)
        if _is_prompt_file(path) or _is_prompt_file(target):
            found.append(path)
    return found


def _is_prompt_file(path: Path) -> bool:
    return path.suffix.lower() in _PROMPT_SUFFIXES or path.name.lower() in {"prompt", "prompts.md"}


def _frontmatter(text: str) -> dict[str, str]:
    if not text.startswith("---"):
        return {}
    end = text.find("\n---", 3)
    if end == -1:
        return {}
    data: dict[str, str] = {}
    for line in text[3:end].splitlines():
        if not line.strip() or line.lstrip().startswith("#") or ":" not in line:
            continue
        key, _, value = line.partition(":")
        data[key.strip()] = value.strip().strip("\"'")
    return data


def _hidden_padding(text: str) -> bool:
    if _BLANK_PAD.search(text):
        return True
    for line in text.splitlines():
        if line.lstrip().startswith("|"):
            continue
        if _SPACE_PAD.search(line):
            return True
    return False


def _read_text(path: Path) -> str | None:
    try:
        blob = path.read_bytes()[:_TEXT_SCAN_BYTES]
    except OSError:
        return None
    if b"\x00" in blob:
        return None
    return blob.decode("utf-8", errors="replace")


_LICENSE_NAME = re.compile(r"^(?:LICENSE|LICENCE|COPYING)(?:[.-].*)?$", re.IGNORECASE)
_SKIP_DIRS = {
    ".git",
    ".venv",
    "venv",
    "node_modules",
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
}


def _license_findings(declared: str, checkout: Path, material: Path) -> list[str]:
    try:
        operator, required = license_terms(declared)
    except RecipeError as exc:
        return [str(exc)]
    files = _license_files(checkout, material)
    if not files:
        return ["checkout has no license file for the declared license"]
    detected: set[str] = set()
    for path in files:
        text = _read_text(path)
        if text:
            detected.update(_detect_licenses(text))
    if not detected:
        names = ", ".join(path.name for path in files)
        return [f"could not recognize a license in {names}"]
    satisfied = (
        all(item in detected for item in required)
        if operator == "AND"
        else any(item in detected for item in required)
    )
    if satisfied:
        return []
    found = ", ".join(sorted(detected))
    return [f"declared license {declared} does not match checkout license {found}"]


def _license_files(checkout: Path, material: Path) -> list[Path]:
    directories = _license_directories(checkout, material)
    files: list[Path] = []
    seen: set[Path] = set()
    for directory in directories:
        if not directory.is_dir():
            continue
        for child in directory.iterdir():
            if child.is_file() and not child.is_symlink() and _LICENSE_NAME.match(child.name):
                resolved = child.resolve(strict=False)
                if resolved not in seen:
                    seen.add(resolved)
                    files.append(child)
    if material.is_dir() and not material.is_symlink():
        for dirpath, dirnames, filenames in os.walk(material, followlinks=False):
            dirnames[:] = [
                name
                for name in dirnames
                if name not in _SKIP_DIRS and not (Path(dirpath) / name).is_symlink()
            ]
            for name in filenames:
                path = Path(dirpath) / name
                if path.is_symlink() or not _LICENSE_NAME.match(name):
                    continue
                resolved = path.resolve(strict=False)
                if resolved not in seen:
                    seen.add(resolved)
                    files.append(path)
    return files


def _license_directories(checkout: Path, material: Path) -> list[Path]:
    root = checkout.resolve(strict=False)
    start = material.resolve(strict=False)
    if not start.is_dir():
        start = start.parent
    directories: list[Path] = []
    current = start
    while True:
        directories.append(current)
        if current == root:
            break
        if root not in current.parents:
            break
        parent = current.parent
        if parent == current:
            break
        current = parent
    return directories


def _detect_licenses(text: str) -> set[str]:
    lowered = text.lower()
    detected: set[str] = set()
    if "cc0 1.0" in lowered or "cc0-1.0" in lowered or "creative commons zero" in lowered:
        detected.add("CC0-1.0")
    if "apache license" in lowered and "version 2.0" in lowered:
        detected.add("Apache-2.0")
    if "mit license" in lowered or "permission is hereby granted, free of charge" in lowered:
        detected.add("MIT")
    if "mozilla public license, version 2.0" in lowered:
        detected.add("MPL-2.0")
    if "bsd 2-clause" in lowered or "bsd-2-clause" in lowered:
        detected.add("BSD-2-Clause")
    if "bsd 3-clause" in lowered or "bsd-3-clause" in lowered:
        detected.add("BSD-3-Clause")
    if "isc license" in lowered:
        detected.add("ISC")
    if "this is free and unencumbered software released into the public domain" in lowered:
        detected.add("Unlicense")
    if "bsd zero clause" in lowered or "0bsd" in lowered:
        detected.add("0BSD")
    return detected


def _symlink_findings(checkout: Path, material: Path) -> list[str]:
    root = checkout.resolve(strict=False)
    findings: list[str] = []
    for path in _symlink_candidates(material, confine=checkout):
        if not path.is_symlink():
            continue
        target = path.resolve(strict=False)
        if not _is_inside(root, target):
            findings.append(f"symlink escapes checkout: {path.name} -> {os.readlink(path)}")
    return findings


def _symlink_candidates(material: Path, *, confine: Path | None = None) -> list[Path]:
    candidates = [material]
    root = _confine_root(material, confine)
    start = _scan_root(material, confine=confine)
    if start is None or not start.is_dir():
        return candidates
    stack = [start]
    visited: set[Path] = set()
    while stack:
        current = stack.pop()
        if current in visited:
            continue
        visited.add(current)
        try:
            children = list(current.iterdir())
        except OSError:
            continue
        for child in children:
            if child.name in _SKIP_DIRS:
                continue
            candidates.append(child)
            target = _resolved_inside(child, root)
            if target is not None and target.is_dir():
                stack.append(target)
    return candidates


def _scan_files(material: Path, *, confine: Path | None = None) -> list[Path]:
    root = _confine_root(material, confine)
    start = _scan_root(material, confine=confine)
    if start is None:
        return []
    if start.is_file():
        return [material]
    if not start.is_dir():
        return []
    found: list[Path] = []
    stack = [start]
    visited: set[Path] = set()
    while stack:
        current = stack.pop()
        if current in visited:
            continue
        visited.add(current)
        try:
            children = list(current.iterdir())
        except OSError:
            continue
        for child in children:
            if child.name in _SKIP_DIRS:
                continue
            target = _resolved_inside(child, root)
            if target is None:
                continue
            if target.is_dir():
                stack.append(target)
            elif target.is_file():
                found.append(child)
    return found


def _scan_root(material: Path, *, confine: Path | None = None) -> Path | None:
    return _resolved_inside(material, _confine_root(material, confine))


def _confine_root(material: Path, confine: Path | None) -> Path:
    base = confine if confine is not None else material
    return base.resolve(strict=False)


def _resolved_inside(path: Path, root: Path) -> Path | None:
    try:
        resolved = path.resolve(strict=False)
    except OSError:
        return None
    if _is_inside(root, resolved):
        return resolved
    return None


def _finding_path(material: Path, path: Path) -> str:
    if material.is_file() or (material.is_symlink() and material.resolve(strict=False).is_file()):
        return path.name
    roots = [material]
    resolved = material.resolve(strict=False)
    if resolved != material:
        roots.append(resolved)
    for root in roots:
        try:
            return path.relative_to(root).as_posix()
        except ValueError:
            try:
                return path.resolve(strict=False).relative_to(root.resolve(strict=False)).as_posix()
            except ValueError:
                continue
    return path.name


def _is_inside(root: Path, candidate: Path) -> bool:
    try:
        candidate.relative_to(root)
    except ValueError:
        return False
    return True
