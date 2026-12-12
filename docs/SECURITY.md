# Security Architecture

This document details the threat model, encryption design, and security trade-offs of kleys.

## Threat Model: Four Attacks Eliminated

### 1. File-Harvesting Malware

**Threat:** Supply-chain attacks, post-exploitation tools, and ransomware scan disk for `.env` files and exfiltrate them.

**kleys defense:**
- **File mode** writes secrets to a temp file only during command execution, then deletes it. The file exists for the lifetime of the child process and can survive SIGKILL or a crash.
- **FD mode** (`@SECRETS@`) keeps secrets off disk — no file is written. They remain readable by same-UID processes that can inspect the child (`/proc/<pid>/fd/N`; Yama may restrict this, but `kernel.yama.ptrace_scope=0` and root do not).
- **Export mode** (`--export`) keeps secrets off disk and passes them via the environment. They remain readable by same-UID processes through `/proc/<pid>/environ` (and `ps e`) while the child runs.

**Recommendation:** Use `@SECRETS@` or `--export` on systems with active malware concerns.

### 2. The `.env` in git Accident

**Threat:** One `git add .` and credentials are in repository history forever, accessible to anyone with repo access or cloned copies.

**kleys defense:** FD mode and export mode never write secrets to disk, so there is nothing to stage, commit, or push. File mode writes the target (default `.env`) while the child runs; avoid `git add .` during that window and add `.env` to `.gitignore` as defence in depth.

**Strong mitigation, not absolute:** FD/export remove the on-disk artefact. File mode deletes it at exit, but SIGKILL or a crash can leave it behind.

### 3. Process-Table Leaks

**Threat:** The pattern `export $(cat .env | xargs)` spawns intermediate processes (`cat`, `xargs`, `echo`) whose command-line arguments expose secrets to any user running `ps aux`.

**kleys defense:**
- **Export mode** (`--export`) passes secrets directly in the subprocess environment without intermediate processes.
- The decryption and parsing happen inside kleys, not in shell subprocesses.
- Your command sees secrets as inherited env vars, not as command-line arguments.

**Attack pattern prevented:**
```bash
# ❌ Dangerous: creates ps-visible processes
export $(cat .env | xargs)  # → "cat", "xargs", "echo" see secrets

# ✅ Secure: no intermediate processes
kleys --export -- mycommand   # → secrets go directly to subprocess env
```

### 4. LLM Data Exposure

**Threat:** Secrets in `.env` files on disk can be read by AI coding agents with filesystem access, even with safety instructions. Additionally, secrets pasted into LLM prompts for debugging may be retained in training data or exposed through breaches.

**kleys defense:**
- **File mode** — Temp file exists only during execution, minimal window for agent access.
- **FD mode** — Secrets never written to disk; agent cannot find file to read.
- **Export mode** — Secrets never written to disk; agent cannot find file to read.
- **Zero file source** — Nothing to accidentally paste into an LLM prompt.

**Recommendation:** Use `@SECRETS@` or `--export` to eliminate the file entirely.

---

## Keyring Attack Surface: D-Bus Enumeration

### Architecture

The Linux Secret Service API (D-Bus) is the underlying transport for GNOME Keyring, KWallet, and similar services. **Any process running under your user account can enumerate D-Bus to discover and retrieve keyring secrets — no authentication required.**

```
Your User Session
├── kleys process
│   └── keyring library
│       └── D-Bus session bus (accessible to all user processes)
├── Attacker process (malware, compromised pip package, etc.)
│   └── secretstorage library
│       └── D-Bus GetSecret() calls → D-Bus daemon responses
└── Keyring daemon (gnome-keyring, kwallet, etc.)
    └── kleys:{app-name} entry (username "secrets")
        └── kleys-enc: envelope + AES-256-GCM ciphertext      (encrypted)
        └── plaintext .env content                             (if --unencrypted used)
```

### Without Encryption (`--unencrypted`)

An attacker's process can enumerate the keyring:

```python
import secretstorage

bus = secretstorage.dbus_init()
col = secretstorage.get_default_collection(bus)
for item in col.get_all_items():
    secret = item.get_secret().decode()  # Plaintext
    print(f"Found secret: {secret}")
```

**Result:** Attacker reads plaintext secrets.

### With Encryption (default)

