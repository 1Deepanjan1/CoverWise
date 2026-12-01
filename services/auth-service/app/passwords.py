"""Argon2id password hashing via pwdlib."""

from pwdlib import PasswordHash
from pwdlib.hashers.argon2 import Argon2Hasher

_hasher = PasswordHash((Argon2Hasher(),))  # Argon2id is pwdlib's Argon2 variant

# Verified against when the email is unknown, so timing doesn't reveal which emails exist.
_DUMMY_HASH = _hasher.hash("dummy-password-for-timing-1")


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password: str, password_hash: str | None) -> bool:
    if password_hash is None:
        _hasher.verify(password, _DUMMY_HASH)
        return False
    return _hasher.verify(password, password_hash)
