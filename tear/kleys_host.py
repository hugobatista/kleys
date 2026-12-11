"""A tear host that drives the real kleys CLI.

Start it through ``tear test --host 'tear/host.sh'``. The host speaks
tear's JSON-lines host protocol (v4), so only the standard library and
the project's own environment are needed.

It serves one test, ``kleys-cli``: a model of the store, lookup, clear
and run surface against an isolated, file-backed keyring. Every trial
starts with an entry written by kleys v0.2.1, so the payload format of
the last tagged release is always exercised.
"""

from __future__ import annotations

import base64
import configparser
import json
import os
import subprocess
import sys
import tempfile
import time
import traceback
from pathlib import Path
from typing import Any, NamedTuple

VERSION = 4
TEST_ID = "kleys-cli"
NODE = "kleys"
PASSWORD = "tear-password"
WRONG_PASSWORD = "not-the-password"

REPO = Path(__file__).resolve().parent.parent
SRC = REPO / "src"

# Written by kleys v0.2.1, the last tagged release:
#   git show v0.2.1:src/kleys/crypto.py
#   encrypt("A=legacy-v1\n", "tear-password")
# v0.2.1 only ever wrote `kleys-enc:v1:` payloads (PBKDF2-HMAC-SHA256,
# 600k iterations, Fernet). Current code must read them and upgrade them
# to v2 on `run`.
LEGACY_APP = "legacy"
LEGACY_SECRETS = {"A": "legacy-v1"}
LEGACY_TEXT = "A=legacy-v1\n"
LEGACY_PAYLOAD = (
    "kleys-enc:v1:klC87m5aWs4lTV2qzXU8kQ==:"
    "gAAAAABrGx2jTkWsdCOBaxPCTmKTUJUMPUGXOSDbe9d0iAi5F-28zHYYV2Z6LB"
    "kqgw1ZKCbAavKn6aA75BD5pRVovSV7UhbgRA=="
)

# Written by kleys v0.1.0, which wrote the Fernet token with no marker:
#   git show v0.1.0:src/kleys/crypto.py
#   encrypt("A=legacy-unmarked", "tear-password")
OLD_APP = "old"
OLD_SECRETS = {"A": "legacy-unmarked"}
OLD_TEXT = "A=legacy-unmarked"
OLD_PAYLOAD = (
    "NaiLueZMzA2A6VPLQTm0mg==:"
    "gAAAAABrG5Gu8dex42xDirMqv2G26x307Run3OXkJ0hIFHn71wUG1ugdSOkpcae1mC"
    "reW9JghGTcqbunu-k0vVjHsahP9GmMQReafUJCTH1hfbIxbDSugCU="
)
LEGACY_KEYS = (LEGACY_APP, OLD_APP)

# The child prints its own markers so the test can tell the child's view
# from kleys's own progress messages on stdout.
RUN_SCRIPT = (
    'printf "@BEGIN@\\n"; cat "$SECRETS_FILE"; '
    'printf "@MODE@ %s\\n" "$(stat -c %a "$SECRETS_FILE")"'
)

KEYS = ("demo", "alt")
MAPPINGS = ({"A": "1"}, {"A": "1", "B": "2"})
MULTILINE = ({"A": "1", "B": "2"}, {"A": "1", "B": "2", "C": "3"})

# A file the user already had before kleys ran.
DOTENV = "DECOY=from-repo\n"


def export_script(mapping: dict[str, str]) -> str:
    """A child that prints the mapping it was given through the env."""
    parts = ['printf "@BEGIN@\\n"']
    for name in mapping:
        parts.append(f'printf "%s=%s\\n" {name} "${{{name}-}}"')
    parts.append('printf "SECRETS_FILE=%s\\n" "${SECRETS_FILE-UNSET}"')
    parts.append('printf "KLEYS_PASSWORD=%s\\n" "${KLEYS_PASSWORD-UNSET}"')
    return "; ".join(parts)


RUN_EXIT_SCRIPT = (
    'printf "@BEGIN@\\n"; cat "$SECRETS_FILE"; '
    'printf "@MODE@ %s\\n" "$(stat -c %a "$SECRETS_FILE")"; exit 42'
)

FD_SCRIPT = (
    'printf "@BEGIN@\\n"; cat @SECRETS@; '
    'printf "@FD@%s\\n" "${SECRETS_FILE-UNSET}"'
)


class ModelError(Exception):
    """A named tear assertion."""

    def __init__(
        self,
        name: str,
        message: str,
        expected: Any = None,
        observed: Any = None,
    ) -> None:
        super().__init__(message)
        self.name = name
        self.message = message
        self.expected = expected
        self.observed = observed

    def wire(self) -> dict[str, Any]:
        failure: dict[str, Any] = {
            "name": self.name,
            "message": self.message,
        }
        if self.expected is not None:
            failure["expected"] = self.expected
        if self.observed is not None:
            failure["observed"] = self.observed
        return {
            "kind": "assert",
            "message": self.message,
            "failure": failure,
        }


def _names(variable: str) -> set[str]:
    return {
        name.strip()
        for name in os.environ.get(variable, "").split(",")
        if name.strip()
    }


def canonical(mapping: dict[str, str]) -> str:
    """The KEY=VALUE text kleys stores from pasted input.

    `kleys store` joins the pasted lines, so the text has no final
    newline; a payload written by an older version may have one.
    """
    return "\n".join(f"{k}={v}" for k, v in mapping.items())


class Stored(NamedTuple):
    """What a key must answer to lookup, and what a child must see."""

    mapping: dict[str, str]
    text: str
    plain: bool = False


