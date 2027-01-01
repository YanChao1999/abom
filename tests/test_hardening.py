from __future__ import annotations

import json
from pathlib import Path

import pytest

from abom.cli import AbomError, cmd_install, cmd_link, cmd_use
from abom.recipe import RecipeError, parse_catalog, recipe_from_mapping, validate_git_ref

PIN = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"


def _core_entry(**source: str) -> dict:
    payload = {"git": "https://example.com/skill.git", "ref": PIN, "path": "skills/demo"}
    payload.update(source)
    return {
        "name": "core-skill",
        "kind": "skill",
        "description": "Pinned skill.",
        "homepage": "https://example.com",
        "license": "MIT",
        "source": payload,
    }


def test_core_catalog_rejects_a_branch_ref() -> None:
    with pytest.raises(RecipeError, match="commit pin"):
        recipe_from_mapping(_core_entry(ref="main"), core=True)


def test_core_catalog_rejects_a_non_https_git_url() -> None:
    with pytest.raises(RecipeError, match="https"):
        recipe_from_mapping(_core_entry(git="http://example.com/skill.git"), core=True)


def test_private_catalog_still_accepts_a_branch_ref() -> None:
    recipe = recipe_from_mapping(_core_entry(ref="main"), core=False)
    assert recipe.ref == "main"


def test_git_ref_rejects_option_like_values() -> None:
    with pytest.raises(RecipeError, match="safe git ref"):
        validate_git_ref("--upload-pack=id")


def test_install_and_link_reject_path_names(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ABOM_HOME", str(tmp_path / "home"))
    with pytest.raises(AbomError, match="separators"):
        cmd_install("../escape", str(tmp_path))
    with pytest.raises(AbomError, match="separators"):
        cmd_link("skill-demo", str(tmp_path), "../escape")
    with pytest.raises(AbomError, match="separators"):
        cmd_use("skill-demo", str(tmp_path), link_name="../escape")


def test_core_parse_requires_pins() -> None:
    text = json.dumps({"schema": "abom.catalog/v1", "recipes": [_core_entry()]})
    recipes, _raw = parse_catalog(text, "core", core=True)
    assert recipes["core-skill"].ref == PIN


def test_https_redirect_handler_rejects_plain_http() -> None:
    import urllib.request

    from abom.net import FetchError, _HttpsOnlyRedirectHandler

    handler = _HttpsOnlyRedirectHandler()
    request = urllib.request.Request("https://example.com/catalog.json")
    with pytest.raises(FetchError, match="https"):
        handler.redirect_request(
            request, None, 302, "Found", {}, "http://example.com/catalog.json"
        )
