"""Encrypted payload formats.

v1 (legacy): kleys-enc:v1:<salt_b64>:<fernet_token>
    PBKDF2-HMAC-SHA256 (600k iterations, 16-byte salt) derives a 32-byte
    Fernet key: 16 bytes for HMAC-SHA256 and 16 bytes for AES-128-CBC.
    The token is Fernet's URL-safe base64 envelope (version, timestamp,
    IV, ciphertext, HMAC).

v2 (current):
    kleys-enc:v2:scrypt:<n>:<r>:<p>:<salt_b64>:<nonce_b64>:<ciphertext>
    scrypt with the stored parameters (new writes use n=2**17, r=8, p=1)
    derives a 32-byte AES-256-GCM key. Every write uses a fresh 12-byte
    nonce. The associated data ``kleys:v2:<app_name>`` binds the payload
    to one keyring entry. Parameters are validated before use. New writes
    can lower the cost with ``KLEYS_SCRYPT_N`` in constrained environments.
"""

import base64
import hashlib
import os
from typing import Literal

SALT_LENGTH = 16
NONCE_LENGTH = 12
KEY_LENGTH = 32
_PREFIX = "kleys-enc:"
_V1_MARKER = f"{_PREFIX}v1:"
_V2_MARKER = f"{_PREFIX}v2:"
# Frozen per payload version so changing a default cannot break old entries.
_V1_ITERATIONS = 600_000
_SCRYPT_ALGORITHM = "scrypt"
DEFAULT_SCRYPT_N = 2**17
_SCRYPT_N = DEFAULT_SCRYPT_N
_ENV_SCRYPT_N = "KLEYS_SCRYPT_N"
_SCRYPT_R = 8
_SCRYPT_P = 1
_MIN_SCRYPT_N = 2**14
_MAX_SCRYPT_N = 2**17
_MAX_SCRYPT_P = 4
_AAD_PREFIX = "kleys:v2:"

PayloadVersion = Literal["v1", "v2", "unknown", "plaintext"]


class KdfError(RuntimeError):
    """Raised when key derivation fails for resource reasons."""


def _derive_v1_key(password: str, salt: bytes) -> bytes:
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

    kdf = PBKDF2HMAC(
        algorithm=hashes.SHA256(),
        length=KEY_LENGTH,
        salt=salt,
        iterations=_V1_ITERATIONS,
    )
    return kdf.derive(password.encode("utf-8"))


def _derive_scrypt_key(
    password: str, salt: bytes, n: int, r: int, p: int
) -> bytes:
    return hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=n,
        r=r,
        p=p,
        dklen=KEY_LENGTH,
        maxmem=128 * n * r + (1 << 20),
    )


def _validate_scrypt_params(n: int, r: int, p: int) -> None:
    if n < _MIN_SCRYPT_N or n > _MAX_SCRYPT_N:
        raise ValueError("scrypt n out of range")
    if n & (n - 1):
        raise ValueError("scrypt n must be a power of two")
    if r != _SCRYPT_R:
        raise ValueError("scrypt r out of range")
    if p < 1 or p > _MAX_SCRYPT_P:
        raise ValueError("scrypt p out of range")


def scrypt_write_n() -> int:
    raw = os.environ.get(_ENV_SCRYPT_N)
    if raw is None:
        return _SCRYPT_N
    try:
        n = int(raw, 10)
    except ValueError:
        raise ValueError(f"{_ENV_SCRYPT_N} must be an integer") from None
    if n < _MIN_SCRYPT_N or n > _MAX_SCRYPT_N or n & (n - 1):
        raise ValueError(
            f"{_ENV_SCRYPT_N} must be a power of two between "
            f"{_MIN_SCRYPT_N} and {_MAX_SCRYPT_N}"
        )
    return n


def _aad(app_name: str) -> bytes:
    return f"{_AAD_PREFIX}{app_name}".encode()


def _b64decode(value: str) -> bytes:
    return base64.b64decode(value, validate=True)