```python
import secretstorage

bus = secretstorage.dbus_init()
col = secretstorage.get_default_collection(bus)
for item in col.get_all_items():
    secret = item.get_secret().decode()
    # secret = "kleys-enc:v2:scrypt:131072:8:1:salt:nonce:ciphertext"
    # Useless without the decryption password
    print(f"Found ciphertext: {secret}")
```

**Result:** Attacker reads ciphertext only. Decryption password is **never stored in the keyring** — it's resolved from:
1. `--password` CLI flag
2. `KLEYS_PASSWORD` env var
3. Interactive prompt (TTY only)

Without the password, the ciphertext is cryptographically secure against
brute-force: v2 uses scrypt (~128 MiB per guess) and v1 uses 600K PBKDF2
iterations.

---

## Encryption Protocol

### Payload Versions

kleys stores encrypted payloads in one of two versioned formats. The
`v1`/`v2` numbers are encryption payload format versions, not kleys package
versions.

| | v1 (legacy) | v2 (current) |
|---|---|---|
| Marker | `kleys-enc:v1:` (v0.1.x wrote no marker; it is read as v1) | `kleys-enc:v2:` |
| Cipher | Fernet: AES-128-CBC + HMAC-SHA256 | AES-256-GCM |
| KDF | PBKDF2-HMAC-SHA256, 600K iterations | scrypt `n=2**17`, `r=8`, `p=1` (override `KLEYS_SCRYPT_N`) |
| Key use | PBKDF2 32 B, split into 16 B HMAC + 16 B AES | scrypt 32 B used directly as the AES-256 key |
| Nonce/IV | 128-bit IV inside the Fernet token | 12-byte nonce in the payload |
| Authentication | HMAC-SHA256 (Fernet) | 128-bit GCM tag |
| Binding | None | AAD `kleys:v2:<app_name>` |
| Payload | `<salt_b64>:<fernet_token>` | `scrypt:<n>:<r>:<p>:<salt_b64>:<nonce_b64>:<ciphertext_b64>` |
| Writes | Read-only legacy | New writes |

### Key Derivation (v2: scrypt)

```mermaid
sequenceDiagram
    participant User
    participant kleys
    participant scrypt

    User->>kleys: password (user-provided)
    kleys->>kleys: salt = os.urandom(16)
    kleys->>scrypt: scrypt(password, salt, n=2**17, r=8, p=1)
    scrypt-->>kleys: 32-byte key
    Note over kleys: v2 uses all 32 bytes as the AES-256 key
```

**Parameters (v2):**
- **KDF:** scrypt
- **Cost:** `n=2**17`, `r=8`, `p=1` (~128 MiB per guess); `KLEYS_SCRYPT_N` can lower it for new writes
- **Salt:** 16 random bytes per encryption operation (prevents rainbow tables)
- **Output:** 32 bytes (256 bits)

**Why scrypt:** PBKDF2 is compute-only, so a GPU can test many passwords in
parallel with little memory. scrypt makes each guess consume memory, which
raises the cost of offline guessing if the keyring is copied. The parameters
are stored in the payload and bounded before use, so the cost can be raised
later without a new format. Password strength still dominates. scrypt is not
FIPS-approved; if FIPS compliance is a hard requirement, the v2 format does
not meet it (v1 PBKDF2 remains readable, but is no longer written).

**KDF cost override:** `KLEYS_SCRYPT_N` controls the scrypt cost for new v2
writes:

| Value | Memory | Approx. time |
|---|---:|---:|
| `2**17` (131072, default) | ~128 MiB | ~0.4 s |
| `2**16` (65536) | ~64 MiB | ~0.2 s |
| `2**15` (32768) | ~32 MiB | ~0.1 s |
| `2**14` (16384) | ~16 MiB | ~0.05 s |

- Values must be decimal powers of two between `2**14` and `2**17`.
- Invalid values are rejected with an error.
- Values below the default print a warning; they lower the offline guessing cost.
- It only affects new writes: the payload stores its own cost, and decryption uses that stored value. An entry written at `2**17` still needs ~128 MiB to decrypt, even when the override is set lower; write the entry in the constrained environment (or re-store it there) if it must be read there.
- It is ignored with `--unencrypted`.
- v1 entries migrated by `run` use the current value.
- If decryption cannot allocate the required memory, kleys reports the key-derivation failure explicitly and suggests lowering `KLEYS_SCRYPT_N` instead of reporting a wrong password.

Example:

