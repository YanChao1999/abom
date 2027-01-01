"""HTTPS fetch helpers for catalogs, taps, and advisory feeds."""

from __future__ import annotations

import urllib.error
import urllib.request

MAX_FETCH_BYTES = 1_000_000


class FetchError(Exception):
    pass


def fetch_https_bytes(url: str, *, timeout: float, user_agent: str) -> bytes:
    """Download an https URL, refusing redirects off https and oversized bodies."""
    cleaned = url.strip()
    if not cleaned.lower().startswith("https://"):
        raise FetchError(f"url must be https: {url}")
    request = urllib.request.Request(cleaned, headers={"User-Agent": user_agent})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            final = str(response.geturl() or cleaned)
            if not final.lower().startswith("https://"):
                raise FetchError(f"url redirected off https: {final}")
            length = response.headers.get("Content-Length") if response.headers else None
            if length is not None:
                try:
                    declared = int(length)
                except ValueError:
                    declared = -1
                if declared > MAX_FETCH_BYTES:
                    raise FetchError(f"response is larger than {MAX_FETCH_BYTES} bytes")
            body = response.read(MAX_FETCH_BYTES + 1)
    except FetchError:
        raise
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
        raise FetchError(f"could not fetch '{url}': {exc}") from exc
    if len(body) > MAX_FETCH_BYTES:
        raise FetchError(f"response is larger than {MAX_FETCH_BYTES} bytes")
    return body


def fetch_https_text(url: str, *, timeout: float, user_agent: str) -> str:
    try:
        return fetch_https_bytes(url, timeout=timeout, user_agent=user_agent).decode("utf-8")
    except UnicodeError as exc:
        raise FetchError(f"could not fetch '{url}': {exc}") from exc
