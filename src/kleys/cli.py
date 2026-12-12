import json
import os
import sys
from typing import Any

from kleys import __version__, crypto, modes
from kleys import keyring_ as kr
from kleys.console import error, info, success, warn
from kleys.modes import resolve_app_name
from kleys.password import resolve_decrypt_password
from kleys.utils import parse_env

_TOP_HELP = """\
Usage: kleys [OPTIONS] -- COMMAND [ARGS...]

  Execute commands with secrets loaded from your system keyring.
  Use '--' to separate kleys options from the command to execute.

Commands:
  run                   Execute a command with secrets from the keyring
  store, add            Store secrets for a key in the keyring
  lookup, list, show    Display all stored secrets for a key
  clear, delete, rm     Delete all stored secrets for a key
  doctor, diagnose      Diagnose the keyring environment

Keyring:
  Kleys needs a keyring backend. In containers, CI or VMs without D-Bus,
  use a file-backed keyring:
    uvx --with keyrings.alt kleys <subcommand> ...
    uv tool install --force "kleys[headless]"

  Run 'kleys doctor' to diagnose the current environment.
  See docs/HEADLESS.md for details and security trade-offs.

Environment:
  KLEYS_PASSWORD       Encryption/decryption password (preferred over
                       --password)
  KLEYS_SCRYPT_N       scrypt cost for new v2 writes: a decimal power of
                       two between 16384 and 131072 (default: 131072).
                       Lower it only on memory-constrained hosts; it does
                       not reduce the read cost of existing entries.

Use 'kleys run --help' for run options.
Use 'kleys lookup --help' for lookup options.
Use 'kleys clear --help' for clear options.
"""

_VERSION_HELP = """\
kleys {version}
"""


def _top_help() -> str:
    return f"kleys {__version__}\n\n{_TOP_HELP}"


_RUN_HELP = """\
Usage: kleys run [OPTIONS] COMMAND [ARGS...]

  Execute a command with secrets loaded from your system keyring.

  Avoids storing .env files on disk by loading secrets encrypted from
  the system keyring (GNOME Keyring, KWallet, macOS Keychain, Windows
  Credential Manager) and passing them to your command via temp file,
  environment variables, or file descriptor.

Options:
  --secrets-file FILE, -f FILE
                        Path used to expose secrets to the subprocess in
                        file mode (default mode). A temp file is created
                        at this path with the secrets and SECRETS_FILE
                        env var points to it. On POSIX, the file is
                        written with mode 0600 and symlinks or
                        non-regular files are refused. If FILE already
                        exists, kleys offers to import it into the
                        keyring instead (default: .env)
  --key KEY, -k KEY     Keyring entry identifier
                        (default: current folder name)
  --export, -e          Export secrets as environment variables directly
                        to the subprocess (overrides file mode, no temp
                        file created). The secrets content must be in
                        valid KEY=VALUE format per line.
  --password PASSWORD   Encrypt secrets with a password (AES-256-GCM).
                        If PASSWORD is omitted, resolves from
                        KLEYS_PASSWORD env var or prompts.
  --unencrypted, -u     Disable encryption, store/retrieve secrets as
                        plaintext (default: encryption is enabled).
  --force               Overwrite an existing secrets file without
                        asking and delete it when the command exits.
                        Required when stdin is not a terminal.
  --stdin               Read secrets from stdin until EOF, store them for
                        the key, then run the command. The child does not
                        receive stdin. Useful in scripts and CI.
  --help, -h            Show this help message

FD mode (no disk I/O):
  Use @SECRETS@ in any COMMAND argument to have kleys replace it with
  a file descriptor pointing to the secrets content. The secrets are
  written to an in-memory pipe — never touches disk. Not supported on
  Windows (use --export or --secrets-file on Windows).

Examples:
  # Default file mode — secrets written to a temp .env, SECRETS_FILE set
  kleys run uv run pywrangler dev

  # Export mode — secrets injected as environment variables, no file created
  kleys run --export ansible-playbook site.yml

  # FD mode — @SECRETS@ replaced by in-memory file descriptor, zero disk I/O
  kleys run act --secret-file @SECRETS@

  # Custom secrets-file name instead of default .env
  kleys run --secrets-file .secrets act --secret-file .secrets

  # Different keyring entry for different environments (dev, staging, prod)
  kleys run --key myproject-prod npm start
"""