```bash
KLEYS_SCRYPT_N=65536 KLEYS_PASSWORD=... kleys store --key myapp
```

**v1 (legacy):** PBKDF2-HMAC-SHA256 with 600,000 iterations and a 16-byte
salt. The 32-byte output is split into a 16-byte HMAC key and a 16-byte
AES-128-CBC key for Fernet.

**Why random salt per operation:** Encrypting the same plaintext with the same password twice produces different ciphertexts. Prevents keyring entries from being compared or pattern-matched.

### v2 Encryption (AES-256-GCM)

```
plaintext + password + app_name
  │
  ├─ scrypt(password, salt, n=2**17, r=8, p=1) → 32-byte key
  ├─ nonce = 12 random bytes
  ├─ AESGCM(key).encrypt(nonce, plaintext, aad="kleys:v2:<app_name>")
  │     → ciphertext + 128-bit tag
  │
  └─ return: "kleys-enc:v2:scrypt:131072:8:1:" + base64(salt)
             + ":" + base64(nonce) + ":" + base64(ciphertext)
```

**Stored in keyring:**
`kleys-enc:v2:scrypt:131072:8:1:salt:nonce:ciphertext`

**Example:**
```
kleys-enc:v2:scrypt:131072:8:1:c2FsdA==:bm9uY2U=:3q2+7w...
```

**Why AAD:** the associated data `kleys:v2:<app_name>` makes the ciphertext
valid only for its own keyring entry. Without it, an attacker who can write
to a file-backed keyring could copy a payload from key A to key B and the
decryption would succeed.

### v1 Encryption (Fernet, legacy)

```
plaintext + password
  │
  ├─ salt = 16 random bytes
  ├─ PBKDF2(password, salt, 600K iterations) → 32-byte key
  ├─ Fernet(base64url(key)).encrypt(plaintext) → token
  │   ├─ 16-byte HMAC-SHA256 signing key
  │   ├─ 16-byte AES-128-CBC encryption key
  │   └─ token = version || timestamp || IV || ciphertext || HMAC
  │
  └─ return: "kleys-enc:v1:" + base64(salt) + ":" + token
```

**Stored in keyring:** `kleys-enc:v1:salt:fernet_token`

**Example:**
```
kleys-enc:v1:c2FsdHNhbHRzYWx0c2FsdA==:gAAAAAB...
```

The Fernet token is URL-safe base64. Its 128-bit IV is generated by Fernet
and lives inside the token; v1 has no separate nonce field.

**Versioning:** the `kleys-enc:` prefix is the envelope marker. v2 is
AES-256-GCM with scrypt; v1 is the legacy Fernet format. New writes always
use v2. The v1/v2 numbers are encryption payload format versions, not kleys
package versions. An unknown version may come from a newer encryption format
or from a corrupted payload; kleys does not assume which. Unknown versions
are rejected with an explicit `UNSUPPORTED_VERSION` error instead of being
treated as plaintext. v1 read support is legacy and will be removed in a
future major release once the migration window ends.

The v2 format was hardened before its first release. Pre-hardening v2
payloads created on `main` (three fields, PBKDF2, no AAD) are rejected and
must be re-stored; no tagged release ever wrote them.

### Decryption

```
v2 payload + password + app_name
  │
  ├─ split on ":" → algorithm, n, r, p, salt_b64, nonce_b64,
  │                  ciphertext_b64
  ├─ validate algorithm=scrypt, n/r/p bounds, salt and nonce lengths
  ├─ scrypt(password, base64_decode(salt), n, r, p) → 32-byte key
  ├─ AESGCM(key).decrypt(nonce, ciphertext,
  │                      aad="kleys:v2:<app_name>") → plaintext
  │
  └─ return plaintext (or None on any error)

v1 payload + password
  │
  ├─ split on ":" → salt_b64, token_b64
  ├─ PBKDF2(password, base64_decode(salt), 600K iterations) → 32-byte key
  ├─ Fernet(key).decrypt(token) → plaintext
  │
  └─ return plaintext (or None on any error)
```

**Error handling:** If the password is wrong, the salt/nonce is corrupted,
the ciphertext is tampered, or the app name does not match the AAD,
`decrypt()` returns `None` and kleys exits with an error. Unknown envelope
versions also return `None` (fail closed). Stored scrypt parameters are
untrusted and validated (field count, algorithm, `n` power of two and
bounded, `r=8`, `1 <= p <= 4`) before any key derivation.

