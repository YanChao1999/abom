"""Discover skills, prompts, and MCP configs already present in a workspace."""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from pathlib import Path

from abom.advisory import AdvisoryError, load_rules
from abom.check import inspect_local
from abom.wire import PROMPT_TARGETS, SKILL_TARGETS

SCAN_SCHEMA = "abom.scan/v1"
_SKIP_DIR_NAMES = {
    ".git",
    ".hg",
    ".svn",
    ".venv",
    "venv",
    "node_modules",
    "__pycache__",
    ".tox",
    ".mypy_cache",
    ".pytest_cache",
    "dist",
    "build",
}
_SKILL_PARENTS = {tuple(path.split("/")) for paths in SKILL_TARGETS.values() for path in paths}
_PROMPT_PARENTS = {tuple(path.split("/")) for paths in PROMPT_TARGETS.values() for path in paths}
_RUNNERS = {"npx", "npx.cmd", "uvx", "bunx", "pnpx", "pipx", "pnpm"}
_NPM_PIN = re.compile(r"^(@[^/]+/)?[^@]+@(?!latest$)[^\s]+$")
_PY_PIN = re.compile(r"^[A-Za-z0-9_.-]+==[^\s]+$")


@dataclass(frozen=True)
class Discovered:
    kind: str
    name: str
    path: str
    managed: bool
    ok: bool
    findings: tuple[str, ...]
    recipe: str | None = None


@dataclass(frozen=True)
class ScanReport:
    workspace: Path
    items: tuple[Discovered, ...]
    ok: bool

    @property
    def unmanaged(self) -> tuple[Discovered, ...]:
        return tuple(item for item in self.items if not item.managed)


def scan_workspace(workspace: Path, *, strict: bool = False) -> ScanReport:
    root = workspace.expanduser().resolve(strict=False)
    if not root.is_dir():
        raise FileNotFoundError(f"workspace '{root}' is not a directory")
    items: list[Discovered] = []
    for kind, path in _discover_materials(root):
        items.append(_inspect_material_item(root, kind, path))
    for config in _discover_mcp_files(root):
        items.extend(_inspect_mcp_file(root, config))
    items.sort(key=lambda item: (item.kind, item.path, item.name))
    failed = any(not item.ok for item in items)
    if strict and any(not item.managed for item in items):
        failed = True
    return ScanReport(root, tuple(items), not failed)


def format_scan(report: ScanReport) -> str:
    status = "pass" if report.ok else "fail"
    lines = [
        f"scan: {status}",
        f"workspace: {report.workspace}",
        f"found: {len(report.items)}",
    ]
    if not report.items:
        lines.append("no skills, prompts, or MCP configs found")
        return "\n".join(lines)
    for item in report.items:
        owner = item.recipe or ("managed" if item.managed else "unmanaged")
        result = "ok" if item.ok else "fail"
        lines.append(f"{item.kind}  {owner}  {result}  {item.path}")
        for finding in item.findings:
            lines.append(f"  - {finding}")
    return "\n".join(lines)


def scan_to_dict(report: ScanReport) -> dict:
    return {
        "schema": SCAN_SCHEMA,
        "ok": report.ok,
        "workspace": str(report.workspace),
        "items": [
            {
                "kind": item.kind,
                "name": item.name,
                "path": item.path,
                "managed": item.managed,
                "recipe": item.recipe,
                "ok": item.ok,
                "findings": list(item.findings),
            }
            for item in report.items
        ],
    }


def _discover_materials(root: Path) -> list[tuple[str, Path]]:
    found: list[tuple[str, Path]] = []
    seen: set[Path] = set()
    for directory in _walk_dirs(root):
        kind = _parent_kind(root, directory)
        if kind is None:
            continue
        try:
            children = sorted(directory.iterdir(), key=lambda path: path.name)
        except OSError:
            continue
        for child in children:
            if child.name.startswith("."):
                continue
            key = child
            if key in seen:
                continue
            seen.add(key)
            found.append((kind, child))
    return found