_LOOKUP_HELP = """\
Usage: kleys lookup [OPTIONS]

  Display all stored secrets for a key.

  Loads secrets from the system keyring for the given key and prints
  them to stdout. Tries encrypted entry first, falls back to plaintext.

Aliases: show, list

Options:
  --key KEY, -k KEY       Keyring entry identifier
                          (default: current folder name)
  --password PASSWORD     Decryption password (required if encrypted)
  --json                  Machine-readable output: {"secrets": {...}} on
                          success, {"error": {"kind": ..., "message": ...}}
                          on failure. Never prompts for a password — it is
                          read from --password or KLEYS_PASSWORD only.
                          The OS keyring may still prompt to unlock.
                          Failure kinds: NO_SECRETS, NO_PASSWORD,
                          DECRYPT_FAILED, UNSUPPORTED_VERSION,
                          BACKEND_UNAVAILABLE, INTERNAL_ERROR.
                          DECRYPT_FAILED also covers key-derivation
                          memory failures; the message names
                          KLEYS_SCRYPT_N.
                          When stdout is a terminal, control characters
                          in secrets are escaped; use --json or redirect
                          for raw bytes.
                          The stored content is parsed as KEY=VALUE lines;
                          blank lines, # comments and lines without '=' are
                          skipped. Content not in KEY=VALUE format yields
                          {"secrets": {}}.
  --help, -h              Show this help message
"""

_STORE_HELP = """\
Usage: kleys store [OPTIONS]

  Store secrets for a key in the keyring without running a command.

  Reads secrets from --secrets-file, from the default .env file, from
  --stdin, or from pasted input, stores them for the given key and exits.
  When reading from a file, kleys asks for confirmation first and removes
  the file after storing. Without a terminal, kleys never prompts: an
  existing file is refused unless --force or --stdin is given.

Aliases: add

Options:
  --key KEY, -k KEY       Keyring entry identifier
                          (default: current folder name)
  --secrets-file FILE, -f FILE
                          Path to read secrets from (default: .env).
                          Symlinks and non-regular files are refused
                          on POSIX.
  --stdin                 Read secrets from stdin until EOF, even when a
                          .env file exists. Blank lines are preserved.
  --force                 Import an existing file without asking and
                          delete it after storing. Required without a
                          terminal.
  --password PASSWORD     Encrypt secrets with a password (AES-256-GCM).
                          If PASSWORD is omitted, resolves from
                          KLEYS_PASSWORD env var or prompts.
  --unencrypted, -u       Disable encryption, store secrets as plaintext
                          (default: encryption is enabled).
  --help, -h              Show this help message
"""

_CLEAR_HELP = """\
Usage: kleys clear [OPTIONS]

  Delete all stored secrets for a key.

  Removes both encrypted and plaintext entries from the system keyring.

Aliases: delete, rm

Options:
  --key KEY, -k KEY       Keyring entry identifier
                          (default: current folder name)
  --force                 Skip confirmation prompt
  --help, -h              Show this help message
"""

_DOCTOR_HELP = """\
Usage: kleys doctor [OPTIONS]

  Diagnose the keyring environment.

  Reports the selected keyring backend, the D-Bus/Secret Service state,
  whether secretstorage and keyrings.alt are installed, and a concrete
  recommendation. Exits 0 when a usable backend is available, 1 otherwise.

Aliases: diagnose

Options:
  --help, -h              Show this help message
"""


_PASSWORD_WARNING = (
    "Warning: --password is visible in process listings"
    " (e.g., ps aux on Unix/macOS, tasklist on Windows)."
    " Use KLEYS_PASSWORD env var or interactive prompt instead."
)


def _consume_opt_val(
    args: list[str],
    i: int,
    *names: str,
    flags: tuple[str, ...] = (),
) -> tuple[str, int] | None:
    a = args[i]
    for name in names:
        if a.startswith(f"{name}="):
            return a.split("=", 1)[1], i + 1
        if a == name:
            if i + 1 >= len(args) or args[i + 1] in flags:
                error(f"error: {name} requires a value")
                sys.exit(1)
            return args[i + 1], i + 2
    return None