def encrypt(plaintext: str, password: str, app_name: str) -> str:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    salt = os.urandom(SALT_LENGTH)
    nonce = os.urandom(NONCE_LENGTH)
    n = scrypt_write_n()
    key = _derive_scrypt_key(password, salt, n, _SCRYPT_R, _SCRYPT_P)
    ciphertext = AESGCM(key).encrypt(
        nonce, plaintext.encode("utf-8"), _aad(app_name)
    )
    salt_b64 = base64.b64encode(salt).decode("ascii")
    nonce_b64 = base64.b64encode(nonce).decode("ascii")
    ciphertext_b64 = base64.b64encode(ciphertext).decode("ascii")
    return (
        f"{_V2_MARKER}{_SCRYPT_ALGORITHM}"
        f":{n}:{_SCRYPT_R}:{_SCRYPT_P}"
        f":{salt_b64}:{nonce_b64}:{ciphertext_b64}"
    )


def _is_unmarked_v1(payload: str) -> bool:
    """Whether ``payload`` is the v0.1.x form: ``salt_b64:fernet_token``."""
    salt_b64, sep, token = payload.partition(":")
    if not sep or not token.startswith("gAAAA"):
        return False
    try:
        return len(_b64decode(salt_b64)) == SALT_LENGTH
    except ValueError:
        return False


def payload_version(payload: str) -> PayloadVersion:
    if payload.startswith(_V2_MARKER):
        return "v2"
    if payload.startswith(_V1_MARKER):
        return "v1"
    if payload.startswith(_PREFIX):
        return "unknown"
    if _is_unmarked_v1(payload):
        return "v1"
    return "plaintext"


def is_encrypted(payload: str) -> bool:
    return payload_version(payload) != "plaintext"


def needs_migration(payload: str) -> bool:
    return payload_version(payload) == "v1"


# Legacy v1 (Fernet) support; remove after the documented deprecation window.
def _decrypt_v1(payload: str, password: str) -> str:
    from cryptography.fernet import Fernet

    salt_b64, token = payload.split(":", 1)
    salt = _b64decode(salt_b64)
    key = _derive_v1_key(password, salt)
    f = Fernet(base64.urlsafe_b64encode(key))
    return f.decrypt(token.encode("utf-8")).decode("utf-8")


def _decrypt_v2(payload: str, password: str, app_name: str | None) -> str:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    if app_name is None:
        raise ValueError("app name required for v2")
    (
        algorithm,
        n_raw,
        r_raw,
        p_raw,
        salt_b64,
        nonce_b64,
        ciphertext_b64,
    ) = payload.split(":")
    if algorithm != _SCRYPT_ALGORITHM:
        raise ValueError("unsupported v2 algorithm")
    n, r, p = int(n_raw), int(r_raw), int(p_raw)
    _validate_scrypt_params(n, r, p)
    salt = _b64decode(salt_b64)
    nonce = _b64decode(nonce_b64)
    ciphertext = _b64decode(ciphertext_b64)
    if len(salt) != SALT_LENGTH or len(nonce) != NONCE_LENGTH:
        raise ValueError("invalid salt or nonce length")
    try:
        key = _derive_scrypt_key(password, salt, n, r, p)
    except (MemoryError, ValueError) as exc:
        raise KdfError(
            "not enough memory to derive the key."
            " Lower KLEYS_SCRYPT_N and retry."
        ) from exc
    return (
        AESGCM(key).decrypt(nonce, ciphertext, _aad(app_name)).decode("utf-8")
    )


def decrypt(
    payload: str, password: str, app_name: str | None = None
) -> str | None:
    """Decrypt a payload.

    Returns None for a wrong password or malformed payload. Raises
    KdfError when key derivation fails for resource reasons.
    """
    from cryptography.exceptions import InvalidTag
    from cryptography.fernet import InvalidToken

    try:
        version = payload_version(payload)
        if version == "v2":
            return _decrypt_v2(payload[len(_V2_MARKER) :], password, app_name)
        if version == "unknown":
            return None
        # v1 and unmarked legacy payloads both use the Fernet format.
        return _decrypt_v1(payload.removeprefix(_V1_MARKER), password)
    except MemoryError as exc:
        raise KdfError(
            "not enough memory to decrypt the payload."
            " Lower KLEYS_SCRYPT_N if this is a v2 entry."
        ) from exc
    except (ValueError, InvalidToken, InvalidTag):
        return None