def _discover_mcp_files(root: Path) -> list[Path]:
    found: list[Path] = []
    seen: set[Path] = set()
    for directory in _walk_dirs(root):
        try:
            children = list(directory.iterdir())
        except OSError:
            continue
        for child in children:
            if not child.is_file() and not child.is_symlink():
                continue
            if not _is_mcp_file(root, child):
                continue
            resolved = child.resolve(strict=False)
            if resolved in seen:
                continue
            seen.add(resolved)
            found.append(child)
    return sorted(found, key=lambda path: path.as_posix())


def _walk_dirs(root: Path) -> list[Path]:
    found: list[Path] = []
    stack = [root]
    visited: set[Path] = set()
    while stack:
        current = stack.pop()
        try:
            resolved = current.resolve(strict=False)
        except OSError:
            continue
        if resolved in visited:
            continue
        visited.add(resolved)
        found.append(current)
        if _parent_kind(root, current) is not None:
            continue
        try:
            children = list(current.iterdir())
        except OSError:
            continue
        for child in children:
            if child.name in _SKIP_DIR_NAMES:
                continue
            if child.is_symlink():
                target = child.resolve(strict=False)
                if target.is_dir() and _is_inside(root, target):
                    stack.append(child)
                continue
            if child.is_dir():
                stack.append(child)
    return found


def _parent_kind(root: Path, directory: Path) -> str | None:
    try:
        parts = directory.resolve(strict=False).relative_to(root).parts
    except ValueError:
        try:
            parts = directory.relative_to(root).parts
        except ValueError:
            return None
    if len(parts) >= 2 and parts[-2:] in _SKILL_PARENTS:
        return "skill"
    if len(parts) >= 2 and parts[-2:] in _PROMPT_PARENTS:
        return "prompt"
    return None


def _is_mcp_file(root: Path, path: Path) -> bool:
    try:
        parts = path.resolve(strict=False).relative_to(root).parts
    except ValueError:
        try:
            parts = path.relative_to(root).parts
        except ValueError:
            return False
    if parts[-1:] == (".mcp.json",) or parts == (".mcp.json",):
        return True
    if len(parts) >= 2 and parts[-2:] in {(".cursor", "mcp.json"), (".vscode", "mcp.json")}:
        return True
    return False


def _inspect_material_item(root: Path, kind: str, path: Path) -> Discovered:
    relative = _relative(root, path)
    managed, recipe = _managed_link(path)
    findings: list[str] = []
    target = path.resolve(strict=False)
    if path.is_symlink() and not _allowed_target(root, target):
        findings.append(f"symlink leaves the workspace and abom store: {relative}")
    confine = _scan_confine(root, target, managed=managed)
    report = inspect_local(kind, path, confine=confine)
    findings.extend(report.findings)
    ok = not findings
    return Discovered(kind, path.name, relative, managed, ok, tuple(findings), recipe)


def _inspect_mcp_file(root: Path, path: Path) -> list[Discovered]:
    relative = _relative(root, path)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        return [
            Discovered(
                "mcp",
                path.name,
                relative,
                False,
                False,
                (f"could not read MCP config: {exc}",),
            )
        ]
    if not isinstance(data, dict):
        return [
            Discovered("mcp", path.name, relative, False, False, ("MCP config must be an object",))
        ]
    servers = data.get("mcpServers")
    if servers is None:
        servers = data.get("servers")
    if servers is None:
        return []
    if not isinstance(servers, dict):
        return [
            Discovered(
                "mcp",
                path.name,
                relative,
                False,
                False,
                ("mcpServers must be an object",),
            )
        ]
    items: list[Discovered] = []
    remote = _remote_shell_pattern()
    for name, entry in servers.items():
        label = str(name)
        item_path = f"{relative}#{label}"
        findings: list[str] = []
        if not isinstance(entry, dict):
            findings.append("MCP server entry must be an object")
            items.append(Discovered("mcp", label, item_path, False, False, tuple(findings)))
            continue
        command = entry.get("command")
        args = entry.get("args") if isinstance(entry.get("args"), list) else []
        rendered = " ".join(
            [str(command or ""), *[str(arg) for arg in args if isinstance(arg, (str, int, float))]]
        ).strip()
        managed, recipe = _managed_mcp(command, args)
        if remote is not None and rendered and remote.search(rendered):
            findings.append(f"mcp command looks like a remote shell: {rendered}")
        unpinned = _unpinned_runner(command, args)
        if unpinned:
            findings.append(unpinned)
        items.append(
            Discovered("mcp", label, item_path, managed, not findings, tuple(findings), recipe)
        )
    return items


