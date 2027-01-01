# Security

abom treats catalog skills, prompts, MCP servers, and packages as supply-chain
material. Install-time checks live in `src/abom/rules.json`. Published
compromises are `ABOM-YYYY-NNNN` advisories in `src/abom/advisories.json`.

## Report a problem

Do not open a public issue for an unfixed compromise that still affects
installable recipes. Use GitHub private vulnerability reporting on this
repository, or email the maintainer listed on the GitHub profile.

Include:

- recipe name, git URL, ref, and path
- the commit you scanned, if you have it
- the finding: prompt injection, hidden instructions, a prerequisite download,
  a remote shell, or another install-time hijack
- a SkillSpector or `abom check` excerpt if you have one

## Weekly SkillSpector reports

NVIDIA SkillSpector runs on a maintainer machine, not on every pull request.
Once a week:

```bash
uv tool install --python 3.13 skillspector
python scripts/weekly_skillspector.py
```

The script clones each public catalog skill at its recipe ref, runs
`abom check`, then `skillspector scan --no-llm`, and writes
`reports/weekly/<date>/report.md`. Open a GitHub issue with the
**Weekly scan report** template and paste that summary.

A scan finding is not an advisory by itself. After triage:

1. `python scripts/next_advisory_id.py`
2. Append the advisory to `src/abom/advisories.json`
3. Merge to `main` so GitHub Pages republishes `advisories.json`

Clients refresh that https feed by default only after the detached
Ed25519 signature in `advisories.json.sig` verifies with the `cryptography`
library against `src/abom/catalog.pub`. An unsigned or tampered feed is
ignored. `abom check`, `abom install`, `abom upgrade`, and `abom rollback`
then refuse the affected material.

The Pages workflow signs `recipes.json` and `advisories.json` with the
repository secret `ABOM_SIGNING_KEY`. Keep the seed out of git. The matching
public key is committed as `src/abom/catalog.pub`.

## Recipe pull requests

A pull request that adds or edits `src/abom/recipes.json` still runs the
catalog validator. Copilot review runs only for new recipes or when
`source.git`, `source.path`, `kind`, or `license` changes; commit pins rely on
`abom check`, and a failed check fails the job. Copilot sees the skill text
files, not only the first page of `SKILL.md`. That review does not replace the
weekly SkillSpector report.
