from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from pytest_mock import MockerFixture

from kleys import cli


class TestParseOptions:
    def test_no_args_defaults(self) -> None:
        opts, cmd = cli._parse_options([])
        assert opts["file"] == ".env"
        assert opts["app_name"] is None
        assert opts["source_mode"] is False
        assert opts["password"] is None
        assert opts["plaintext_mode"] is False
        assert opts["force"] is False
        assert cmd == []

    def test_force_flag(self) -> None:
        opts, cmd = cli._parse_options(["--force", "tool"])
        assert opts["force"] is True
        assert cmd == ["tool"]

    def test_help_exits(self) -> None:
        with pytest.raises(SystemExit):
            cli._parse_options(["--help"])

    def test_help_h_exits(self) -> None:
        with pytest.raises(SystemExit):
            cli._parse_options(["-h"])

    def test_secrets_file_option(self) -> None:
        opts, cmd = cli._parse_options(
            ["--secrets-file", "custom.env", "run", "test"]
        )
        assert opts["file"] == "custom.env"
        assert cmd == ["run", "test"]

    def test_secrets_file_equals_syntax(self) -> None:
        opts, cmd = cli._parse_options(
            ["--secrets-file=custom.env", "run", "test"]
        )
        assert opts["file"] == "custom.env"
        assert cmd == ["run", "test"]

    def test_secrets_file_short(self) -> None:
        opts, cmd = cli._parse_options(["-f", "custom.env", "run"])
        assert opts["file"] == "custom.env"
        assert cmd == ["run"]

    def test_key_equals_syntax(self) -> None:
        opts, cmd = cli._parse_options(["--key=myapp", "run", "test"])
        assert opts["app_name"] == "myapp"
        assert cmd == ["run", "test"]

    def test_key_equals_no_command(self) -> None:
        opts, cmd = cli._parse_options(["--key=myapp"])
        assert opts["app_name"] == "myapp"
        assert cmd == []

    def test_key_equals_with_double_dash(self) -> None:
        opts, cmd = cli._parse_options(["--key=myapp", "--", "cat", ".env"])
        assert opts["app_name"] == "myapp"
        assert cmd == ["cat", ".env"]

    def test_key_option(self) -> None:
        opts, cmd = cli._parse_options(["--key", "myapp", "run", "test"])
        assert opts["app_name"] == "myapp"
        assert cmd == ["run", "test"]

    def test_key_short(self) -> None:
        opts, cmd = cli._parse_options(["-k", "myapp", "run"])
        assert opts["app_name"] == "myapp"
        assert cmd == ["run"]

    def test_export_flag(self) -> None:
        opts, cmd = cli._parse_options(["--export", "run"])
        assert opts["source_mode"] is True
        assert cmd == ["run"]

    def test_export_short(self) -> None:
        opts, cmd = cli._parse_options(["-e", "run"])
        assert opts["source_mode"] is True
        assert cmd == ["run"]

    def test_password_equals_syntax(self) -> None:
        opts, cmd = cli._parse_options(["--password=hunter2", "run"])
        assert opts["password"] == "hunter2"
        assert cmd == ["run"]

    def test_password_option(self) -> None:
        opts, cmd = cli._parse_options(["--password", "hunter2", "run"])
        assert opts["password"] == "hunter2"
        assert cmd == ["run"]

    def test_password_missing_value(self) -> None:
        with pytest.raises(SystemExit):
            cli._parse_options(["--password"])

    def test_password_eats_double_dash(self) -> None:
        opts, cmd = cli._parse_options(["--password", "--", "run"])
        assert opts["password"] == "--"
        assert cmd == ["run"]

    def test_unencrypted_flag(self) -> None:
        opts, cmd = cli._parse_options(["--unencrypted", "run"])
        assert opts["plaintext_mode"] is True
        assert cmd == ["run"]

    def test_unencrypted_short(self) -> None:
        opts, cmd = cli._parse_options(["-u", "run"])
        assert opts["plaintext_mode"] is True
        assert cmd == ["run"]

    def test_all_options(self) -> None:
        opts, cmd = cli._parse_options(
            [
                "--secrets-file",
                "secrets.env",
                "--key",
                "myapp",
                "--export",
                "--password",
                "p4ss",
                "--unencrypted",
                "command",
                "--arg",
                "value",
            ],
        )
        assert opts["file"] == "secrets.env"
        assert opts["app_name"] == "myapp"
        assert opts["source_mode"] is True
        assert opts["password"] == "p4ss"
        assert opts["plaintext_mode"] is True
        assert cmd == ["command", "--arg", "value"]

    def test_at_secrets_token_preserved(self) -> None:
        opts, cmd = cli._parse_options(["cmd", "--file", "@SECRETS@"])
        assert cmd == ["cmd", "--file", "@SECRETS@"]

    def test_external_args_with_flags(self) -> None:
        opts, cmd = cli._parse_options(["-e", "cmd", "arg1", "--flag", "val"])
        assert opts["source_mode"] is True
        assert cmd == ["cmd", "arg1", "--flag", "val"]

    def test_secrets_file_missing_value(self) -> None:
        with pytest.raises(SystemExit):
            cli._parse_options(["--secrets-file"])

    def test_key_missing_value(self) -> None:
        with pytest.raises(SystemExit):
            cli._parse_options(["--key"])

    def test_no_comand_returns_empty(self) -> None:
        opts, cmd = cli._parse_options(["--export"])
        assert cmd == []

    def test_key_equals_with_unknown_option_before_dd(self) -> None:
        opts, cmd = cli._parse_options(
            ["--key=endurain-renovate", "-export", "--", "cmd", "arg"]
        )
        assert opts["app_name"] == "endurain-renovate"
        assert cmd == ["-export", "--", "cmd", "arg"]

    def test_double_dash_separator(self) -> None:
        opts, cmd = cli._parse_options(["--key", "myapp", "--", "cat", ".env"])
        assert opts["app_name"] == "myapp"
        assert cmd == ["cat", ".env"]

    def test_double_dash_without_options(self) -> None:
        opts, cmd = cli._parse_options(["--", "cmd", "--arg"])
        assert cmd == ["cmd", "--arg"]

    def test_double_dash_no_command(self) -> None:
        opts, cmd = cli._parse_options(["--key", "x", "--"])
        assert opts["app_name"] == "x"
        assert cmd == []


