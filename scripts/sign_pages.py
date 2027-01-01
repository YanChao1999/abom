#!/usr/bin/env python3
"""Sign the GitHub Pages catalog and advisory feed.

Reads the 32-byte Ed25519 seed from ABOM_SIGNING_KEY and writes
site/recipes.json.sig and site/advisories.json.sig. The matching public key
must be src/abom/catalog.pub.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_ROOT / "src"))

from abom.trust import TrustError, public_from_seed, sign_bytes, verify_detached

SITE = _ROOT / "site"
PUBKEY = _ROOT / "src" / "abom" / "catalog.pub"
DOCUMENTS = ("recipes.json", "advisories.json")


def main() -> int:
    seed = os.environ.get("ABOM_SIGNING_KEY", "").strip()
    if not seed:
        print("ABOM_SIGNING_KEY is required to publish signed Pages feeds", file=sys.stderr)
        return 1
    try:
        expected = PUBKEY.read_text(encoding="utf-8").strip()
        actual = public_from_seed(seed).strip()
        if actual != expected:
            raise TrustError("ABOM_SIGNING_KEY does not match src/abom/catalog.pub")
        for name in DOCUMENTS:
            path = SITE / name
            body = path.read_bytes()
            signature = sign_bytes(body, seed)
            (SITE / f"{name}.sig").write_text(signature, encoding="utf-8")
            verify_detached(body, signature, bytes.fromhex(expected))
    except (OSError, TrustError, ValueError) as exc:
        print(f"could not sign Pages feeds: {exc}", file=sys.stderr)
        return 1
    print("signed recipes.json and advisories.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
