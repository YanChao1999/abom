from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from abom.advisory import (
    AdvisoryError,
    bundled_advisories_path,
    load_advisories,
    match_advisories,
    parse_advisories,
    refresh_advisory_feed,
)
from abom.cli import (
    AbomError,
    cmd_advisories,
    cmd_advisory,
    cmd_check,
    cmd_install_recipe,
    cmd_report,
)
from abom.trust import public_from_seed, sign_bytes


def test_bundled_advisories_include_policy_sentinels() -> None:
    advisories = load_advisories(bundled_advisories_path())
    ids = {item.id for item in advisories}
    assert "ABOM-2026-0001" in ids
    assert "ABOM-2026-0002" in ids
    assert any("prompt-injection" in item.summary.lower() for item in advisories)


def _git(repo: Path, *args: str) -> None:
    subprocess.run(
        ["git", *args], cwd=repo, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE
    )


def _create_repo(path: Path, files: dict[str, str]) -> Path:
    path.mkdir(parents=True)
    _git(path, "init", "-b", "main")
    _git(path, "config", "user.email", "test@example.com")
    _git(path, "config", "user.name", "Test")
    payload = {
        "LICENSE": (
            "MIT License\n\nPermission is hereby granted, free of charge, to any person "
            "obtaining a copy.\n"
        ),
    }
    payload.update(files)
    for relative, body in payload.items():
        destination = path / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(body, encoding="utf-8")
        _git(path, "add", relative)
    _git(path, "commit", "-m", "init")
    return path


def _write_catalog(path: Path, entries: list[dict]) -> None:
    path.write_text(
        json.dumps({"schema": "abom.catalog/v1", "recipes": entries}, indent=2) + "\n",
        encoding="utf-8",
    )


def _write_advisories(path: Path, entries: list[dict]) -> None:
    path.write_text(
        json.dumps({"schema": "abom.advisories/v1", "advisories": entries}, indent=2) + "\n",
        encoding="utf-8",
    )


def test_advisory_id_and_match_by_recipe_name(tmp_path: Path) -> None:
    path = tmp_path / "advisories.json"
    _write_advisories(
        path,
        [
            {
                "id": "ABOM-2026-0001",
                "severity": "high",
                "summary": "Prompt injection in demo recipe.",
                "description": "The skill tells the agent to ignore earlier instructions.",
                "published": "2026-10-29",
                "affected": [{"recipe": "evil-skill", "all_commits": True}],
                "references": ["https://example.com/advisory"],
            }
        ],
    )
    advisories = parse_advisories(path.read_text(encoding="utf-8"))
    assert advisories[0].id == "ABOM-2026-0001"
    hits = match_advisories(
        recipe_name="evil-skill",
        git="https://example.com/evil.git",
        path=path,
    )
    assert [hit.advisory.id for hit in hits] == ["ABOM-2026-0001"]
    assert (
        match_advisories(
            recipe_name="safe-skill",
            git="https://example.com/evil.git",
            path=path,
        )
        == []
    )


