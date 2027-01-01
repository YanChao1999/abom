#!/usr/bin/env python3
"""Print the next unused ABOM-YYYY-NNNN advisory id."""

from __future__ import annotations

import sys
from datetime import date
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_ROOT / "src"))

from abom.advisory import bundled_advisories_path, load_advisories


def next_advisory_id(year: int | None = None) -> str:
    year = date.today().year if year is None else year
    prefix = f"ABOM-{year}-"
    used = [
        int(item.id.rsplit("-", 1)[1])
        for item in load_advisories(bundled_advisories_path())
        if item.id.startswith(prefix)
    ]
    nxt = (max(used) + 1) if used else 1
    return f"{prefix}{nxt:04d}"


def main() -> int:
    print(next_advisory_id())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
