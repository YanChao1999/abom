"""Verify detached Ed25519 signatures on remote catalogs and advisory feeds."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)
from cryptography.hazmat.primitives.serialization import (
    Encoding,
    NoEncryption,
    PrivateFormat,
    PublicFormat,
)

from abom.net import FetchError, fetch_https_bytes

PUBKEY_FILE = "catalog.pub"
_HEX = set("0123456789abcdef")


class TrustError(Exception):
    pass


def bundled_public_key_path() -> Path:
    return Path(__file__).resolve().parent / PUBKEY_FILE


def parse_key_hex(text: str, *, label: str, size: int) -> bytes:
    cleaned = "".join(text.split()).lower()
    if len(cleaned) != size * 2 or any(char not in _HEX for char in cleaned):
        raise TrustError(f"{label} must be {size * 2} hex characters")
    return bytes.fromhex(cleaned)


def bundled_public_key() -> bytes:
    path = bundled_public_key_path()
    try:
        return parse_key_hex(path.read_text(encoding="utf-8"), label=str(path), size=32)
    except OSError as exc:
        raise TrustError(f"could not read catalog public key '{path}': {exc}") from exc


def public_key_for_env(name: str) -> bytes:
    raw = os.environ.get(name, "").strip()
    if raw:
        return parse_key_hex(raw, label=name, size=32)
    return bundled_public_key()


def key_fingerprint(public: bytes) -> str:
    return hashlib.sha256(public).hexdigest()


def signature_url(url: str) -> str:
    return url.rstrip() + ".sig"


def verify_detached(message: bytes, signature_text: str, public: bytes) -> None:
    signature = parse_key_hex(signature_text, label="signature", size=64)
    try:
        Ed25519PublicKey.from_public_bytes(public).verify(signature, message)
    except (InvalidSignature, ValueError) as exc:
        raise TrustError("signature does not match the downloaded document") from exc


def fetch_verified_bytes(url: str, *, timeout: float, user_agent: str, public: bytes) -> bytes:
    try:
        body = fetch_https_bytes(url, timeout=timeout, user_agent=user_agent)
        signature = fetch_https_bytes(
            signature_url(url), timeout=timeout, user_agent=user_agent
        ).decode("utf-8")
    except (FetchError, UnicodeError) as exc:
        raise TrustError(str(exc)) from exc
    verify_detached(body, signature, public)
    return body


def fetch_verified_text(url: str, *, timeout: float, user_agent: str, public: bytes) -> str:
    try:
        return fetch_verified_bytes(
            url, timeout=timeout, user_agent=user_agent, public=public
        ).decode("utf-8")
    except UnicodeError as exc:
        raise TrustError(f"could not fetch '{url}': {exc}") from exc


def _private_key(seed_hex: str) -> Ed25519PrivateKey:
    seed = parse_key_hex(seed_hex, label="signing key", size=32)
    try:
        return Ed25519PrivateKey.from_private_bytes(seed)
    except ValueError as exc:
        raise TrustError("signing key is not a valid Ed25519 seed") from exc


def sign_bytes(message: bytes, seed_hex: str) -> str:
    return _private_key(seed_hex).sign(message).hex() + "\n"


def public_from_seed(seed_hex: str) -> str:
    public = _private_key(seed_hex).public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
    return public.hex() + "\n"


def generate_seed_hex() -> str:
    seed = Ed25519PrivateKey.generate().private_bytes(
        Encoding.Raw, PrivateFormat.Raw, NoEncryption()
    )
    return seed.hex() + "\n"
