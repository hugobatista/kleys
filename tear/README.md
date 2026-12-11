# Tear model: the kleys CLI

A [tear](https://github.com/anomalyco/tear) model test that drives the real
`kleys` CLI through seeded sequences of actions against an isolated,
file-backed keyring. Each failure shrinks to a minimal tape and prints a
`tpbt1_…` replay token.

The host lives in `kleys_host.py` and speaks tear's host protocol (v4)
itself, so the repository gains no dependency: only the `tear` CLI has to
be installed, outside the project.

## Run

```sh
tear test --host 'tear/host.sh' --runs 20
```

`tear` must be on `PATH`. The host runs `uv run --extra headless`, because
`keyrings.alt` (the file-backed keyring) is an optional extra.

Replay a failure exactly as printed:

```sh
tear test --host 'tear/host.sh' --test kleys-cli --replay tpbt1_…
```

## What the model covers

Every trial starts with two real keyring entries and with
`KLEYS_PASSWORD` set: one **written by kleys v0.2.1** (the last tagged
release, `kleys-enc:v1:`) and one **written by v0.1.0**, which used no
envelope marker (`<salt>:<token>`). Actions:

| Action | What it runs |
|---|---|
| `store` | `kleys store --key K` with `KEY=VALUE` lines on stdin, in a clean directory |
| `store_over` | the same, in a directory that already has a `.env`; it must refuse and leave the file alone |
| `store_stdin_over` | `kleys store --stdin --key K` in that directory; it must store everything and leave the `.env` alone |
| `store_file` | `kleys store --key K -f creds.env`; it must refuse without `--force` and keep the file |
| `store_file_force` | the same with `--force`; it must import and delete `creds.env` |
| `store_plain` | `kleys store --unencrypted --key K` with `KEY=VALUE` lines on stdin |
| `store_nopw` | the same without `KLEYS_PASSWORD` or `--password`; it must refuse and keep the entry |
| `lookup` | `kleys lookup --key K --json` |
| `lookup_nopw` | the same with `KLEYS_PASSWORD` removed |
| `lookup_wrongpw` | the same with a wrong `KLEYS_PASSWORD` |
| `clear` | `kleys clear --key K --force` |
| `clear_noforce` | `kleys clear --key K` without `--force`; it must refuse and keep the entry |
| `run_file` | `kleys run --key K -- sh -c '…'`; the child reads `$SECRETS_FILE` and `stat`s its mode, and the file must be gone afterwards |
| `run_in_repo` | the same, in a directory that already has a `.env`; it must refuse without `--force` and leave the file alone |
| `run_in_repo_force` | the same with `--force`; it must run the child and delete the `.env` |
| `run_exit` | the same as `run_file`, but the child exits 42; the code must propagate and the file must be gone |
| `run_force_dir` | `run --force --secrets-file` a directory; the error must be clean |
| `run_signal` | `run` a slow child, wait for the secrets file, send `SIGTERM`; exit 143 and no file left |
| `run_export` | `kleys run --export --key K -- sh -c '…'`; the child prints its environment |
| `run_fd` | `kleys run --key K -- sh -c 'cat @SECRETS@'` |
| `run_symlink` | `run --secrets-file` a dangling symlink; it must be refused |
| `run_baddir` | `run --secrets-file missing/creds.env`; the error must be clean |

Named invariants:

- keyring format: `legacy-v1-readable` and
  `legacy-v1-unmarked-readable` (on every `open`),
  `legacy-migrated-on-run`, `store-plain-payload`;
- store: `store-succeeds`, `store-plain-succeeds`, `store-no-password-exits`,
  `store-no-password-keeps-entry`, `store-over-refuses`,
  `store-over-preserves-dotenv`, `store-stdin-succeeds`,
  `store-stdin-preserves-dotenv`, `store-file-needs-force`,
  `store-file-preserves-file`, `store-file-succeeds`,
  `store-file-deleted`;
- lookup: `lookup-roundtrip`, `lookup-missing`, `lookup-nopw-missing`,
  `lookup-nopw-plain`, `lookup-nopw-encrypted`, `lookup-wrong-password`;
- clear: `clear-existing`, `clear-missing`, `clear-needs-force`,
  `clear-noforce-keeps-entry`;
- run: `run-file-exits`, `run-file-contents`, `run-file-0600`,
  `run-missing-exits`, `run-in-repo-needs-force`,
  `run-in-repo-preserves-dotenv`, `run-in-repo-exits`,
  `run-in-repo-contents`, `run-in-repo-0600`,
  `run-in-repo-force-deletes`,
  `run-export-exits`, `run-export-env`, `run-export-no-secrets-file`,
  `run-export-no-password`, `run-fd-exits`, `run-fd-contents`,
  `run-fd-secrets-file`, `run-refuses-symlink`, `run-missing-directory`,
  `run-file-deletes`, `run-exit-code`, `run-exit-deletes`,
  `run-signal-exit`, `run-signal-deletes`.

The oracle is only what the test asked kleys to store; the model never
re-implements `parse_env` or the payload format.

## Notes

- `TEAR_MODEL_SKIP=name[,name…]` drops actions from the tape, and
  `TEAR_MODEL_ONLY=name[,name…]` keeps just those. It also understands
  `legacy_unmarked`, which skips the v0.1.0 entry and its boot check.
- The model encodes the target contract of #29, #30, #31 and #32, so it
  fails on `store_over`, `store_stdin_over`, `store_file`,
  `store_file_force`, `run_in_repo` and `run_in_repo_force` until those
  issues are fixed. Until then, run with

  ```sh
  TEAR_MODEL_SKIP=legacy_unmarked,store_over,store_stdin_over,store_file,store_file_force,run_in_repo,run_in_repo_force
  ```

  `legacy_unmarked` is the separate v0.1.x payload bug, #33.
- Not part of `hatch run validate`: tear is not a project dependency, and
  this model is too slow (one real subprocess per action) for CI.
- The keyring is `keyrings.alt.file.PlaintextKeyring` under a per-trial
  `XDG_DATA_HOME`, so no system keyring or D-Bus session is touched.
- Each action runs one process, so the model is sequential; real
  interleavings between two `kleys` processes are not scheduled by tear.
- `run_signal` is the one timing-dependent action: it polls for the
  secrets file and sends `SIGTERM` once it appears, with a 5 s cap.
- `TEAR_MODEL_ONLY`/`TEAR_MODEL_SKIP` that leave no choices fail the
  trial (`error:choices`) instead of passing an empty tape.
