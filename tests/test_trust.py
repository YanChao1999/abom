from __future__ import annotations

from abom.trust import TrustError, public_from_seed, sign_bytes, verify_detached

SEED = "9d61b19deffd5a60ba844af492ec2cc44449c5697b326919703bac031cae7f60"
PUBLIC = "d75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a"
EMPTY_SIG = (
    "e5564300c360ac729086e2cc806e828a84877f1eb8e5d974d873e06522490155"
    "5fb8821590a33bacc61e39701cf9b46bd25bf5f0595bbe24655141438e7a100b"
)


def test_cryptography_matches_rfc_8032_vector() -> None:
    assert public_from_seed(SEED).strip() == PUBLIC
    assert sign_bytes(b"", SEED).strip() == EMPTY_SIG
    verify_detached(b"", EMPTY_SIG, bytes.fromhex(PUBLIC))


def test_verify_rejects_a_changed_document() -> None:
    signature = sign_bytes(b'{"schema":"abom.catalog/v1"}', SEED)
    try:
        verify_detached(b'{"schema":"tampered"}', signature, bytes.fromhex(PUBLIC))
    except TrustError as exc:
        assert "signature does not match" in str(exc)
    else:
        raise AssertionError("tampered document must fail verification")
