from __future__ import annotations

import hashlib
import hmac
import os
from typing import Optional


def hash_password(password: str, salt: Optional[str] = None) -> str:
    """Generate a PBKDF2-HMAC-SHA256 hash with a random 16-byte salt (100,000 iterations)."""
    if salt is None:
        salt = os.urandom(16).hex()
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 100_000)
    return f"{salt}${dk.hex()}"


def verify_password(password: str, password_hash: str) -> bool:
    """Verify a password in constant time to prevent timing attacks."""
    try:
        salt, _ = password_hash.split("$")
        return hmac.compare_digest(hash_password(password, salt), password_hash)
    except ValueError:
        return False


# Backward-compatible Italian alias during incremental refactoring
verifica_password = verify_password