class TestMainBlock:
    def test_main_block(self, mocker: MockerFixture) -> None:
        dispatch = mocker.patch("kleys.modes.dispatch")
        mocker.patch.object(sys, "argv", ["kleys", "echo", "hello"])
        ns = dict(vars(cli))
        ns["__name__"] = "__main__"
        exec(compile(open(cli.__file__).read(), cli.__file__, "exec"), ns)
        dispatch.assert_called_once()


class TestMain:
    def test_empty_command_exits(self, mocker: MockerFixture) -> None:
        mocker.patch("kleys.modes.dispatch")
        with pytest.raises(SystemExit) as exc:
            cli.main([])
        assert exc.value.code == 1

    def test_dispatch_called(self, mocker: MockerFixture) -> None:
        dispatch = mocker.patch("kleys.modes.dispatch")
        cli.main(["echo", "hello"])
        dispatch.assert_called_once_with(
            command=["echo", "hello"],
            file=".env",
            app_name=mocker.ANY,
            source_mode=False,
            password=None,
            plaintext_mode=False,
            force=False,
            stdin_mode=False,
        )

    def test_app_name_defaults_to_cwd(self, mocker: MockerFixture) -> None:
        dispatch = mocker.patch("kleys.modes.dispatch")
        cli.main(["run"])
        assert dispatch.call_args.kwargs["app_name"] != ""

    def test_all_options_passed_to_dispatch(
        self, mocker: MockerFixture
    ) -> None:
        dispatch = mocker.patch("kleys.modes.dispatch")
        cli.main(
            [
                "--secrets-file",
                "s.env",
                "--key",
                "myapp",
                "--export",
                "--password",
                "p@ss",
                "--unencrypted",
                "cmd",
                "--ext",
                "val",
            ]
        )
        kwargs = dispatch.call_args.kwargs
        assert kwargs["file"] == "s.env"
        assert kwargs["app_name"] == "myapp"
        assert kwargs["source_mode"] is True
        assert kwargs["password"] == "p@ss"
        assert kwargs["plaintext_mode"] is True
        assert kwargs["command"] == ["cmd", "--ext", "val"]


class TestParseLookupOptions:
    """Tests for _parse_lookup_options."""

    def test_no_args_defaults(self) -> None:
        opts = cli._parse_lookup_options([])
        assert opts == {"app_name": None, "password": None, "json": False}

    def test_key_equals_syntax(self) -> None:
        opts = cli._parse_lookup_options(["--key=myapp"])
        assert opts["app_name"] == "myapp"

    def test_key_option(self) -> None:
        opts = cli._parse_lookup_options(["--key", "myapp"])
        assert opts["app_name"] == "myapp"

    def test_key_short(self) -> None:
        opts = cli._parse_lookup_options(["-k", "myapp"])
        assert opts["app_name"] == "myapp"

    def test_password_equals_syntax(self) -> None:
        opts = cli._parse_lookup_options(["--password=hunter2"])
        assert opts["password"] == "hunter2"

    def test_password_option(self) -> None:
        opts = cli._parse_lookup_options(["--password", "hunter2"])
        assert opts["password"] == "hunter2"

    def test_help_exits(self) -> None:
        with pytest.raises(SystemExit):
            cli._parse_lookup_options(["--help"])

    def test_help_h_exits(self) -> None:
        with pytest.raises(SystemExit):
            cli._parse_lookup_options(["-h"])

    def test_unknown_option_exits(self) -> None:
        with pytest.raises(SystemExit):
            cli._parse_lookup_options(["--unknown"])

    def test_key_missing_value(self) -> None:
        with pytest.raises(SystemExit):
            cli._parse_lookup_options(["--key"])

    def test_password_missing_value(self) -> None:
        with pytest.raises(SystemExit):
            cli._parse_lookup_options(["--password"])

    def test_password_flag_not_consumed_as_value(self) -> None:
        with pytest.raises(SystemExit):
            cli._parse_lookup_options(["--password", "--json"])

    def test_key_flag_not_consumed_as_value(self) -> None:
        with pytest.raises(SystemExit):
            cli._parse_lookup_options(["--key", "--json"])

    def test_password_equals_json_literal(self) -> None:
        opts = cli._parse_lookup_options(["--password=--json"])
        assert opts["password"] == "--json"

    def test_password_warns_in_json_mode(self, mocker: MockerFixture) -> None:
        mock_warn = mocker.patch("kleys.cli.warn")
        cli._parse_lookup_options(["--json", "--password", "hunter2"])
        mock_warn.assert_called_once_with(cli._PASSWORD_WARNING)

    def test_json_flag(self) -> None:
        opts = cli._parse_lookup_options(["--json"])
        assert opts["json"] is True

    def test_json_flag_with_key(self) -> None:
        opts = cli._parse_lookup_options(["--key", "myapp", "--json"])
        assert opts["app_name"] == "myapp"
        assert opts["json"] is True


class TestParseClearOptions:
    """Tests for _parse_clear_options."""

    def test_no_args_defaults(self) -> None:
        opts = cli._parse_clear_options([])
        assert opts == {"app_name": None, "force": False}

    def test_key_equals_syntax(self) -> None:
        opts = cli._parse_clear_options(["--key=myapp"])
        assert opts["app_name"] == "myapp"

    def test_key_option(self) -> None:
        opts = cli._parse_clear_options(["--key", "myapp"])
        assert opts["app_name"] == "myapp"

    def test_key_short(self) -> None:
        opts = cli._parse_clear_options(["-k", "myapp"])
        assert opts["app_name"] == "myapp"

    def test_force_flag(self) -> None:
        opts = cli._parse_clear_options(["--force"])
        assert opts["force"] is True

    def test_help_exits(self) -> None:
        with pytest.raises(SystemExit):
            cli._parse_clear_options(["--help"])

    def test_help_h_exits(self) -> None:
        with pytest.raises(SystemExit):
            cli._parse_clear_options(["-h"])

    def test_unknown_option_exits(self) -> None:
        with pytest.raises(SystemExit):
            cli._parse_clear_options(["--unknown"])

    def test_key_missing_value(self) -> None:
        with pytest.raises(SystemExit):
            cli._parse_clear_options(["--key"])


