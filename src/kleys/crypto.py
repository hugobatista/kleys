"""Encrypted payload formats.

v1 (legacy): kleys-enc:v1:<salt_b64>:<fernet_token>
    PBKDF2-HMAC-SHA256 (600k iterations, 16-byte salt) derives a 32-byte
    Fernet key: 16 bytes for HMAC-SHA256 and 16 bytes for AES-128-CBC.
    The token is Fernet's URL-safe base64 envelope (version, timestamp,
    IV, ciphertext, HMAC).

v2 (current): kleys-enc:v2:<salt_b64>:<nonce_b64>:<ciphertext_b64>
    PBKDF2-HMAC-SHA256 derives a 32-byte AES-256-GCM key. Every write
    uses a fresh 12-byte nonce; the ciphertext includes the 128-bit tag.
"""

import base64
import os
from typing import Literal

from cryptography.exceptions import InvalidTag
from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

SALT_LENGTH = 16
NONCE_LENGTH = 12
KEY_LENGTH = 32
_PREFIX = "kleys-enc:"
_V1_MARKER = f"{_PREFIX}v1:"
_V2_MARKER = f"{_PREFIX}v2:"
# Frozen per payload version so changing a default cannot break old entries.
_V1_ITERATIONS = 600_000
_V2_ITERATIONS = 600_000

PayloadVersion = Literal["v1", "v2", "unknown", "plaintext"]


def _derive_key(password: str, salt: bytes, iterations: int) -> bytes:
    kdf = PBKDF2HMAC(
        algorithm=hashes.SHA256(),
        length=KEY_LENGTH,
        salt=salt,
        iterations=iterations,
    )
    return kdf.derive(password.encode("utf-8"))


def _b64decode(value: str) -> bytes:
    return base64.b64decode(value, validate=True)


def encrypt(plaintext: str, password: str) -> str:
    salt = os.urandom(SALT_LENGTH)
    nonce = os.urandom(NONCE_LENGTH)
    key = _derive_key(password, salt, _V2_ITERATIONS)
    ciphertext = AESGCM(key).encrypt(nonce, plaintext.encode("utf-8"), None)
    salt_b64 = base64.b64encode(salt).decode("ascii")
    nonce_b64 = base64.b64encode(nonce).decode("ascii")
    ciphertext_b64 = base64.b64encode(ciphertext).decode("ascii")
    return f"{_V2_MARKER}{salt_b64}:{nonce_b64}:{ciphertext_b64}"


def payload_version(payload: str) -> PayloadVersion:
    if payload.startswith(_V2_MARKER):
        return "v2"
    if payload.startswith(_V1_MARKER):
        return "v1"
    if payload.startswith(_PREFIX):
        return "unknown"
    return "plaintext"


def is_encrypted(payload: str) -> bool:
    return payload_version(payload) != "plaintext"


def needs_migration(payload: str) -> bool:
    return payload_version(payload) == "v1"


# Legacy v1 (Fernet) support; remove after the documented deprecation window.
def _decrypt_v1(payload: str, password: str) -> str:
    salt_b64, token = payload.split(":", 1)
    salt = _b64decode(salt_b64)
    key = _derive_key(password, salt, _V1_ITERATIONS)
    f = Fernet(base64.urlsafe_b64encode(key))
    return f.decrypt(token.encode("utf-8")).decode("utf-8")


def _decrypt_v2(payload: str, password: str) -> str:
    salt_b64, nonce_b64, ciphertext_b64 = payload.split(":")
    salt = _b64decode(salt_b64)
    nonce = _b64decode(nonce_b64)
    ciphertext = _b64decode(ciphertext_b64)
    key = _derive_key(password, salt, _V2_ITERATIONS)
    return AESGCM(key).decrypt(nonce, ciphertext, None).decode("utf-8")


def decrypt(payload: str, password: str) -> str | None:
    try:
        version = payload_version(payload)
        if version == "v2":
            return _decrypt_v2(payload[len(_V2_MARKER) :], password)
        if version == "unknown":
            return None
        # v1 and unmarked legacy payloads both use the Fernet format.
        return _decrypt_v1(payload.removeprefix(_V1_MARKER), password)
    except (ValueError, InvalidToken, InvalidTag):
        return None
