import os
import subprocess
import sys
import threading
from pathlib import Path
from typing import NoReturn

from kleys import console, crypto
from kleys import keyring_ as kr
from kleys.keyring_ import (
    KeyringUnavailableError,
    keyring_unavailable_message,
)
from kleys.password import (
    resolve_decrypt_password,
    resolve_encrypt_password,
)
from kleys.utils import (
    SecretsFileError,
    create_temp_env,
    parse_env,
    read_secrets_file,
    setup_cleanup,
)

_EXIT_COMMAND_NOT_FOUND = 127
_EXIT_COMMAND_NOT_EXECUTABLE = 126
_MAX_STDIN_CHARS = 10 * 1024 * 1024


def resolve_app_name(name: str | None) -> str:
    resolved = name or Path.cwd().name
    return resolved if resolved else "root"


def _abort_keyring_unavailable() -> NoReturn:
    console.error(f"Error: {keyring_unavailable_message()}")
    sys.exit(1)


def store_content(
    content: str,
    app_name: str,
    password: str | None,
    plaintext_mode: bool,
) -> None:
    try:
        if plaintext_mode:
            kr.store(app_name, content)
        else:
            pw = resolve_encrypt_password(password)
            if pw is None:
                console.error(
                    "Error: No password available for encryption."
                    " Use --unencrypted, KLEYS_PASSWORD, or"
                    " --password PASSWORD."
                )
                sys.exit(1)
            try:
                n = crypto.scrypt_write_n()
                if n < crypto.DEFAULT_SCRYPT_N:
                    console.warn(
                        f"Warning: KLEYS_SCRYPT_N={n} is below the"
                        f" default {crypto.DEFAULT_SCRYPT_N}; new entries"
                        " use a lower KDF cost."
                    )
                payload = crypto.encrypt(content, pw, app_name)
            except MemoryError:
                console.error(
                    "Error: not enough memory to encrypt secrets."
                    " Lower KLEYS_SCRYPT_N and retry."
                )
                sys.exit(1)
            except ValueError as exc:
                console.error(f"Error: {exc}. Lower KLEYS_SCRYPT_N and retry.")
                sys.exit(1)
            kr.store(app_name, payload)
    except KeyringUnavailableError:
        _abort_keyring_unavailable()
    if plaintext_mode:
        console.success(
            f"\u2713 Stored in keyring as '{app_name}' (not encrypted)"
        )
    else:
        console.success(f"\u2713 Stored in keyring as '{app_name}' (encrypted)")


def prompt_paste_content() -> str:
    console.info(
        "Paste secrets content (KEY=VALUE), then press"
        " Ctrl-D (Unix) / Ctrl-Z+Enter (Windows),"
    )
    console.info("  or press Enter on an empty line to finish:")
    console.info("(Press Ctrl-C to cancel)")
    lines: list[str] = []
    try:
        while True:
            line = input()
            if not line:
                break
            lines.append(line)
    except EOFError:
        pass
    secrets_input = "\n".join(lines)
    if not secrets_input:
        console.error("Error: No secrets provided. Aborting.")
        sys.exit(1)
    return secrets_input


def read_stdin_content() -> str:
    if sys.stdin.isatty():
        console.warn(
            "Warning: reading secrets from the terminal; input is echoed."
            " Pipe a file or use a hidden prompt instead."
        )
    content = sys.stdin.read(_MAX_STDIN_CHARS + 1)
    if len(content) > _MAX_STDIN_CHARS:
        console.error(
            f"Error: stdin exceeds the {_MAX_STDIN_CHARS} character limit."
        )
        sys.exit(1)
    content = content.rstrip("\n")
    if not content:
        console.error("Error: No secrets provided on stdin.")
        sys.exit(1)
    return content


def _offer_store_file(
    file: str, app_name: str, password: str | None, plaintext_mode: bool
) -> bool:
    if not sys.stdin.isatty():
        return False
    console.info(f"\u2139 Found existing local file: {file}")
    import typer

    try:
        answer = typer.prompt(
            f"Store this file in the keyring for key='{app_name}'? (y/n)"
        )
    except typer.Abort:
        return False
    else:
        typer.echo("")
    if not answer.lower().startswith("y"):
        return False
    import_secrets_file(file, app_name, password, plaintext_mode)
    return True