class Host:
    """One kleys host; its state belongs to the trial tear opened."""

    def __init__(self) -> None:
        self.dir: Path | None = None
        self.open_count = 0
        self.action_count = 0
        self.expected: dict[str, Stored | None] = {}
        self.pending: list[
            tuple[dict[str, Any], dict[str, Any], dict[str, Any]]
        ] = []

    # -- protocol --------------------------------------------------

    def handle(self, request: dict[str, Any]) -> dict[str, Any]:
        request_id = request.get("id")
        op = request.get("op")
        now = request.get("nowNs")
        try:
            if request.get("v") != VERSION:
                raise ValueError(f"unsupported protocol version in {request}")
            if op == "describe":
                return self._reply(request_id, result=self._describe())
            if op == "open":
                self._open(request)
                return self._reply(request_id, now=now, timers={})
            if op == "close":
                self._reset()
                return self._reply(request_id, timers={})
            if op == "choices":
                return self._reply(
                    request_id,
                    result={"choices": self._choices()},
                    now=now,
                    timers=self._timers(),
                )
            if op == "act":
                result = self._act(request)
                return self._reply(
                    request_id,
                    result=result,
                    now=now,
                    timers=self._timers(),
                )
            if op == "reply":
                self._reply_hooks()
                return self._reply(request_id, now=now, timers=self._timers())
            if op == "check":
                return self._reply(request_id, now=now, timers=self._timers())
            if op == "turn":
                # No node here has pending work or timers of its own.
                return self._reply(request_id, now=now, timers=self._timers())
            if op == "settle":
                return self._reply(
                    request_id,
                    result=None,
                    now=now,
                    timers=self._timers(),
                )
            raise ValueError(f"unsupported op {op!r}")
        except ModelError as exc:
            return self._reply(request_id, error=exc.wire(), timers={})
        except Exception as exc:  # noqa: BLE001 - reported as a defect
            return self._reply(
                request_id,
                error={
                    "kind": "defect",
                    "message": str(exc),
                    "stack": traceback.format_exc(),
                },
                timers={},
            )

    def _reply(
        self,
        request_id: Any,
        *,
        result: Any = None,
        error: dict[str, Any] | None = None,
        now: str | None = None,
        timers: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        reply: dict[str, Any] = {
            "v": VERSION,
            "id": request_id,
            "ok": error is None,
        }
        if error is None and result is not None:
            reply["result"] = result
        if error is not None:
            reply["error"] = error
        reply["idle"] = True
        reply["out"] = []
        reply["nextTimerNs"] = None
        reply["timers"] = timers or {}
        reply["events"] = []
        reply["done"] = []
        reply["decisions"] = {
            "platform": {"decisions": [], "forced": 0},
            "runtime": {"decisions": [], "forced": 0},
        }
        reply["nodes"] = []
        if now is not None:
            reply["nowNs"] = now
        return reply

    def _describe(self) -> dict[str, Any]:
        return {
            "tests": [
                {
                    "id": TEST_ID,
                    "description": "kleys CLI: store, lookup, clear, run",
                    "maxSteps": 12,
                    "hosts": [NODE],
                }
            ]
        }

    def _timers(self) -> dict[str, Any]:
        return {NODE: None} if self.dir is not None else {}

    # -- trial lifecycle -------------------------------------------

    def _open(self, request: dict[str, Any]) -> None:
        if request.get("test") != TEST_ID:
            raise ValueError(f"unknown test {request.get('test')!r}")
        self._reset()
        self.open_count += 1
        base = request.get("dataDir") or tempfile.mkdtemp(prefix="kleys-")
        self.dir = Path(base) / f"trial-{self.open_count}"
        self.dir.mkdir(parents=True)
        entries = self._legacy_entries()
        self.expected = {
            app: Stored(dict(secrets), text)
            for app, _payload, secrets, text in entries
        }
        self._seed_legacy(entries)
        self._boot_check(entries)

    def _reset(self) -> None:
        self.dir = None
        self.expected = {}
        self.pending = []
        self.action_count = 0

    def _legacy_entries(
        self,
    ) -> list[tuple[str, str, dict[str, str], str]]:
        entries = [(LEGACY_APP, LEGACY_PAYLOAD, LEGACY_SECRETS, LEGACY_TEXT)]
        if "legacy_unmarked" not in _names("TEAR_MODEL_SKIP"):
            entries.append((OLD_APP, OLD_PAYLOAD, OLD_SECRETS, OLD_TEXT))
        return entries

    def _seed_legacy(
        self, entries: list[tuple[str, str, dict[str, str], str]]
    ) -> None:
        seed = self._dir("seed")
        code = (
            "import json, sys, keyring\n"
            "for app, payload in json.loads(sys.argv[1]).items():\n"
            "    keyring.set_password('kleys:' + app, 'secrets', payload)\n"
        )
        payloads = {app: payload for app, payload, _s, _t in entries}
        done = self._run(
            [sys.executable, "-c", code, json.dumps(payloads)],
            seed,
        )
        if done.returncode != 0:
            raise RuntimeError(f"seeding the keyring failed: {done.stderr}")

    def _boot_check(
        self, entries: list[tuple[str, str, dict[str, str], str]]
    ) -> None:
        for app, _payload, secrets, _text in entries:
            name = (
                "legacy-v1-readable"
                if app == LEGACY_APP
                else "legacy-v1-unmarked-readable"
            )
            reply = self._lookup(app)
            observed = reply.get("json", {}).get("secrets")
            if reply["exit"] != 0 or observed != secrets:
                raise ModelError(
                    name,
                    "a keyring entry written by an older kleys release no"
                    " longer decrypts; upgrading kleys loses it",
                    expected=secrets,
                    observed=observed,
                )

    # -- actions ---------------------------------------------------

    def _choices(self) -> list[dict[str, Any]]:
        skip = _names("TEAR_MODEL_SKIP")
        only = _names("TEAR_MODEL_ONLY")
        choices: list[dict[str, Any]] = []
        for key in KEYS:
            for mapping in MAPPINGS:
                action = {"op": "store", "key": key, "secret": mapping}
                choices.append({"weight": 2, "action": action})
            for mapping in MULTILINE:
                action = {"op": "store_over", "key": key, "secret": mapping}
                choices.append({"weight": 2, "action": action})
                action = {
                    "op": "store_stdin_over",
                    "key": key,
                    "secret": mapping,
                }
                choices.append({"weight": 2, "action": action})
            for mapping in MULTILINE:
                action = {"op": "store_file", "key": key, "secret": mapping}
                choices.append({"weight": 2, "action": action})
                action = {
                    "op": "store_file_force",
                    "key": key,
                    "secret": mapping,
                }
                choices.append({"weight": 2, "action": action})
            for mapping in MAPPINGS:
                action = {"op": "store_plain", "key": key, "secret": mapping}
                choices.append({"weight": 2, "action": action})
                action = {"op": "store_nopw", "key": key, "secret": mapping}
                choices.append({"weight": 2, "action": action})
        for key in (*KEYS, *LEGACY_KEYS):
            choices.append(
                {"weight": 2, "action": {"op": "lookup", "key": key}}
            )
            choices.append(
                {"weight": 1, "action": {"op": "run_file", "key": key}}
            )
            choices.append(
                {"weight": 1, "action": {"op": "run_in_repo", "key": key}}
            )
            choices.append(
                {
                    "weight": 1,
                    "action": {"op": "run_in_repo_force", "key": key},
                }
            )
            choices.append(
                {"weight": 1, "action": {"op": "run_export", "key": key}}
            )
            choices.append(
                {"weight": 1, "action": {"op": "run_fd", "key": key}}
            )
            choices.append(
                {"weight": 1, "action": {"op": "run_exit", "key": key}}
            )
            choices.append(
                {"weight": 1, "action": {"op": "run_force_dir", "key": key}}
            )
            choices.append(
                {"weight": 1, "action": {"op": "run_signal", "key": key}}
            )
            choices.append(
                {"weight": 1, "action": {"op": "lookup_nopw", "key": key}}
            )
            choices.append(
                {"weight": 1, "action": {"op": "lookup_wrongpw", "key": key}}
            )
            choices.append(
                {"weight": 1, "action": {"op": "run_symlink", "key": key}}
            )
            choices.append(
                {"weight": 1, "action": {"op": "run_baddir", "key": key}}
            )
        for key in KEYS:
            choices.append({"action": {"op": "clear", "key": key}})
            choices.append({"action": {"op": "clear_noforce", "key": key}})
        filtered = [
            choice
            for choice in choices
            if choice["action"]["op"] not in skip
            and (not only or choice["action"]["op"] in only)
        ]
        if not filtered:
            raise ValueError("TEAR_MODEL_ONLY/TEAR_MODEL_SKIP left no choices")
        return filtered

    def _act(self, request: dict[str, Any]) -> dict[str, Any]:
        action = request.get("action") or {}
        op = action.get("op")
        key = action["key"]
        context: dict[str, Any] = {}
        self.action_count += 1
        if op == "store":
            reply = self._store(key, action["secret"], self._dir("store"))
        elif op == "store_over":
            reply = self._store(key, action["secret"], self.store_over_cwd())
            context["dotenv"] = str(self.store_over_cwd() / ".env")
        elif op == "store_stdin_over":
            reply = self._store(
                key,
                action["secret"],
                self.store_over_cwd(),
                extra=("--stdin",),
            )
            context["dotenv"] = str(self.store_over_cwd() / ".env")
        elif op == "lookup":
            reply = self._lookup(key)
        elif op == "clear":
            done = self._kleys(
                ["clear", "--key", key, "--force"], self._dir("clear")
            )
            reply = self._result(done)
        elif op == "run_file":
            cwd = self._dir("run")
            done = self._kleys(
                ["run", "--key", key, "--", "sh", "-c", RUN_SCRIPT],
                cwd,
            )
            reply = self._result(done)
            context["dotenv"] = str(cwd / ".env")
        elif op == "run_exit":
            cwd = self._dir("run-exit")
            done = self._kleys(
                ["run", "--key", key, "--", "sh", "-c", RUN_EXIT_SCRIPT],
                cwd,
            )
            reply = self._result(done)
            context["dotenv"] = str(cwd / ".env")
        elif op == "run_signal":
            reply, cwd = self._run_signal(key)
            context["dotenv"] = str(cwd / ".env")
        elif op == "run_force_dir":
            cwd = self._dir("run-force-dir")
            target = cwd / "secrets-dir"
            target.mkdir()
            done = self._kleys(
                [
                    "run",
                    "--force",
                    "--key",
                    key,
                    "--secrets-file",
                    str(target),
                    "--",
                    "sh",
                    "-c",
                    "exit 0",
                ],
                cwd,
            )
            reply = self._result(done)
        elif op == "clear_noforce":
            done = self._kleys(
                ["clear", "--key", key], self._dir("clear-noforce")
            )
            reply = self._result(done)
        elif op == "store_nopw":
            cwd = self._dir("store-nopw")
            done = self._kleys(
                ["store", "--key", key],
                cwd,
                canonical(action["secret"]) + "\n",
                drop=("KLEYS_PASSWORD",),
            )
            reply = self._result(done)
        elif op == "store_file":
            reply, creds = self._store_file(key, action["secret"])
            context["stored_text"] = canonical(action["secret"]) + "\n"
            context["creds"] = str(creds)
        elif op == "store_file_force":
            reply, creds = self._store_file(key, action["secret"], force=True)
            context["stored_text"] = canonical(action["secret"]) + "\n"
            context["creds"] = str(creds)
        elif op == "run_in_repo":
            reply, repo = self._run_in_repo(key)
            context["dotenv"] = str(repo)
        elif op == "run_in_repo_force":
            reply, repo = self._run_in_repo(key, force=True)
            context["dotenv"] = str(repo)
        elif op == "run_export":
            mapping = self.expected.get(key)
            script = export_script(mapping.mapping if mapping else {"A": ""})
            done = self._kleys(
                ["run", "--export", "--key", key, "--", "sh", "-c", script],
                self._dir("run-export"),
            )
            reply = self._result(done)
        elif op == "run_fd":
            done = self._kleys(
                ["run", "--key", key, "--", "sh", "-c", FD_SCRIPT],
                self._dir("run-fd"),
            )
            reply = self._result(done)
        elif op == "store_plain":
            reply = self._store_plain(key, action["secret"])
        elif op == "lookup_nopw":
            done = self._kleys(
                ["lookup", "--key", key, "--json"],
                self._dir("lookup-nopw"),
                drop=("KLEYS_PASSWORD",),
            )
            reply = self._result(done)
            try:
                reply["json"] = json.loads(done.stdout)
            except ValueError:
                reply["json"] = None
        elif op == "lookup_wrongpw":
            done = self._kleys(
                ["lookup", "--key", key, "--json"],
                self._dir("lookup-wrongpw"),
                set_env={"KLEYS_PASSWORD": WRONG_PASSWORD},
            )
            reply = self._result(done)
            try:
                reply["json"] = json.loads(done.stdout)
            except ValueError:
                reply["json"] = None
        elif op == "run_symlink":
            reply, link = self._run_symlink(key)
            context["link"] = str(link)
        elif op == "run_baddir":
            done = self._kleys(
                [
                    "run",
                    "--key",
                    key,
                    "--secrets-file",
                    "missing/creds.env",
                    "--",
                    "sh",
                    "-c",
                    "exit 0",
                ],
                self._dir("run-baddir"),
            )
            reply = self._result(done)
        else:
            raise ValueError(f"unknown action {op!r}")
        self.pending.append((action, reply, context))
        return reply

    def store_over_cwd(self) -> Path:
        """A directory that already has a .env, like a real project."""
        assert self.dir is not None
        cwd = self.dir / "store-over"
        cwd.mkdir(exist_ok=True)
        dotenv = cwd / ".env"
        if not dotenv.exists():
            dotenv.write_text(DOTENV, encoding="utf-8")
        return cwd

    def _store(
        self,
        key: str,
        mapping: dict[str, str],
        cwd: Path,
        extra: tuple[str, ...] = (),
    ) -> dict[str, Any]:
        pasted = canonical(mapping) + "\n"
        done = self._kleys(["store", *extra, "--key", key], cwd, pasted)
        return self._result(done)

    def _store_file(
        self, key: str, mapping: dict[str, str], force: bool = False
    ) -> tuple[dict[str, Any], Path]:
        cwd = self._dir("store-file")
        creds = cwd / "creds.env"
        creds.write_text(canonical(mapping) + "\n", encoding="utf-8")
        args = ["store", "--key", key, "-f", "creds.env"]
        if force:
            args.insert(1, "--force")
        done = self._kleys(args, cwd)
        return self._result(done), creds

    def _run_in_repo(
        self, key: str, force: bool = False
    ) -> tuple[dict[str, Any], Path]:
        cwd = self._dir("run-repo")
        dotenv = cwd / ".env"
        dotenv.write_text(DOTENV, encoding="utf-8")
        args = ["run"]
        if force:
            args.append("--force")
        args += ["--key", key, "--", "sh", "-c", RUN_SCRIPT]
        done = self._kleys(args, cwd)
        return self._result(done), dotenv

    def _run_signal(self, key: str) -> tuple[dict[str, Any], Path]:
        cwd = self._dir("run-signal")
        argv = [
            sys.executable,
            "-c",
            "import sys; from kleys.cli import main; main()",
            "run",
            "--key",
            key,
            "--",
            "sh",
            "-c",
            "sleep 1",
        ]
        proc = subprocess.Popen(
            argv,
            cwd=str(cwd),
            env=self._env(),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        dotenv = cwd / ".env"
        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline and not dotenv.exists():
            if proc.poll() is not None:
                break
            time.sleep(0.01)
        seen = dotenv.exists()
        if proc.poll() is None:
            proc.terminate()
        try:
            out, err = proc.communicate(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            out, err = proc.communicate()
        base = str(self.dir) if self.dir is not None else ""
        return (
            {
                "exit": proc.returncode,
                "stdout": out[-4000:].replace(base, "<trial>"),
                "stderr": err[-2000:].replace(base, "<trial>"),
                "file_seen": seen,
            },
            cwd,
        )

    def _check_dotenv(self, context: dict[str, Any], name: str) -> None:
        path = Path(context["dotenv"])
        observed = path.read_text(encoding="utf-8") if path.exists() else None
        if observed != DOTENV:
            raise ModelError(
                name,
                "the .env that already existed was changed or removed",
                expected=DOTENV,
                observed=observed,
            )

    def _check_absent(self, path: str, name: str) -> None:
        if Path(path).exists():
            raise ModelError(
                name,
                "the file kleys owns was not removed",
                observed="still exists",
            )

    def _payload_version(self, key: str) -> str | None:
        assert self.dir is not None
        path = self.dir / "xdg" / "python_keyring" / "keyring_pass.cfg"
        if not path.exists():
            return None
        config = configparser.ConfigParser(interpolation=None)
        config.read(path, encoding="utf-8")
        raw = config.get("kleys_3A" + key, "secrets", fallback=None)
        if raw is None:
            return None
        payload = base64.decodebytes(raw.strip().encode("ascii"))
        text = payload.decode("utf-8", "replace")
        if text.startswith("kleys-enc:v2:"):
            return "v2"
        if text.startswith("kleys-enc:v1:"):
            return "v1"
        if text.startswith("kleys-enc:"):
            return "unknown"
        return "plaintext"

    def _run_symlink(self, key: str) -> tuple[dict[str, Any], Path]:
        cwd = self._dir("run-symlink")
        link = cwd / "link.env"
        link.symlink_to("target.env")
        done = self._kleys(
            [
                "run",
                "--key",
                key,
                "--secrets-file",
                "link.env",
                "--",
                "sh",
                "-c",
                "exit 0",
            ],
            cwd,
        )
        return self._result(done), link

    def _store_plain(self, key: str, mapping: dict[str, str]) -> dict[str, Any]:
        cwd = self._dir("store-plain")
        pasted = canonical(mapping) + "\n"
        done = self._kleys(
            ["store", "--unencrypted", "--key", key], cwd, pasted
        )
        return self._result(done)

    def _lookup(self, key: str) -> dict[str, Any]:
        done = self._kleys(
            ["lookup", "--key", key, "--json"], self._dir("lookup")
        )
        reply = self._result(done)
        try:
            reply["json"] = json.loads(done.stdout)
        except ValueError:
            reply["json"] = None
        return reply

    def _reply_hooks(self) -> None:
        pending, self.pending = self.pending, []
        for action, reply, context in pending:
            self._check(action, reply, context)

    def _check(
        self,
        action: dict[str, Any],
        reply: dict[str, Any],
        context: dict[str, Any],
    ) -> None:
        op = action["op"]
        key = action["key"]
        if op == "store":
            self._assert_exit(reply, 0, "store-succeeds")
            self.expected[key] = Stored(
                dict(action["secret"]), canonical(action["secret"])
            )
        elif op == "store_over":
            self._check_store_over(reply, context)
        elif op == "store_stdin_over":
            self._assert_exit(reply, 0, "store-stdin-succeeds")
            self.expected[key] = Stored(
                dict(action["secret"]), canonical(action["secret"])
            )
            self._check_dotenv(context, "store-stdin-preserves-dotenv")
        elif op == "lookup":
            self._check_lookup(key, reply)
        elif op == "clear":
            self._check_clear(key, reply)
        elif op == "run_file":
            self._check_run(key, reply, "run-file", context, "run-file-deletes")
        elif op == "run_exit":
            self._check_run_exit(key, reply, context)
        elif op == "run_force_dir":
            self._check_run_force_dir(key, reply)
        elif op == "run_signal":
            self._check_run_signal(key, reply, context)
        elif op == "clear_noforce":
            self._check_clear_noforce(key, reply)
        elif op == "store_nopw":
            self._check_store_nopw(key, reply)
        elif op == "run_in_repo":
            self._check_run_needs_force(key, reply, context)
        elif op == "run_in_repo_force":
            self._check_run(key, reply, "run-in-repo", context)
            if self.expected.get(key) is not None:
                self._check_absent(
                    context["dotenv"], "run-in-repo-force-deletes"
                )
        elif op == "store_file":
            self._check_store_file(reply, context)
        elif op == "store_file_force":
            self._assert_exit(reply, 0, "store-file-succeeds")
            self.expected[key] = Stored(
                dict(action["secret"]), context["stored_text"]
            )
            self._check_absent(context["creds"], "store-file-deleted")
        elif op == "store_plain":
            self._assert_exit(reply, 0, "store-plain-succeeds")
            self.expected[key] = Stored(
                dict(action["secret"]),
                canonical(action["secret"]),
                plain=True,
            )
            version = self._payload_version(key)
            if version != "plaintext":
                raise ModelError(
                    "store-plain-payload",
                    "an entry stored with --unencrypted is not plaintext",
                    expected="plaintext",
                    observed=version,
                )
        elif op == "run_export":
            self._check_export(key, reply)
        elif op == "run_fd":
            self._check_fd(key, reply)
        elif op == "lookup_nopw":
            self._check_lookup_nopw(key, reply)
        elif op == "lookup_wrongpw":
            self._check_lookup_wrongpw(key, reply)
        elif op == "run_symlink":
            self._check_symlink(key, reply, context)
        elif op == "run_baddir":
            self._check_baddir(key, reply)

    def _check_export(self, key: str, reply: dict[str, Any]) -> None:
        stored = self.expected.get(key)
        if stored is None:
            self._assert_exit(reply, 1, "run-export-missing-exits")
            return
        self._assert_exit(reply, 0, "run-export-exits")
        try:
            values = split_export_output(reply["stdout"])
        except ValueError as exc:
            raise ModelError(
                "run-export-env", f"the child did not run: {exc}"
            ) from exc
        observed = {name: values.get(name) for name in stored.mapping}
        if observed != stored.mapping:
            raise ModelError(
                "run-export-env",
                f"the child of 'run --export --key {key}' saw the wrong"
                " environment",
                expected=stored.mapping,
                observed=observed,
            )
        if values.get("SECRETS_FILE") != "UNSET":
            raise ModelError(
                "run-export-no-secrets-file",
                "run --export set SECRETS_FILE even though it wrote no file",
                expected="UNSET",
                observed=values.get("SECRETS_FILE"),
            )
        if values.get("KLEYS_PASSWORD") != "UNSET":
            raise ModelError(
                "run-export-no-password",
                "KLEYS_PASSWORD leaked into the child environment",
                expected="UNSET",
                observed=values.get("KLEYS_PASSWORD"),
            )

    def _check_fd(self, key: str, reply: dict[str, Any]) -> None:
        stored = self.expected.get(key)
        if stored is None:
            self._assert_exit(reply, 1, "run-fd-missing-exits")
            return
        self._assert_exit(reply, 0, "run-fd-exits")
        try:
            content, fd_path = split_fd_output(reply["stdout"])
        except ValueError as exc:
            raise ModelError(
                "run-fd-contents", f"the child did not run: {exc}"
            ) from exc
        if content != stored.text:
            raise ModelError(
                "run-fd-contents",
                f"the child of 'run --key {key}' read the wrong bytes from"
                " @SECRETS@",
                expected=stored.text,
                observed=content,
            )
        if not fd_path.startswith("/dev/fd/"):
            raise ModelError(
                "run-fd-secrets-file",
                "SECRETS_FILE does not name the file descriptor",
                expected="/dev/fd/<n>",
                observed=fd_path,
            )

    def _check_lookup_wrongpw(self, key: str, reply: dict[str, Any]) -> None:
        stored = self.expected.get(key)
        payload = reply.get("json") or {}
        kind = payload.get("error", {}).get("kind")
        if stored is None:
            self._assert_exit(reply, 1, "lookup-wrong-password")
            if kind != "NO_SECRETS":
                raise ModelError(
                    "lookup-wrong-password",
                    f"lookup of '{key}' should report NO_SECRETS",
                    expected="NO_SECRETS",
                    observed=kind,
                )
            return
        if stored.plain:
            self._assert_exit(reply, 0, "lookup-wrong-password")
            observed = payload.get("secrets")
            if observed != stored.mapping:
                raise ModelError(
                    "lookup-wrong-password",
                    "a plaintext entry needs no password but did not"
                    " return its secrets",
                    expected=stored.mapping,
                    observed=observed,
                )
            return
        self._assert_exit(reply, 1, "lookup-wrong-password")
        if kind != "DECRYPT_FAILED":
            raise ModelError(
                "lookup-wrong-password",
                "a wrong password did not report DECRYPT_FAILED",
                expected="DECRYPT_FAILED",
                observed=kind,
            )
        if payload.get("secrets") is not None:
            raise ModelError(
                "lookup-wrong-password",
                "a wrong password returned secrets",
                observed=payload.get("secrets"),
            )

    def _check_baddir(self, key: str, reply: dict[str, Any]) -> None:
        if self.expected.get(key) is None:
            self._assert_exit(reply, 1, "run-missing-exits")
            return
        self._assert_exit(reply, 1, "run-missing-directory")
        if "could not write" not in reply["stderr"]:
            raise ModelError(
                "run-missing-directory",
                "the error does not say the file could not be written",
                expected="could not write",
                observed=reply["stderr"][-200:],
            )

    def _check_symlink(
        self,
        key: str,
        reply: dict[str, Any],
        context: dict[str, Any],
    ) -> None:
        if self.expected.get(key) is None:
            self._assert_exit(reply, 1, "run-missing-exits")
            return
        self._assert_exit(reply, 1, "run-refuses-symlink")
        if "symlink" not in (reply["stderr"] + reply["stdout"]):
            raise ModelError(
                "run-refuses-symlink",
                "the error does not name the symlink",
                expected="symlink",
                observed=reply["stderr"][-200:],
            )
        target = Path(context["link"]).with_name("target.env")
        if target.exists():
            raise ModelError(
                "run-refuses-symlink",
                "kleys wrote the secrets through the symlink",
                observed=str(target),
            )

    def _check_lookup_nopw(self, key: str, reply: dict[str, Any]) -> None:
        stored = self.expected.get(key)
        payload = reply.get("json") or {}
        kind = payload.get("error", {}).get("kind")
        if stored is None:
            self._assert_exit(reply, 1, "lookup-nopw-missing")
            if kind != "NO_SECRETS":
                raise ModelError(
                    "lookup-nopw-missing",
                    f"lookup of '{key}' should report NO_SECRETS",
                    expected="NO_SECRETS",
                    observed=kind,
                )
            return
        if stored.plain:
            self._assert_exit(reply, 0, "lookup-nopw-plain")
            observed = payload.get("secrets")
            if observed != stored.mapping:
                raise ModelError(
                    "lookup-nopw-plain",
                    "a plaintext entry was not readable without a password",
                    expected=stored.mapping,
                    observed=observed,
                )
            return
        self._assert_exit(reply, 1, "lookup-nopw-encrypted")
        if kind != "NO_PASSWORD":
            raise ModelError(
                "lookup-nopw-encrypted",
                "an encrypted entry did not ask for a password",
                expected="NO_PASSWORD",
                observed=kind,
            )

    def _check_lookup(self, key: str, reply: dict[str, Any]) -> None:
        stored = self.expected.get(key)
        if stored is None:
            self._assert_exit(reply, 1, "lookup-missing")
            kind = (reply.get("json") or {}).get("error", {}).get("kind")
            if kind != "NO_SECRETS":
                raise ModelError(
                    "lookup-missing",
                    f"lookup of '{key}' should report NO_SECRETS",
                    expected="NO_SECRETS",
                    observed=kind,
                )
            return
        self._assert_exit(reply, 0, "lookup-roundtrip")
        observed = (reply.get("json") or {}).get("secrets")
        if observed != stored.mapping:
            raise ModelError(
                "lookup-roundtrip",
                f"lookup of '{key}' did not return everything that was stored",
                expected=stored.mapping,
                observed=observed,
            )

    def _check_clear(self, key: str, reply: dict[str, Any]) -> None:
        if self.expected.get(key) is None:
            self._assert_exit(reply, 1, "clear-missing")
            return
        self._assert_exit(reply, 0, "clear-existing")
        self.expected[key] = None

    def _check_store_over(
        self, reply: dict[str, Any], context: dict[str, Any]
    ) -> None:
        self._assert_exit(reply, 1, "store-over-refuses")
        self._assert_names_flag(reply, "--stdin", "store-over-refuses")
        self._check_dotenv(context, "store-over-preserves-dotenv")

    def _check_store_file(
        self, reply: dict[str, Any], context: dict[str, Any]
    ) -> None:
        self._assert_exit(reply, 1, "store-file-needs-force")
        self._assert_names_flag(reply, "--force", "store-file-needs-force")
        if not Path(context["creds"]).exists():
            raise ModelError(
                "store-file-preserves-file",
                "a refused import removed the file",
            )

    def _check_run_needs_force(
        self,
        key: str,
        reply: dict[str, Any],
        context: dict[str, Any],
    ) -> None:
        if self.expected.get(key) is None:
            self._assert_exit(reply, 1, "run-missing-exits")
            return
        self._assert_exit(reply, 1, "run-in-repo-needs-force")
        self._assert_names_flag(reply, "--force", "run-in-repo-needs-force")
        self._check_dotenv(context, "run-in-repo-preserves-dotenv")

    def _assert_names_flag(
        self, reply: dict[str, Any], flag: str, name: str
    ) -> None:
        text = reply["stdout"] + reply["stderr"]
        if flag not in text:
            raise ModelError(
                name,
                f"the refusal does not name {flag}",
                expected=flag,
                observed=text[-200:],
            )

    def _check_run_exit(
        self, key: str, reply: dict[str, Any], context: dict[str, Any]
    ) -> None:
        if self.expected.get(key) is None:
            self._assert_exit(reply, 1, "run-missing-exits")
            return
        self._assert_exit(reply, 42, "run-exit-code")
        self._check_absent(context["dotenv"], "run-exit-deletes")

    def _check_run_force_dir(self, key: str, reply: dict[str, Any]) -> None:
        if self.expected.get(key) is None:
            self._assert_exit(reply, 1, "run-missing-exits")
            return
        self._assert_exit(reply, 1, "run-directory-error")
        if "could not write" not in reply["stderr"]:
            raise ModelError(
                "run-directory-error",
                "the error does not say the file could not be written",
                expected="could not write",
                observed=reply["stderr"][-200:],
            )

    def _check_run_signal(
        self, key: str, reply: dict[str, Any], context: dict[str, Any]
    ) -> None:
        if self.expected.get(key) is None:
            self._assert_exit(reply, 1, "run-missing-exits")
            return
        if not reply["file_seen"]:
            raise ModelError(
                "run-signal-deletes",
                "the secrets file was never created",
                observed=reply["stderr"][-200:],
            )
        self._assert_exit(reply, 143, "run-signal-exit")
        self._check_absent(context["dotenv"], "run-signal-deletes")

    def _check_clear_noforce(self, key: str, reply: dict[str, Any]) -> None:
        self._assert_exit(reply, 1, "clear-needs-force")
        self._assert_names_flag(reply, "--force", "clear-needs-force")
        stored = self.expected.get(key)
        if stored is None:
            return
        after = self._lookup(key)
        self._assert_exit(after, 0, "clear-noforce-keeps-entry")
        observed = (after.get("json") or {}).get("secrets")
        if observed != stored.mapping:
            raise ModelError(
                "clear-noforce-keeps-entry",
                "a refused clear removed or changed the entry",
                expected=stored.mapping,
                observed=observed,
            )

    def _check_store_nopw(self, key: str, reply: dict[str, Any]) -> None:
        self._assert_exit(reply, 1, "store-no-password-exits")
        text = (reply["stdout"] + reply["stderr"]).lower()
        if "password" not in text:
            raise ModelError(
                "store-no-password-exits",
                "the error does not mention the missing password",
                expected="password",
                observed=text[-200:],
            )
        stored = self.expected.get(key)
        if stored is None:
            return
        after = self._lookup(key)
        self._assert_exit(after, 0, "store-no-password-keeps-entry")
        observed = (after.get("json") or {}).get("secrets")
        if observed != stored.mapping:
            raise ModelError(
                "store-no-password-keeps-entry",
                "a failed store changed the entry",
                expected=stored.mapping,
                observed=observed,
            )

    def _check_run(
        self,
        key: str,
        reply: dict[str, Any],
        prefix: str,
        context: dict[str, Any] | None = None,
        deletes: str | None = None,
    ) -> None:
        stored = self.expected.get(key)
        if stored is None:
            self._assert_exit(reply, 1, f"{prefix}-missing-exits")
            return
        self._assert_exit(reply, 0, f"{prefix}-exits")
        try:
            content, mode = split_run_output(reply["stdout"])
        except ValueError as exc:
            raise ModelError(
                f"{prefix}-contents", f"the child did not run: {exc}"
            ) from exc
        if content != stored.text:
            raise ModelError(
                f"{prefix}-contents",
                f"the child of 'run --key {key}' saw the wrong secrets",
                expected=stored.text,
                observed=content,
            )
        if mode != "600":
            raise ModelError(
                f"{prefix}-0600",
                f"the secrets file of 'run --key {key}' is not mode 0600",
                expected="600",
                observed=mode,
            )
        if deletes is not None:
            assert context is not None
            self._check_absent(context["dotenv"], deletes)
        if key in LEGACY_KEYS:
            version = self._payload_version(key)
            if version != "v2":
                raise ModelError(
                    "legacy-migrated-on-run",
                    "a v1 entry used by 'run' was not upgraded to v2",
                    expected="v2",
                    observed=version,
                )

    # -- plumbing --------------------------------------------------

    def _assert_exit(
        self, reply: dict[str, Any], expected: int, name: str
    ) -> None:
        if reply["exit"] != expected:
            detail = " ".join(
                (reply["stderr"].strip() or reply["stdout"].strip()).split()
            )
            if len(detail) > 160:
                detail = detail[:157] + "..."
            raise ModelError(
                name,
                f"expected exit {expected}, observed {reply['exit']}: {detail}",
                expected=expected,
                observed=reply["exit"],
            )

    def _dir(self, name: str) -> Path:
        assert self.dir is not None
        path = self.dir / f"{name}-{self.action_count}"
        path.mkdir(parents=True, exist_ok=True)
        return path

    def _kleys(
        self,
        args: list[str],
        cwd: Path,
        stdin_text: str = "",
        drop: tuple[str, ...] = (),
        set_env: dict[str, str] | None = None,
    ) -> subprocess.CompletedProcess[str]:
        return self._run(
            [
                sys.executable,
                "-c",
                "import sys; from kleys.cli import main; main()",
                *args,
            ],
            cwd,
            stdin_text,
            drop,
            set_env,
        )

    def _run(
        self,
        argv: list[str],
        cwd: Path,
        stdin_text: str = "",
        drop: tuple[str, ...] = (),
        set_env: dict[str, str] | None = None,
    ) -> subprocess.CompletedProcess[str]:
        env = self._env()
        for name in drop:
            env.pop(name, None)
        env.update(set_env or {})
        return subprocess.run(
            argv,
            cwd=str(cwd),
            env=env,
            input=stdin_text,
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )

    def _env(self) -> dict[str, str]:
        assert self.dir is not None
        env = dict(os.environ)
        for name in (
            "KLEYS_PASSWORD",
            "KLEYS_SCRYPT_N",
            "KEYRING_PROPERTY_APPID",
            "PYTHON_KEYRING_BACKEND",
            "TEAR_CHANNEL_FDS",
            "TEAR_CHANNEL_ADDR",
            "TEAR_SOCKET",
            "XDG_DATA_HOME",
        ):
            env.pop(name, None)
        env["PYTHONPATH"] = str(SRC)
        env["PYTHON_KEYRING_BACKEND"] = "keyrings.alt.file.PlaintextKeyring"
        env["XDG_DATA_HOME"] = str(self.dir / "xdg")
        env["KLEYS_PASSWORD"] = PASSWORD
        env["KLEYS_SCRYPT_N"] = "16384"
        return env

    def _result(self, done: subprocess.CompletedProcess[str]) -> dict[str, Any]:
        # Paths differ between trials; keep them out of the reply so a
        # replay compares byte for byte.
        base = str(self.dir) if self.dir is not None else ""
        return {
            "exit": done.returncode,
            "stdout": done.stdout[-4000:].replace(base, "<trial>"),
            "stderr": done.stderr[-2000:].replace(base, "<trial>"),
        }


def split_run_output(stdout: str) -> tuple[str, str]:
    """Split the child's output into (secrets content, file mode)."""
    begin = "@BEGIN@\n"
    start = stdout.find(begin)
    if start < 0:
        raise ValueError("no @BEGIN@ marker on stdout")
    rest = stdout[start + len(begin) :]
    marker = rest.rfind("@MODE@ ")
    if marker < 0:
        raise ValueError("no @MODE@ marker on stdout")
    return rest[:marker], rest[marker + len("@MODE@ ") :].strip()


def split_export_output(stdout: str) -> dict[str, str]:
    """Read the NAME=value lines the export child printed."""
    begin = "@BEGIN@\n"
    start = stdout.find(begin)
    if start < 0:
        raise ValueError("no @BEGIN@ marker on stdout")
    values: dict[str, str] = {}
    for line in stdout[start + len(begin) :].splitlines():
        name, sep, value = line.partition("=")
        if not sep:
            raise ValueError(f"unexpected child output line {line!r}")
        values[name] = value
    return values


def split_fd_output(stdout: str) -> tuple[str, str]:
    """Split the child's output into (secrets content, SECRETS_FILE)."""
    begin = "@BEGIN@\n"
    start = stdout.find(begin)
    if start < 0:
        raise ValueError("no @BEGIN@ marker on stdout")
    rest = stdout[start + len(begin) :]
    marker = rest.rfind("@FD@")
    if marker < 0:
        raise ValueError("no @FD@ marker on stdout")
    return rest[:marker], rest[marker + len("@FD@") :].strip()


def channels() -> tuple[int, int]:
    fds = os.environ.get("TEAR_CHANNEL_FDS")
    if not fds:
        return 0, 1
    first, second = (int(part) for part in fds.split(",")[:2])
    return first, second


def read_lines(fd: int) -> Any:
    buffer = b""
    while True:
        chunk = os.read(fd, 1 << 16)
        if not chunk:
            return
        buffer += chunk
        while b"\n" in buffer:
            line, buffer = buffer.split(b"\n", 1)
            if line.strip():
                yield line


def write_reply(fd: int, reply: dict[str, Any]) -> None:
    data = (json.dumps(reply, separators=(",", ":")) + "\n").encode("utf-8")
    while data:
        written = os.write(fd, data)
        data = data[written:]


def main() -> int:
    in_fd, out_fd = channels()
    host = Host()
    for line in read_lines(in_fd):
        try:
            request = json.loads(line)
        except ValueError:
            host_error = {
                "v": VERSION,
                "id": None,
                "ok": False,
                "error": {
                    "kind": "protocol",
                    "message": "request is not JSON",
                },
                "idle": True,
                "out": [],
                "nextTimerNs": None,
                "timers": {},
                "events": [],
                "done": [],
                "decisions": {
                    "platform": {"decisions": [], "forced": 0},
                    "runtime": {"decisions": [], "forced": 0},
                },
                "nodes": [],
            }
            write_reply(out_fd, host_error)
            continue
        write_reply(out_fd, host.handle(request))
    return 0


if __name__ == "__main__":
    sys.exit(main())