**Migration:** v1 entries are upgraded automatically on the first `run`
that decrypts them. If the keyring write fails, kleys warns and continues
with the decrypted secrets. Once a v2 payload is written, older kleys
versions that only understand the v1 marker may treat it as plaintext;
do not downgrade after migration. A v2 payload is bound to its keyring key;
renaming an entry requires re-storing its secrets.

### Why AES-256-GCM

AES-128 is not broken by Shor's algorithm, but Grover's algorithm reduces
its effective margin to roughly 64 bits. AES-256-GCM restores a margin of
roughly 128 bits and uses a single authenticated-encryption primitive.
This is symmetric hardening, not a public-key migration: kleys does not use
RSA, ECC, or Diffie-Hellman. The payload is versioned so a future primitive
can be introduced without breaking existing entries.

---

## Threat Coverage Matrix

Which kleys feature protects against which threat:

| Threat | File mode | FD mode | Export mode | Encryption |
|--------|-----------|---------|-------------|-----------|
| **File-harvesting malware** | Partial (brief window) | ✅ Full | ✅ Full | — |
| **Git accidents** | ⚠️ Partial — only file mode writes `.env`; FD/export never create it | ✅ Full | ✅ Full | — |
| **Process-table leaks** | ✅ Full | ✅ Full | ✅ Full | — |
| **LLM data exposure** | Partial (brief window) | ✅ Full | ✅ Full | — |
| **D-Bus enumeration** | — | — | — | ✅ Full |

> File mode writes the target path (default `.env`) for the lifetime of the child process and deletes it at exit. If kleys is killed with SIGKILL or crashes before cleanup, the file can remain. FD mode and export mode never create it.

**Key insight:** 
- **Execution modes** (File, FD, Export) address the *external threat* of malware reading files or git accidents by eliminating disk I/O and intermediate processes.
- **Encryption** addresses the *internal threat* of D-Bus enumeration by any process with local access.
- **Use both:** `kleys --export` (zero disk, no intermediate processes) + encryption (default) = maximum protection.

---

## Mode Security Trade-offs

### File Mode (default)

**Trade-off:** Convenience vs. brief disk exposure.

- **Pros:** Works everywhere, compatible with all tools, SECRETS_FILE env var available
- **Cons:** Temp file on disk (though auto-deleted)
- **Risk window:** Only while subprocess runs, but detectable in `/tmp`

On POSIX, the file is created with mode `0600` from the first byte and
symlinks are refused with `O_NOFOLLOW`; non-regular files (FIFOs, devices)
are also refused; an existing regular file is forced to `0600` before the
secrets are written. `O_NOFOLLOW` protects only the final path component: a
symlinked parent directory or a hardlink is still followed. Windows has no
`O_NOFOLLOW` and does not apply POSIX modes, so symlinks are followed there.
The file is deleted at exit, but SIGKILL or a crash can leave it behind.

**Best for:** Local development, tools that must read from a file path.

**Avoid when:** Running on shared systems, from an untrusted directory, or
when malware is a concern.

### FD Mode (`@SECRETS@`)

**Trade-off:** Security vs. Unix-only limitation.

- **Pros:** Zero disk I/O; no directory entry; nothing to scan, stage or commit
- **Cons:** Unix/macOS only (Windows exits with error); requires tool support for `/dev/fd/N`; the descriptor is visible to same-UID processes through `/proc/<pid>/fd/N` unless Yama/ptrace restrictions apply, and readable by the child by design
- **Risk window:** Secrets in memory and in the pipe while the child runs

**Best for:** CI/CD, Docker, any Unix tool that accepts a file descriptor path.

**Note:** Not all tools support FD mode — some verify file existence with `stat()` or require a regular file.

### Export Mode (`--export`)

**Trade-off:** Maximum compatibility vs. environment variable visibility.

- **Pros:** Works on all platforms, transparent to tools, zero disk I/O
- **Cons:** Secrets visible to same-UID processes via `/proc/<pid>/environ` (and `ps e`) while the process runs; tools must use env vars
- **Risk window:** Secrets in subprocess environment while process runs

**Best for:** Tools that consume env vars (Terraform, Ansible, shell scripts).

**Note:** `ps e` shows environment only for running processes. Once subprocess exits, env vars disappear.

---

## Terminal Output

