import atexit
import errno
import os
import signal
import stat
import sys
import tempfile

_FILE_PATH: str | None = None


class SecretsFileError(RuntimeError):
    """Raised when a secrets file cannot be created or read safely."""


def parse_env(content: str) -> dict[str, str]:
    """Parse ``KEY=VALUE`` lines into a mapping.

    Surrounding whitespace is stripped from keys and values. Blank lines,
    ``#`` comments and lines without ``=`` are skipped. Duplicate keys
    keep the last value.
    """
    env: dict[str, str] = {}
    for line in content.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip()
        if key:
            env[key] = value
    return env


def _cleanup() -> None:
    global _FILE_PATH
    if _FILE_PATH is not None:
        if os.path.exists(_FILE_PATH):
            try:
                os.remove(_FILE_PATH)
            except OSError:
                pass
        _FILE_PATH = None


def _signal_handler(signum: int, frame: object) -> None:
    _cleanup()
    sys.exit(128 + signum)


def setup_cleanup() -> None:
    atexit.register(_cleanup)
    signal.signal(signal.SIGINT, _signal_handler)
    if sys.platform != "win32":
        signal.signal(signal.SIGTERM, _signal_handler)


def _secrets_file_error(
    path: str, exc: OSError, action: str
) -> SecretsFileError:
    if exc.errno == getattr(errno, "ELOOP", None):
        return SecretsFileError(
            f"refusing to {action} secrets through the symlink '{path}'"
        )
    reason = exc.strerror or str(exc)
    return SecretsFileError(f"could not {action} '{path}': {reason}")


def _require_regular_file(fd: int, path: str, action: str) -> None:
    try:
        mode = os.fstat(fd).st_mode
    except OSError as exc:
        raise _secrets_file_error(path, exc, action) from exc
    if not stat.S_ISREG(mode):
        raise SecretsFileError(
            f"refusing to {action} secrets through a non-regular file '{path}'"
        )


def _open_secrets_file(path: str) -> int:
    flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC
    flags |= getattr(os, "O_NOFOLLOW", 0)
    flags |= getattr(os, "O_NONBLOCK", 0)
    try:
        fd = os.open(path, flags, 0o600)
    except OSError as exc:
        raise _secrets_file_error(path, exc, "write") from exc
    try:
        _require_regular_file(fd, path, "write")
    except SecretsFileError:
        os.close(fd)
        raise
    return fd


def read_secrets_file(path: str) -> str:
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    flags |= getattr(os, "O_NONBLOCK", 0)
    try:
        fd = os.open(path, flags)
    except OSError as exc:
        raise _secrets_file_error(path, exc, "read") from exc
    try:
        _require_regular_file(fd, path, "read")
    except SecretsFileError:
        os.close(fd)
        raise
    try:
        with os.fdopen(fd, encoding="utf-8") as f:
            return f.read()
    except OSError as exc:
        raise _secrets_file_error(path, exc, "read") from exc


def create_temp_env(content: str, path: str | None = None) -> str:
    global _FILE_PATH
    if path is None:
        try:
            fd, path = tempfile.mkstemp(suffix=".env", prefix="kleys-")
        except OSError as exc:
            reason = exc.strerror or str(exc)
            raise SecretsFileError(
                f"could not create a temporary secrets file: {reason}"
            ) from exc
    else:
        fd = _open_secrets_file(path)
    _FILE_PATH = path
    try:
        if sys.platform != "win32":
            os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(content)
    except OSError as exc:
        raise _secrets_file_error(path, exc, "write") from exc
    return path


def get_temp_path() -> str | None:
    return _FILE_PATH


def reset_cleanup_state() -> None:
    global _FILE_PATH
    _FILE_PATH = None
