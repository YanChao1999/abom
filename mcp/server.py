#!/usr/bin/env python3
"""stdio MCP server for the abom catalog.

Launch with `python mcp/server.py`. Messages are JSON-RPC, either one JSON
object per line or a Content-Length frame. Logs go to stderr.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any

_MAX_FRAME_BYTES = 1_000_000
_ROOT = Path(__file__).resolve().parents[1]
_SRC = _ROOT / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

from abom import __version__
from abom.cli import (
    AbomError,
    cmd_add,
    cmd_audit,
    cmd_check,
    cmd_init,
    cmd_install_recipe,
    cmd_link,
    cmd_recipes,
    cmd_remove,
    cmd_rollback,
    cmd_scan,
    cmd_search,
    cmd_show,
    cmd_sync,
    cmd_tap_add,
    cmd_tap_list,
    cmd_tap_remove,
    cmd_tap_update,
    cmd_unuse,
    cmd_update,
    cmd_upgrade,
    cmd_use,
)
from abom.project import ProjectError, find_workspace

PROTOCOL_VERSION = "2024-11-05"
SERVER_NAME = "abom"
_READ_TOOLS = {
    "list_recipes",
    "show_recipe",
    "check_recipe",
    "search_installed",
    "audit_lock",
    "scan_workspace",
    "list_taps",
}

_TOOLS: list[dict[str, Any]] = [
    {
        "name": "update_catalog",
        "description": "Refresh the remote recipe catalog, advisory feed, and private taps. Does not upgrade installed checkouts.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "list_recipes",
        "description": "List abom recipes. Optionally filter by name, kind, or description.",
        "inputSchema": {
            "type": "object",
            "properties": {"query": {"type": "string"}},
            "additionalProperties": False,
        },
    },
    {
        "name": "show_recipe",
        "description": "Show one abom recipe, whether it is installed, and the check result when it is installed.",
        "inputSchema": {
            "type": "object",
            "properties": {"name": {"type": "string"}},
            "required": ["name"],
            "additionalProperties": False,
        },
    },
    {
        "name": "check_recipe",
        "description": "Verify an abom recipe's kind and install safety. Clones temporarily when it is not installed.",
        "inputSchema": {
            "type": "object",
            "properties": {"name": {"type": "string"}},
            "required": ["name"],
            "additionalProperties": False,
        },
    },
    {
        "name": "install_recipe",
        "description": "Install an abom recipe by name after the kind and security check passes. Optionally wire it with use_target.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "name": {"type": "string"},
                "use_target": {
                    "type": "string",
                    "description": "Project root to wire into; use '.' for the nearest workspace from cwd",
                },
                "agent": {
                    "type": "string",
                    "enum": ["cursor", "claude", "copilot", "agents", "codex", "all"],
                },
                "workspace": {"type": "string"},
            },
            "required": ["name"],
            "additionalProperties": False,
        },
    },
    {
        "name": "search_installed",
        "description": "List installed abom tools, optionally filtered by name.",
        "inputSchema": {
            "type": "object",
            "properties": {"query": {"type": "string"}},
            "additionalProperties": False,
        },
    },
    {
        "name": "link_tool",
        "description": "Symlink an installed abom tool into a target repository's .abom directory.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "name": {"type": "string"},
                "target_repo": {"type": "string"},
                "link_name": {"type": "string"},
            },
            "required": ["name", "target_repo"],
            "additionalProperties": False,
        },
    },
    {
        "name": "init_project",
        "description": "Initialize .abom/project.json in the nearest workspace.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "agent": {
                    "anyOf": [
                        {
                            "type": "string",
                            "enum": ["cursor", "claude", "copilot", "agents", "codex", "all"],
                        },
                        {
                            "type": "array",
                            "items": {
                                "type": "string",
                                "enum": ["cursor", "claude", "copilot", "agents", "codex", "all"],
                            },
                            "minItems": 1,
                        },
                    ]
                }
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "add_recipe",
        "description": "Install if needed, wire the nearest workspace, and update abom.lock.json.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "name": {"type": "string"},
                "agent": {
                    "type": "string",
                    "enum": ["cursor", "claude", "copilot", "agents", "codex", "all"],
                },
            },
            "required": ["name"],
            "additionalProperties": False,
        },
    },
    {
        "name": "use_tool",
        "description": "Wire an installed skill, prompt, or MCP into Cursor, Claude, Copilot, agents, or Codex paths.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "name": {"type": "string"},
                "target_repo": {
                    "type": "string",
                    "description": "Project root; omit to use the nearest workspace from cwd",
                },
                "agent": {
                    "type": "string",
                    "enum": ["cursor", "claude", "copilot", "agents", "codex", "all"],
                },
                "link_name": {"type": "string"},
                "workspace": {"type": "string"},
            },
            "required": ["name"],
            "additionalProperties": False,
        },
    },
    {
        "name": "unuse_tool",
        "description": "Remove wiring for a tool from the nearest workspace.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "name": {"type": "string"},
                "target_repo": {"type": "string"},
            },
            "required": ["name"],
            "additionalProperties": False,
        },
    },
    {
        "name": "upgrade_tool",
        "description": "Upgrade one installed recipe checkout, or all of them when name is omitted.",
        "inputSchema": {
            "type": "object",
            "properties": {"name": {"type": "string"}},
            "additionalProperties": False,
        },
    },
    {
        "name": "rollback_tool",
        "description": "Restore an installed recipe to its previous receipt commit.",
        "inputSchema": {
            "type": "object",
            "properties": {"name": {"type": "string"}},
            "required": ["name"],
            "additionalProperties": False,
        },
    },
    {
        "name": "sync_tools",
        "description": "Install stored commits so they match abom.lock.json without removing other pins.",
        "inputSchema": {
            "type": "object",
            "properties": {"lock_file": {"type": "string"}},
            "additionalProperties": False,
        },
    },
    {
        "name": "audit_lock",
        "description": "Replay advisories and project policy against a lock file without installing.",
        "inputSchema": {
            "type": "object",
            "properties": {"lock_file": {"type": "string"}},
            "additionalProperties": False,
        },
    },
    {
        "name": "scan_workspace",
        "description": "Discover skills, prompts, and MCP configs in the nearest workspace and check them.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "strict": {
                    "type": "boolean",
                    "description": "Fail when a discovered material is not managed by abom",
                }
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "list_taps",
        "description": "List the public core trust root and registered private catalog taps.",
        "inputSchema": {
            "type": "object",
            "properties": {},
            "additionalProperties": False,
        },
    },
    {
        "name": "add_tap",
        "description": "Register a local path, https catalog JSON, or git catalog as a named private tap.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "name": {"type": "string"},
                "source": {"type": "string"},
                "ref": {"type": "string"},
                "path": {"type": "string"},
            },
            "required": ["name", "source"],
            "additionalProperties": False,
        },
    },
    {
        "name": "update_tap",
        "description": "Refresh cached url/git taps.",
        "inputSchema": {
            "type": "object",
            "properties": {"name": {"type": "string"}},
            "additionalProperties": False,
        },
    },
    {
        "name": "remove_tap",
        "description": "Remove a registered private catalog tap.",
        "inputSchema": {
            "type": "object",
            "properties": {"name": {"type": "string"}},
            "required": ["name"],
            "additionalProperties": False,
        },
    },
    {
        "name": "remove_tool",
        "description": "Remove an installed abom tool and its receipt.",
        "inputSchema": {
            "type": "object",
            "properties": {"name": {"type": "string"}},
            "required": ["name"],
            "additionalProperties": False,
        },
    },
]


def handle_message(message: dict[str, Any]) -> dict[str, Any] | None:
    method = message.get("method")
    if not isinstance(method, str):
        return _error(message.get("id"), -32600, "invalid request")
    if method.startswith("notifications/") or "id" not in message:
        return None
    msg_id = message.get("id")
    params = message.get("params")
    if params is None:
        params = {}
    if not isinstance(params, dict):
        return _error(msg_id, -32602, "invalid params")

    if method == "initialize":
        return _result(
            msg_id,
            {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {"tools": {}},
                "serverInfo": {"name": SERVER_NAME, "version": __version__},
            },
        )
    if method == "ping":
        return _result(msg_id, {})
    if method == "tools/list":
        return _result(msg_id, {"tools": _visible_tools()})
    if method == "tools/call":
        return _result(msg_id, _call_tool(params))
    return _error(msg_id, -32601, f"method not found: {method}")


def _call_tool(params: dict[str, Any]) -> dict[str, Any]:
    name = params.get("name")
    arguments = params.get("arguments") or {}
    if not isinstance(name, str) or not isinstance(arguments, dict):
        return _tool_error("tools/call requires a tool name and arguments object")
    if name not in _READ_TOOLS and not _write_enabled():
        return _tool_error("MCP write tools are disabled; set ABOM_MCP_WRITE=1")
    try:
        text = _dispatch(name, arguments)
    except AbomError as exc:
        return _tool_error(str(exc))
    except KeyError as exc:
        return _tool_error(f"missing argument {exc}")
    return {"content": [{"type": "text", "text": text}], "isError": False}


def _dispatch(name: str, arguments: dict[str, Any]) -> str:
    if name == "list_recipes":
        return "\n".join(cmd_recipes(arguments.get("query")))
    if name == "show_recipe":
        return cmd_show(_required(arguments, "name"))
    if name == "check_recipe":
        return cmd_check(_required(arguments, "name"))
    if name == "install_recipe":
        use_target = arguments.get("use_target")
        workspace = arguments.get("workspace")
        agent = arguments.get("agent")
        confine = _mcp_workspace()
        return cmd_install_recipe(
            _required(arguments, "name"),
            use_target=_workspace_target(
                use_target if isinstance(use_target, str) else None, allow_nearest=True
            ),
            agent=agent if isinstance(agent, str) else None,
            workspace=_workspace_target(workspace if isinstance(workspace, str) else None),
            confine=confine,
        )
    if name == "search_installed":
        found = cmd_search(arguments.get("query"))
        return "\n".join(found)
    if name == "link_tool":
        target = _workspace_target(_required(arguments, "target_repo"))
        if target is None:
            raise AbomError("target repository is required")
        return cmd_link(
            _required(arguments, "name"),
            target,
            arguments.get("link_name"),
            confine=_mcp_workspace(),
        )
    if name == "init_project":
        agent = arguments.get("agent")
        confine = _mcp_workspace()
        if isinstance(agent, str):
            return cmd_init(agents=[agent], confine=confine)
        if isinstance(agent, list) and agent and all(isinstance(item, str) for item in agent):
            return cmd_init(agents=agent, confine=confine)
        return cmd_init(confine=confine)
    if name == "add_recipe":
        agent = arguments.get("agent")
        return "\n".join(
            cmd_add(
                _required(arguments, "name"),
                agent=agent if isinstance(agent, str) else None,
                confine=_mcp_workspace(),
            )
        )
    if name == "use_tool":
        target = arguments.get("target_repo")
        agent = arguments.get("agent")
        workspace = arguments.get("workspace")
        return cmd_use(
            _required(arguments, "name"),
            _workspace_target(target if isinstance(target, str) else None, allow_nearest=True),
            agent=agent if isinstance(agent, str) else None,
            link_name=arguments.get("link_name"),
            workspace=_workspace_target(workspace if isinstance(workspace, str) else None),
            confine=_mcp_workspace(),
        )
    if name == "unuse_tool":
        target = arguments.get("target_repo")
        return cmd_unuse(
            _required(arguments, "name"),
            _workspace_target(target if isinstance(target, str) else None, allow_nearest=True),
            confine=_mcp_workspace(),
        )
    if name == "update_catalog":
        return "\n".join(cmd_update())
    if name == "upgrade_tool":
        name_arg = arguments.get("name")
        lines = cmd_upgrade(name_arg if isinstance(name_arg, str) else None)
        return "\n".join(lines)
    if name == "rollback_tool":
        return cmd_rollback(_required(arguments, "name"))
    if name == "sync_tools":
        lock_file = arguments.get("lock_file")
        path = _confined_lock_path(lock_file)
        return "\n".join(cmd_sync(path))
    if name == "audit_lock":
        lock_file = arguments.get("lock_file")
        path = Path(lock_file).expanduser() if isinstance(lock_file, str) and lock_file else None
        return cmd_audit(path)
    if name == "scan_workspace":
        strict = arguments.get("strict") is True
        return cmd_scan(strict=strict)
    if name == "list_taps":
        return "\n".join(cmd_tap_list())
    if name == "add_tap":
        source = arguments.get("source") or arguments.get("catalog")
        if not isinstance(source, str) or not source.strip():
            raise KeyError("source")
        ref = arguments.get("ref")
        path = arguments.get("path")
        return cmd_tap_add(
            _required(arguments, "name"),
            source,
            ref=ref if isinstance(ref, str) else "main",
            path=path if isinstance(path, str) else "recipes.json",
        )
    if name == "update_tap":
        name_arg = arguments.get("name")
        return "\n".join(cmd_tap_update(name_arg if isinstance(name_arg, str) else None))
    if name == "remove_tap":
        return cmd_tap_remove(_required(arguments, "name"))
    if name == "remove_tool":
        return cmd_remove(_required(arguments, "name"))
    raise AbomError(f"unknown tool '{name}'")


def _write_enabled() -> bool:
    return os.environ.get("ABOM_MCP_WRITE", "").strip().lower() in {"1", "true", "yes"}


def _visible_tools() -> list[dict[str, Any]]:
    if _write_enabled():
        return _TOOLS
    return [tool for tool in _TOOLS if tool["name"] in _READ_TOOLS]


def _mcp_workspace() -> Path:
    try:
        return find_workspace().resolve()
    except ProjectError as exc:
        raise AbomError(str(exc)) from exc


def _workspace_target(target: str | None, *, allow_nearest: bool = False) -> str | None:
    if target is None:
        return None
    cleaned = str(target).strip()
    if allow_nearest and cleaned in {".", ""}:
        return "."
    if not cleaned:
        return None
    workspace = _mcp_workspace()
    resolved = Path(cleaned).expanduser().resolve(strict=False)
    if resolved != workspace and workspace not in resolved.parents:
        raise AbomError(f"MCP target '{resolved}' is outside the current workspace")
    return str(resolved)


def _confined_lock_path(lock_file: object) -> Path | None:
    if not isinstance(lock_file, str) or not lock_file.strip():
        return None
    resolved = Path(lock_file).expanduser().resolve(strict=False)
    workspace = _mcp_workspace()
    if resolved != workspace and workspace not in resolved.parents:
        raise AbomError(f"MCP target '{resolved}' is outside the current workspace")
    return resolved


def _required(arguments: dict[str, Any], key: str) -> str:
    value = arguments.get(key)
    if not isinstance(value, str) or not value.strip():
        raise KeyError(key)
    return value


def _tool_error(text: str) -> dict[str, Any]:
    return {"content": [{"type": "text", "text": text}], "isError": True}


def _result(msg_id: Any, result: dict[str, Any]) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": msg_id, "result": result}


def _error(msg_id: Any, code: int, message: str) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": msg_id, "error": {"code": code, "message": message}}


def read_message(stream: Any) -> dict[str, Any] | None:
    line = stream.readline()
    if not line:
        return None
    if line.lower().startswith(b"content-length:"):
        length = int(line.split(b":", 1)[1].strip())
        if length < 0 or length > _MAX_FRAME_BYTES:
            raise json.JSONDecodeError("frame too large", "", 0)
        while True:
            header = stream.readline()
            if header in (b"\n", b"\r\n", b""):
                break
        body = stream.read(length)
        return json.loads(body.decode("utf-8"))
    text = line.decode("utf-8").strip()
    if not text:
        return read_message(stream)
    return json.loads(text)


def write_message(stream: Any, message: dict[str, Any]) -> None:
    body = json.dumps(message, separators=(",", ":")).encode("utf-8")
    stream.write(f"Content-Length: {len(body)}\r\n\r\n".encode("ascii"))
    stream.write(body)
    stream.flush()


def main() -> int:
    while True:
        try:
            message = read_message(sys.stdin.buffer)
        except json.JSONDecodeError:
            write_message(sys.stdout.buffer, _error(None, -32700, "parse error"))
            continue
        if message is None:
            return 0
        response = handle_message(message)
        if response is not None:
            write_message(sys.stdout.buffer, response)


if __name__ == "__main__":
    raise SystemExit(main())
