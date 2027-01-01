---
name: abom
description: Install, check, use, sync, update, upgrade, lock, roll back, and tap private catalogs for agent skills, prompts, MCP servers, and packages with the abom CLI. Use when the user wants to add an agent material, refresh the recipe catalog, wire it into Cursor/Claude/Copilot/Codex paths, pin commits, or overlay a private catalog on the public core trust root.
---

# abom

abom is the agent bill of materials manager. Recipes are published from `src/abom/recipes.json` to `https://yanchao1999.github.io/abom/recipes.json`. Installed clients refresh that catalog when the detached Ed25519 signature verifies, the schema is `abom.catalog/v1`, and the entry parses; a missing signature, failed refresh, or an entry this client cannot parse keeps the packaged recipe. Install by recipe name. The git URL stays in the catalog.

## When to use

Use this skill when the user asks to install a skill, prompt, MCP server, or package, to add a recipe, or to see what is already installed. Run `abom check <name>` before `abom install <name>` when the recipe is new.

## Commands

```bash
abom recipes [query]
abom info <name>
abom show <name>
abom check <name>
abom init [--agent cursor] [--agent claude]
abom add <name>
abom install <name> [--use --agent cursor]
abom use <name>
abom unuse <name>
abom update
abom upgrade [name]
abom lock [--check]
abom audit
abom scan [--strict]
abom sync
abom rollback <name>
abom tap list
abom tap add <name> <path|https://…json|git-url>
abom tap update [name]
abom catalogs
abom search [query]
abom link <name> <target_repo> [--link-name <name>]
abom remove <name>
```

`abom init --agent cursor --agent claude` records both as the project default. `abom use` and `abom add` wire every recorded agent when `--agent` is omitted. `abom add` stores the recipe ref tip at `$ABOM_HOME/store/<name>/<commit>`, wires the nearest workspace to that tree, and updates `abom.lock.json` (commit, digest, rules version, advisory digest). Two projects can pin different commits; `abom sync` does not remove the other tree. MCP config launches the locked checkout. `abom audit` replays advisories against the lock without reinstalling. `abom scan` discovers skills, prompts, and MCP configs already in the workspace and checks them. Optional `.abom/policy.json` sets allowed licenses, kinds, and required advisory sources. `abom unuse` removes project wiring. Taps accept local JSON, https catalog URLs, or git repos. Advisory feed: `https://yanchao1999.github.io/abom/advisories.json` (`ABOM_ADVISORIES` / `ABOM_ADVISORIES_EXTRA`). `ABOM_HOME` overrides `~/.abom`.

## Add a recipe

Append one object to the `recipes` list. The name is `<publisher>-<material>` and must match `^[a-z0-9]+(?:[._-][a-z0-9]+)*$`.

```json
{
  "name": "abom-skill",
  "kind": "skill",
  "description": "One line describing what this material does and when to use it.",
  "homepage": "https://github.com/YanChao1999/abom",
  "license": "MIT",
  "source": {
    "git": "https://github.com/YanChao1999/abom.git",
    "ref": "0123456789abcdef0123456789abcdef01234567",
    "path": "skills/abom"
  }
}
```

`kind` is `skill`, `prompt`, `mcp`, or `package`. Public core recipes pin `source.ref` to a 40-character commit and use an `https` clone URL. `source.path` is the file or directory inside the clone that `abom link` points at.

## Checks

`abom check` and `abom install` reject a checkout that does not match its kind, a clone URL whose scheme can run a helper, a symlink that leaves the checkout, a skill or prompt that contains a prompt-injection instruction, a required-helper download, hidden Unicode, or a skill, prompt, or package lifecycle script that pipes a download into a shell. The checkout must also include a license file whose text satisfies the recipe `license` field. A pull request that changes a recipe asks Copilot to review the cloned skill text for those compromises. NVIDIA SkillSpector runs locally once a week and is reported separately; see `SECURITY.md`. Fix the recipe or the upstream material before installing.

Install this package from GitHub with `pip install git+https://github.com/YanChao1999/abom.git`, then run `abom recipes`.

## This repo

- `abom-skill` is this skill (`skills/abom`).
- `abom-mcp` is the stdio MCP server (`mcp/server.py`). Launch it with `python mcp/server.py`. By default it exposes list, show, check, search, audit, and tap listing. Set `ABOM_MCP_WRITE=1` to allow install, use, update, upgrade, sync, tap edits, rollback, link, and remove, and keep those targets inside the current workspace.