class TestHandleLookup:
    """Tests for _handle_lookup."""

    def test_encrypted_found_decrypts_and_displays(
        self, mocker: MockerFixture
    ) -> None:
        mocker.patch(
            "kleys.keyring_.lookup",
            return_value="kleys-enc:v1:encrypted:b64==",
        )
        mocker.patch(
            "kleys.cli.resolve_decrypt_password", return_value="thepassword"
        )
        mocker.patch(
            "kleys.crypto.decrypt", return_value="KEY=value\nSECRET=123"
        )
        mock_info = mocker.patch("kleys.cli.info")

        cli._handle_lookup(["--key", "myapp"])

        mock_info.assert_called_once_with("KEY=value\nSECRET=123")

    def test_encrypted_found_no_password_exits(
        self, mocker: MockerFixture
    ) -> None:
        mocker.patch(
            "kleys.keyring_.lookup",
            return_value="kleys-enc:v1:encrypted:b64==",
        )
        mocker.patch("kleys.cli.resolve_decrypt_password", return_value=None)
        mock_error = mocker.patch("kleys.cli.error")

        with pytest.raises(SystemExit):
            cli._handle_lookup(["--key", "myapp"])

        mock_error.assert_called_once()
        assert "password" in mock_error.call_args[0][0].lower()

    def test_encrypted_found_decrypt_fails_exits(
        self, mocker: MockerFixture
    ) -> None:
        mocker.patch(
            "kleys.keyring_.lookup",
            return_value="kleys-enc:v1:encrypted:b64==",
        )
        mocker.patch(
            "kleys.cli.resolve_decrypt_password", return_value="thepassword"
        )
        mocker.patch("kleys.crypto.decrypt", return_value=None)
        mock_error = mocker.patch("kleys.cli.error")

        with pytest.raises(SystemExit):
            cli._handle_lookup(["--key", "myapp"])

        mock_error.assert_called_once()
        assert "decrypt" in mock_error.call_args[0][0].lower()

    def test_kdf_error_exits_with_hint(self, mocker: MockerFixture) -> None:
        mocker.patch(
            "kleys.keyring_.lookup",
            return_value="kleys-enc:v2:scrypt:131072:8:1:x:y:z",
        )
        mocker.patch(
            "kleys.cli.resolve_decrypt_password", return_value="thepassword"
        )
        mocker.patch(
            "kleys.crypto.decrypt",
            side_effect=cli.crypto.KdfError(
                "not enough memory. Lower KLEYS_SCRYPT_N and retry."
            ),
        )
        mock_error = mocker.patch("kleys.cli.error")

        with pytest.raises(SystemExit):
            cli._handle_lookup(["--key", "myapp"])

        assert "KLEYS_SCRYPT_N" in mock_error.call_args[0][0]

    def test_json_kdf_error_exits(
        self,
        mocker: MockerFixture,
        capsys,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        monkeypatch.delenv("KLEYS_PASSWORD", raising=False)
        mocker.patch(
            "kleys.keyring_.lookup",
            return_value="kleys-enc:v2:scrypt:131072:8:1:x:y:z",
        )
        mocker.patch(
            "kleys.crypto.decrypt",
            side_effect=cli.crypto.KdfError(
                "not enough memory. Lower KLEYS_SCRYPT_N and retry."
            ),
        )

        with pytest.raises(SystemExit) as exc:
            cli._handle_lookup(["--key", "myapp", "--json", "--password", "pw"])

        assert exc.value.code == 1
        out = capsys.readouterr().out
        payload = json.loads(out)
        assert payload["error"]["kind"] == "DECRYPT_FAILED"
        assert "KLEYS_SCRYPT_N" in payload["error"]["message"]

    def test_unknown_version_exits_with_specific_error(
        self, mocker: MockerFixture
    ) -> None:
        mocker.patch(
            "kleys.keyring_.lookup",
            return_value="kleys-enc:v3:encrypted:b64==",
        )
        resolve = mocker.patch("kleys.cli.resolve_decrypt_password")
        decrypt = mocker.patch("kleys.crypto.decrypt")
        mock_error = mocker.patch("kleys.cli.error")

        with pytest.raises(SystemExit):
            cli._handle_lookup(["--key", "myapp"])

        resolve.assert_not_called()
        decrypt.assert_not_called()
        mock_error.assert_called_once()
        message = mock_error.call_args[0][0].lower()
        assert "unsupported payload version" in message
        assert "newer kleys version" in message
        assert "corrupted" in message

    def test_v1_lookup_does_not_migrate(self, mocker: MockerFixture) -> None:
        mocker.patch(
            "kleys.keyring_.lookup",
            return_value="kleys-enc:v1:encrypted:b64==",
        )
        mocker.patch(
            "kleys.cli.resolve_decrypt_password", return_value="thepassword"
        )
        mocker.patch("kleys.crypto.decrypt", return_value="KEY=value")
        mocker.patch("kleys.cli.info")
        store = mocker.patch("kleys.cli.kr.store")

        cli._handle_lookup(["--key", "myapp"])

        store.assert_not_called()

    def test_plaintext_found_displays(self, mocker: MockerFixture) -> None:
        mocker.patch("kleys.keyring_.lookup", return_value="PLAIN=value")
        mock_info = mocker.patch("kleys.cli.info")

        cli._handle_lookup(["--key", "myapp"])

        mock_info.assert_called_once_with("PLAIN=value")

    def test_no_secrets_exits_with_error(self, mocker: MockerFixture) -> None:
        mocker.patch("kleys.keyring_.lookup", return_value=None)
        mock_warn = mocker.patch("kleys.cli.warn")

        with pytest.raises(SystemExit):
            cli._handle_lookup(["--key", "myapp"])

        mock_warn.assert_called_once()
        assert "No secrets found" in mock_warn.call_args[0][0]

    def test_json_plaintext_found(self, mocker: MockerFixture, capsys) -> None:
        mocker.patch(
            "kleys.keyring_.lookup",
            return_value="API_KEY=abc\n# comment\nEMPTY=\n",
        )

        cli._handle_lookup(["--key", "myapp", "--json"])

        out = capsys.readouterr().out
        assert json.loads(out) == {"secrets": {"API_KEY": "abc", "EMPTY": ""}}

    def test_json_encrypted_found_decrypts(
        self, mocker: MockerFixture, capsys
    ) -> None:
        mocker.patch(
            "kleys.keyring_.lookup",
            return_value="kleys-enc:v1:encrypted:b64==",
        )
        mocker.patch(
            "kleys.crypto.decrypt",
            return_value="KEY=value\nSECRET=123",
        )

        cli._handle_lookup(["--key", "myapp", "--json", "--password", "pw"])

        out = capsys.readouterr().out
        assert json.loads(out) == {"secrets": {"KEY": "value", "SECRET": "123"}}

    def test_json_password_from_env(
        self, mocker: MockerFixture, capsys, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("KLEYS_PASSWORD", "envpw")
        mocker.patch(
            "kleys.keyring_.lookup",
            return_value="kleys-enc:v1:encrypted:b64==",
        )
        decrypt = mocker.patch("kleys.crypto.decrypt", return_value="KEY=value")
        resolve = mocker.patch("kleys.cli.resolve_decrypt_password")

        cli._handle_lookup(["--key", "myapp", "--json"])

        decrypt.assert_called_once_with(mocker.ANY, "envpw", "myapp")
        resolve.assert_not_called()
        out = capsys.readouterr().out
        assert json.loads(out) == {"secrets": {"KEY": "value"}}

    def test_json_password_warns_on_stderr_without_prompt(
        self, mocker: MockerFixture, capsys, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.delenv("KLEYS_PASSWORD", raising=False)
        mocker.patch(
            "kleys.keyring_.lookup",
            return_value="kleys-enc:v1:encrypted:b64==",
        )
        mocker.patch("kleys.crypto.decrypt", return_value="KEY=value")
        resolve = mocker.patch("kleys.cli.resolve_decrypt_password")

        cli._handle_lookup(["--key", "myapp", "--json", "--password", "pw"])

        resolve.assert_not_called()
        captured = capsys.readouterr()
        assert captured.out == '{"secrets": {"KEY": "value"}}\n'
        assert "\x1b" not in captured.out
        assert "visible in process listings" in captured.err

    def test_json_no_secrets_exits(self, mocker: MockerFixture, capsys) -> None:
        mocker.patch("kleys.keyring_.lookup", return_value=None)
        mock_warn = mocker.patch("kleys.cli.warn")

        with pytest.raises(SystemExit) as exc:
            cli._handle_lookup(["--key", "myapp", "--json"])

        assert exc.value.code == 1
        mock_warn.assert_not_called()
        out = capsys.readouterr().out
        assert json.loads(out)["error"]["kind"] == "NO_SECRETS"

    def test_json_encrypted_no_password_exits(
        self, mocker: MockerFixture, capsys, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.delenv("KLEYS_PASSWORD", raising=False)
        mocker.patch(
            "kleys.keyring_.lookup",
            return_value="kleys-enc:v1:encrypted:b64==",
        )

        with pytest.raises(SystemExit) as exc:
            cli._handle_lookup(["--key", "myapp", "--json"])

        assert exc.value.code == 1
        out = capsys.readouterr().out
        assert json.loads(out)["error"]["kind"] == "NO_PASSWORD"

    def test_json_decrypt_fails_exits(
        self, mocker: MockerFixture, capsys, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.delenv("KLEYS_PASSWORD", raising=False)
        mocker.patch(
            "kleys.keyring_.lookup",
            return_value="kleys-enc:v1:encrypted:b64==",
        )
        mocker.patch("kleys.crypto.decrypt", return_value=None)

        with pytest.raises(SystemExit) as exc:
            cli._handle_lookup(
                ["--key", "myapp", "--json", "--password", "wrong"]
            )

        assert exc.value.code == 1
        out = capsys.readouterr().out
        assert json.loads(out)["error"]["kind"] == "DECRYPT_FAILED"

    def test_json_unknown_version_exits(
        self, mocker: MockerFixture, capsys
    ) -> None:
        mocker.patch(
            "kleys.keyring_.lookup",
            return_value="kleys-enc:v3:encrypted:b64==",
        )
        decrypt = mocker.patch("kleys.crypto.decrypt")

        with pytest.raises(SystemExit) as exc:
            cli._handle_lookup(["--key", "myapp", "--json"])

        assert exc.value.code == 1
        decrypt.assert_not_called()
        out = capsys.readouterr().out
        error = json.loads(out)["error"]
        assert error["kind"] == "UNSUPPORTED_VERSION"
        assert "unsupported payload version" in error["message"].lower()
        assert "newer kleys version" in error["message"].lower()
        assert "corrupted" in error["message"].lower()

    def test_json_backend_unavailable_exits(
        self, mocker: MockerFixture, capsys
    ) -> None:
        mocker.patch(
            "kleys.keyring_.lookup",
            side_effect=cli.kr.KeyringUnavailableError("keyring down"),
        )

        with pytest.raises(SystemExit) as exc:
            cli._handle_lookup(["--key", "myapp", "--json"])

        assert exc.value.code == 1
        payload = json.loads(capsys.readouterr().out)
        assert payload["error"]["kind"] == "BACKEND_UNAVAILABLE"
        assert "keyring down" in payload["error"]["message"]

    def test_text_backend_unavailable_exits(
        self, mocker: MockerFixture
    ) -> None:
        mocker.patch(
            "kleys.keyring_.lookup",
            side_effect=cli.kr.KeyringUnavailableError("keyring down"),
        )
        mock_error = mocker.patch("kleys.cli.error")

        with pytest.raises(SystemExit) as exc:
            cli._handle_lookup(["--key", "myapp"])

        assert exc.value.code == 1
        assert "keyring down" in mock_error.call_args[0][0]

    def test_json_unexpected_error_exits(
        self, mocker: MockerFixture, capsys
    ) -> None:
        mocker.patch(
            "kleys.keyring_.lookup",
            side_effect=RuntimeError("boom"),
        )

        with pytest.raises(SystemExit) as exc:
            cli._handle_lookup(["--key", "myapp", "--json"])

        assert exc.value.code == 1
        out = capsys.readouterr().out
        assert json.loads(out)["error"]["kind"] == "INTERNAL_ERROR"

    def test_text_unexpected_error_reraises(
        self, mocker: MockerFixture
    ) -> None:
        mocker.patch(
            "kleys.keyring_.lookup",
            side_effect=RuntimeError("boom"),
        )

        with pytest.raises(RuntimeError):
            cli._handle_lookup(["--key", "myapp"])

    def test_json_content_without_pairs(
        self, mocker: MockerFixture, capsys
    ) -> None:
        mocker.patch(
            "kleys.keyring_.lookup",
            return_value="not a pair\n# comment\n",
        )

        cli._handle_lookup(["--key", "myapp", "--json"])

        out = capsys.readouterr().out
        assert json.loads(out) == {"secrets": {}}


class TestHandleClear:
    """Tests for _handle_clear."""

    def test_deletes_entry(self, mocker: MockerFixture) -> None:
        mock_delete = mocker.patch("kleys.keyring_.delete", return_value=True)
        mock_success = mocker.patch("kleys.cli.success")

        cli._handle_clear(["--key", "myapp", "--force"])

        mock_success.assert_called_once_with("Deleted secrets for 'myapp'")
        mock_delete.assert_called_once_with("myapp")

    def test_nothing_to_delete_exits(self, mocker: MockerFixture) -> None:
        mocker.patch("kleys.keyring_.delete", return_value=False)
        mock_warn = mocker.patch("kleys.cli.warn")

        with pytest.raises(SystemExit):
            cli._handle_clear(["--key", "myapp", "--force"])

        mock_warn.assert_called_once()
        assert "No secrets found" in mock_warn.call_args[0][0]

    def test_backend_unavailable_exits(self, mocker: MockerFixture) -> None:
        mocker.patch(
            "kleys.keyring_.delete",
            side_effect=cli.kr.KeyringUnavailableError("keyring down"),
        )
        mock_error = mocker.patch("kleys.cli.error")

        with pytest.raises(SystemExit) as exc:
            cli._handle_clear(["--key", "myapp", "--force"])

        assert exc.value.code == 1
        assert "keyring down" in mock_error.call_args[0][0]

    def test_confirms_before_delete(self, mocker: MockerFixture) -> None:
        mocker.patch("sys.stdin.isatty", return_value=True)
        mocker.patch("typer.confirm", return_value=True)
        mocker.patch("kleys.keyring_.delete", return_value=True)
        mock_success = mocker.patch("kleys.cli.success")

        cli._handle_clear(["--key", "myapp"])

        mock_success.assert_called_once_with("Deleted secrets for 'myapp'")

    def test_cancelled_by_user(self, mocker: MockerFixture) -> None:
        mocker.patch("sys.stdin.isatty", return_value=True)
        mocker.patch("typer.confirm", return_value=False)
        mock_warn = mocker.patch("kleys.cli.warn")

        with pytest.raises(SystemExit):
            cli._handle_clear(["--key", "myapp"])

        mock_warn.assert_called_once_with("Clear cancelled.")

    def test_abort_confirmation(self, mocker: MockerFixture) -> None:
        import typer as _typer

        mocker.patch("sys.stdin.isatty", return_value=True)
        mocker.patch("typer.confirm", side_effect=_typer.Abort)
        mock_warn = mocker.patch("kleys.cli.warn")

        with pytest.raises(SystemExit):
            cli._handle_clear(["--key", "myapp"])

        mock_warn.assert_called_once_with("Clear cancelled.")

    def test_non_interactive_requires_force(
        self, mocker: MockerFixture
    ) -> None:
        mocker.patch("sys.stdin.isatty", return_value=False)
        mock_error = mocker.patch("kleys.cli.error")

        with pytest.raises(SystemExit):
            cli._handle_clear(["--key", "myapp"])

        mock_error.assert_called_once()
        assert "force" in mock_error.call_args[0][0].lower()


class TestParseStoreOptions:
    def test_no_args_defaults(self) -> None:
        opts = cli._parse_store_options([])
        assert opts["app_name"] is None
        assert opts["password"] is None
        assert opts["plaintext_mode"] is False
        assert opts["file"] is None
        assert opts["stdin"] is False
        assert opts["force"] is False

    def test_stdin_flag(self) -> None:
        opts = cli._parse_store_options(["--stdin"])
        assert opts["stdin"] is True

    def test_force_flag(self) -> None:
        opts = cli._parse_store_options(["--force"])
        assert opts["force"] is True

    def test_key_option(self) -> None:
        opts = cli._parse_store_options(["--key", "myapp"])
        assert opts["app_name"] == "myapp"

    def test_key_short(self) -> None:
        opts = cli._parse_store_options(["-k", "myapp"])
        assert opts["app_name"] == "myapp"

    def test_secrets_file_option(self) -> None:
        opts = cli._parse_store_options(["--secrets-file", "custom.env"])
        assert opts["file"] == "custom.env"

    def test_secrets_file_short(self) -> None:
        opts = cli._parse_store_options(["-f", "custom.env"])
        assert opts["file"] == "custom.env"

    def test_password_option(self) -> None:
        opts = cli._parse_store_options(["--password", "p4ss"])
        assert opts["password"] == "p4ss"

    def test_unencrypted_flag(self) -> None:
        opts = cli._parse_store_options(["--unencrypted"])
        assert opts["plaintext_mode"] is True

    def test_unencrypted_short(self) -> None:
        opts = cli._parse_store_options(["-u"])
        assert opts["plaintext_mode"] is True

    def test_help_exits(self) -> None:
        with pytest.raises(SystemExit):
            cli._parse_store_options(["--help"])

    def test_unknown_option_exits(self) -> None:
        with pytest.raises(SystemExit):
            cli._parse_store_options(["--unknown"])

    def test_key_missing_value(self) -> None:
        with pytest.raises(SystemExit):
            cli._parse_store_options(["--key"])


class TestHandleStore:
    def test_stores_from_file_after_confirmation(
        self, mocker: MockerFixture, mock_is_tty: None
    ) -> None:
        mocker.patch("os.path.exists", return_value=True)
        mock_offer = mocker.patch(
            "kleys.modes._offer_store_file", return_value=True
        )
        mock_remove = mocker.patch("os.remove")

        cli._handle_store(["--secrets-file", "custom.env"])

        mock_offer.assert_called_once_with(
            "custom.env", mocker.ANY, None, False
        )
        mock_remove.assert_called_once_with("custom.env")

    def test_stores_default_env_after_confirmation(
        self,
        mocker: MockerFixture,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        mock_is_tty: None,
    ) -> None:
        file = tmp_path / ".env"
        file.write_text("KEY=val\n")
        mock_offer = mocker.patch(
            "kleys.modes._offer_store_file", return_value=True
        )
        mock_remove = mocker.patch("os.remove")

        monkeypatch.chdir(tmp_path)
        cli._handle_store([])

        mock_offer.assert_called_once_with(".env", mocker.ANY, None, False)
        mock_remove.assert_called_once_with(".env")

    def test_declined_confirmation_pastes(
        self, mocker: MockerFixture, mock_is_tty: None
    ) -> None:
        mocker.patch("os.path.exists", return_value=True)
        mocker.patch("kleys.modes._offer_store_file", return_value=False)
        mocker.patch("kleys.modes.prompt_paste_content", return_value="PASTE=1")
        mock_store = mocker.patch("kleys.modes.store_content")
        mock_remove = mocker.patch("os.remove")

        cli._handle_store(["--secrets-file", "custom.env"])

        mock_store.assert_called_once_with("PASTE=1", mocker.ANY, None, False)
        mock_remove.assert_not_called()

    def test_secrets_file_missing_exits(self, mocker: MockerFixture) -> None:
        mocker.patch("os.path.exists", return_value=False)
        mock_error = mocker.patch("kleys.cli.error")

        with pytest.raises(SystemExit):
            cli._handle_store(["--secrets-file", "missing.env"])

        mock_error.assert_called_once()
        assert "File not found" in mock_error.call_args[0][0]

    def test_paste_when_no_file(
        self,
        mocker: MockerFixture,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        mocker.patch("kleys.modes.prompt_paste_content", return_value="PASTE=1")
        mock_store = mocker.patch("kleys.modes.store_content")
        mock_remove = mocker.patch("os.remove")

        monkeypatch.chdir(tmp_path)
        cli._handle_store([])

        mock_store.assert_called_once_with("PASTE=1", mocker.ANY, None, False)
        mock_remove.assert_not_called()

    def test_non_interactive_refuses_existing_file(
        self,
        mocker: MockerFixture,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        mock_non_tty: None,
    ) -> None:
        (tmp_path / ".env").write_text("LOCAL=1\n")
        mock_error = mocker.patch("kleys.cli.error")
        mock_offer = mocker.patch("kleys.modes._offer_store_file")
        mock_paste = mocker.patch("kleys.modes.prompt_paste_content")

        monkeypatch.chdir(tmp_path)
        with pytest.raises(SystemExit) as exc:
            cli._handle_store([])

        assert exc.value.code == 1
        message = mock_error.call_args[0][0]
        assert "--force" in message
        assert "--stdin" in message
        mock_offer.assert_not_called()
        mock_paste.assert_not_called()

    def test_stdin_reads_even_with_env(
        self,
        mocker: MockerFixture,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        mock_non_tty: None,
    ) -> None:
        dotenv = tmp_path / ".env"
        dotenv.write_text("LOCAL=1\n")
        mocker.patch("kleys.modes.read_stdin_content", return_value="PASTE=1")
        mock_store = mocker.patch("kleys.modes.store_content")
        mock_remove = mocker.patch("os.remove")

        monkeypatch.chdir(tmp_path)
        cli._handle_store(["--stdin"])

        mock_store.assert_called_once_with("PASTE=1", mocker.ANY, None, False)
        mock_remove.assert_not_called()
        assert dotenv.read_text() == "LOCAL=1\n"

    def test_stdin_conflicts_with_secrets_file(
        self, mocker: MockerFixture
    ) -> None:
        mock_error = mocker.patch("kleys.cli.error")
        with pytest.raises(SystemExit) as exc:
            cli._handle_store(["--stdin", "-f", "creds.env"])
        assert exc.value.code == 1
        assert "--stdin" in mock_error.call_args[0][0]

    def test_force_imports_secrets_file(
        self, mocker: MockerFixture, mock_non_tty: None
    ) -> None:
        mocker.patch("os.path.exists", return_value=True)
        mock_import = mocker.patch("kleys.modes.import_secrets_file")
        mock_remove = mocker.patch("os.remove")

        cli._handle_store(["--secrets-file", "creds.env", "--force"])

        mock_import.assert_called_once_with(
            "creds.env", mocker.ANY, None, False
        )
        mock_remove.assert_called_once_with("creds.env")

    def test_force_imports_default_env(
        self,
        mocker: MockerFixture,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        mock_non_tty: None,
    ) -> None:
        (tmp_path / ".env").write_text("LOCAL=1\n")
        mock_import = mocker.patch("kleys.modes.import_secrets_file")
        mock_remove = mocker.patch("os.remove")

        monkeypatch.chdir(tmp_path)
        cli._handle_store(["--force"])

        mock_import.assert_called_once_with(".env", mocker.ANY, None, False)
        mock_remove.assert_called_once_with(".env")


class TestHandleDoctor:
    def _diag(self, **overrides: Any) -> cli.kr.KeyringDiagnosis:
        defaults: dict[str, Any] = {
            "backend_name": "TestKeyring (test.module)",
            "backend_usable": True,
            "file_backed": False,
            "file_path": None,
            "secret_service": "available",
            "secretstorage_installed": True,
            "keyrings_alt_installed": True,
        }
        defaults.update(overrides)
        return cli.kr.KeyringDiagnosis(**defaults)

    def test_help_exits(self, capsys) -> None:
        with pytest.raises(SystemExit) as exc:
            cli._handle_doctor(["--help"])
        assert exc.value.code == 0
        assert "Usage: kleys doctor" in capsys.readouterr().out

    def test_help_short_exits(self) -> None:
        with pytest.raises(SystemExit) as exc:
            cli._handle_doctor(["-h"])
        assert exc.value.code == 0

    def test_unknown_option_exits(self, mocker: MockerFixture) -> None:
        mock_error = mocker.patch("kleys.cli.error")
        with pytest.raises(SystemExit) as exc:
            cli._handle_doctor(["--nope"])
        assert exc.value.code == 1
        assert "unknown option" in mock_error.call_args[0][0]

    def test_system_backend_exits_zero(
        self, mocker: MockerFixture, capsys
    ) -> None:
        mocker.patch("kleys.keyring_.diagnose", return_value=self._diag())
        with pytest.raises(SystemExit) as exc:
            cli._handle_doctor([])
        assert exc.value.code == 0
        out = capsys.readouterr().out
        assert "Backend:              TestKeyring" in out
        assert "File-backed:          no" in out
        assert "Recommendation: system keyring is available." in out

    def test_file_backend_exits_zero(
        self, mocker: MockerFixture, capsys
    ) -> None:
        mocker.patch(
            "kleys.keyring_.diagnose",
            return_value=self._diag(
                file_backed=True, file_path="/tmp/ring.cfg"
            ),
        )
        with pytest.raises(SystemExit) as exc:
            cli._handle_doctor([])
        assert exc.value.code == 0
        out = capsys.readouterr().out
        assert "File:                 /tmp/ring.cfg" in out
        assert "file-backed keyring in use" in out

    def test_unusable_backend_exits_one(
        self, mocker: MockerFixture, capsys
    ) -> None:
        mocker.patch(
            "kleys.keyring_.diagnose",
            return_value=self._diag(backend_usable=False),
        )
        mocker.patch(
            "kleys.keyring_.keyring_install_hint",
            return_value="INSTALL-HINT",
        )
        with pytest.raises(SystemExit) as exc:
            cli._handle_doctor([])
        assert exc.value.code == 1
        assert "INSTALL-HINT" in capsys.readouterr().out

    def test_json_output_keeps_stdout_clean_with_file_backend(
        self, mocker: MockerFixture, capsys
    ) -> None:
        class _FileBackend:
            __module__ = "keyrings.alt.file"
            file_path = "/tmp/ring.cfg"

        mocker.patch("keyring.get_keyring", return_value=_FileBackend())
        mocker.patch("keyring.get_password", return_value="TOKEN=abc")

        cli._handle_lookup(["--key", "myapp", "--json"])

        captured = capsys.readouterr()
        assert json.loads(captured.out) == {"secrets": {"TOKEN": "abc"}}
        assert "file-backed keyring" in captured.err


class TestMainRouting:
    """Tests for main() subcommand routing."""

    def test_empty_args_exits(self, mocker: MockerFixture) -> None:
        mock_run = mocker.patch("kleys.cli._handle_run")
        mock_lookup = mocker.patch("kleys.cli._handle_lookup")
        mock_clear = mocker.patch("kleys.cli._handle_clear")

        with pytest.raises(SystemExit) as exc:
            cli.main([])
        assert exc.value.code == 1
        mock_run.assert_not_called()
        mock_lookup.assert_not_called()
        mock_clear.assert_not_called()

    def test_help_exits(self, mocker: MockerFixture) -> None:
        mock_run = mocker.patch("kleys.cli._handle_run")
        mock_lookup = mocker.patch("kleys.cli._handle_lookup")
        mock_clear = mocker.patch("kleys.cli._handle_clear")

        with pytest.raises(SystemExit) as exc:
            cli.main(["--help"])
        assert exc.value.code == 0
        mock_run.assert_not_called()
        mock_lookup.assert_not_called()
        mock_clear.assert_not_called()

    def test_help_mentions_kdf_override(self, capsys) -> None:
        with pytest.raises(SystemExit) as exc:
            cli.main(["--help"])
        assert exc.value.code == 0
        assert "KLEYS_SCRYPT_N" in capsys.readouterr().out

    def test_version_exits(self, mocker: MockerFixture) -> None:
        mock_run = mocker.patch("kleys.cli._handle_run")
        mock_lookup = mocker.patch("kleys.cli._handle_lookup")
        mock_clear = mocker.patch("kleys.cli._handle_clear")

        with pytest.raises(SystemExit) as exc:
            cli.main(["--version"])
        assert exc.value.code == 0
        mock_run.assert_not_called()
        mock_lookup.assert_not_called()
        mock_clear.assert_not_called()

    def test_version_short_exits(self, mocker: MockerFixture) -> None:
        mock_run = mocker.patch("kleys.cli._handle_run")
        mock_lookup = mocker.patch("kleys.cli._handle_lookup")
        mock_clear = mocker.patch("kleys.cli._handle_clear")

        with pytest.raises(SystemExit) as exc:
            cli.main(["-V"])
        assert exc.value.code == 0
        mock_run.assert_not_called()
        mock_lookup.assert_not_called()
        mock_clear.assert_not_called()

    def test_run_subcommand(self, mocker: MockerFixture) -> None:
        mock_run = mocker.patch("kleys.cli._handle_run")
        mock_lookup = mocker.patch("kleys.cli._handle_lookup")
        mock_clear = mocker.patch("kleys.cli._handle_clear")

        cli.main(["run", "echo", "hello"])

        mock_run.assert_called_once_with(["echo", "hello"])
        mock_lookup.assert_not_called()
        mock_clear.assert_not_called()

    def test_lookup_subcommand(self, mocker: MockerFixture) -> None:
        mock_run = mocker.patch("kleys.cli._handle_run")
        mock_lookup = mocker.patch("kleys.cli._handle_lookup")
        mock_clear = mocker.patch("kleys.cli._handle_clear")

        cli.main(["lookup"])

        mock_lookup.assert_called_once_with([])
        mock_run.assert_not_called()
        mock_clear.assert_not_called()

    def test_show_alias(self, mocker: MockerFixture) -> None:
        mock_run = mocker.patch("kleys.cli._handle_run")
        mock_lookup = mocker.patch("kleys.cli._handle_lookup")
        mock_clear = mocker.patch("kleys.cli._handle_clear")

        cli.main(["show"])

        mock_lookup.assert_called_once_with([])
        mock_run.assert_not_called()
        mock_clear.assert_not_called()

    def test_clear_subcommand(self, mocker: MockerFixture) -> None:
        mock_run = mocker.patch("kleys.cli._handle_run")
        mock_lookup = mocker.patch("kleys.cli._handle_lookup")
        mock_clear = mocker.patch("kleys.cli._handle_clear")

        cli.main(["clear"])

        mock_clear.assert_called_once_with([])
        mock_run.assert_not_called()
        mock_lookup.assert_not_called()

    def test_list_alias(self, mocker: MockerFixture) -> None:
        mock_run = mocker.patch("kleys.cli._handle_run")
        mock_lookup = mocker.patch("kleys.cli._handle_lookup")
        mock_clear = mocker.patch("kleys.cli._handle_clear")

        cli.main(["list"])

        mock_lookup.assert_called_once_with([])
        mock_run.assert_not_called()
        mock_clear.assert_not_called()

    def test_lookup_alias(self, mocker: MockerFixture) -> None:
        mock_run = mocker.patch("kleys.cli._handle_run")
        mock_lookup = mocker.patch("kleys.cli._handle_lookup")
        mock_clear = mocker.patch("kleys.cli._handle_clear")

        cli.main(["lookup", "--key", "myapp"])

        mock_lookup.assert_called_once_with(["--key", "myapp"])
        mock_run.assert_not_called()
        mock_clear.assert_not_called()

    def test_store_subcommand(self, mocker: MockerFixture) -> None:
        mock_run = mocker.patch("kleys.cli._handle_run")
        mock_lookup = mocker.patch("kleys.cli._handle_lookup")
        mock_clear = mocker.patch("kleys.cli._handle_clear")
        mock_store = mocker.patch("kleys.cli._handle_store")

        cli.main(["store", "--key", "myapp"])

        mock_store.assert_called_once_with(["--key", "myapp"])
        mock_run.assert_not_called()
        mock_lookup.assert_not_called()
        mock_clear.assert_not_called()

    def test_add_alias(self, mocker: MockerFixture) -> None:
        mock_run = mocker.patch("kleys.cli._handle_run")
        mock_lookup = mocker.patch("kleys.cli._handle_lookup")
        mock_clear = mocker.patch("kleys.cli._handle_clear")
        mock_store = mocker.patch("kleys.cli._handle_store")

        cli.main(["add"])

        mock_store.assert_called_once_with([])
        mock_run.assert_not_called()
        mock_lookup.assert_not_called()
        mock_clear.assert_not_called()

    def test_delete_alias(self, mocker: MockerFixture) -> None:
        mock_run = mocker.patch("kleys.cli._handle_run")
        mock_lookup = mocker.patch("kleys.cli._handle_lookup")
        mock_clear = mocker.patch("kleys.cli._handle_clear")

        cli.main(["delete", "--key", "myapp", "--force"])

        mock_clear.assert_called_once_with(["--key", "myapp", "--force"])
        mock_run.assert_not_called()
        mock_lookup.assert_not_called()

    def test_rm_alias(self, mocker: MockerFixture) -> None:
        mock_run = mocker.patch("kleys.cli._handle_run")
        mock_lookup = mocker.patch("kleys.cli._handle_lookup")
        mock_clear = mocker.patch("kleys.cli._handle_clear")

        cli.main(["rm", "--key", "myapp", "--force"])

        mock_clear.assert_called_once_with(["--key", "myapp", "--force"])
        mock_run.assert_not_called()
        mock_lookup.assert_not_called()

    def test_doctor_subcommand(self, mocker: MockerFixture) -> None:
        mock_run = mocker.patch("kleys.cli._handle_run")
        mock_doctor = mocker.patch("kleys.cli._handle_doctor")

        cli.main(["doctor"])

        mock_doctor.assert_called_once_with([])
        mock_run.assert_not_called()

    def test_diagnose_alias(self, mocker: MockerFixture) -> None:
        mock_run = mocker.patch("kleys.cli._handle_run")
        mock_doctor = mocker.patch("kleys.cli._handle_doctor")

        cli.main(["diagnose", "--help"])

        mock_doctor.assert_called_once_with(["--help"])
        mock_run.assert_not_called()

    def test_help_mentions_keyring_section(self, capsys) -> None:
        with pytest.raises(SystemExit) as exc:
            cli.main(["--help"])
        assert exc.value.code == 0
        out = capsys.readouterr().out
        assert "Keyring:" in out
        assert "uvx --with keyrings.alt" in out
        assert "kleys[headless]" in out
        assert "kleys doctor" in out

    def test_backward_compat_treats_as_run(self, mocker: MockerFixture) -> None:
        mock_run = mocker.patch("kleys.cli._handle_run")
        mock_lookup = mocker.patch("kleys.cli._handle_lookup")
        mock_clear = mocker.patch("kleys.cli._handle_clear")

        cli.main(["echo", "hello"])

        mock_run.assert_called_once_with(["echo", "hello"])
        mock_lookup.assert_not_called()
        mock_clear.assert_not_called()

    def test_backward_compat_key_before_command(
        self, mocker: MockerFixture
    ) -> None:
        mock_run = mocker.patch("kleys.cli._handle_run")
        mock_lookup = mocker.patch("kleys.cli._handle_lookup")
        mock_clear = mocker.patch("kleys.cli._handle_clear")

        cli.main(["--key", "app", "--", "echo", "hello"])

        mock_run.assert_called_once_with(
            ["--key", "app", "--", "echo", "hello"]
        )
        mock_lookup.assert_not_called()
        mock_clear.assert_not_called()


class TestImportGraph:
    def test_help_path_does_not_import_heavy_modules(self) -> None:
        source = Path(__file__).resolve().parents[1] / "src"
        code = (
            "import sys\n"
            "import kleys.cli\n"
            "heavy = [\n"
            "    name\n"
            "    for name in ('typer', 'cryptography', 'keyring')\n"
            "    if name in sys.modules\n"
            "]\n"
            "if heavy:\n"
            "    raise SystemExit('imported: ' + ', '.join(heavy))\n"
        )
        env = os.environ.copy()
        env["PYTHONPATH"] = str(source)
        proc = subprocess.Popen(
            [sys.executable, "-c", code],
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        _, err = proc.communicate()
        assert proc.returncode == 0, err.decode()


class TestRunStdinOption:
    def test_parse_stdin(self) -> None:
        opts, command = cli._parse_options(["--stdin", "run"])
        assert opts["stdin_mode"] is True
        assert command == ["run"]

    def test_main_passes_stdin_mode(self, mocker: MockerFixture) -> None:
        dispatch = mocker.patch("kleys.modes.dispatch")
        cli.main(["run", "--stdin", "--", "echo"])
        assert dispatch.call_args.kwargs["stdin_mode"] is True
