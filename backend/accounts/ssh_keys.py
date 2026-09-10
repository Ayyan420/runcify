"""
Real OpenSSH public-key parsing + fingerprinting, shared by the account
SSH-keys API (accounts/serializers.py) and the SSH gateway's auth callback
(environments/sshd.py) so both agree on exactly the same fingerprint for
the same key.
"""

import base64
import hashlib

from cryptography.hazmat.primitives.serialization import (
    Encoding,
    PublicFormat,
    load_ssh_public_key,
)


class InvalidSSHPublicKey(ValueError):
    pass


def parse_public_key(text: str) -> tuple[str, str]:
    """Returns (canonical_public_key_line, sha256_fingerprint). Raises InvalidSSHPublicKey on garbage input."""
    text = text.strip()
    if not text or "\n" in text or "PRIVATE KEY" in text:
        raise InvalidSSHPublicKey("Paste a single-line OpenSSH public key (e.g. 'ssh-ed25519 AAAA... you@host'), not a private key.")
    try:
        key = load_ssh_public_key(text.encode())
    except Exception as exc:
        raise InvalidSSHPublicKey(f"Not a valid OpenSSH public key: {exc}") from exc
    canonical = key.public_bytes(Encoding.OpenSSH, PublicFormat.OpenSSH)
    # OpenSSH's own fingerprint (`ssh-keygen -lf`) is SHA256 of the raw
    # decoded key blob, NOT of the "type base64" ASCII line -- hashing the
    # ASCII text produces a fingerprint that never matches what a customer
    # sees from their own `ssh-keygen -lf`, which defeats the point of
    # showing it to them for verification. Confirmed against a real
    # ssh-keygen-generated key during this session.
    key_blob = base64.b64decode(canonical.split(b" ")[1])
    digest = hashlib.sha256(key_blob).digest()
    fingerprint = "SHA256:" + base64.b64encode(digest).decode().rstrip("=")
    return canonical.decode(), fingerprint
