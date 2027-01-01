#!/usr/bin/env python3
"""Build the GitHub Pages site from the recipe catalog."""

from __future__ import annotations

import html
import json
import re
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "src" / "abom" / "recipes.json"
ADVISORIES = ROOT / "src" / "abom" / "advisories.json"
SITE = ROOT / "site"
HOME = "https://yanchao1999.github.io/abom/"
REPO = "https://github.com/YanChao1999/abom"
FEED = f"{HOME}advisories.json"
_COMMIT = re.compile(r"^[0-9a-f]{40}$")

COMMANDS = [
    (
        "install <name> [--use] [--locked]",
        "Install a catalog recipe; bare --use wires the nearest workspace",
    ),
    (
        "add <name>",
        "Install if needed, wire the nearest workspace, and update abom.lock.json",
    ),
    (
        "init [--agent name]...",
        "Create .abom/project.json. Repeat --agent for more than one default",
    ),
    ("use <name> [target]", "Wire into the nearest workspace from cwd (uv-style)"),
    ("unuse <name>", "Remove project wiring (skills/prompts/mcp + project.json)"),
    ("update", "Refresh the remote recipe catalog and private taps"),
    ("upgrade [name]", "Move installed checkouts to the recipe ref tip"),
    ("rollback <name>", "Restore the previous receipt commit"),
    (
        "lock [--check]",
        "Write or verify abom.lock.json (commit, digest, rules version, advisory digest)",
    ),
    ("sync", "Install each locked commit into the store without removing other pins"),
    ("audit", "Replay advisories and project policy against the lock without installing"),
    (
        "tap list|add|update|remove",
        "Private path/url/git catalog taps over the public core trust root",
    ),
    ("catalogs", "List merged catalog sources and the trust root"),
    ("recipes [query]", "List installable recipes"),
    ("info <name>", "Show one catalog entry"),
    ("show <name>", "Catalog entry, install state, and check result"),
    ("check <name>", "Verify kind, license, and advisories"),
    ("report <name>", "Print a reproducible JSON security report"),
    ("advisories [query]", "List published ABOM advisories"),
    ("advisory <id>", "Show one advisory"),
    ("search [query]", "List installed tools"),
    ("link <name> <target>", "Symlink into <target>/.abom/"),
    ("remove <name>", "Remove an installed tool and its receipt"),
]


def _require_pinned_core(catalog: dict) -> None:
    recipes = catalog.get("recipes")
    if not isinstance(recipes, list) or not recipes:
        raise SystemExit("recipes.json must contain a recipes list")
    for recipe in recipes:
        if not isinstance(recipe, dict):
            raise SystemExit("recipes.json contains a non-object recipe")
        name = recipe.get("name") or "<unnamed>"
        source = recipe.get("source")
        if not isinstance(source, dict):
            raise SystemExit(f"recipe '{name}' is missing a source object")
        git = str(source.get("git") or "")
        ref = str(source.get("ref") or "")
        if not git.lower().startswith("https://"):
            raise SystemExit(f"recipe '{name}' core git url must be https")
        if not _COMMIT.fullmatch(ref):
            raise SystemExit(f"recipe '{name}' core source.ref must be a 40-character commit pin")


def main() -> None:
    catalog = json.loads(CATALOG.read_text(encoding="utf-8"))
    _require_pinned_core(catalog)
    advisories = json.loads(ADVISORIES.read_text(encoding="utf-8"))
    recipes = sorted(catalog["recipes"], key=lambda recipe: recipe["name"])
    advisory_entries = advisories.get("advisories") or []
    rows = "\n".join(_row(recipe) for recipe in recipes)
    command_rows = "\n".join(_command_row(command, summary) for command, summary in COMMANDS)
    advisory_rows = "\n".join(_advisory_row(item) for item in advisory_entries)
    if not advisory_rows:
        advisory_rows = (
            '<tr><td colspan="3">No published advisories yet. '
            f'Subscribe to <a href="{FEED}"><code>{FEED}</code></a>.</td></tr>'
        )
    SITE.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(ADVISORIES, SITE / "advisories.json")
    shutil.copyfile(CATALOG, SITE / "recipes.json")
    (SITE / "index.html").write_text(_page(rows, command_rows, advisory_rows), encoding="utf-8")


def _row(recipe: dict) -> str:
    name = html.escape(recipe["name"])
    kind = html.escape(recipe["kind"])
    license_id = html.escape(recipe["license"])
    description = html.escape(recipe["description"])
    homepage = html.escape(recipe["homepage"], quote=True)
    return (
        "<tr>"
        f'<td><a href="{homepage}"><code>{name}</code></a></td>'
        f"<td>{kind}</td>"
        f"<td>{license_id}</td>"
        f"<td>{description}</td>"
        "</tr>"
    )


def _command_row(command: str, summary: str) -> str:
    return (
        f"<tr><td><code>abom {html.escape(command)}</code></td><td>{html.escape(summary)}</td></tr>"
    )


