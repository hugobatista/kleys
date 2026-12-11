# AGENTS.md — kleys

## Commands

```bash
uv run hatch run test      # runs pytest (config in pyproject.toml)
uv run hatch run typecheck # runs mypy (config in pyproject.toml)
uv run hatch run validate  # lint → format-check → test → typecheck
```

## Python version

The runtime version lives in `.python-version`; `uv` reads it automatically.
Dependency and runtime updates are managed by Renovate; see `renovate.json`
and the shared presets. Do not hardcode Python versions in workflows, mypy,
or Ruff. The Python floor is defined in `pyproject.toml`.

## Dependencies and supply chain

This is a security project. Do not add new dependencies.

- Prefer the Python standard library. If no stdlib equivalent exists, prefer a
  dependency that is already in the project.
- Any proposal to add a dependency must include a matrix with: who maintains
  it, release history, license, transitive dependencies, attack surface, and
  pros/cons. Add it only with explicit maintainer approval.
- When adding hashes to files, update `renovate.json` with the policy that
  keeps those hashes updated (for example a `pip-compile` manager rule and
  `lockFileMaintenance`). Do not add a hash that Renovate cannot maintain.

## Entrypoint

`kleys.cli:main` → manual arg parsing → subcommand dispatcher.

Four subcommands:
- **run** — execute a command with secrets (file/source/FD modes)
- **store** (alias: add) — store secrets for a key without running a command
- **lookup** (aliases: show, list) — display all stored secrets for an app
- **clear** (aliases: delete, rm) — delete all stored secrets for an app

Keyring entries use service `kleys:{app}`, username `secrets`. Encrypted payloads
use the versioned `kleys-enc:` envelope (v2 AES-256-GCM with scrypt and
AAD, legacy v1 Fernet including the unmarked v0.1.x form;
v1/v2 are payload format versions, not package versions);
`crypto.is_encrypted()` detects it and v1 entries are upgraded on `run`. On Linux, the
`application` attribute is set to `kleys` via `KEYRING_PROPERTY_APPID`. When running a
command, prefer the `kleys [OPTIONS] -- COMMAND` form (options before the command,
`--` separates them).

CLI parsing is manual (not Typer decorators). Typer used only for `prompt`/`secho`.

## Testing

`conftest.py` auto-mocks `keyring`, `subprocess.run`, `atexit.register`, `signal.signal`. No test touches real keyring or subprocess.

Must call `subprocess.run.reset_mock()` before each test that inspects it (shared mock). FD mode tests must mock `os.pipe` returning specific FDs like `(10, 11)`.

Must call "uv run hatch run validate" to run all tests, including type checks and linting, after implementing a new feature or fixing a bug. 