def _parse_options(args: list[str]) -> tuple[dict[str, Any], list[str]]:
    opts = {
        "file": ".env",
        "app_name": None,
        "source_mode": False,
        "password": None,
        "plaintext_mode": False,
        "force": False,
        "stdin_mode": False,
    }
    i = 0
    while i < len(args):
        a = args[i]
        if a in ("--help", "-h"):
            sys.stdout.write(_RUN_HELP)
            sys.exit(0)
        elif r := _consume_opt_val(args, i, "--secrets-file", "-f"):
            opts["file"], i = r
        elif r := _consume_opt_val(args, i, "--key", "-k"):
            opts["app_name"], i = r
        elif a in ("--export", "-e"):
            opts["source_mode"] = True
            i += 1
        elif r := _consume_opt_val(args, i, "--password"):
            warn(_PASSWORD_WARNING)
            opts["password"], i = r
        elif a in ("--unencrypted", "-u"):
            opts["plaintext_mode"] = True
            i += 1
        elif a == "--force":
            opts["force"] = True
            i += 1
        elif a == "--stdin":
            opts["stdin_mode"] = True
            i += 1
        elif a == "--":
            i += 1
            break
        else:
            break
    return opts, args[i:]


def _parse_lookup_options(args: list[str]) -> dict[str, Any]:
    opts: dict[str, Any] = {
        "app_name": None,
        "password": None,
        "json": False,
    }
    lookup_flags = ("--json", "--help", "-h")
    i = 0
    while i < len(args):
        a = args[i]
        if a in ("--help", "-h"):
            sys.stdout.write(_LOOKUP_HELP)
            sys.exit(0)
        elif r := _consume_opt_val(args, i, "--key", "-k", flags=lookup_flags):
            opts["app_name"], i = r
        elif r := _consume_opt_val(args, i, "--password", flags=lookup_flags):
            warn(_PASSWORD_WARNING)
            opts["password"], i = r
        elif a == "--json":
            opts["json"] = True
            i += 1
        else:
            error(f"error: unknown option {a!r}")
            sys.exit(1)
    return opts


def _parse_clear_options(args: list[str]) -> dict[str, Any]:
    opts: dict[str, Any] = {
        "app_name": None,
        "force": False,
    }
    i = 0
    while i < len(args):
        a = args[i]
        if a in ("--help", "-h"):
            sys.stdout.write(_CLEAR_HELP)
            sys.exit(0)
        elif r := _consume_opt_val(args, i, "--key", "-k"):
            opts["app_name"], i = r
        elif a == "--force":
            opts["force"] = True
            i += 1
        else:
            error(f"error: unknown option {a!r}")
            sys.exit(1)
    return opts


def _parse_store_options(args: list[str]) -> dict[str, Any]:
    opts: dict[str, Any] = {
        "app_name": None,
        "password": None,
        "plaintext_mode": False,
        "file": None,
        "stdin": False,
        "force": False,
    }
    i = 0
    while i < len(args):
        a = args[i]
        if a in ("--help", "-h"):
            sys.stdout.write(_STORE_HELP)
            sys.exit(0)
        elif r := _consume_opt_val(args, i, "--key", "-k"):
            opts["app_name"], i = r
        elif r := _consume_opt_val(args, i, "--secrets-file", "-f"):
            opts["file"], i = r
        elif r := _consume_opt_val(args, i, "--password"):
            warn(_PASSWORD_WARNING)
            opts["password"], i = r
        elif a in ("--unencrypted", "-u"):
            opts["plaintext_mode"] = True
            i += 1
        elif a == "--stdin":
            opts["stdin"] = True
            i += 1
        elif a == "--force":
            opts["force"] = True
            i += 1
        else:
            error(f"error: unknown option {a!r}")
            sys.exit(1)
    return opts


def _handle_run(args: list[str]) -> None:
    opts, command = _parse_options(args)
    opts["app_name"] = resolve_app_name(opts["app_name"])
    opts["command"] = command
    modes.dispatch(**opts)


def _emit_lookup_json_secrets(content: str) -> None:
    sys.stdout.write(json.dumps({"secrets": parse_env(content)}))
    sys.stdout.write("\n")