When stdout is a terminal, `lookup` escapes control characters in displayed
secrets (except newline and tab) to prevent terminal escape injection. Use
`--json` or redirect stdout to get the raw bytes. The escaping is display-only
and never changes the secrets passed to a command.

---

## Encryption Configuration

### Default Behavior (Encrypted)

```bash
# First run: prompts for password, stores encrypted
kleys -- npm start

# Password saved implicitly in memory during session
# Subsequent runs: prompts again (or reads KLEYS_PASSWORD)
kleys -- npm start  # → asks for password
```

Entries stored as `kleys:{app}` (username `secrets`) in keyring.

### CI/CD Configuration

In automation, provide password via environment or use `--unencrypted`:

```bash
# Via environment variable
KLEYS_PASSWORD=$(cat /etc/secrets/kleys-pw) kleys -- deploy.sh

# Or disable encryption (if in isolated CI container)
kleys --unencrypted -- deploy.sh
```

**Recommendation:** Always use `KLEYS_PASSWORD` in CI/CD to maintain encryption end-to-end.

In memory-constrained CI containers, also set `KLEYS_SCRYPT_N=65536` or `32768` when writing entries. The override only affects new writes; reading an entry written at `2**17` still needs ~128 MiB.

### Opting Out

```bash
# Disable encryption (plaintext in keyring)
kleys --unencrypted -- npm start

# Readable by any D-Bus client
```

**When to use:** 
- Isolated CI environments where D-Bus access is restricted
- Development machines in fully controlled networks
- **Not recommended** for personal workstations

---

## File-Backed Keyring (Headless)

In containers, CI and VMs without D-Bus, the optional `headless` extra makes
`keyring` fall back to `keyrings.alt.file.PlaintextKeyring`. This keeps
kleys usable where no system keyring exists, at the cost of a different
storage model.

**What changes:**

- The payload is stored in a single INI file, by default
  `${XDG_DATA_HOME:-~/.local/share}/python_keyring/keyring_pass.cfg`.
- The file is created with mode `0600`.
- There is no OS-level lock, unlock or session isolation. Anyone who can read
  the file can read every entry.
- kleys encryption still applies by default, so the file contains
  `kleys-enc:` ciphertext (v2 for new writes), not plaintext.

**What does not change:**

- The scrypt (v2) / PBKDF2 (v1) + AES-256-GCM protocol described above.
- The requirement to keep `KLEYS_PASSWORD` outside the keyring file.

**Risk summary:**

| Threat | Protection |
|---|---|
| Casual file inspection | Ciphertext (default encryption) + `0600` |
| Process with read access to the file | Ciphertext; plaintext with `--unencrypted` |
| Filesystem or volume compromise | Ciphertext, but the file can be copied and attacked offline |
| Shared multi-user host | Not recommended; use a system keyring |

**Recommendations:**

1. Keep encryption enabled and provide `KLEYS_PASSWORD` from a CI secret store.
2. Put `XDG_DATA_HOME` on a volume with restricted access and copy it only
   when necessary.
3. Do not place the file in a shared directory or a world-readable path.
4. Delete the file or volume when the environment is destroyed.

kleys prints a one-time warning to **stderr** when all effective backends are
file-based. `kleys doctor` reports the backend, the file path and the
D-Bus/Secret Service state. See [Headless environments](HEADLESS.md).

## Best Practices

1. **Always use encryption** (default) on personal machines and development workstations.
2. **Use `--export` or `@SECRETS@`** to eliminate disk I/O when possible.
3. **Use `KLEYS_PASSWORD` in CI/CD** to maintain encrypted secrets end-to-end.
4. **Lock your keyring** when away from your machine (`gnome-control-center`, KWallet settings).
5. **Rotate secrets regularly** using `kleys clear` and re-entering them.
6. **Use different `--key` names** for different environments (dev, staging, prod) to avoid confusion.
7. **Never put secrets in version control** — not even encrypted `.env` files. Use kleys instead.
8. **In headless environments, restrict the file-backed keyring** to a
   private volume and keep encryption enabled, as described above.
9. **In low-memory containers, set `KLEYS_SCRYPT_N`** when writing entries
   (`65536` or `32768`). Reading an entry written at `2**17` still needs
   ~128 MiB, so write it in the environment where it will be read.

---

For architecture and data flow details, see [ARCHITECT.md](ARCHITECT.md).
