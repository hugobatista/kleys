from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest
import typer
from pytest_mock import MockerFixture

from kleys import modes
from kleys.keyring_ import KeyringUnavailableError
from kleys.utils import SecretsFileError


class TestOfferStoreFile:
    def test_user_accepts_plaintext(
        self, mocker: MockerFixture, tmp_path: Path
    ) -> None:
        file = tmp_path / ".env"
        file.write_text("KEY=val\n")
        mocker.patch("typer.prompt", return_value="y")
        kr_store = mocker.patch("kleys.modes.kr.store")
        result = modes._offer_store_file(str(file), "myapp", None, True)
        assert result is True
        kr_store.assert_called_once_with("myapp", "KEY=val\n")

    def test_user_accepts_encrypted(
        self, mocker: MockerFixture, tmp_path: Path
    ) -> None:
        file = tmp_path / ".env"
        file.write_text("KEY=val\n")
        mocker.patch("typer.prompt", return_value="y")
        mocker.patch("kleys.modes.resolve_encrypt_password", return_value="pw")
        mocker.patch(
            "kleys.modes.crypto.encrypt",
            return_value="encrypted-blob",
        )
        kr_store = mocker.patch("kleys.modes.kr.store")
        result = modes._offer_store_file(str(file), "myapp", None, False)
        assert result is True
        kr_store.assert_called_once_with("myapp", "encrypted-blob")

    def test_reads_non_ascii_content(
        self, mocker: MockerFixture, tmp_path: Path
    ) -> None:
        file = tmp_path / ".env"
        file.write_text("PASSWORD=p\u00e3ssw\u00f6rd\n", encoding="utf-8")
        mocker.patch("typer.prompt", return_value="y")
        kr_store = mocker.patch("kleys.modes.kr.store")
        result = modes._offer_store_file(str(file), "myapp", None, True)
        assert result is True
        kr_store.assert_called_once_with(
            "myapp", "PASSWORD=p\u00e3ssw\u00f6rd\n"
        )

    def test_invalid_utf8_exits_with_friendly_error(
        self, mocker: MockerFixture, tmp_path: Path, capsys
    ) -> None:
        file = tmp_path / ".env"
        file.write_bytes(b"KEY=\xff\n")
        mocker.patch("typer.prompt", return_value="y")
        kr_store = mocker.patch("kleys.modes.kr.store")
        with pytest.raises(SystemExit) as exc:
            modes._offer_store_file(str(file), "myapp", None, True)
        assert exc.value.code == 1
        assert "is not valid UTF-8" in capsys.readouterr().err
        kr_store.assert_not_called()

    def test_read_os_error_exits_with_friendly_error(
        self, mocker: MockerFixture, tmp_path: Path, capsys
    ) -> None:
        file = tmp_path / ".env"
        file.write_text("K=v\n", encoding="utf-8")

        def accept_then_remove(*args: object, **kwargs: object) -> str:
            file.unlink()
            return "y"

        mocker.patch("typer.prompt", side_effect=accept_then_remove)
        kr_store = mocker.patch("kleys.modes.kr.store")
        with pytest.raises(SystemExit) as exc:
            modes._offer_store_file(str(file), "myapp", None, True)
        assert exc.value.code == 1
        assert "could not read" in capsys.readouterr().err
        kr_store.assert_not_called()

    def test_read_secrets_file_error_exits(
        self, mocker: MockerFixture, tmp_path: Path, capsys
    ) -> None:
        file = tmp_path / ".env"
        file.write_text("K=v\n", encoding="utf-8")
        mocker.patch("typer.prompt", return_value="y")
        mocker.patch(
            "kleys.modes.read_secrets_file",
            side_effect=SecretsFileError("refusing to read"),
        )
        kr_store = mocker.patch("kleys.modes.kr.store")
        with pytest.raises(SystemExit) as exc:
            modes._offer_store_file(str(file), "myapp", None, True)
        assert exc.value.code == 1
        assert "refusing to read" in capsys.readouterr().err
        kr_store.assert_not_called()

    def test_user_declines(self, mocker: MockerFixture, tmp_path: Path) -> None:
        file = tmp_path / ".env"
        file.write_text("K=v\n")
        mocker.patch("typer.prompt", return_value="n")
        kr_store = mocker.patch("kleys.modes.kr.store")
        result = modes._offer_store_file(str(file), "myapp", None, True)
        assert result is False
        kr_store.assert_not_called()

    def test_no_password_available(
        self, mocker: MockerFixture, tmp_path: Path
    ) -> None:
        file = tmp_path / ".env"
        file.write_text("K=v\n")
        mocker.patch("typer.prompt", return_value="y")
        mocker.patch("kleys.modes.resolve_encrypt_password", return_value=None)
        with pytest.raises(SystemExit):
            modes._offer_store_file(str(file), "myapp", None, False)

    def test_abort_on_prompt(
        self, mocker: MockerFixture, tmp_path: Path
    ) -> None:
        import typer as _typer

        file = tmp_path / ".env"
        file.write_text("K=v\n")
        mocker.patch("typer.prompt", side_effect=_typer.Abort)
        kr_store = mocker.patch("kleys.modes.kr.store")
        result = modes._offer_store_file(str(file), "myapp", None, True)
        assert result is False
        kr_store.assert_not_called()

    def test_store_keyring_unavailable_plaintext(
        self, mocker: MockerFixture, tmp_path: Path
    ) -> None:
        file = tmp_path / ".env"
        file.write_text("K=v\n")
        mocker.patch("typer.prompt", return_value="y")
        mocker.patch(
            "kleys.modes.kr.store",
            side_effect=KeyringUnavailableError,
        )
        with pytest.raises(SystemExit):
            modes._offer_store_file(str(file), "myapp", None, True)

    def test_store_keyring_unavailable_encrypted(
        self, mocker: MockerFixture, tmp_path: Path
    ) -> None:
        file = tmp_path / ".env"
        file.write_text("K=v\n")
        mocker.patch("typer.prompt", return_value="y")
        mocker.patch("kleys.modes.resolve_encrypt_password", return_value="pw")
        mocker.patch("kleys.modes.crypto.encrypt", return_value="encrypted")
        mocker.patch(
            "kleys.modes.kr.store",
            side_effect=KeyringUnavailableError,
        )
        with pytest.raises(SystemExit):
            modes._offer_store_file(str(file), "myapp", None, False)


_UNMARKED_V1 = (
    "oA/Azn/E4yaha/d3vcG22w==:"
    "gAAAAABrG5tRtLBY-GQUv_8lFoKNoD-HICso5IU4WkXy24MUcLqsaDwnes3S4zaPo"
    "Yq_81Ue_k7eEpEyYO1_jpWH0vDlVxfVilslMU3RvxeQoFuNAIVQkSI="
)


