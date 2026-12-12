import importlib
import importlib.util
import os
import sys
import threading
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

from kleys import console

_SERVICE_PREFIX = "kleys:"
_USERNAME = "secrets"
_APPLICATION_ID = "kleys"

os.environ["KEYRING_PROPERTY_APPID"] = _APPLICATION_ID

SecretServiceState = Literal[
    "missing", "unavailable", "available", "unsupported"
]

_file_backend_warned = False
_SECRET_SERVICE_TIMEOUT = 2.0
_KEYRING_READ_TIMEOUT = 5.0
_KEYRING_WRITE_TIMEOUT = 10.0
_KEYRING_SELECT_TIMEOUT = 5.0


class KeyringUnavailableError(RuntimeError):
    pass


@dataclass(frozen=True)
class KeyringDiagnosis:
    backend_name: str
    backend_usable: bool
    file_backed: bool
    file_path: str | None
    secret_service: SecretServiceState
    secretstorage_installed: bool
    keyrings_alt_installed: bool


def reset_file_backend_warning() -> None:
    global _file_backend_warned
    _file_backend_warned = False


def _module_available(name: str) -> bool:
    try:
        return importlib.util.find_spec(name) is not None
    except (ImportError, ValueError):
        return False


def _probe_secret_service() -> SecretServiceState:
    if sys.platform != "linux":
        return "unsupported"
    if not _module_available("secretstorage"):
        return "missing"
    try:
        secretstorage = importlib.import_module("secretstorage")
        bus = secretstorage.dbus_init()
        available = bool(secretstorage.check_service_availability(bus))
    except Exception:
        return "unavailable"
    return "available" if available else "unavailable"


def _secret_service_state(
    timeout: float = _SECRET_SERVICE_TIMEOUT,
) -> SecretServiceState:
    result: list[SecretServiceState] = []

    def probe() -> None:
        result.append(_probe_secret_service())

    thread = threading.Thread(target=probe, daemon=True)
    thread.start()
    thread.join(timeout)
    return result[0] if result else "unavailable"


def keyring_install_hint() -> str:
    state = _secret_service_state()
    if state == "available":
        return (
            "  A Secret Service provider is available, but the keyring"
            " backend could\n"
            "  not be loaded. Check PYTHON_KEYRING_BACKEND and your keyring\n"
            "  configuration."
        )
    if state == "missing":
        return (
            "  SecretStorage is not installed in the environment running"
            " kleys.\n"
            "  Install it in that same environment:\n"
            "    uvx:       uvx --with secretstorage kleys <subcommand> ...\n"
            "    uv tool:   uv tool install --force kleys --with"
            " secretstorage\n"
            "    pip/venv:  pip install secretstorage\n"
            "\n"
            "  apt install python3-secretstorage only affects the system"
            " Python,\n"
            "  which uvx, uv tool and pipx do not use."
        )
    if state == "unsupported":
        return (
            "  No working keyring backend was found for this platform.\n"
            "  Install one in the environment that runs kleys:\n"
            "    pip/venv:  pip install keyrings.alt\n"
            "    uvx:       uvx --with keyrings.alt kleys <subcommand> ..."
        )
    return (
        "  No reachable D-Bus session or Secret Service provider was found.\n"
        "  In containers, CI, VMs or unkernel, use a file-backed keyring:\n"
        "    uvx:       uvx --with keyrings.alt kleys <subcommand> ...\n"
        '    uv tool:   uv tool install --force "kleys[headless]"\n'
        '    pipx:      pipx install --force "kleys[headless]"\n'
        '    pip/venv:  pip install "kleys[headless]"\n'
        "\n"
        "  apt installs packages for the system Python only. uvx, uv tool and\n"
        "  pipx use isolated environments and cannot see them.\n"
        "\n"
        "  Even with SecretStorage installed, a D-Bus session and a running\n"
        "  Secret Service provider (GNOME Keyring/KWallet) are required.\n"
        "\n"
        "  See docs/HEADLESS.md for details and security trade-offs."
    )


def keyring_unavailable_message() -> str:
    return (
        "No keyring backend is available. Kleys needs a system keyring, or a\n"
        "file-backed keyring in headless environments.\n"
        f"{keyring_install_hint()}"
    )


def _unavailable_error() -> KeyringUnavailableError:
    return KeyringUnavailableError(keyring_unavailable_message())


def _call_with_timeout[T](
    func: Callable[[], T],
    *,
    timeout: float,
    operation: str,
    may_complete: bool = False,
) -> T:
    result: list[T] = []
    errors: list[BaseException] = []

    def run() -> None:
        try:
            result.append(func())
        except BaseException as exc:
            errors.append(exc)

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    thread.join(timeout)
    if thread.is_alive():
        suffix = (
            "; the operation may still complete in the background"
            if may_complete
            else ""
        )
        raise KeyringUnavailableError(
            f"keyring {operation} did not respond within {timeout:g}s{suffix}"
        )
    if errors:
        raise errors[0]
    return result[0]