def import_secrets_file(
    file: str, app_name: str, password: str | None, plaintext_mode: bool
) -> None:
    """Read ``file`` and store it in the keyring, without asking."""
    try:
        content = read_secrets_file(file)
    except SecretsFileError as exc:
        console.error(f"Error: {exc}.")
        sys.exit(1)
    except UnicodeDecodeError:
        console.error(
            f"Error: {file} is not valid UTF-8. Re-save it as UTF-8 and retry."
        )
        sys.exit(1)
    store_content(content, app_name, password, plaintext_mode)


def _try_load_from_keyring(
    app_name: str,
    password: str | None,
    plaintext_mode: bool,
) -> str | None:
    try:
        payload = kr.lookup(app_name)
    except KeyringUnavailableError:
        _abort_keyring_unavailable()
    if payload is None:
        return None
    if crypto.is_encrypted(payload):
        if plaintext_mode:
            return None
        if crypto.payload_version(payload) == "unknown":
            console.error(
                "Error: Encrypted entry uses an unsupported payload version."
                " The payload may have been created by a newer kleys version"
                " or may be corrupted. Upgrade kleys or re-store the entry."
            )
            sys.exit(1)
        pw = resolve_decrypt_password(password)
        if pw is None:
            console.error(
                "Error: Encrypted entry found but no password"
                " available. Use --password PASSWORD or set"
                " KLEYS_PASSWORD."
            )
            sys.exit(1)
        try:
            decrypted = crypto.decrypt(payload, pw, app_name)
        except crypto.KdfError as exc:
            console.error(f"Error: {exc}")
            sys.exit(1)
        if decrypted is None:
            console.error(
                "Error: Decryption failed. Wrong password or corrupted data."
            )
            sys.exit(1)
        # Best-effort upgrade: a failed write must not block the command.
        if crypto.needs_migration(payload):
            try:
                kr.store(app_name, crypto.encrypt(decrypted, pw, app_name))
            except (KeyringUnavailableError, OSError, MemoryError, ValueError):
                console.warn(
                    f"Warning: could not upgrade entry for '{app_name}' to"
                    " AES-256-GCM; keeping the v1 payload. Lower"
                    " KLEYS_SCRYPT_N if memory is limited."
                )
        return decrypted
    if not plaintext_mode:
        console.info(
            f"\u2139 Found plaintext entry for key="
            f"'{app_name}' \u2014 unencrypted"
        )
    return payload


def _interactive_prompt_and_store(
    app_name: str,
    password: str | None,
    plaintext_mode: bool,
) -> str:
    console.warn(f"\u26a0 No secrets found for key='{app_name}' in keyring.")
    if not sys.stdin.isatty():
        console.error(
            "Error: No secrets found and stdin is not a terminal."
            " Use 'kleys store --stdin' or 'kleys run --stdin'."
        )
        sys.exit(1)
    content = prompt_paste_content()
    store_content(content, app_name, password, plaintext_mode)
    return content


def _warn_overwrite(file: str, ask: bool = True) -> None:
    import typer

    console.warn(
        f"The existing '{file}' will be overwritten with the secrets and"
        " deleted when the command exits."
    )
    if not ask:
        return
    try:
        if not typer.confirm("Continue?"):
            sys.exit(1)
    except typer.Abort:
        sys.exit(1)
    typer.echo("")


def _require_overwrite(file: str, force: bool) -> None:
    if force:
        _warn_overwrite(file, ask=False)
        return
    if not sys.stdin.isatty():
        console.error(
            f"Error: '{file}' already exists. Use '--force' to overwrite"
            " and delete it, or '--secrets-file FILE' / '--export' to"
            " avoid writing that path."
        )
        sys.exit(1)
    _warn_overwrite(file)


def _env(**extra: str) -> dict[str, str]:
    env = {
        k: v
        for k, v in os.environ.items()
        if k
        not in ("KLEYS_PASSWORD", "KLEYS_SCRYPT_N", "KEYRING_PROPERTY_APPID")
    }
    env.update(extra)
    return env


