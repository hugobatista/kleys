[![GitHub Tag](https://img.shields.io/github/v/tag/hugobatista/kleys?logo=github&label=latest)](https://go.hugobatista.com/gh/kleys/releases)
[![CI](https://img.shields.io/github/actions/workflow/status/hugobatista/kleys/ci.yml?label=CI)](https://go.hugobatista.com/gh/kleys/actions/workflows/ci.yml)
[![PyPI - Version](https://img.shields.io/pypi/v/kleys.svg)](https://pypi.org/project/kleys)
[![GHCR Tag](https://img.shields.io/github/v/tag/hugobatista/kleys?logo=docker&logoColor=white&label=GHCR)](https://go.hugobatista.com/gh/kleys/packages)

# kleys 🔐

*κλείς (kleís) — Greek for "key". Because your secrets should live in a keyring, not a `.env` file.*

**Execute commands with secrets fetched encrypted from your keyring, eliminating permanent `.env` files on disk. Works on Linux, macOS, and Windows.**

kleys is a CLI tool that stores secrets **encrypted** (AES-256-GCM, enabled by default) in your system's keyring, then loads them at runtime to run your commands — eliminating `.env` files from disk. Perfect for developers who want to keep credentials off the filesystem while maintaining a smooth development workflow.

## Quick Example

<!-- ![Demo: file & FD modes](docs/demo1-optimized.gif) -->

Instead of this (storing secrets on disk):
```bash
# ❌ Dangerous: secrets exposed on filesystem
cat .env  # DATABASE_PASSWORD=super_secret
python app.py
```

Do this (secrets from keyring):
```bash
# ✅ Secure: secrets loaded from keyring, never persisted to disk
kleys -- python app.py
```

**Under the hood:** kleys retrieves your secrets from the system keyring and passes them to your command — no permanent `.env` files on disk. It has three modes: **file mode** (default) writes a temp `.env` with secure permissions and deletes it after; **file descriptor mode** (`@SECRETS@`) passes secrets via an in-memory FD with zero disk writes; **export mode** (`--export`) exports secrets as real environment variables without writing any file.

> **🔒 Encryption by default:** All secrets are encrypted with AES-256-GCM (scrypt, `n=2^17`; override with `KLEYS_SCRYPT_N`) before being stored in the keyring. An attacker who enumerates your keyring gets ciphertext, not plaintext. The decryption key is never stored in the keyring. Use `--unencrypted` only when necessary.

## Why You Need This

**Four threats this reduces. Each mode has trade-offs; choose the one that fits your environment.**

**1. File-harvesting malware.** Supply-chain attacks and post-exploitation tools scan disk for `.env` files and exfiltrate them. With `--export` or `@SECRETS@`, the file never exists on disk — nothing to steal.

**2. The `.env` in git accident.** One wrong `git add .` and credentials are in your repository history forever. No `.env` file on disk means nothing to stage, commit, or push.

**3. Process-table leaks.** The common pattern `export $(cat .env | xargs)` spawns `cat`, `xargs`, and `echo` subprocesses whose command-line arguments expose your secrets to any user running `ps aux`. `--export` passes secrets directly in the subprocess environment — no intermediate processes, no command-line arguments, no process-table leaks.

**4. LLM data exposure.** AI coding agents with filesystem access can read `.env` files and act on credentials — even with safety instructions in place. And secrets included in LLM prompts may be retained in training data or exposed through breaches. No file on disk means nothing for agents to find and nothing to leak through a prompt.

```bash
kleys --export -- ansible-playbook site.yml  # no file = no malware, no git risk
kleys --export -- ./deploy.sh                # no subprocess = no ps leaks
kleys --export -- npm run dev                # all four, every time
```

## Prerequisites

- **Python** — see `pyproject.toml` for the supported floor.
- A keyring service: GNOME Keyring, KWallet, macOS Keychain, or Windows Credential Manager
- For containers, CI or VMs without D-Bus: the optional `headless` extra
  (see [Headless environments](docs/HEADLESS.md))

## Installation

### From PyPI (Recommended)

```bash
pip install kleys
```

Or with uv:

```bash
uv tool install kleys
```

Or with pipx:

```bash
pipx install kleys
```

### Headless / containers

Containers, CI runners and VMs usually have no D-Bus session bus or Secret
Service provider. Install the optional file-backed keyring:

```bash
uv tool install "kleys[headless]"
# or
pipx install "kleys[headless]"
# or one-off with uvx
uvx --with keyrings.alt kleys show
```

Run `kleys doctor` to see the selected backend and a recommendation. See
[Headless environments](docs/HEADLESS.md) for details and security
trade-offs.

### From source

```bash
git clone https://github.com/hugobatista/kleys.git
cd kleys
pip install .
```

### Docker

kleys also runs on Docker — see [Docker Guide](docs/DOCKER.md) for standalone and host keyring workflows.

## Usage

```bash
kleys [OPTIONS] -- COMMAND [ARGS...]
kleys store [--key KEY] [--secrets-file FILE]
kleys lookup [--key KEY] [--password PASSWORD]
kleys clear [--key KEY]
kleys doctor
```

Both forms are accepted: `kleys [OPTIONS] COMMAND [ARGS...]` and
`kleys [OPTIONS] -- COMMAND [ARGS...]`.

### Subcommands

| Subcommand | Aliases | Description |
|------------|---------|-------------|
| `run` | — | Execute a command with secrets from the keyring (default when no subcommand given) |
| `store` | `add` | Store secrets for a key without running a command |
| `lookup` | `show`, `list` | Display all stored secrets for a key |
| `clear` | `delete`, `rm` | Delete all stored secrets for a key |
| `doctor` | `diagnose` | Diagnose the keyring backend and environment |

### Run Options

| Option | Description |
|--------|-------------|
| `--secrets-file FILE`, `-f FILE` | Path used to expose secrets to the subprocess in file mode (default mode). A temp file is created at this path with the secrets and `SECRETS_FILE` env var points to it. On POSIX, the file is written with mode `0600`, and symlinks or non-regular files are refused; Windows does not apply these checks. If FILE already exists and no keyring entry is found for the key, kleys offers to import it into the keyring (default: `.env`). Without a terminal, an existing FILE is refused unless `--force` is given |
| `--key KEY`, `-k KEY` | Keyring entry identifier (default: current folder name) |
| `--export`, `-e` | Export secrets as environment variables directly to the subprocess (overrides file mode, no temp file created). The secrets content must be in valid `KEY=VALUE` format per line — the user is responsible for correct formatting. |
| `--password PASSWORD` | Encrypt secrets with a password (AES-256-GCM). If omitted, resolves from `KLEYS_PASSWORD` env var or prompts. |
| `--unencrypted`, `-u` | Disable encryption, store/retrieve secrets as plaintext (default: encryption enabled). |
| `--force` | Overwrite an existing secrets file without asking and delete it when the command exits. Required when stdin is not a terminal; the error names `--force`, `--secrets-file` and `--export`. |
| `--stdin` | Read secrets from stdin until EOF, store them for the key, then run the command. The child does not receive stdin. Useful in scripts and CI. |

### Store Options

| Option | Description |
|--------|-------------|
| `--key KEY`, `-k KEY` | Keyring entry identifier (default: current folder name) |
| `--secrets-file FILE`, `-f FILE` | Path to read secrets from (default: `.env`). Symlinks and non-regular files are refused on POSIX. kleys asks for confirmation before importing a file, and removes it after storing. Without a terminal, pass `--force`. If no file is found, kleys prompts for pasted input. |
| `--stdin` | Read secrets from stdin until EOF, even when a `.env` file exists. Blank lines are preserved. |
| `--force` | Import an existing file without asking and delete it after storing. Required when stdin is not a terminal; without it, `store` refuses an existing file and the error names `--force` and `--stdin`. |
| `--password PASSWORD` | Encrypt secrets with a password (AES-256-GCM). If omitted, resolves from `KLEYS_PASSWORD` env var or prompts. |
| `--unencrypted`, `-u` | Disable encryption, store secrets as plaintext (default: encryption enabled). |

### Lookup / Clear Options

| Option | Description |
|--------|-------------|
| `--key KEY`, `-k KEY` | Keyring entry identifier (default: current folder name) |
| `--password PASSWORD` | Decryption password (prompts if omitted and needed) |

For machine-readable output, `lookup` accepts `--json`: on success it prints
`{"secrets": {"KEY": "value", ...}}`; on failure `{"error": {"kind": ...,
"message": ...}}` with kinds `NO_SECRETS`, `NO_PASSWORD`,
`DECRYPT_FAILED`, `UNSUPPORTED_VERSION` (entry written by a newer kleys),
`BACKEND_UNAVAILABLE` (keyring backend error) and
`INTERNAL_ERROR` (unexpected failure).
In `--json` mode kleys never prompts for a password — it is read from
`--password` or `KLEYS_PASSWORD` only. The OS keyring may still show an
unlock prompt. This is the contract used by the
[Hermes Agent](https://github.com/hugobatista/hermes-kleys) secret-source
plugin.

> **Expected format:** the stored content must be in `KEY=VALUE` format
> per line. In `--json` mode kleys parses those pairs — blank lines, `#`
> comments and lines without `=` are skipped. Keys and values are trimmed
> of surrounding whitespace; duplicate keys keep the last value. Content
> with no such pairs yields `{"secrets": {}}`.

```bash
kleys lookup --key myproject --json
# {"secrets": {"API_KEY": "abc", "EMPTY": ""}}
```

When stdout is a terminal, `lookup` escapes control characters in the
displayed secrets (except newline and tab) to prevent terminal escape
injection. Use `--json` or redirect stdout to get the raw bytes. The escaping
is display-only and never changes the secrets passed to a command.

### Environment

| Variable | Description |
|----------|-------------|
| `KLEYS_PASSWORD` | Encryption password used automatically for encrypt/decrypt when set, unless overridden by `--password PASSWORD`. |
| `KLEYS_SCRYPT_N` | Optional scrypt cost for new v2 writes: a power of two between `2^14` and `2^17`. Lower it on memory-constrained hosts. |

> **Encrypted by default (AES-256-GCM).** Use `--unencrypted` to opt out (not recommended).

## Modes of Operation

kleys has three modes for passing secrets to your command:

| Mode | How to enable | How secrets arrive | Writes to disk? |
|------|--------------|-------------------|-----------------|
| **File** (default) | No flag | Temp `.env` file, `SECRETS_FILE` points to it | Temp file, auto-deleted |
| **File Descriptor** | `@SECRETS@` token in args | In-memory FD as `/dev/fd/9`, `SECRETS_FILE=/dev/fd/9` | Never (Unix only) |
| **Export** | `--export` / `-e` flag | Exported as environment variables in the subprocess environment | Never |

Pick the mode that matches how your tool reads secrets. The examples below show each mode in action.

For detailed data flow and how secrets traverse each mode, see [Architecture](docs/ARCHITECT.md).

## Examples

### Example 1: Python development with uv

```bash
kleys -- uv run pywrangler dev
```

**What happens:**
1. Loads `.env` from keyring for current folder
2. Creates temporary `.env` file
3. Runs `uv run pywrangler dev` with secrets available
4. Deletes `.env` after command completes

### Example 2: Python project with hatch

```bash
kleys -- hatch run dev
```

Perfect for running development servers where you need environment variables but don't want them persisted on disk.

### Example 3: Ansible playbook with environment variables

```bash
kleys --export -- ansible-playbook site.yml
```

**Before kleys:**
```bash
source .env && ansible-playbook site.yml
```

**What happens with `--export`:**
1. Loads secrets from keyring (or offers to import a local `.env` file if no keyring entry exists)
2. Parses every `KEY=VALUE` pair and sets them in the subprocess environment
3. Runs `ansible-playbook site.yml` with all env vars available
4. No temp file is needed when loading from keyring — secrets stay in memory

Useful for any tool that expects secrets as environment variables — Ansible, Terraform, custom scripts, etc.

### Example 4: GitHub Actions local testing with act

```bash
kleys --secrets-file .secrets -- act --secret-file .secrets
```

**What happens:**
1. Uses custom file name `.secrets` instead of `.env`
2. Loads or prompts for secrets under that filename
3. Runs `act` with the secrets file
4. Cleans up `.secrets` after execution

This is especially useful for testing GitHub Actions workflows locally while keeping production secrets secure.

### Example 5: Multiple environments with custom key names

```bash
# Development environment
kleys --key myproject-dev -- npm start

# Production environment
kleys --key myproject-prod -- npm start
```

Each `--key` name is a separate keyring entry, allowing you to manage different secret sets (dev, staging, prod) for the same project.

### Example 6: Docker commands

```bash
kleys -- docker-compose up
```

Great for docker-compose files that source `.env` for configuration.

### Example 7: Inspecting the secrets file path

```bash
# File mode: SECRETS_FILE points to the temp file
kleys -- bash -c 'echo "Secrets file: $SECRETS_FILE"'

# FD mode: SECRETS_FILE points to the file descriptor
kleys -- bash -c 'echo "Secrets FD: $SECRETS_FILE"' --secret-file @SECRETS@
```

The `SECRETS_FILE` environment variable is set in both file and FD modes.

### Example 8: File descriptor mode (no disk I/O)

> **Note:** FD mode (`@SECRETS@`) is Unix/macOS only — not supported on Windows. Use `--export` or `--secrets-file` on Windows instead.

```bash
kleys -- act --secret-file @SECRETS@
```

**What happens:**
1. Detects `@SECRETS@` token in arguments
2. Loads secrets from keyring into memory
3. Creates file descriptor at `/dev/fd/9` (no disk write)
4. Replaces `@SECRETS@` with `/dev/fd/9`
5. Runs `act` which reads secrets from the file descriptor
6. FD automatically closes — no cleanup needed

**Perfect for:**
- GitHub Actions local testing with `act`
- Docker with `--env-file`
- Any tool that can read from file descriptors

**Won't work for:**
- Shell sourcing (`source $SECRETS_FILE`)
- Tools that verify file exists with stat checks
- Tools that need to read the file multiple times

### Example 9: Docker with file descriptor mode

```bash
kleys -- docker run --env-file @SECRETS@ myimage
```

Secrets are loaded from keyring and passed to Docker without ever touching the disk. The `@SECRETS@` token automatically enables zero-disk-I/O mode.

### Example 10: Store secrets without running a command

```bash
kleys store                 # stores pasted input, or offers to import .env if present
kleys store --key myproject # same, for a specific key
kleys store -f .secrets     # reads .secrets and stores it
```

Stores secrets for the key and exits. When reading from a file, kleys asks for
confirmation and removes the source file after storing.

### Example 11: View stored secrets

```bash
kleys lookup
kleys lookup --key myproject
```

Prints the secrets content to stdout (no header). Decrypts automatically when needed.
Warnings go to stderr, so stdout can be piped safely.

### Example 12: Delete stored secrets

```bash
kleys clear
kleys clear --key myproject
```

Deletes all secrets for the app. Useful for resetting or rotating credentials.

## Advanced Features

### Custom Secrets File Locations

```bash
# Use a different file name
kleys --secrets-file .env.production -- npm run build

# Use a path in a different directory
kleys --secrets-file /tmp/my-secrets -- ./deploy.sh
```

### SECRETS_FILE Environment Variable

In **file mode** and **FD mode**, your command receives `SECRETS_FILE` pointing to the secrets source:

```bash
# File mode: points to temp .env
kleys -- bash -c 'echo "Secrets are at: $SECRETS_FILE"'
# FD mode: points to /dev/fd/9
kleys -- bash -c 'echo "Secrets are at: $SECRETS_FILE"' --secret-file @SECRETS@
```

In **export mode** (`--export`), `SECRETS_FILE` is not set — the secrets are already in the environment.

### File Descriptor Mode (No Disk I/O)

> **Note:** FD mode is Unix/macOS only — not supported on Windows. Use `--export` or `--secrets-file` instead.

For maximum security, use the `@SECRETS@` token in your command to pass secrets via file descriptor without writing to disk:

```bash
kleys -- act --secret-file @SECRETS@
```

**How it works:**
- kleys detects the `@SECRETS@` token in your command arguments
- Loads secrets from keyring into memory only
- Creates file descriptor at `/dev/fd/9` (no disk write)
- Replaces `@SECRETS@` token with `/dev/fd/9` in all arguments
- Your command reads from the FD as if it were a file
- No temp file created, no cleanup needed
- FD automatically closes when command completes

**Security benefits:**
- Zero disk I/O — secrets never touch the filesystem
- No directory entry visible in `ls`
- Automatic cleanup (pipe closes on exit)
- No permission race conditions
- Simple, explicit syntax — just use `@SECRETS@` where you need it

**Compatibility:**

✅ **Works with these tools:**
```bash
kleys -- act --secret-file @SECRETS@
kleys -- docker run --env-file @SECRETS@ image
```

Replaced tokens work just like file paths:
```bash
kleys -- mycommand --config @SECRETS@ --output results.txt
# All @SECRETS@ tokens are replaced with /dev/fd/9
```

### Export Mode (Environment Variable Export)

For tools that expect secrets as actual environment variables (like Ansible, shell scripts, or tools that call `os.getenv`), use the `--export` flag:

```bash
kleys --export -- ansible-playbook site.yml
```

**How it works:**
- Before running your command, kleys parses the secrets into `KEY=VALUE` pairs
- These pairs are injected into the subprocess environment — your command sees them as real env vars
- **No temp file is written** — secrets are loaded directly from keyring into memory
- Works with `@SECRETS@` too — exports from keyring directly into env without touching disk
- When a local `.env` file already exists (not loaded from keyring), it is read directly from disk

**Which tools benefit from `--export`?**

| Tool | Without --export | With --export |
|------|-----------------|---------------|
| Ansible | `source .env && ansible-playbook ...` | `kleys --export -- ansible-playbook ...` |
| Terraform | `source .env && terraform plan` | `kleys --export -- terraform plan` |
| Shell scripts | `source .env && ./deploy.sh` | `kleys --export -- ./deploy.sh` |
| Any `os.getenv`/`$VAR` consumer | needs vars in environment | vars are exported automatically |

**Key difference:** without `--export`, secrets are written to a temp file and `SECRETS_FILE` env var is set.
With `--export`, secrets are loaded directly into memory — no temp file, no `SECRETS_FILE`, just real env vars.

**Combined with `@SECRETS@`:**
```bash
kleys --export -- ansible-playbook --vault-password-file @SECRETS@ site.yml
```
This both exports secrets into the environment AND passes one via file descriptor — maximum flexibility with zero disk writes.

### Encrypted Mode (Default, Password-Protected Secrets)

Encryption is **enabled by default**. All secrets are encrypted with AES-256-GCM before being stored in the keyring:

```bash
# Default: prompts for password (with confirmation) on first use
kleys -- npm start

# Password from environment variable
KLEYS_PASSWORD=hunter2 kleys -- npm start

# Explicit password (visible in ps — use with care)
kleys --password hunter2 -- npm start

# Opt out of encryption
kleys --unencrypted -- npm start
```

**How it works:**

1. Each app has a single keyring entry (`kleys:{key}`, username `secrets`). Encrypted entries use the versioned `kleys-enc:` envelope: v2 (AES-256-GCM with scrypt and AAD) for new writes, v1 (Fernet/AES-128-CBC) for entries created by older versions.
2. On lookup, kleys reads the entry and decrypts it according to the payload version. Unknown versions fail closed instead of being treated as plaintext.
3. On `run`, a v1 entry is automatically re-encrypted as v2 after a successful decrypt. If the keyring write fails, kleys warns and continues with the decrypted secrets. `lookup` never writes.
4. On first run (no existing entry), you'll be prompted for a password (with confirmation) unless `KLEYS_PASSWORD` or `--password VALUE` is set.
5. Existing plaintext entries remain readable with a warning: `ℹ Found plaintext entry — not encrypted`. New entries will be encrypted.
6. Use `--unencrypted` to disable encryption entirely (e.g., for CI/CD scripts that can't provide a password).

**Migrating v1 entries:** there is no manual migration command. v1 entries are upgraded transparently on the first `run` that uses them. Entries that are never used remain v1; re-store them with `kleys store` if you want to force the upgrade. Do not downgrade to a kleys version that only understands v1 — old clients may treat a v2 payload as plaintext. v1 read support is legacy and will be removed in a future major release once the migration window ends; release notes will announce the deprecation.

**Payload versions:** the `v1`/`v2` in `kleys-enc:v1:`/`kleys-enc:v2:` are encryption-format versions, not kleys package versions. They identify how the ciphertext is encoded (Fernet vs AES-256-GCM); a kleys release can change without changing the payload version.

**Payload formats:**
- **v2 (current):** `kleys-enc:v2:scrypt:<n>:<r>:<p>:<salt_b64>:<nonce_b64>:<ciphertext_b64>` — AES-256-GCM with scrypt (`n=2^17`, `r=8`, `p=1`), a 16-byte salt, 12-byte nonce, 128-bit authentication tag, and AAD bound to the keyring key.
- **v1 (legacy):** `kleys-enc:v1:<salt_b64>:<fernet_token>` — Fernet (AES-128-CBC + HMAC-SHA256), read-only.

A v2 payload is bound to its keyring key through the AAD. To move secrets to another key, re-store them; copying the ciphertext to another entry will not decrypt.

See [Security Architecture](docs/SECURITY.md#payload-versions) for the full algorithm.

**Password resolution priority** (encrypt and decrypt):

| Priority | Source |
|----------|--------|
| 1 | `--password VALUE` (explicit) |
| 2 | `KLEYS_PASSWORD` env var |
| 3 | Interactive prompt (with confirmation when storing) |

**Password confirmation:** When prompted interactively to create a new encrypted entry, the password is asked twice to prevent typos. The decrypt path (loading existing entries) prompts once without confirmation.

**Auto-detection:** If an encrypted entry exists and no password flags are passed, the tool resolves via env var or prompt automatically.

**Security:** Encrypted secrets resist D-Bus `GetSecret` attacks — an attacker who enumerates the keyring gets ciphertext, not plaintext. The decryption key is never stored in the keyring.

**Key derivation:** v2 uses scrypt (`n=2^17`, `r=8`, `p=1`) with a random 16-byte salt for each encryption operation. The 32-byte output is used directly as the AES-256 key; every write uses a fresh 96-bit nonce and AAD `kleys:v2:<key>`. The scrypt parameters are stored in the payload and validated before use, so the cost can be raised later. v1 entries still use PBKDF2-HMAC-SHA256 with 600,000 iterations.

#### `KLEYS_SCRYPT_N`

Controls the scrypt cost for **new v2 writes**:

| Value | Memory | Approx. time |
|---|---:|---:|
| `131072` (`2^17`, default) | ~128 MiB | ~0.4 s |
| `65536` (`2^16`) | ~64 MiB | ~0.2 s |
| `32768` (`2^15`) | ~32 MiB | ~0.1 s |
| `16384` (`2^14`) | ~16 MiB | ~0.05 s |

- Values must be decimal powers of two between `16384` and `131072`.
- Invalid values are rejected with an error.
- Values below the default print a warning; they lower the offline guessing cost.
- It only affects new writes. Reading an entry uses the cost stored in its payload, so an entry written at `2^17` still needs ~128 MiB to decrypt.
- It is ignored with `--unencrypted`.
- v1 entries migrated by `run` use the current value.
- If decryption cannot allocate the memory, kleys reports the key-derivation failure and suggests `KLEYS_SCRYPT_N` instead of reporting a wrong password.

Example:

```bash
KLEYS_SCRYPT_N=65536 KLEYS_PASSWORD=... kleys store --key myapp
```

**CI/CD note:** If you run `kleys` in automation without a password, you must add `--unencrypted` or set `KLEYS_PASSWORD`:
```bash
# After (encryption is default — choose one):
kleys --unencrypted -- deploy.sh
# OR
KLEYS_PASSWORD=$(cat /etc/secret.txt) kleys -- deploy.sh
```

On memory-constrained CI containers, also set `KLEYS_SCRYPT_N=65536` (64 MiB) or `32768` (32 MiB) when writing entries. It only affects new writes; an entry written at `2^17` still needs ~128 MiB to decrypt.

### First-Run Setup

On first use (when secrets aren't in keyring):

1. kleys checks the keyring for an existing entry — if found, it uses those secrets and skips setup
2. If no keyring entry exists and a `.env` file is present, kleys offers to import it
3. If you decline (or no `.env` file exists), kleys prompts: "Paste your secrets content..."
4. Paste your `.env` content (KEY=VALUE format)
5. Press `Ctrl-D` (Unix) / `Ctrl-Z + Enter` (Windows) to finish (or `Ctrl-C` to cancel)
6. Secrets are encrypted and stored in system keyring
7. Future runs load automatically

For scripts and CI, skip the prompt with `kleys store --stdin < .env` or `kleys run --stdin < .env`. The child command does not receive stdin when `run --stdin` is used.

## Migrating from v0.1.x (breaking change in v0.2.0)

> **Before migrating, make sure you have copies of your secrets.** The only way to
> read v0.1.x entries is with kleys v0.1.x (`kleys show --key <app>`). After
> upgrading to v0.2.0, those entries are unreadable.
>
> **Note:** this section is about kleys package versions. The `v1`/`v2` in
> `kleys-enc:v1:`/`kleys-enc:v2:` are encryption payload versions and do not
> track the kleys release.

**v0.2.0 changed the keyring entry format.** Each app now uses a single entry with
`service` = `kleys:{key}` and `username` = `secrets`. Encrypted payloads carry a
versioned `kleys-enc:` envelope (v1 at the time of v0.2.0; v2 in newer versions).

Entries stored by v0.1.x — `service` = `{key}` or `{key}-encrypted` with
`username` = `__secrets__` — are **no longer read** by kleys. They remain in your
keyring as orphaned entries.

To migrate:

1. Re-store each key: run `kleys run` again (or `kleys store`). Since the lookup
   finds nothing, kleys offers to import the local `.env` or prompts for pasted
   input. The encryption password remains valid; new writes use the v2
   AES-256-GCM payload.
2. (Optional) Remove the orphaned entries. In the Seahorse GUI, or with
   `secret-tool`:

   ```bash
   # List orphaned entries
   secret-tool search --all application "Python keyring library"

   # Delete one app's orphaned entry
   secret-tool clear application "Python keyring library" service <app>
   ```

## Security Notes

- **Keyring encryption**: Secrets stored in your system's encrypted keyring service
- **File permissions** (file mode): Temporary files created with `600` permissions (owner read/write only)
- **Short-lived exposure** (file mode): Files on disk exist only during command execution
- **Zero disk I/O**: Use `@SECRETS@` (FD mode) or `--export` (export mode) — those modes never write secrets to disk
- **No persistent `.env`**: FD and export modes never create a file. File mode writes the target (default `.env`) only while the child runs and deletes it at exit; a SIGKILL or crash can leave it behind.
- **Session isolation**: Each terminal session can use different secrets with `--key` flag
- **Encrypted payloads** (AES-256-GCM): Secret content is encrypted with AES-256-GCM before keyring storage by default, protecting against D-Bus `GetSecret` enumeration attacks. See the section below for details. Use `--unencrypted` to disable.
- **File-backed keyring** (headless extra): Secrets live in a `0600` file instead of the OS keyring. kleys still encrypts by default, but any process that can read the file can read the ciphertext. See [Headless environments](docs/HEADLESS.md).

### Why Encrypted Mode Matters: The Keyring Enumeration Attack

The Linux Secret Service API (D-Bus) that powers GNOME Keyring, KWallet, and similar services is accessible to **any process running under your user account** — no authentication required. This means any code on your machine (malware, a compromised `pip install`, a malicious Node.js package, or even a curious colleague) can enumerate every item in your keyring:

```python
import secretstorage

bus = secretstorage.dbus_init()
col = secretstorage.get_default_collection(bus)
for item in col.get_all_items():
    print(f"  Label: {item.get_label()}")
    print(f"  Attributes: {item.get_attributes()}")
    print(f"  Secret: {item.get_secret().decode(errors='replace')}")
    print()
```

This is **not a vulnerability** in the keyring — it is by design. The keyring service provides session-level isolation (secrets are encrypted at rest when the session is locked), but once you unlock your keyring at login, any process sharing your D-Bus session can retrieve every secret in plaintext.

**This is why kleys encrypts by default.** When using encrypted mode (AES-256-GCM, enabled by default):

- An enumerating attacker sees only **ciphertext** — meaningless without the decryption password
- The decryption password is **never stored in the keyring** (resolved via interactive prompt, environment variable, or `--password` flag)
- Even if an attacker dumps every keyring entry, your secrets remain confidential

See [Security Architecture](docs/SECURITY.md) for a detailed analysis of the D-Bus attack surface and encryption protocol.

**When `--unencrypted` is used**, secrets in the keyring are as exposed as `.env` files on disk — any process with D-Bus access can read them. Reserve `--unencrypted` for ephemeral or isolated environments (e.g., CI containers where D-Bus access is restricted).

**⚠️ Important**: While kleys improves security, temporary files are still written to disk briefly in file mode. For maximum security:
- **Use `@SECRETS@`** for tools that accept a file path (FD mode — zero disk I/O)
- **Use `--export`** for tools that need env vars (export mode — zero disk I/O)
- Use encrypted home directories
- Ensure your keyring is properly locked when not in use
- Be cautious running kleys on shared systems

## Troubleshooting

### "Command fails with @SECRETS@"

The command may require a regular file instead of a file descriptor. Try without the `@SECRETS@` token:

```bash
# If this fails:
kleys -- mycommand --file @SECRETS@

# Try this instead:
kleys -- mycommand
```

### "No secrets found" on every run

The keyring store may have failed silently. Run with `--unencrypted` and `--export` to trigger a fresh prompt:

```bash
kleys --unencrypted --export -- your-command
```

### Command fails but secrets file remains

If your command crashes before cleanup runs, manually remove the temp file:

```bash
rm .env       # on Unix/macOS
del .env      # on Windows (cmd.exe)
Remove-Item .env  # on Windows (PowerShell)
```

### Want to delete stored secrets

Use the `clear` subcommand to delete all stored secrets for a key:

```bash
kleys clear
kleys clear --key myproject
```

### "No keyring backend is available"

The environment running kleys has no usable keyring backend. Run:

```bash
kleys doctor
```

Common causes:

- **Container, CI or VM without D-Bus.** Install the file-backed keyring:
  `uv tool install --force "kleys[headless]"`, or use
  `uvx --with keyrings.alt kleys ...`.
- **`uvx` / `uv tool` / `pipx` environment.** These tools use isolated
  environments and cannot see packages installed with `apt`. Install the
  binding or extra inside that same environment.
- **D-Bus exists but the provider is not running.** Start GNOME Keyring or
  KWallet in the session, or use the `headless` extra.

See [Headless environments](docs/HEADLESS.md) for the full decision table.

## Uninstallation

```bash
pip uninstall kleys
```

Or with the tool installer you used:

```bash
uv tool uninstall kleys  # if installed with uv
pipx uninstall kleys     # if installed with pipx
```