def _call_keyring[T](
    func: Callable[[], T],
    *,
    timeout: float,
    operation: str,
    may_complete: bool = False,
) -> T:
    if sys.platform != "linux":
        return func()
    return _call_with_timeout(
        func,
        timeout=timeout,
        operation=operation,
        may_complete=may_complete,
    )


def _leaf_backends(backend: object) -> list[object]:
    children = getattr(backend, "backends", None)
    if isinstance(children, (list, tuple)) and children:
        leaves: list[object] = []
        for child in children:
            leaves.extend(_leaf_backends(child))
        return leaves
    return [backend]


def _is_file_based(backend: object) -> bool:
    return type(backend).__module__.startswith("keyrings.alt.file")


def _is_fail_backend(backend: object) -> bool:
    return type(backend).__module__ == "keyring.backends.fail"


def _backend_label(backend: object) -> str:
    cls = type(backend)
    return f"{cls.__name__} ({cls.__module__})"


def _file_backend_path(backend: object) -> str | None:
    try:
        path = getattr(backend, "file_path", None)
    except Exception:
        return None
    return path if isinstance(path, str) else None


def _is_usable(backend: object) -> bool:
    return any(not _is_fail_backend(b) for b in _leaf_backends(backend))


def _warn_if_file_backend() -> None:
    global _file_backend_warned
    if _file_backend_warned:
        return
    import keyring

    try:
        backend = _call_keyring(
            keyring.get_keyring,
            timeout=_KEYRING_SELECT_TIMEOUT,
            operation="backend selection",
        )
    except Exception:
        return
    leaves = _leaf_backends(backend)
    if not leaves or not all(_is_file_based(b) for b in leaves):
        return
    _file_backend_warned = True
    path = _file_backend_path(leaves[0])
    location = f" at {path}" if path else ""
    console.warn(
        f"Warning: using a file-backed keyring{location}.\n"
        "  Secrets are still encrypted by kleys when encryption is enabled,\n"
        "  but the keyring file is not protected by the OS keyring.\n"
        "  See docs/HEADLESS.md for security trade-offs."
    )


def diagnose() -> KeyringDiagnosis:
    secretstorage_installed = _module_available("secretstorage")
    keyrings_alt_installed = _module_available("keyrings.alt")
    secret_service = _secret_service_state()
    import keyring

    try:
        backend = _call_keyring(
            keyring.get_keyring,
            timeout=_KEYRING_SELECT_TIMEOUT,
            operation="backend selection",
        )
    except Exception as exc:
        return KeyringDiagnosis(
            backend_name=f"<error: {exc}>",
            backend_usable=False,
            file_backed=False,
            file_path=None,
            secret_service=secret_service,
            secretstorage_installed=secretstorage_installed,
            keyrings_alt_installed=keyrings_alt_installed,
        )
    leaves = _leaf_backends(backend)
    file_leaves = [leaf for leaf in leaves if _is_file_based(leaf)]
    file_path = next(
        (p for p in (_file_backend_path(leaf) for leaf in file_leaves) if p),
        None,
    )
    return KeyringDiagnosis(
        backend_name=", ".join(_backend_label(leaf) for leaf in leaves),
        backend_usable=_is_usable(backend),
        file_backed=bool(file_leaves) and len(file_leaves) == len(leaves),
        file_path=file_path,
        secret_service=secret_service,
        secretstorage_installed=secretstorage_installed,
        keyrings_alt_installed=keyrings_alt_installed,
    )


def store(app_name: str, secret: str) -> None:
    _warn_if_file_backend()
    import keyring

    try:
        _call_keyring(
            lambda: keyring.set_password(
                f"{_SERVICE_PREFIX}{app_name}", _USERNAME, secret
            ),
            timeout=_KEYRING_WRITE_TIMEOUT,
            operation="store",
            may_complete=True,
        )
    except KeyringUnavailableError:
        raise
    except Exception as exc:
        raise _unavailable_error() from exc


def lookup(app_name: str) -> str | None:
    _warn_if_file_backend()
    import keyring

    try:
        return _call_keyring(
            lambda: keyring.get_password(
                f"{_SERVICE_PREFIX}{app_name}", _USERNAME
            ),
            timeout=_KEYRING_READ_TIMEOUT,
            operation="lookup",
        )
    except KeyringUnavailableError:
        raise
    except Exception as exc:
        raise _unavailable_error() from exc


def delete(app_name: str) -> bool:
    _warn_if_file_backend()
    import keyring
    import keyring.errors

    try:
        _call_keyring(
            lambda: keyring.delete_password(
                f"{_SERVICE_PREFIX}{app_name}", _USERNAME
            ),
            timeout=_KEYRING_WRITE_TIMEOUT,
            operation="delete",
            may_complete=True,
        )
        return True
    except keyring.errors.PasswordDeleteError:
        return False
    except KeyringUnavailableError:
        raise
    except Exception as exc:
        raise _unavailable_error() from exc