def _emit_lookup_json_error(kind: str, message: str) -> None:
    sys.stdout.write(json.dumps({"error": {"kind": kind, "message": message}}))
    sys.stdout.write("\n")


def _lookup_and_emit(
    app_name: str, password: str | None, json_mode: bool
) -> None:
    payload = kr.lookup(app_name)
    if payload is None:
        if json_mode:
            _emit_lookup_json_error(
                "NO_SECRETS",
                f"No secrets found for key='{app_name}' in keyring.",
            )
            sys.exit(1)
        warn(f"No secrets found for key='{app_name}' in keyring.")
        sys.exit(1)

    if crypto.is_encrypted(payload):
        # Lookup is read-only: unlike `run`, it never upgrades v1 entries.
        if crypto.payload_version(payload) == "unknown":
            message = (
                "Encrypted entry uses an unsupported payload version."
                " The payload may have been created by a newer kleys version"
                " or may be corrupted. Upgrade kleys or re-store the entry."
            )
            if json_mode:
                _emit_lookup_json_error("UNSUPPORTED_VERSION", message)
            else:
                error(f"Error: {message}")
            sys.exit(1)
        if json_mode:
            decrypt_password = password or os.environ.get("KLEYS_PASSWORD")
        else:
            decrypt_password = resolve_decrypt_password(password)
        if decrypt_password is None:
            if json_mode:
                _emit_lookup_json_error(
                    "NO_PASSWORD",
                    "Encrypted entry found but no password available."
                    " Use --password PASSWORD or set KLEYS_PASSWORD.",
                )
                sys.exit(1)
            error(
                "Error: Encrypted entry found but no password"
                " available. Use --password PASSWORD or set"
                " KLEYS_PASSWORD."
            )
            sys.exit(1)
        try:
            secrets = crypto.decrypt(payload, decrypt_password, app_name)
        except crypto.KdfError as exc:
            if json_mode:
                _emit_lookup_json_error("DECRYPT_FAILED", str(exc))
                sys.exit(1)
            error(f"Error: {exc}")
            sys.exit(1)
        if secrets is None:
            if json_mode:
                _emit_lookup_json_error(
                    "DECRYPT_FAILED",
                    "Decryption failed. Wrong password or corrupted data.",
                )
                sys.exit(1)
            error("Error: Decryption failed. Wrong password or corrupted data.")
            sys.exit(1)
        if json_mode:
            _emit_lookup_json_secrets(secrets)
        else:
            info(secrets)
    else:
        if json_mode:
            _emit_lookup_json_secrets(payload)
        else:
            info(payload)


def _handle_lookup(args: list[str]) -> None:
    opts = _parse_lookup_options(args)
    app_name = resolve_app_name(opts["app_name"])
    json_mode = opts["json"]

    try:
        _lookup_and_emit(app_name, opts["password"], json_mode)
    except kr.KeyringUnavailableError as exc:
        if json_mode:
            _emit_lookup_json_error("BACKEND_UNAVAILABLE", str(exc))
        else:
            error(f"Error: {exc}")
        sys.exit(1)
    except Exception:
        if not json_mode:
            raise
        _emit_lookup_json_error(
            "INTERNAL_ERROR",
            "Unexpected error while looking up secrets.",
        )
        sys.exit(1)


def _handle_store(args: list[str]) -> None:
    opts = _parse_store_options(args)
    app_name = resolve_app_name(opts["app_name"])

    if opts["stdin"] and opts["file"] is not None:
        error("error: --stdin cannot be combined with --secrets-file")
        sys.exit(1)

    if opts["stdin"]:
        _store_stdin(app_name, opts)
        return

    source = opts["file"] if opts["file"] is not None else ".env"
    if not os.path.exists(source):
        if opts["file"] is not None:
            error(f"Error: File not found: {source}")
            sys.exit(1)
        _store_pasted(app_name, opts)
        return

    if opts["force"]:
        modes.import_secrets_file(
            source, app_name, opts["password"], opts["plaintext_mode"]
        )
        os.remove(source)
        return

    if not sys.stdin.isatty():
        error(
            f"Error: '{source}' already exists. Use '--force' to import and"
            " delete it, or '--stdin' to read from stdin."
        )
        sys.exit(1)

    if modes._offer_store_file(
        source, app_name, opts["password"], opts["plaintext_mode"]
    ):
        os.remove(source)
    else:
        _store_pasted(app_name, opts)


