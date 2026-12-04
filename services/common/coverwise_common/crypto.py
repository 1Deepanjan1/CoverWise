"""Encryption at rest for sensitive files (identity documents): AES-256-GCM, authenticated.

Format: b"CWE1" + 12-byte random nonce + ciphertext-with-tag. The storage key (path) is bound in as associated
data, so a file copied to another submission's path fails to decrypt.

Key: KYC_ENCRYPTION_KEY (base64 of 32 random bytes; `openssl rand -base64 32`). For local development without
one, a key is derived from INTERNAL_SERVICE_TOKEN with HKDF, so files are still never written in plain text.
Production (.env from scripts/deploy/generate-env.sh) always sets its own key. Losing the key makes the stored
documents unreadable: back it up with the .env, separately from the document backups.
"""

import base64
import os
import secrets

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

MAGIC = b"CWE1"
NONCE = 12


class FileCipher:
    def __init__(self, key: bytes):
        if len(key) != 32:
            raise ValueError("encryption key must be 32 bytes")
        self._aead = AESGCM(key)

    @classmethod
    def from_env(cls, env_var: str = "KYC_ENCRYPTION_KEY", purpose: bytes = b"coverwise-kyc-files") -> "FileCipher":
        raw = os.getenv(env_var, "").strip()
        if raw:
            return cls(base64.b64decode(raw, validate=True))
        fallback = os.getenv("INTERNAL_SERVICE_TOKEN", "")
        if not fallback:
            raise RuntimeError(f"{env_var} (or INTERNAL_SERVICE_TOKEN) must be set to store documents encrypted")
        key = HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=purpose).derive(fallback.encode())
        return cls(key)

    def encrypt(self, data: bytes, context: str) -> bytes:
        nonce = secrets.token_bytes(NONCE)
        return MAGIC + nonce + self._aead.encrypt(nonce, data, context.encode())

    def decrypt(self, blob: bytes, context: str) -> bytes:
        if not blob.startswith(MAGIC):
            raise ValueError("not an encrypted CoverWise file")
        nonce = blob[len(MAGIC) : len(MAGIC) + NONCE]
        return self._aead.decrypt(nonce, blob[len(MAGIC) + NONCE :], context.encode())


def is_encrypted(blob: bytes) -> bool:
    return blob.startswith(MAGIC)
