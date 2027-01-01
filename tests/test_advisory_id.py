from __future__ import annotations

import importlib.util
from pathlib import Path


def test_next_advisory_id_follows_the_bundled_feed() -> None:
    path = Path(__file__).resolve().parents[1] / "scripts" / "next_advisory_id.py"
    spec = importlib.util.spec_from_file_location("next_advisory_id", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.next_advisory_id(2026) == "ABOM-2026-0003"