def _store_pasted(app_name: str, opts: dict[str, Any]) -> None:
    content = modes.prompt_paste_content()
    modes.store_content(
        content, app_name, opts["password"], opts["plaintext_mode"]
    )


def _store_stdin(app_name: str, opts: dict[str, Any]) -> None:
    content = modes.read_stdin_content()
    modes.store_content(
        content, app_name, opts["password"], opts["plaintext_mode"]
    )


def _format_doctor(diag: kr.KeyringDiagnosis) -> str:
    def yes_no(value: bool) -> str:
        return "yes" if value else "no"

    lines = [
        f"kleys {__version__}",
        f"Python:               {sys.version.split()[0]} ({sys.executable})",
        f"Platform:             {sys.platform}",
        f"Backend:              {diag.backend_name}",
        f"Usable:               {yes_no(diag.backend_usable)}",
        f"File-backed:          {yes_no(diag.file_backed)}",
    ]
    if diag.file_path:
        lines.append(f"File:                 {diag.file_path}")
    lines += [
        f"SecretStorage:        {yes_no(diag.secretstorage_installed)}",
        f"keyrings.alt:         {yes_no(diag.keyrings_alt_installed)}",
        f"D-Bus/Secret Service: {diag.secret_service}",
    ]
    if diag.backend_usable and diag.file_backed:
        lines.append(
            "Recommendation: file-backed keyring in use. This works without"
            " D-Bus;\n  see docs/HEADLESS.md for security trade-offs."
        )
    elif diag.backend_usable:
        lines.append("Recommendation: system keyring is available.")
    else:
        lines.append("Recommendation:")
        lines.append(kr.keyring_install_hint())
    return "\n".join(lines) + "\n"


def _handle_doctor(args: list[str]) -> None:
    if args:
        if args[0] in ("--help", "-h"):
            sys.stdout.write(_DOCTOR_HELP)
            sys.exit(0)
        error(f"error: unknown option {args[0]!r}")
        sys.exit(1)
    diag = kr.diagnose()
    sys.stdout.write(_format_doctor(diag))
    sys.exit(0 if diag.backend_usable else 1)


def _handle_clear(args: list[str]) -> None:
    opts = _parse_clear_options(args)
    app_name = resolve_app_name(opts["app_name"])

    if not opts["force"]:
        if not sys.stdin.isatty():
            error(
                "Error: Confirmation required. Use --force to skip prompt"
                " in non-interactive mode."
            )
            sys.exit(1)
        import typer

        try:
            msg = (
                f"Danger: This will delete all secrets for"
                f" '{app_name}'. Continue?"
            )
            confirmed = typer.confirm(msg)
            typer.echo("")
        except typer.Abort:
            confirmed = False
        if not confirmed:
            warn("Clear cancelled.")
            sys.exit(1)

    try:
        deleted = kr.delete(app_name)
    except kr.KeyringUnavailableError as exc:
        error(f"Error: {exc}")
        sys.exit(1)
    if deleted:
        success(f"Deleted secrets for '{app_name}'")
    else:
        warn(f"No secrets found for key='{app_name}' in keyring.")
        sys.exit(1)


def main(argv: list[str] | None = None) -> None:
    args = argv if argv is not None else sys.argv[1:]

    if not args:
        sys.stdout.write(_top_help())
        sys.exit(1)

    if args[0] in ("--version", "-V"):
        sys.stdout.write(_VERSION_HELP.format(version=__version__))
        sys.exit(0)

    if args[0] in ("--help", "-h"):
        sys.stdout.write(_top_help())
        sys.exit(0)

    subcommand = args[0]
    remaining = args[1:]

    if subcommand == "run":
        _handle_run(remaining)
    elif subcommand in ("lookup", "list", "show"):
        _handle_lookup(remaining)
    elif subcommand in ("clear", "delete", "rm"):
        _handle_clear(remaining)
    elif subcommand in ("store", "add"):
        _handle_store(remaining)
    elif subcommand in ("doctor", "diagnose"):
        _handle_doctor(remaining)
    else:
        _handle_run(args)


if __name__ == "__main__":
    main()