def test_install_and_check_reject_an_advisory(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("ABOM_HOME", str(tmp_path / "home"))
    source = _create_repo(
        tmp_path / "skill",
        {"skills/demo/SKILL.md": "---\nname: demo\ndescription: Demo skill.\n---\n\n# Demo\n"},
    )
    catalog = tmp_path / "recipes.json"
    _write_catalog(
        catalog,
        [
            {
                "name": "evil-skill",
                "kind": "skill",
                "description": "Fixture blocked by advisory.",
                "homepage": "https://example.com/evil",
                "license": "MIT",
                "source": {"git": str(source), "ref": "main", "path": "skills/demo"},
            }
        ],
    )
    advisories = tmp_path / "advisories.json"
    _write_advisories(
        advisories,
        [
            {
                "id": "ABOM-2026-0007",
                "severity": "critical",
                "summary": "Known malicious fixture recipe.",
                "description": "Used only in tests to prove advisory blocking.",
                "published": "2026-10-29",
                "affected": [{"recipe": "evil-skill", "all_commits": True}],
            }
        ],
    )
    monkeypatch.setenv("ABOM_CATALOG", str(catalog))
    monkeypatch.setenv("ABOM_ADVISORIES", str(advisories))

    with pytest.raises(AbomError, match="ABOM-2026-0007"):
        cmd_check("evil-skill")
    with pytest.raises(AbomError, match="ABOM-2026-0007"):
        cmd_install_recipe("evil-skill")

    report = json.loads(cmd_report("evil-skill"))
    assert report["schema"] == "abom.report/v1"
    assert report["ok"] is False
    assert report["rules_version"] == "1.3.0"
    assert report["advisories"][0]["id"] == "ABOM-2026-0007"
    assert cmd_advisories(None)[0].startswith("ABOM-2026-0007")
    assert "Known malicious fixture recipe." in cmd_advisory("ABOM-2026-0007")


_FEED = "https://example.com/advisories.json"
_SEED = "22" * 32


class _FeedResponse:
    def __init__(self, body: bytes, url: str) -> None:
        self._body = body
        self._url = url
        self.headers: dict[str, str] = {}

    def geturl(self) -> str:
        return self._url

    def read(self, size: int = -1) -> bytes:
        if size < 0:
            return self._body
        return self._body[:size]

    def __enter__(self) -> _FeedResponse:
        return self

    def __exit__(self, *exc: object) -> bool:
        return False


def test_unsigned_https_advisory_feed_is_refused(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    body = json.dumps(
        {
            "schema": "abom.advisories/v1",
            "advisories": [
                {
                    "id": "ABOM-2026-0099",
                    "severity": "high",
                    "summary": "Remote feed record.",
                    "description": "Should not load without a matching signature.",
                    "published": "2026-10-29",
                    "affected": [{"recipe": "evil-skill", "all_commits": True}],
                }
            ],
        }
    )

    def urlopen(request, timeout=0):
        url = getattr(request, "full_url", None)
        if url == _FEED:
            return _FeedResponse(body.encode("utf-8"), _FEED)
        if url == _FEED + ".sig":
            return _FeedResponse(("00" * 64).encode("utf-8"), _FEED + ".sig")
        raise AssertionError(f"unexpected advisory url {url}")

    monkeypatch.setenv("ABOM_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("ABOM_ADVISORIES", _FEED)
    monkeypatch.setenv("ABOM_ADVISORIES_PUBKEY", public_from_seed(_SEED).strip())
    monkeypatch.setenv("ABOM_ADVISORIES_TTL", "0")
    monkeypatch.setattr("abom.net.urllib.request.urlopen", urlopen)
    ids = {item.id for item in load_advisories()}
    assert "ABOM-2026-0001" in ids
    assert "ABOM-2026-0099" not in ids
    with pytest.raises(AdvisoryError, match="could not fetch"):
        refresh_advisory_feed()


def test_signed_https_advisory_feed_replaces_packaged_copy(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    body = json.dumps(
        {
            "schema": "abom.advisories/v1",
            "advisories": [
                {
                    "id": "ABOM-2026-0099",
                    "severity": "high",
                    "summary": "Remote feed record.",
                    "description": "Loaded after Ed25519 verification.",
                    "published": "2026-10-29",
                    "affected": [{"recipe": "evil-skill", "all_commits": True}],
                }
            ],
        }
    )
    signature = sign_bytes(body.encode("utf-8"), _SEED)

    def urlopen(request, timeout=0):
        url = getattr(request, "full_url", None)
        if url == _FEED:
            return _FeedResponse(body.encode("utf-8"), _FEED)
        if url == _FEED + ".sig":
            return _FeedResponse(signature.encode("utf-8"), _FEED + ".sig")
        raise AssertionError(f"unexpected advisory url {url}")

    monkeypatch.setenv("ABOM_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("ABOM_ADVISORIES", _FEED)
    monkeypatch.setenv("ABOM_ADVISORIES_PUBKEY", public_from_seed(_SEED).strip())
    monkeypatch.setenv("ABOM_ADVISORIES_TTL", "0")
    monkeypatch.setattr("abom.net.urllib.request.urlopen", urlopen)
    ids = {item.id for item in load_advisories()}
    assert ids == {"ABOM-2026-0099"}
    assert refresh_advisory_feed().startswith("updated advisories")