def _managed_link(path: Path) -> tuple[bool, str | None]:
    if not path.is_symlink():
        return False, None
    target = path.resolve(strict=False)
    home = _abom_home()
    if not _is_inside(home, target):
        return False, None
    recipe = _recipe_from_store(target, home)
    return True, recipe


def _managed_mcp(command: object, args: list) -> tuple[bool, str | None]:
    home = _abom_home()
    candidates = [command, *args]
    for value in candidates:
        if not isinstance(value, str) or not value or value.startswith("-"):
            continue
        path = Path(value).expanduser()
        if not path.is_absolute():
            continue
        resolved = path.resolve(strict=False)
        if _is_inside(home, resolved):
            return True, _recipe_from_store(resolved, home)
    return False, None


def _recipe_from_store(target: Path, home: Path) -> str | None:
    try:
        relative = target.relative_to(home)
    except ValueError:
        return None
    parts = relative.parts
    if len(parts) >= 2 and parts[0] in {"store", "tools"}:
        return parts[1]
    return None


def _scan_confine(root: Path, target: Path, *, managed: bool) -> Path:
    if managed:
        home = _abom_home()
        try:
            parts = target.relative_to(home).parts
        except ValueError:
            return target if target.exists() else root
        if len(parts) >= 3 and parts[0] == "store":
            return home / "store" / parts[1] / parts[2]
        if len(parts) >= 2 and parts[0] == "tools":
            return home / "tools" / parts[1]
        return home
    return root


def _allowed_target(root: Path, target: Path) -> bool:
    return _is_inside(root, target) or _is_inside(_abom_home(), target)


def _abom_home() -> Path:
    raw = os.environ.get("ABOM_HOME")
    return (Path(raw).expanduser() if raw else Path.home() / ".abom").resolve(strict=False)


def _relative(root: Path, path: Path) -> str:
    try:
        return path.relative_to(root).as_posix()
    except ValueError:
        return path.as_posix()


def _is_inside(root: Path, candidate: Path) -> bool:
    try:
        candidate.relative_to(root)
    except ValueError:
        return False
    return True


def _unpinned_runner(command: object, args: list) -> str | None:
    tokens = []
    if isinstance(command, str) and command.strip():
        tokens.append(command.strip())
    tokens.extend(str(arg) for arg in args if isinstance(arg, str))
    if not tokens:
        return None
    runner = Path(tokens[0]).name.lower()
    rest = tokens[1:]
    if runner == "pnpm" and rest[:1] == ["dlx"]:
        runner = "pnpx"
        rest = rest[1:]
    if runner not in _RUNNERS and runner != "pnpx":
        return None
    packages = [token for token in rest if token and not token.startswith("-")]
    if not packages:
        return f"unpinned package runner: {' '.join(tokens)}"
    spec = packages[0]
    if runner in {"uvx", "pipx"}:
        pinned = bool(_PY_PIN.fullmatch(spec.split("[", 1)[0]))
    else:
        pinned = bool(_NPM_PIN.fullmatch(spec))
    if pinned:
        return None
    return f"unpinned package runner: {' '.join(tokens)}"


def _remote_shell_pattern() -> re.Pattern[str] | None:
    try:
        _version, rules = load_rules()
    except AdvisoryError:
        return None
    for rule in rules:
        if rule.id == "ABOM-RULE-remote-shell" and rule.pattern:
            flags = re.IGNORECASE if "i" in rule.flags.lower() else 0
            return re.compile(rule.pattern, flags)
    return None