class TestTryLoadFromKeyring:
    def test_unmarked_v1_decrypts_and_migrates(
        self, mocker: MockerFixture
    ) -> None:
        mocker.patch("kleys.modes.kr.lookup", return_value=_UNMARKED_V1)
        mocker.patch(
            "kleys.modes.resolve_decrypt_password",
            return_value="legacy-password",
        )
        store = mocker.patch("kleys.modes.kr.store")

        result = modes._try_load_from_keyring("myapp", None, False)

        assert result == "API_KEY=legacy-value\n"
        payload = store.call_args[0][1]
        assert payload.startswith("kleys-enc:v2:")

    def test_v1_migration_uses_current_scrypt_n(
        self, mocker: MockerFixture, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("KLEYS_SCRYPT_N", "16384")
        mocker.patch("kleys.modes.kr.lookup", return_value=_UNMARKED_V1)
        mocker.patch(
            "kleys.modes.resolve_decrypt_password",
            return_value="legacy-password",
        )
        store = mocker.patch("kleys.modes.kr.store")

        result = modes._try_load_from_keyring("myapp", None, False)

        assert result == "API_KEY=legacy-value\n"
        payload = store.call_args[0][1]
        assert payload.startswith("kleys-enc:v2:scrypt:16384:8:1:")

    def test_encrypted_found_decrypts_and_returns(
        self, mocker: MockerFixture
    ) -> None:
        mocker.patch(
            "kleys.modes.kr.lookup",
            return_value="kleys-enc:v2:encrypted-blob",
        )
        mocker.patch("kleys.modes.resolve_decrypt_password", return_value="pw")
        mocker.patch(
            "kleys.modes.crypto.decrypt",
            return_value="decrypted-content",
        )
        result = modes._try_load_from_keyring("myapp", None, False)
        assert result == "decrypted-content"

    def test_v1_entry_is_migrated_to_v2(self, mocker: MockerFixture) -> None:
        mocker.patch(
            "kleys.modes.kr.lookup",
            return_value="kleys-enc:v1:encrypted-blob",
        )
        mocker.patch("kleys.modes.resolve_decrypt_password", return_value="pw")
        mocker.patch(
            "kleys.modes.crypto.decrypt",
            return_value="decrypted-content",
        )
        encrypt = mocker.patch(
            "kleys.modes.crypto.encrypt", return_value="v2-blob"
        )
        kr_store = mocker.patch("kleys.modes.kr.store")
        result = modes._try_load_from_keyring("myapp", None, False)
        assert result == "decrypted-content"
        encrypt.assert_called_once_with("decrypted-content", "pw", "myapp")
        kr_store.assert_called_once_with("myapp", "v2-blob")

    def test_v2_entry_is_not_migrated(self, mocker: MockerFixture) -> None:
        mocker.patch(
            "kleys.modes.kr.lookup",
            return_value="kleys-enc:v2:encrypted-blob",
        )
        mocker.patch("kleys.modes.resolve_decrypt_password", return_value="pw")
        mocker.patch(
            "kleys.modes.crypto.decrypt",
            return_value="decrypted-content",
        )
        encrypt = mocker.patch("kleys.modes.crypto.encrypt")
        kr_store = mocker.patch("kleys.modes.kr.store")
        result = modes._try_load_from_keyring("myapp", None, False)
        assert result == "decrypted-content"
        encrypt.assert_not_called()
        kr_store.assert_not_called()

    def test_migration_write_failure_warns_and_continues(
        self, mocker: MockerFixture
    ) -> None:
        mocker.patch(
            "kleys.modes.kr.lookup",
            return_value="kleys-enc:v1:encrypted-blob",
        )
        mocker.patch("kleys.modes.resolve_decrypt_password", return_value="pw")
        mocker.patch(
            "kleys.modes.crypto.decrypt",
            return_value="decrypted-content",
        )
        mocker.patch("kleys.modes.crypto.encrypt", return_value="v2-blob")
        mocker.patch(
            "kleys.modes.kr.store",
            side_effect=KeyringUnavailableError("down"),
        )
        warn = mocker.patch("kleys.modes.console.warn")
        result = modes._try_load_from_keyring("myapp", None, False)
        assert result == "decrypted-content"
        warn.assert_called_once()
        assert "could not upgrade" in warn.call_args[0][0].lower()

    def test_migration_encrypt_failure_warns_and_continues(
        self, mocker: MockerFixture
    ) -> None:
        mocker.patch(
            "kleys.modes.kr.lookup",
            return_value="kleys-enc:v1:encrypted-blob",
        )
        mocker.patch("kleys.modes.resolve_decrypt_password", return_value="pw")
        mocker.patch(
            "kleys.modes.crypto.decrypt",
            return_value="decrypted-content",
        )
        mocker.patch(
            "kleys.modes.crypto.encrypt",
            side_effect=OSError("no entropy"),
        )
        warn = mocker.patch("kleys.modes.console.warn")
        result = modes._try_load_from_keyring("myapp", None, False)
        assert result == "decrypted-content"
        warn.assert_called_once()

    def test_unknown_version_exits_before_password_prompt(
        self, mocker: MockerFixture
    ) -> None:
        mocker.patch(
            "kleys.modes.kr.lookup",
            return_value="kleys-enc:v3:encrypted-blob",
        )
        resolve = mocker.patch("kleys.modes.resolve_decrypt_password")
        mock_error = mocker.patch("kleys.modes.console.error")
        with pytest.raises(SystemExit):
            modes._try_load_from_keyring("myapp", None, False)
        resolve.assert_not_called()
        mock_error.assert_called_once()
        message = mock_error.call_args[0][0].lower()
        assert "unsupported payload version" in message
        assert "newer kleys version" in message
        assert "corrupted" in message

    def test_no_password_exits(self, mocker: MockerFixture) -> None:
        mocker.patch(
            "kleys.modes.kr.lookup",
            return_value="kleys-enc:v1:encrypted-blob",
        )
        mocker.patch("kleys.modes.resolve_decrypt_password", return_value=None)
        with pytest.raises(SystemExit):
            modes._try_load_from_keyring("myapp", None, False)

    def test_decrypt_fails_exits(self, mocker: MockerFixture) -> None:
        mocker.patch(
            "kleys.modes.kr.lookup",
            return_value="kleys-enc:v1:encrypted-blob",
        )
        mocker.patch("kleys.modes.resolve_decrypt_password", return_value="pw")
        mocker.patch("kleys.modes.crypto.decrypt", return_value=None)
        with pytest.raises(SystemExit):
            modes._try_load_from_keyring("myapp", None, False)

    def test_kdf_error_exits_with_hint(self, mocker: MockerFixture) -> None:
        mocker.patch(
            "kleys.modes.kr.lookup",
            return_value="kleys-enc:v2:scrypt:131072:8:1:x:y:z",
        )
        mocker.patch("kleys.modes.resolve_decrypt_password", return_value="pw")
        mocker.patch(
            "kleys.modes.crypto.decrypt",
            side_effect=modes.crypto.KdfError(
                "not enough memory. Lower KLEYS_SCRYPT_N and retry."
            ),
        )
        mock_error = mocker.patch("kleys.modes.console.error")
        with pytest.raises(SystemExit) as exc:
            modes._try_load_from_keyring("myapp", None, False)
        assert exc.value.code == 1
        assert "KLEYS_SCRYPT_N" in mock_error.call_args[0][0]

    def test_plaintext_found_returns(self, mocker: MockerFixture) -> None:
        mocker.patch("kleys.modes.kr.lookup", return_value="plain-content")
        result = modes._try_load_from_keyring("myapp", None, False)
        assert result == "plain-content"

    def test_encrypted_ignored_in_plaintext_mode(
        self, mocker: MockerFixture
    ) -> None:
        mocker.patch(
            "kleys.modes.kr.lookup",
            return_value="kleys-enc:v1:encrypted-blob",
        )
        result = modes._try_load_from_keyring("myapp", None, True)
        assert result is None

    def test_none_when_missing(self, mocker: MockerFixture) -> None:
        mocker.patch("kleys.modes.kr.lookup", return_value=None)
        result = modes._try_load_from_keyring("myapp", None, False)
        assert result is None

    def test_none_when_missing_plaintext_mode(
        self, mocker: MockerFixture
    ) -> None:
        mocker.patch("kleys.modes.kr.lookup", return_value=None)
        result = modes._try_load_from_keyring("myapp", None, True)
        assert result is None

    def test_keyring_unavailable_exits(self, mocker: MockerFixture) -> None:
        mocker.patch(
            "kleys.modes.kr.lookup",
            side_effect=KeyringUnavailableError("down"),
        )
        with pytest.raises(SystemExit):
            modes._try_load_from_keyring("myapp", None, False)


class TestInteractivePromptAndStore:
    def test_user_input_encrypted(self, mocker: MockerFixture) -> None:
        mocker.patch("builtins.input", side_effect=["USER=provided", EOFError])
        mocker.patch("kleys.modes.resolve_encrypt_password", return_value="pw")
        mocker.patch("kleys.modes.crypto.encrypt", return_value="encrypted")
        result = modes._interactive_prompt_and_store("myapp", None, False)
        assert result == "USER=provided"

    def test_user_input_plaintext(self, mocker: MockerFixture) -> None:
        mocker.patch("builtins.input", side_effect=["plain=text", EOFError])
        result = modes._interactive_prompt_and_store("myapp", None, True)
        assert result == "plain=text"

    def test_empty_line_terminates(self, mocker: MockerFixture) -> None:
        mocker.patch("builtins.input", side_effect=["KEY=val", ""])
        mocker.patch("kleys.modes.resolve_encrypt_password", return_value="pw")
        mocker.patch("kleys.modes.crypto.encrypt", return_value="encrypted")
        result = modes._interactive_prompt_and_store("myapp", None, False)
        assert result == "KEY=val"

    def test_empty_input_exits(self, mocker: MockerFixture) -> None:
        mocker.patch("builtins.input", side_effect=EOFError)
        with pytest.raises(SystemExit):
            modes._interactive_prompt_and_store("myapp", None, False)

    def test_no_password_error_exits(self, mocker: MockerFixture) -> None:
        mocker.patch("builtins.input", side_effect=["KEY=val", EOFError])
        mocker.patch("kleys.modes.resolve_encrypt_password", return_value=None)
        with pytest.raises(SystemExit):
            modes._interactive_prompt_and_store("myapp", None, False)

    def test_keyring_unavailable_plaintext_exits(
        self, mocker: MockerFixture
    ) -> None:
        mocker.patch("builtins.input", side_effect=["USER=provided", EOFError])
        mocker.patch(
            "kleys.modes.kr.store",
            side_effect=KeyringUnavailableError,
        )
        with pytest.raises(SystemExit):
            modes._interactive_prompt_and_store("myapp", None, True)

    def test_keyring_unavailable_encrypted_exits(
        self, mocker: MockerFixture
    ) -> None:
        mocker.patch("builtins.input", side_effect=["USER=provided", EOFError])
        mocker.patch("kleys.modes.resolve_encrypt_password", return_value="pw")
        mocker.patch("kleys.modes.crypto.encrypt", return_value="encrypted")
        mocker.patch(
            "kleys.modes.kr.store",
            side_effect=KeyringUnavailableError,
        )
        with pytest.raises(SystemExit):
            modes._interactive_prompt_and_store("myapp", None, False)


class TestStoreContent:
    def test_encrypted_stores_encrypted(self, mocker: MockerFixture) -> None:
        mocker.patch("kleys.modes.resolve_encrypt_password", return_value="pw")
        mocker.patch("kleys.modes.crypto.encrypt", return_value="encrypted")
        kr_store = mocker.patch("kleys.modes.kr.store")
        modes.store_content("KEY=val\n", "myapp", None, False)
        kr_store.assert_called_once_with("myapp", "encrypted")

    def test_plaintext_stores_content(self, mocker: MockerFixture) -> None:
        kr_store = mocker.patch("kleys.modes.kr.store")
        modes.store_content("KEY=val\n", "myapp", None, True)
        kr_store.assert_called_once_with("myapp", "KEY=val\n")

    def test_plaintext_ignores_scrypt_n(
        self, mocker: MockerFixture, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("KLEYS_SCRYPT_N", "not-a-number")
        kr_store = mocker.patch("kleys.modes.kr.store")
        modes.store_content("K=v", "myapp", None, True)
        kr_store.assert_called_once_with("myapp", "K=v")

    def test_no_password_exits(self, mocker: MockerFixture) -> None:
        mocker.patch("kleys.modes.resolve_encrypt_password", return_value=None)
        with pytest.raises(SystemExit):
            modes.store_content("KEY=val\n", "myapp", None, False)

    def test_keyring_unavailable_plaintext_exits(
        self, mocker: MockerFixture
    ) -> None:
        mocker.patch(
            "kleys.modes.kr.store",
            side_effect=KeyringUnavailableError,
        )
        with pytest.raises(SystemExit):
            modes.store_content("KEY=val\n", "myapp", None, True)

    def test_keyring_unavailable_encrypted_exits(
        self, mocker: MockerFixture
    ) -> None:
        mocker.patch("kleys.modes.resolve_encrypt_password", return_value="pw")
        mocker.patch("kleys.modes.crypto.encrypt", return_value="encrypted")
        mocker.patch(
            "kleys.modes.kr.store",
            side_effect=KeyringUnavailableError,
        )
        with pytest.raises(SystemExit):
            modes.store_content("KEY=val\n", "myapp", None, False)


class TestPromptPasteContent:
    def test_reads_lines(self, mocker: MockerFixture) -> None:
        mocker.patch("builtins.input", side_effect=["A=1", "B=2", EOFError])
        assert modes.prompt_paste_content() == "A=1\nB=2"

    def test_empty_line_terminates(self, mocker: MockerFixture) -> None:
        mocker.patch("builtins.input", side_effect=["A=1", ""])
        assert modes.prompt_paste_content() == "A=1"

    def test_empty_input_exits(self, mocker: MockerFixture) -> None:
        mocker.patch("builtins.input", side_effect=EOFError)
        with pytest.raises(SystemExit):
            modes.prompt_paste_content()


class TestExecFile:
    def test_writes_to_file_path_and_runs(
        self, mocker: MockerFixture, tmp_path: Path
    ) -> None:
        secrets_path = tmp_path / ".env"
        mocker.patch("kleys.utils._FILE_PATH", None)
        import subprocess

        content = "CONTENT=val\n"
        result = modes._exec_file(["echo", "hi"], content, str(secrets_path))
        assert result == 0
        assert secrets_path.read_text() == content
        subprocess.run.assert_called_once()
        env_arg = subprocess.run.call_args[1]["env"]
        assert env_arg["SECRETS_FILE"] == str(secrets_path)

    def test_file_not_found_error(
        self, mocker: MockerFixture, tmp_path: Path
    ) -> None:
        secrets_path = tmp_path / ".env"
        mocker.patch("kleys.utils._FILE_PATH", None)
        import subprocess

        mocker.patch.object(subprocess, "run", side_effect=FileNotFoundError())
        content = "CONTENT=val\n"
        result = modes._exec_file(["nonexistent"], content, str(secrets_path))
        assert result == 127

    def test_os_error(
        self, mocker: MockerFixture, tmp_path: Path, capsys
    ) -> None:
        secrets_path = tmp_path / ".env"
        mocker.patch("kleys.utils._FILE_PATH", None)
        import subprocess

        mocker.patch.object(
            subprocess,
            "run",
            side_effect=PermissionError(13, "Permission denied"),
        )
        result = modes._exec_file(
            ["noexec"], "CONTENT=val\n", str(secrets_path)
        )
        assert result == 126
        assert "Could not execute 'noexec'" in capsys.readouterr().err

    def test_create_error_returns_1(self, tmp_path: Path, capsys) -> None:
        secrets_path = tmp_path / "missing" / ".env"
        result = modes._exec_file(["echo"], "CONTENT=val\n", str(secrets_path))
        assert result == 1
        assert "could not write" in capsys.readouterr().err


class TestEnv:
    def test_strips_secret_vars(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("KLEYS_PASSWORD", "pw")
        monkeypatch.setenv("KLEYS_SCRYPT_N", "16384")
        monkeypatch.setenv("KEYRING_PROPERTY_APPID", "kleys")
        monkeypatch.setenv("KEEP_ME", "value")
        env = modes._env()
        assert "KLEYS_PASSWORD" not in env
        assert "KLEYS_SCRYPT_N" not in env
        assert "KEYRING_PROPERTY_APPID" not in env
        assert env["KEEP_ME"] == "value"


class TestExecSource:
    def test_sets_env_and_runs(self) -> None:
        import subprocess

        subprocess.run.reset_mock()
        result = modes._exec_source(
            ["printenv"], "DB_URL=postgres://localhost/db\n"
        )
        assert result == 0
        subprocess.run.assert_called_once()
        env_arg = subprocess.run.call_args[1]["env"]
        assert env_arg["DB_URL"] == "postgres://localhost/db"

    def test_file_not_found_error(self, mocker: MockerFixture) -> None:
        import subprocess

        mocker.patch.object(subprocess, "run", side_effect=FileNotFoundError())
        result = modes._exec_source(["nonexistent"], "CONTENT=val\n")
        assert result == 127

    def test_os_error(self, mocker: MockerFixture, capsys) -> None:
        import subprocess

        mocker.patch.object(
            subprocess,
            "run",
            side_effect=PermissionError(13, "Permission denied"),
        )
        result = modes._exec_source(["noexec"], "CONTENT=val\n")
        assert result == 126
        assert "Could not execute 'noexec'" in capsys.readouterr().err


class TestExecFD:
    def test_creates_pipe_and_runs(self, mocker: MockerFixture) -> None:
        mocker.patch("os.pipe", return_value=(10, 11))
        mocker.patch("os.write", side_effect=lambda fd, data: len(data))
        mocker.patch("os.close")
        import subprocess

        subprocess.run.reset_mock()
        result = modes._exec_fd(
            ["tool", "--file", "@SECRETS@"], "SECRET=data\n"
        )
        assert result == 0
        os.write.assert_called_once_with(11, b"SECRET=data\n")
        modified_args = subprocess.run.call_args[0][0]
        assert modified_args == ["tool", "--file", "/dev/fd/10"]
        env_arg = subprocess.run.call_args[1]["env"]
        assert env_arg["SECRETS_FILE"] == "/dev/fd/10"

    def test_no_at_secrets(self, mocker: MockerFixture) -> None:
        mocker.patch("os.pipe", return_value=(10, 11))
        mocker.patch("os.write", side_effect=lambda fd, data: len(data))
        mocker.patch("os.close")
        import subprocess

        subprocess.run.reset_mock()
        result = modes._exec_fd(["tool", "arg"], "DATA=val\n")
        assert result == 0
        modified_args = subprocess.run.call_args[0][0]
        assert modified_args == ["tool", "arg"]

    def test_multiple_at_secrets_tokens(self, mocker: MockerFixture) -> None:
        mocker.patch("os.pipe", return_value=(10, 11))
        mocker.patch("os.write", side_effect=lambda fd, data: len(data))
        mocker.patch("os.close")
        import subprocess

        subprocess.run.reset_mock()
        result = modes._exec_fd(
            ["tool", "@SECRETS@", "--other", "@SECRETS@"], "D=A\n"
        )
        assert result == 0
        modified_args = subprocess.run.call_args[0][0]
        assert modified_args == ["tool", "/dev/fd/10", "--other", "/dev/fd/10"]

    def test_file_not_found_error(self, mocker: MockerFixture, capsys) -> None:
        mocker.patch("os.pipe", return_value=(10, 11))
        mocker.patch("os.write", side_effect=lambda fd, data: len(data))
        mocker.patch("os.close")
        import subprocess

        mocker.patch.object(subprocess, "run", side_effect=FileNotFoundError())
        result = modes._exec_fd(
            ["nonexistent", "--file", "@SECRETS@"], "SECRET=data\n"
        )
        assert result == 127
        assert "Command not found: 'nonexistent'" in capsys.readouterr().err

    def test_os_error(self, mocker: MockerFixture, capsys) -> None:
        mocker.patch("os.pipe", return_value=(10, 11))
        mocker.patch("os.write", side_effect=lambda fd, data: len(data))
        mocker.patch("os.close")
        import subprocess

        mocker.patch.object(
            subprocess,
            "run",
            side_effect=PermissionError(13, "Permission denied"),
        )
        result = modes._exec_fd(
            ["noexec", "--file", "@SECRETS@"], "SECRET=data\n"
        )
        assert result == 126
        assert "Could not execute 'noexec'" in capsys.readouterr().err

    def test_writer_ignores_broken_pipe(self, mocker: MockerFixture) -> None:
        mocker.patch("os.pipe", return_value=(10, 11))
        mocker.patch("os.write", side_effect=BrokenPipeError())
        mocker.patch("os.close")
        import subprocess

        subprocess.run.reset_mock()
        result = modes._exec_fd(
            ["tool", "--file", "@SECRETS@"], "SECRET=data\n"
        )
        assert result == 0


class TestDispatch:
    def test_empty_command_exits(self, mocker: MockerFixture) -> None:
        mocker.patch("kleys.utils.setup_cleanup")
        with pytest.raises(SystemExit) as exc:
            modes.dispatch(
                command=[],
                file=".env",
                app_name="testapp",
                source_mode=False,
                password=None,
                plaintext_mode=False,
            )
        assert exc.value.code == 1

    def test_file_mode(self, mocker: MockerFixture, tmp_path: Path) -> None:
        mocker.patch("kleys.modes.kr.lookup", return_value=None)
        mocker.patch("typer.prompt", return_value="n")
        mocker.patch("typer.confirm", return_value=True)
        mocker.patch("typer.echo")
        mocker.patch("builtins.input", side_effect=["KEY=val", EOFError])
        mocker.patch("kleys.modes.resolve_encrypt_password", return_value="pw")
        mocker.patch("kleys.modes.crypto.encrypt", return_value="encrypted")
        mocker.patch("kleys.utils.setup_cleanup")
        import subprocess

        subprocess.run.reset_mock()
        with pytest.raises(SystemExit) as exc:
            modes.dispatch(
                command=["echo", "hello"],
                file=str(tmp_path / ".env"),
                app_name="testapp",
                source_mode=False,
                password=None,
                plaintext_mode=False,
            )
        assert exc.value.code == 0
        subprocess.run.assert_called_once()

    def test_source_mode(self, mocker: MockerFixture) -> None:
        mocker.patch("kleys.modes.kr.lookup", return_value=None)
        mocker.patch("typer.prompt", return_value="n")
        mocker.patch("typer.echo")
        mocker.patch("builtins.input", side_effect=["DB=prod", EOFError])
        mocker.patch("kleys.modes.resolve_encrypt_password", return_value="pw")
        mocker.patch("kleys.modes.crypto.encrypt", return_value="encrypted")
        mocker.patch("kleys.utils.setup_cleanup")
        import subprocess

        subprocess.run.reset_mock()
        with pytest.raises(SystemExit) as exc:
            modes.dispatch(
                command=["ansible", "playbook.yml"],
                file=".env",
                app_name="testapp",
                source_mode=True,
                password=None,
                plaintext_mode=False,
            )
        assert exc.value.code == 0
        env_arg = subprocess.run.call_args[1]["env"]
        assert env_arg["DB"] == "prod"

    def test_fd_mode_unix(self, mocker: MockerFixture) -> None:
        mocker.patch("kleys.modes.kr.lookup", return_value=None)
        mocker.patch("kleys.modes.resolve_encrypt_password", return_value="pw")
        mocker.patch("kleys.modes.crypto.encrypt", return_value="encrypted")
        mocker.patch("os.pipe", return_value=(10, 11))
        mocker.patch("os.write", side_effect=lambda fd, data: len(data))
        mocker.patch("os.close")
        mocker.patch("builtins.input", side_effect=["K=V", EOFError])
        mocker.patch("sys.platform", "linux")
        mocker.patch("kleys.utils.setup_cleanup")
        import subprocess

        subprocess.run.reset_mock()
        with pytest.raises(SystemExit) as exc:
            modes.dispatch(
                command=["act", "--secret-file", "@SECRETS@"],
                file=".env",
                app_name="testapp",
                source_mode=False,
                password=None,
                plaintext_mode=False,
            )
        assert exc.value.code == 0
        modified_args = subprocess.run.call_args[0][0]
        assert modified_args == ["act", "--secret-file", "/dev/fd/10"]

    def test_fd_mode_command_not_found(
        self, mocker: MockerFixture, capsys
    ) -> None:
        mocker.patch("kleys.modes.kr.lookup", return_value="KEY=val\n")
        mocker.patch("os.pipe", return_value=(10, 11))
        mocker.patch("os.write", side_effect=lambda fd, data: len(data))
        mocker.patch("os.close")
        mocker.patch("sys.platform", "linux")
        mocker.patch("kleys.utils.setup_cleanup")
        import subprocess

        subprocess.run.reset_mock()
        mocker.patch.object(subprocess, "run", side_effect=FileNotFoundError())
        with pytest.raises(SystemExit) as exc:
            modes.dispatch(
                command=["nonexistent", "--secret-file", "@SECRETS@"],
                file=".env",
                app_name="testapp",
                source_mode=False,
                password=None,
                plaintext_mode=False,
            )
        assert exc.value.code == 127
        assert "Command not found: 'nonexistent'" in capsys.readouterr().err

    def test_fd_mode_windows_error(self, mocker: MockerFixture) -> None:
        mocker.patch("kleys.modes.kr.lookup", return_value=None)
        mocker.patch("kleys.modes.resolve_encrypt_password", return_value="pw")
        mocker.patch("kleys.modes.crypto.encrypt", return_value="encrypted")
        mocker.patch("builtins.input", side_effect=["K=V", EOFError])
        mocker.patch("sys.platform", "win32")
        mocker.patch("kleys.utils.setup_cleanup")
        with pytest.raises(SystemExit) as exc:
            modes.dispatch(
                command=["tool", "@SECRETS@"],
                file=".env",
                app_name="testapp",
                source_mode=False,
                password=None,
                plaintext_mode=False,
            )
        assert exc.value.code == 1

    def test_local_file_store_accepted(
        self, mocker: MockerFixture, tmp_path: Path
    ) -> None:
        file = tmp_path / ".env"
        file.write_text("LOCAL=stored\n")
        mocker.patch("typer.prompt", return_value="y")
        mocker.patch("kleys.modes.resolve_encrypt_password", return_value="pw")
        mocker.patch("kleys.modes.crypto.encrypt", return_value="encrypted")
        mocker.patch("kleys.modes.kr.store")
        mocker.patch("kleys.modes.kr.lookup", return_value=None)
        mocker.patch("builtins.input", side_effect=["KEY=val", EOFError])
        mocker.patch("kleys.utils.setup_cleanup")
        import subprocess

        subprocess.run.reset_mock()
        with pytest.raises(SystemExit):
            modes.dispatch(
                command=["run", "me"],
                file=str(file),
                app_name="testapp",
                source_mode=False,
                password=None,
                plaintext_mode=False,
            )
        assert file.read_text(encoding="utf-8") == "KEY=val"
        subprocess.run.assert_called_once()

    def test_local_file_decline_file_mode(
        self,
        mocker: MockerFixture,
        tmp_path: Path,
        mock_is_tty: None,
    ) -> None:
        file = tmp_path / ".env"
        file.write_text("LOCAL=used\n")
        mocker.patch("typer.prompt", return_value="n")
        mocker.patch("typer.confirm", return_value=True)
        mocker.patch("kleys.modes.resolve_encrypt_password", return_value="pw")
        mocker.patch("kleys.modes.crypto.encrypt", return_value="encrypted")
        mocker.patch("kleys.modes.kr.store")
        mocker.patch("kleys.modes.kr.lookup", return_value=None)
        mocker.patch("builtins.input", side_effect=["KEY=pasted", ""])
        mocker.patch("kleys.utils.setup_cleanup")
        import subprocess

        subprocess.run.reset_mock()
        with pytest.raises(SystemExit):
            modes.dispatch(
                command=["run", "me"],
                file=str(file),
                app_name="testapp",
                source_mode=False,
                password=None,
                plaintext_mode=False,
            )
        env_arg = subprocess.run.call_args[1]["env"]
        assert env_arg["SECRETS_FILE"] == str(file.absolute())

    def test_local_file_decline_source_mode(
        self, mocker: MockerFixture, tmp_path: Path
    ) -> None:
        file = tmp_path / ".env"
        file.write_text("LOCAL=env_var\n")
        mocker.patch("typer.prompt", return_value="n")
        mocker.patch("kleys.modes.resolve_encrypt_password", return_value="pw")
        mocker.patch("kleys.modes.crypto.encrypt", return_value="encrypted")
        mocker.patch("kleys.modes.kr.store")
        mocker.patch("kleys.modes.kr.lookup", return_value=None)
        mocker.patch("builtins.input", side_effect=["KEY=pasted_value", ""])
        mocker.patch("kleys.utils.setup_cleanup")
        import subprocess

        subprocess.run.reset_mock()
        with pytest.raises(SystemExit):
            modes.dispatch(
                command=["tool"],
                file=str(file),
                app_name="testapp",
                source_mode=True,
                password=None,
                plaintext_mode=False,
            )
        env_arg = subprocess.run.call_args[1]["env"]
        assert env_arg["KEY"] == "pasted_value"

    def test_local_file_decline_file_mode_not_found(
        self,
        mocker: MockerFixture,
        tmp_path: Path,
        mock_is_tty: None,
    ) -> None:
        file = tmp_path / ".env"
        file.write_text("LOCAL=used\n")
        mocker.patch("typer.prompt", return_value="n")
        mocker.patch("typer.confirm", return_value=True)
        mocker.patch("kleys.modes.resolve_encrypt_password", return_value="pw")
        mocker.patch("kleys.modes.crypto.encrypt", return_value="encrypted")
        mocker.patch("kleys.modes.kr.store")
        mocker.patch("kleys.modes.kr.lookup", return_value=None)
        mocker.patch("builtins.input", side_effect=["KEY=val", ""])
        mocker.patch("kleys.utils.setup_cleanup")
        import subprocess

        subprocess.run.reset_mock()
        mocker.patch.object(subprocess, "run", side_effect=FileNotFoundError())
        with pytest.raises(SystemExit) as exc:
            modes.dispatch(
                command=["nonexistent"],
                file=str(file),
                app_name="testapp",
                source_mode=False,
                password=None,
                plaintext_mode=False,
            )
        assert exc.value.code == 127

    def test_local_file_decline_source_mode_not_found(
        self, mocker: MockerFixture, tmp_path: Path
    ) -> None:
        file = tmp_path / ".env"
        file.write_text("LOCAL=env_var\n")
        mocker.patch("typer.prompt", return_value="n")
        mocker.patch("kleys.modes.resolve_encrypt_password", return_value="pw")
        mocker.patch("kleys.modes.crypto.encrypt", return_value="encrypted")
        mocker.patch("kleys.modes.kr.store")
        mocker.patch("kleys.modes.kr.lookup", return_value=None)
        mocker.patch("builtins.input", side_effect=["KEY=val", ""])
        mocker.patch("kleys.utils.setup_cleanup")
        import subprocess

        subprocess.run.reset_mock()
        mocker.patch.object(subprocess, "run", side_effect=FileNotFoundError())
        with pytest.raises(SystemExit) as exc:
            modes.dispatch(
                command=["nonexistent"],
                file=str(file),
                app_name="testapp",
                source_mode=True,
                password=None,
                plaintext_mode=False,
            )
        assert exc.value.code == 127

    def test_local_file_key_exists_file_mode(
        self,
        mocker: MockerFixture,
        tmp_path: Path,
        mock_is_tty: None,
    ) -> None:
        file = tmp_path / ".env"
        file.write_text("LOCAL=from_dotenv\n")
        mocker.patch(
            "kleys.modes.kr.lookup",
            return_value="kleys-enc:v2:encrypted-blob",
        )
        mocker.patch("kleys.modes.resolve_decrypt_password", return_value="pw")
        mocker.patch(
            "kleys.modes.crypto.decrypt", return_value="KEY=from_keyring"
        )
        mocker.patch("typer.confirm", return_value=True)
        mocker.patch("typer.echo")
        mocker.patch("kleys.utils.setup_cleanup")
        import subprocess

        subprocess.run.reset_mock()
        with pytest.raises(SystemExit):
            modes.dispatch(
                command=["run", "me"],
                file=str(file),
                app_name="testapp",
                source_mode=False,
                password=None,
                plaintext_mode=False,
            )
        env_arg = subprocess.run.call_args[1]["env"]
        assert env_arg["SECRETS_FILE"] == str(file.absolute())

    def test_non_interactive_file_exists_requires_force(
        self,
        mocker: MockerFixture,
        tmp_path: Path,
        mock_non_tty: None,
        capsys,
    ) -> None:
        file = tmp_path / ".env"
        file.write_text("LOCAL=used\n")
        mocker.patch("kleys.modes.kr.lookup", return_value="plaintext")
        mocker.patch("kleys.utils.setup_cleanup")
        import subprocess

        subprocess.run.reset_mock()
        with pytest.raises(SystemExit) as exc:
            modes.dispatch(
                command=["tool"],
                file=str(file),
                app_name="testapp",
                source_mode=False,
                password=None,
                plaintext_mode=False,
            )
        assert exc.value.code == 1
        assert "--force" in capsys.readouterr().err
        subprocess.run.assert_not_called()
        assert file.read_text(encoding="utf-8") == "LOCAL=used\n"

    def test_force_warning_names_deletion(
        self,
        mocker: MockerFixture,
        tmp_path: Path,
        mock_non_tty: None,
        capsys,
    ) -> None:
        file = tmp_path / ".env"
        file.write_text("LOCAL=used\n")
        mocker.patch(
            "kleys.modes.kr.lookup", return_value="kleys-enc:v2:encrypted"
        )
        mocker.patch("kleys.modes.resolve_decrypt_password", return_value="pw")
        mocker.patch("kleys.modes.crypto.decrypt", return_value="KEY=from_key")
        mocker.patch("kleys.utils.setup_cleanup")
        import subprocess

        subprocess.run.reset_mock()
        with pytest.raises(SystemExit):
            modes.dispatch(
                command=["tool"],
                file=str(file),
                app_name="testapp",
                source_mode=False,
                password=None,
                plaintext_mode=False,
                force=True,
            )
        assert "deleted when the command exits" in capsys.readouterr().err

    def test_prompt_names_deletion(
        self,
        mocker: MockerFixture,
        tmp_path: Path,
        mock_is_tty: None,
        capsys,
    ) -> None:
        file = tmp_path / ".env"
        file.write_text("LOCAL=used\n")
        mocker.patch("typer.confirm", return_value=False)
        mocker.patch("kleys.modes.kr.lookup", return_value="plaintext")
        mocker.patch("kleys.utils.setup_cleanup")
        with pytest.raises(SystemExit):
            modes.dispatch(
                command=["tool"],
                file=str(file),
                app_name="testapp",
                source_mode=False,
                password=None,
                plaintext_mode=False,
            )
        assert "deleted when the command exits" in capsys.readouterr().err

    def test_force_overwrites_without_confirm(
        self,
        mocker: MockerFixture,
        tmp_path: Path,
        mock_non_tty: None,
    ) -> None:
        file = tmp_path / ".env"
        file.write_text("LOCAL=used\n")
        mocker.patch(
            "kleys.modes.kr.lookup",
            return_value="kleys-enc:v2:encrypted-blob",
        )
        mocker.patch("kleys.modes.resolve_decrypt_password", return_value="pw")
        mocker.patch(
            "kleys.modes.crypto.decrypt", return_value="KEY=from_keyring"
        )
        confirm = mocker.patch("typer.confirm")
        mocker.patch("kleys.utils.setup_cleanup")
        import subprocess

        subprocess.run.reset_mock()
        with pytest.raises(SystemExit) as exc:
            modes.dispatch(
                command=["tool"],
                file=str(file),
                app_name="testapp",
                source_mode=False,
                password=None,
                plaintext_mode=False,
                force=True,
            )
        assert exc.value.code == 0
        confirm.assert_not_called()
        subprocess.run.assert_called_once()

    def test_local_file_key_exists_source_mode(
        self, mocker: MockerFixture, tmp_path: Path
    ) -> None:
        file = tmp_path / ".env"
        file.write_text("LOCAL=from_dotenv\n")
        mocker.patch(
            "kleys.modes.kr.lookup",
            return_value="kleys-enc:v2:encrypted-blob",
        )
        mocker.patch("kleys.modes.resolve_decrypt_password", return_value="pw")
        mocker.patch(
            "kleys.modes.crypto.decrypt", return_value="KEY=from_keyring"
        )
        mocker.patch("kleys.utils.setup_cleanup")
        import subprocess

        subprocess.run.reset_mock()
        with pytest.raises(SystemExit):
            modes.dispatch(
                command=["tool"],
                file=str(file),
                app_name="testapp",
                source_mode=True,
                password=None,
                plaintext_mode=False,
            )
        env_arg = subprocess.run.call_args[1]["env"]
        assert env_arg["KEY"] == "from_keyring"
        assert "LOCAL" not in env_arg

    def test_local_file_decline_overwrite_cancelled(
        self,
        mocker: MockerFixture,
        tmp_path: Path,
        mock_is_tty: None,
    ) -> None:
        file = tmp_path / ".env"
        file.write_text("SECRET=old\n")
        mocker.patch("typer.prompt", return_value="n")
        mocker.patch("typer.confirm", return_value=False)
        mocker.patch("kleys.utils.setup_cleanup")
        with pytest.raises(SystemExit) as exc:
            modes.dispatch(
                command=["tool"],
                file=str(file),
                app_name="testapp",
                source_mode=False,
                password=None,
                plaintext_mode=False,
            )
        assert exc.value.code == 1

    def test_local_file_decline_overwrite_abort(
        self,
        mocker: MockerFixture,
        tmp_path: Path,
        mock_is_tty: None,
    ) -> None:
        file = tmp_path / ".env"
        file.write_text("SECRET=old\n")
        mocker.patch("typer.prompt", return_value="n")
        mocker.patch("typer.confirm", side_effect=typer.Abort)
        mocker.patch("kleys.utils.setup_cleanup")
        with pytest.raises(SystemExit) as exc:
            modes.dispatch(
                command=["tool"],
                file=str(file),
                app_name="testapp",
                source_mode=False,
                password=None,
                plaintext_mode=False,
            )
        assert exc.value.code == 1


class TestReadStdinContent:
    def test_reads_all_and_strips_trailing_newlines(
        self, mocker: MockerFixture, mock_non_tty: None
    ) -> None:
        mocker.patch.object(sys.stdin, "read", return_value="A=1\n\nB=2\n")
        assert modes.read_stdin_content() == "A=1\n\nB=2"

    def test_tty_warns(self, mocker: MockerFixture, mock_is_tty: None) -> None:
        mocker.patch.object(sys.stdin, "read", return_value="A=1")
        mock_warn = mocker.patch("kleys.modes.console.warn")
        assert modes.read_stdin_content() == "A=1"
        mock_warn.assert_called_once()

    def test_empty_exits(
        self, mocker: MockerFixture, mock_non_tty: None
    ) -> None:
        mocker.patch.object(sys.stdin, "read", return_value="\n")
        mock_error = mocker.patch("kleys.modes.console.error")
        with pytest.raises(SystemExit) as exc:
            modes.read_stdin_content()
        assert exc.value.code == 1
        assert "No secrets provided" in mock_error.call_args[0][0]

    def test_too_large_exits(
        self, mocker: MockerFixture, mock_non_tty: None
    ) -> None:
        mocker.patch.object(modes, "_MAX_STDIN_CHARS", 5)
        mocker.patch.object(sys.stdin, "read", return_value="123456")
        mock_error = mocker.patch("kleys.modes.console.error")
        with pytest.raises(SystemExit) as exc:
            modes.read_stdin_content()
        assert exc.value.code == 1
        assert "character limit" in mock_error.call_args[0][0]


class TestOfferStoreFileNonTty:
    def test_non_tty_returns_false(
        self, mocker: MockerFixture, tmp_path: Path, mock_non_tty: None
    ) -> None:
        file = tmp_path / ".env"
        file.write_text("K=v\n")
        prompt = mocker.patch("typer.prompt")
        assert modes._offer_store_file(str(file), "myapp", None, True) is False
        prompt.assert_not_called()


class TestInteractivePromptNonTty:
    def test_non_tty_exits(
        self, mocker: MockerFixture, mock_non_tty: None
    ) -> None:
        mock_error = mocker.patch("kleys.modes.console.error")
        with pytest.raises(SystemExit) as exc:
            modes._interactive_prompt_and_store("myapp", None, False)
        assert exc.value.code == 1
        assert "not a terminal" in mock_error.call_args[0][0]


class TestStoreContentErrors:
    def test_memory_error_exits(self, mocker: MockerFixture) -> None:
        mocker.patch("kleys.modes.resolve_encrypt_password", return_value="pw")
        mocker.patch("kleys.modes.crypto.scrypt_write_n", return_value=2**17)
        mocker.patch("kleys.modes.crypto.encrypt", side_effect=MemoryError)
        mock_error = mocker.patch("kleys.modes.console.error")
        with pytest.raises(SystemExit) as exc:
            modes.store_content("K=v", "myapp", None, False)
        assert exc.value.code == 1
        assert "not enough memory" in mock_error.call_args[0][0]

    def test_invalid_scrypt_n_exits(self, mocker: MockerFixture) -> None:
        mocker.patch("kleys.modes.resolve_encrypt_password", return_value="pw")
        mocker.patch(
            "kleys.modes.crypto.scrypt_write_n",
            side_effect=ValueError("KLEYS_SCRYPT_N must be an integer"),
        )
        mock_error = mocker.patch("kleys.modes.console.error")
        with pytest.raises(SystemExit) as exc:
            modes.store_content("K=v", "myapp", None, False)
        assert exc.value.code == 1
        assert "KLEYS_SCRYPT_N must be an integer" in mock_error.call_args[0][0]

    def test_low_scrypt_n_warns(self, mocker: MockerFixture) -> None:
        mocker.patch("kleys.modes.resolve_encrypt_password", return_value="pw")
        mocker.patch("kleys.modes.crypto.scrypt_write_n", return_value=2**14)
        mocker.patch("kleys.modes.crypto.encrypt", return_value="encrypted")
        mock_warn = mocker.patch("kleys.modes.console.warn")
        mocker.patch("kleys.modes.kr.store")
        modes.store_content("K=v", "myapp", None, False)
        assert "below the default" in mock_warn.call_args[0][0]


class TestMigrationErrors:
    def test_memory_error_warns(self, mocker: MockerFixture) -> None:
        mocker.patch("kleys.modes.kr.lookup", return_value=_UNMARKED_V1)
        mocker.patch(
            "kleys.modes.resolve_decrypt_password",
            return_value="legacy-password",
        )
        mocker.patch("kleys.modes.crypto.decrypt", return_value="A=1")
        mocker.patch("kleys.modes.crypto.encrypt", side_effect=MemoryError)
        mock_warn = mocker.patch("kleys.modes.console.warn")
        assert modes._try_load_from_keyring("myapp", None, False) == "A=1"
        assert "could not upgrade" in mock_warn.call_args[0][0]

    def test_value_error_warns(self, mocker: MockerFixture) -> None:
        mocker.patch("kleys.modes.kr.lookup", return_value=_UNMARKED_V1)
        mocker.patch(
            "kleys.modes.resolve_decrypt_password",
            return_value="legacy-password",
        )
        mocker.patch("kleys.modes.crypto.decrypt", return_value="A=1")
        mocker.patch(
            "kleys.modes.crypto.encrypt",
            side_effect=ValueError("bad KLEYS_SCRYPT_N"),
        )
        mock_warn = mocker.patch("kleys.modes.console.warn")
        assert modes._try_load_from_keyring("myapp", None, False) == "A=1"
        assert "could not upgrade" in mock_warn.call_args[0][0]


class TestDispatchStdin:
    def test_stdin_mode_stores_and_runs(
        self, mocker: MockerFixture, mock_non_tty: None
    ) -> None:
        mocker.patch("kleys.modes.read_stdin_content", return_value="A=1")
        store = mocker.patch("kleys.modes.store_content")
        lookup = mocker.patch("kleys.modes.kr.lookup")
        mocker.patch("kleys.modes.setup_cleanup")
        with pytest.raises(SystemExit) as exc:
            modes.dispatch(
                command=["tool"],
                file=".env",
                app_name="testapp",
                source_mode=True,
                password=None,
                plaintext_mode=False,
                stdin_mode=True,
            )
        assert exc.value.code == 0
        store.assert_called_once_with("A=1", "testapp", None, False)
        lookup.assert_not_called()

    def test_stdin_mode_existing_file_requires_force(
        self,
        mocker: MockerFixture,
        tmp_path: Path,
        mock_non_tty: None,
    ) -> None:
        file = tmp_path / ".env"
        file.write_text("OLD=1\n")
        mocker.patch("kleys.modes.read_stdin_content", return_value="A=1")
        mocker.patch("kleys.modes.store_content")
        mocker.patch("kleys.modes.setup_cleanup")
        with pytest.raises(SystemExit) as exc:
            modes.dispatch(
                command=["tool"],
                file=str(file),
                app_name="testapp",
                source_mode=False,
                password=None,
                plaintext_mode=False,
                stdin_mode=True,
            )
        assert exc.value.code == 1
        assert file.read_text(encoding="utf-8") == "OLD=1\n"
