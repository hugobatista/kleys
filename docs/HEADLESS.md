# Headless and container environments

kleys normally stores secrets in the operating system keyring: GNOME
Keyring, KWallet, macOS Keychain or Windows Credential Manager. Containers,
CI runners, virtual machines and browser-hosted Linux environments such as
[unkernel](https://github.com/unkernel/unkernel) often have **no D-Bus
session bus and no Secret Service provider**. In that situation the `keyring`
library falls back to a disabled backend and kleys reports that no keyring
backend is available.

The `headless` extra adds [`keyrings.alt`](https://pypi.org/project/keyrings.alt/),
which provides a file-backed keyring. kleys encryption still applies, so the
stored payload is ciphertext when encryption is enabled (the default).

## Install by method

| How kleys is installed | Command |
|---|---|
| `uvx` (one-off) | `uvx --with keyrings.alt kleys <subcommand> ...` |
| `uv tool` | `uv tool install --force "kleys[headless]"` |
| `pipx` | `pipx install --force "kleys[headless]"` |
| `pip` / virtualenv | `pip install "kleys[headless]"` |
| System Python with working D-Bus | `apt install python3-secretstorage` |

For `uvx`, the `--with keyrings.alt` form is the most convenient because no
persistent environment is created:

```bash
uvx --with keyrings.alt --from kleys kleys store
uvx --with keyrings.alt --from kleys kleys show
```

Shells treat `[...]` specially. Quote the requirement:

```bash
uv tool install "kleys[headless]"
pipx install "kleys[headless]"
```

`uv tool` stores the `--with` and extra choices in its receipt, so they
survive `uv tool upgrade`.

## Why `apt install python3-secretstorage` does not solve it

`uvx`, `uv tool` and `pipx` create isolated Python environments. Packages
installed by `apt` belong to the system Python and are not visible inside
those environments. Installing `python3-secretstorage` also does not create
the missing D-Bus session bus or start a Secret Service provider.

Two independent things are required for the system keyring path:

1. The `secretstorage` Python binding must be importable in the environment
   that runs kleys.
2. A reachable D-Bus session bus must have a running Secret Service provider
   (GNOME Keyring, KWallet, or another implementation).

In containers and VMs, step 1 is often already satisfied because `keyring`
depends on `secretstorage` on Linux. Step 2 is the actual blocker.

## Diagnose the environment

```bash
kleys doctor
```

The command reports:

- the Python interpreter and platform;
- the keyring backend that `keyring` selected;
- whether that backend is usable;
- whether it is file-backed and where the file lives;
- whether `secretstorage` and `keyrings.alt` are importable;
- the D-Bus/Secret Service state (`missing`, `unavailable`, `available` or
  `unsupported`);
- a concrete recommendation.

It exits `0` when a usable backend is available (including a file-backed one)
and `1` otherwise. `kleys diagnose` is an alias.

The D-Bus probe has a 2-second timeout. On a broken or hung bus, `doctor`
reports `unavailable` and continues instead of blocking indefinitely. On Linux,
read and write keyring operations are also bounded (5 s for reads, 10 s for
writes); macOS and Windows call their native backends directly. A timed-out
write may still complete in the background; verify it with `kleys lookup`.

## File-backed keyring details

`keyrings.alt.file.PlaintextKeyring` stores entries in a single INI file:

```text
${XDG_DATA_HOME:-~/.local/share}/python_keyring/keyring_pass.cfg
```

The file is created with mode `0600` (owner read/write only). Set
`XDG_DATA_HOME` to move it:

```bash
export XDG_DATA_HOME=/data/kleys
```

In containers and VMs, point `XDG_DATA_HOME` at a persistent volume if the
secrets must survive a restart. On a read-only root filesystem, the default
location is not writable.

When all effective backends are file-based, kleys prints a warning to
**stderr**:

```text
Warning: using a file-backed keyring at /data/kleys/python_keyring/keyring_pass.cfg.
```

The warning is emitted once per process and never goes to stdout, so
`kleys lookup --json` output stays valid.

The warning is not printed when the selected backend is a `Chainer` that also
contains a system backend.

## Security trade-offs

| Storage | At rest | Enumeration risk |
|---|---|---|
| System keyring | Protected by the OS keyring, usually locked at rest | Any process in the unlocked user session can read it |
| File-backed keyring | File permissions `0600`; kleys encryption by default | Any process that can read the file can read the ciphertext; with `--unencrypted` it can read plaintext |

A file-backed keyring is **not** a substitute for a locked system keyring on a
shared multi-user machine. Use it for:

- ephemeral containers and CI jobs;
- VMs and sandboxes with no D-Bus;
- single-user environments where the file lives on a volume with restricted
  access.

Recommendations:

1. Keep encryption enabled and pass `KLEYS_PASSWORD` from a CI secret store.
2. Set `KLEYS_SCRYPT_N` to `65536` (`2**16`, ~64 MiB) or `32768` (`2**15`, ~32 MiB) on memory-constrained containers. It only affects new writes; an entry written at the default `2**17` still needs ~128 MiB to decrypt.
3. Restrict the volume or directory that contains the keyring file.
4. Do not copy the file to a shared or world-readable location.
5. Delete the file (or the volume) when the environment is destroyed.

Example for a memory-constrained container:

```bash
KLEYS_SCRYPT_N=65536 KLEYS_PASSWORD=... kleys store --key myapp
```

## unkernel

unkernel boots a Linux guest in WebAssembly. The guest has network access but
no host D-Bus session bus. Verified working forms:

```bash
uvx --with keyrings.alt --from kleys kleys show
uv tool install --force "kleys[headless]"
```

Persist the keyring file across boots by placing `XDG_DATA_HOME` on a
persistent disk, for example with `unkernel --data` or a mounted directory:

```bash
export XDG_DATA_HOME=/mnt/data
```

The repository contains an opt-in end-to-end test that boots Debian in
unkernel and checks the no-extra error message, the `uvx` path, the
`uv tool` path and `kleys doctor`:

```bash
KLEYS_RUN_UNKERNEL=1 uv run hatch run test-e2e
```

It requires Node.js >= 24 and network access. It is not part of
`uv run hatch run validate`.