def _advisory_row(item: dict) -> str:
    advisory_id = html.escape(str(item.get("id") or ""))
    severity = html.escape(str(item.get("severity") or ""))
    summary = html.escape(str(item.get("summary") or ""))
    return f"<tr><td><code>{advisory_id}</code></td><td>{severity}</td><td>{summary}</td></tr>"


def _page(rows: str, command_rows: str, advisory_rows: str) -> str:
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>abom</title>
  <meta name="description" content="Install an agent tool with one command, wire it into the nearest workspace, and pin it with a lock file.">
  <link rel="canonical" href="{HOME}">
  <style>
    :root {{
      color-scheme: light;
      --ink: #1c1915;
      --muted: #5c564c;
      --line: #d9d1c3;
      --paper: #f6f1e8;
      --card: #fffdf8;
      --mark: #8f3d1b;
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      background: var(--paper);
      color: var(--ink);
      font: 18px/1.5 Georgia, "Iowan Old Style", "Palatino Linotype", Palatino, serif;
    }}
    main {{
      max-width: 920px;
      margin: 0 auto;
      padding: 48px 20px 72px;
    }}
    h1 {{
      margin: 0 0 8px;
      font-size: 56px;
      line-height: 1;
      letter-spacing: -0.03em;
    }}
    h1 span {{ color: var(--mark); }}
    .lede {{
      max-width: 38rem;
      margin: 0 0 28px;
      color: var(--muted);
    }}
    .panels {{
      display: grid;
      grid-template-columns: 1fr 1fr 1fr;
      gap: 16px;
      margin-bottom: 36px;
    }}
    .panels section {{
      background: var(--card);
      border: 1px solid var(--line);
      padding: 16px 18px;
    }}
    .panels h2 {{ margin: 0 0 8px; }}
    .panels p {{
      margin: 0 0 8px;
      color: var(--muted);
      font-size: 16px;
    }}
    @media (max-width: 860px) {{
      .panels {{ grid-template-columns: 1fr; }}
      h1 {{ font-size: 44px; }}
    }}
    code, pre {{
      font-family: "IBM Plex Mono", "ui-monospace", "SFMono-Regular", Menlo, Consolas, monospace;
    }}
    pre {{
      margin: 8px 0 0;
      overflow-x: auto;
      white-space: pre;
    }}
    h2 {{
      font-size: 22px;
      margin: 0 0 12px;
    }}
    section.block {{ margin-bottom: 36px; }}
    table {{
      width: 100%;
      border-collapse: collapse;
      background: var(--card);
    }}
    th, td {{
      text-align: left;
      vertical-align: top;
      padding: 10px 12px;
      border-bottom: 1px solid var(--line);
      font-size: 16px;
    }}
    th {{
      font-size: 13px;
      letter-spacing: 0.04em;
      text-transform: uppercase;
      color: var(--muted);
    }}
    a {{ color: inherit; }}
    footer {{
      margin-top: 28px;
      color: var(--muted);
    }}
  </style>
</head>
<body>
  <main>
    <h1>ab<span>om</span></h1>
    <p class="lede">Agent materials as a supply chain: check before install, wire the nearest workspace, pin digests, and subscribe to ABOM advisories.</p>
    <div class="panels">
      <section>
        <h2>Install</h2>
        <p>Name the tool. The git URL stays in the catalog.</p>
        <pre><code>pip install abom
abom install abom-skill</code></pre>
      </section>
      <section>
        <h2>Wire</h2>
        <p>add wires the nearest workspace and writes the lock.</p>
        <pre><code>abom init
abom add abom-skill
abom unuse abom-skill</code></pre>
      </section>
      <section>
        <h2>Pin</h2>
        <p>Lock digests, sync, and overlay private taps.</p>
        <pre><code>abom lock --check
abom audit
abom sync
abom tap add team https://example.com/team.json</code></pre>
      </section>
    </div>
    <section class="block">
      <h2>Commands</h2>
      <table>
        <thead>
          <tr><th>Command</th><th>What it does</th></tr>
        </thead>
        <tbody>
          {command_rows}
        </tbody>
      </table>
    </section>
    <section class="block">
      <h2>Advisories</h2>
      <p class="lede">Machine-readable feed: <a href="{FEED}"><code>{FEED}</code></a>. Set <code>ABOM_ADVISORIES</code> or <code>ABOM_ADVISORIES_EXTRA</code> to subscribe.</p>
      <table>
        <thead>
          <tr><th>Id</th><th>Severity</th><th>Summary</th></tr>
        </thead>
        <tbody>
          {advisory_rows}
        </tbody>
      </table>
    </section>
    <p class="lede">Skills, prompts, MCP servers, and packages.</p>
    <h2>Recipes</h2>
    <table>
      <thead>
        <tr><th>Name</th><th>Kind</th><th>License</th><th>What it is</th></tr>
      </thead>
      <tbody>
        {rows}
      </tbody>
    </table>
    <footer>
      <a href="{REPO}">YanChao1999/abom</a>
      · MIT
    </footer>
  </main>
</body>
</html>
"""


if __name__ == "__main__":
    main()