def _command_not_found(command: list[str]) -> int:
    shell_hint = (
        'cmd /c "<command>"' if sys.platform == "win32" else "sh -c '<command>'"
    )
    console.error(
        f"Error: Command not found: {command[0]!r}.\n"
        "  Make sure the command is installed and on PATH,\n"
        f"  or wrap in {shell_hint} for shell built-ins."
    )
    return _EXIT_COMMAND_NOT_FOUND


def _command_execution_error(command: list[str], exc: OSError) -> int:
    reason = exc.strerror or str(exc)
    console.error(f"Error: Could not execute {command[0]!r}: {reason}.")
    return _EXIT_COMMAND_NOT_EXECUTABLE


def _exec_file(command: list[str], secrets_content: str, file: str) -> int:
    try:
        path = create_temp_env(secrets_content, path=file)
    except SecretsFileError as exc:
        console.error(f"Error: {exc}.")
        return 1
    console.cmd(f"\u2192 Running: {' '.join(command)}")
    env = _env(SECRETS_FILE=path)
    try:
        result = subprocess.run(command, env=env)
    except FileNotFoundError:
        return _command_not_found(command)
    except OSError as exc:
        return _command_execution_error(command, exc)
    return result.returncode


def _exec_source(command: list[str], secrets_content: str) -> int:
    parsed = parse_env(secrets_content)
    env = _env(**parsed)
    console.cmd(f"\u2192 Running: {' '.join(command)}")
    try:
        result = subprocess.run(command, env=env)
    except FileNotFoundError:
        return _command_not_found(command)
    except OSError as exc:
        return _command_execution_error(command, exc)
    return result.returncode


def _exec_fd(command: list[str], secrets_content: str) -> int:
    r_fd, w_fd = os.pipe()

    def _writer() -> None:
        try:
            data = secrets_content.encode("utf-8")
            while data:
                n = os.write(w_fd, data)
                data = data[n:]
        except BrokenPipeError:
            # Reader closed early, e.g. the command failed to start.
            pass
        finally:
            os.close(w_fd)

    t = threading.Thread(target=_writer, daemon=True)
    t.start()
    fd_path = f"/dev/fd/{r_fd}"
    modified_args = [arg.replace("@SECRETS@", fd_path) for arg in command]
    console.cmd(f"\u2192 Running: {' '.join(modified_args)}")
    try:
        result = subprocess.run(
            modified_args,
            env=_env(SECRETS_FILE=fd_path),
            pass_fds=(r_fd,),
        )
    except FileNotFoundError:
        return _command_not_found(modified_args)
    except OSError as exc:
        return _command_execution_error(modified_args, exc)
    finally:
        os.close(r_fd)
        t.join()
    return result.returncode


def dispatch(
    command: list[str],
    file: str,
    app_name: str,
    source_mode: bool,
    password: str | None,
    plaintext_mode: bool,
    force: bool = False,
    stdin_mode: bool = False,
) -> None:
    if not command:
        console.error("Error: No command specified.")
        sys.exit(1)
    setup_cleanup()
    resolved_app = resolve_app_name(app_name)
    use_fd = any("@SECRETS@" in arg for arg in command)

    secrets_content: str | None
    if stdin_mode:
        stdin_content = read_stdin_content()
        store_content(stdin_content, resolved_app, password, plaintext_mode)
        secrets_content = stdin_content
    else:
        secrets_content = _try_load_from_keyring(
            resolved_app, password, plaintext_mode
        )

    if not use_fd and os.path.exists(file):
        if secrets_content is None:
            if _offer_store_file(file, resolved_app, password, plaintext_mode):
                os.remove(file)
                secrets_content = _try_load_from_keyring(
                    resolved_app, password, plaintext_mode
                )
            elif not source_mode:
                _require_overwrite(file, force)
        elif not source_mode:
            _require_overwrite(file, force)

    if secrets_content is None:
        secrets_content = _interactive_prompt_and_store(
            resolved_app, password, plaintext_mode
        )

    if use_fd:
        if sys.platform == "win32":
            console.error(
                "Error: @SECRETS@ (FD mode) is not supported on Windows."
                " Use --export or --secrets-file instead."
            )
            sys.exit(1)
        sys.exit(_exec_fd(command, secrets_content))
    elif source_mode:
        sys.exit(_exec_source(command, secrets_content))
    else:
        sys.exit(_exec_file(command, secrets_content, file))
