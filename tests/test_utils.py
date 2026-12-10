from __future__ import annotations

import os
import sys

import pytest

from kleys import utils


class TestParseEnv:
    def test_simple_key_value(self) -> None:
        assert utils.parse_env("KEY=value") == {"KEY": "value"}

    def test_multi_line(self) -> None:
        content = "A=1\nB=2\nC=3"
        assert utils.parse_env(content) == {"A": "1", "B": "2", "C": "3"}

    def test_skips_comments(self) -> None:
        content = "# comment\nKEY=val\n# another"
        assert utils.parse_env(content) == {"KEY": "val"}

    def test_skips_empty_lines(self) -> None:
        content = "\n\nKEY=val\n\n"
        assert utils.parse_env(content) == {"KEY": "val"}

    def test_skips_lines_without_equals(self) -> None:
        content = "KEY=val\nINVALID\nOTHER=thing"
        assert utils.parse_env(content) == {"KEY": "val", "OTHER": "thing"}

    def test_value_contains_equals(self) -> None:
        content = "URL=postgres://user:pass@host/db?ssl=true"
        assert utils.parse_env(content) == {
            "URL": "postgres://user:pass@host/db?ssl=true"
        }

    def test_strips_whitespace(self) -> None:
        content = "  KEY  =  value  "
        assert utils.parse_env(content) == {"KEY": "value"}

    def test_duplicate_keys_last_wins(self) -> None:
        content = "KEY=first\nKEY=second"
        assert utils.parse_env(content) == {"KEY": "second"}

    def test_empty_content(self) -> None:
        assert utils.parse_env("") == {}

    def test_only_comments_and_blank(self) -> None:
        content = "# comment\n\n# another\n"
        assert utils.parse_env(content) == {}


class TestCreateTempEnv:
    def test_creates_file_with_content(self) -> None:
        path = utils.create_temp_env("KEY=value\n")
        assert os.path.exists(path)
        with open(path, encoding="utf-8") as f:
            assert f.read() == "KEY=value\n"

    def test_round_trips_non_ascii(self) -> None:
        path = utils.create_temp_env("PASSWORD=p\u00e3ssw\u00f6rd\n")
        with open(path, encoding="utf-8") as f:
            assert f.read() == "PASSWORD=p\u00e3ssw\u00f6rd\n"

    @pytest.mark.skipif(
        sys.platform == "win32",
        reason="chmod semantics differ on Windows",
    )
    def test_sets_600_permissions(self) -> None:
        path = utils.create_temp_env("SECRET=x\n")
        mode = os.stat(path).st_mode & 0o777
        assert mode == 0o600

    def test_skips_fchmod_on_windows(self, mocker, tmp_path) -> None:
        mocker.patch("sys.platform", "win32")
        fchmod = mocker.patch("os.fchmod")
        path = tmp_path / ".env"
        utils.create_temp_env("SECRET=x\n", str(path))
        assert path.exists()
        fchmod.assert_not_called()

    def test_forces_600_on_existing_file(self, tmp_path) -> None:
        path = tmp_path / ".env"
        path.write_text("OLD=1\n", encoding="utf-8")
        os.chmod(path, 0o644)
        utils.create_temp_env("SECRET=x\n", str(path))
        mode = os.stat(path).st_mode & 0o777
        assert mode == 0o600
        assert path.read_text(encoding="utf-8") == "SECRET=x\n"

    @pytest.mark.skipif(
        sys.platform == "win32",
        reason="symlink creation needs privileges on Windows",
    )
    def test_refuses_to_write_through_symlink(self, tmp_path) -> None:
        target = tmp_path / "target"
        target.write_text("original\n", encoding="utf-8")
        link = tmp_path / ".env"
        link.symlink_to(target)
        with pytest.raises(utils.SecretsFileError, match="symlink"):
            utils.create_temp_env("SECRET=x\n", str(link))
        assert target.read_text(encoding="utf-8") == "original\n"

    @pytest.mark.skipif(
        sys.platform == "win32",
        reason="symlink creation needs privileges on Windows",
    )
    def test_refuses_to_read_through_symlink(self, tmp_path) -> None:
        target = tmp_path / "target"
        target.write_text("original\n", encoding="utf-8")
        link = tmp_path / ".env"
        link.symlink_to(target)
        with pytest.raises(utils.SecretsFileError, match="symlink"):
            utils.read_secrets_file(str(link))

    @pytest.mark.skipif(
        sys.platform == "win32",
        reason="/dev/null and FIFOs are POSIX-specific",
    )
    def test_refuses_non_regular_file_on_write(self) -> None:
        with pytest.raises(utils.SecretsFileError, match="non-regular"):
            utils.create_temp_env("SECRET=x\n", os.devnull)

    @pytest.mark.skipif(
        sys.platform == "win32",
        reason="/dev/null and FIFOs are POSIX-specific",
    )
    def test_refuses_non_regular_file_on_read(self) -> None:
        with pytest.raises(utils.SecretsFileError, match="non-regular"):
            utils.read_secrets_file(os.devnull)

    @pytest.mark.skipif(
        sys.platform == "win32",
        reason="/dev/null and FIFOs are POSIX-specific",
    )
    def test_refuses_fifo_on_read(self, tmp_path) -> None:
        path = tmp_path / ".env"
        os.mkfifo(path)
        with pytest.raises(utils.SecretsFileError, match="non-regular"):
            utils.read_secrets_file(str(path))

    def test_fstat_error_raises(self, mocker, tmp_path) -> None:
        path = tmp_path / ".env"
        path.write_text("K=v\n", encoding="utf-8")
        real_fstat = os.fstat
        calls = 0

        def flaky_fstat(fd: int) -> os.stat_result:
            nonlocal calls
            calls += 1
            if calls == 1:
                raise OSError(5, "I/O error")
            return real_fstat(fd)

        mocker.patch("os.fstat", side_effect=flaky_fstat)
        with pytest.raises(utils.SecretsFileError, match="could not read"):
            utils.read_secrets_file(str(path))

    def test_write_error_raises(self, tmp_path) -> None:
        path = tmp_path / "missing" / ".env"
        with pytest.raises(utils.SecretsFileError, match="could not write"):
            utils.create_temp_env("SECRET=x\n", str(path))

    def test_read_error_raises(self, tmp_path) -> None:
        path = tmp_path / "missing.env"
        with pytest.raises(utils.SecretsFileError, match="could not read"):
            utils.read_secrets_file(str(path))

    def test_refuses_directory(self, tmp_path) -> None:
        with pytest.raises(utils.SecretsFileError, match="non-regular"):
            utils.read_secrets_file(str(tmp_path))

    def test_read_error_inside_file_raises(self, mocker, tmp_path) -> None:
        path = tmp_path / ".env"
        path.write_text("K=v\n", encoding="utf-8")

        class BadFile:
            def __init__(self, fd: int) -> None:
                self.fd = fd

            def __enter__(self) -> BadFile:
                return self

            def __exit__(self, *exc: object) -> None:
                os.close(self.fd)

            def read(self) -> str:
                raise OSError(5, "I/O error")

        mocker.patch("os.fdopen", side_effect=lambda fd, **kw: BadFile(fd))
        with pytest.raises(utils.SecretsFileError, match="could not read"):
            utils.read_secrets_file(str(path))

    def test_mkstemp_error_raises(self, mocker) -> None:
        mocker.patch(
            "tempfile.mkstemp",
            side_effect=OSError(28, "No space left on device"),
        )
        with pytest.raises(utils.SecretsFileError, match="could not create"):
            utils.create_temp_env("SECRET=x\n")

    def test_fchmod_error_raises(self, mocker, tmp_path) -> None:
        mocker.patch("sys.platform", "linux")
        mocker.patch("os.fchmod", side_effect=OSError(5, "I/O error"))
        with pytest.raises(utils.SecretsFileError, match="could not write"):
            utils.create_temp_env("SECRET=x\n", str(tmp_path / ".env"))

    def test_reads_content(self, tmp_path) -> None:
        path = tmp_path / ".env"
        path.write_text("PASSWORD=p\u00e3ssw\u00f6rd\n", encoding="utf-8")
        assert (
            utils.read_secrets_file(str(path))
            == "PASSWORD=p\u00e3ssw\u00f6rd\n"
        )

    def test_creates_tracked_path(self) -> None:
        utils.reset_cleanup_state()
        path = utils.create_temp_env("DATA=xyz\n")
        assert utils.get_temp_path() == path


class TestCleanup:
    def test_removes_temp_file(self) -> None:
        utils.reset_cleanup_state()
        path = utils.create_temp_env("clean=me\n")
        assert os.path.exists(path)
        utils._cleanup()
        assert not os.path.exists(path)
        assert utils.get_temp_path() is None

    def test_idempotent_when_no_file(self) -> None:
        utils.reset_cleanup_state()
        utils._cleanup()
        assert utils.get_temp_path() is None

    def test_handles_missing_file_gracefully(self) -> None:
        utils.reset_cleanup_state()
        path = utils.create_temp_env("gone=soon\n")
        os.remove(path)
        utils._cleanup()
        assert utils.get_temp_path() is None

    def test_handles_deleted_between_checks(self, mocker) -> None:
        utils.reset_cleanup_state()
        path = utils.create_temp_env("race=condition\n")
        original_exists = os.path.exists

        def exists_second_call(p):
            if p == path:
                return False
            return original_exists(p)

        mocker.patch("os.path.exists", side_effect=exists_second_call)
        utils._cleanup()

    def test_handles_oserror_on_remove(self, mocker) -> None:
        utils.reset_cleanup_state()
        utils.create_temp_env("error=test\n")
        mocker.patch("os.remove", side_effect=OSError("permission denied"))
        utils._cleanup()
        assert utils.get_temp_path() is None


class TestSignalHandler:
    def test_exits_with_128_plus_signum(self) -> None:
        utils.reset_cleanup_state()
        path = utils.create_temp_env("signal=test\n")
        assert os.path.exists(path)
        with pytest.raises(SystemExit) as exc:
            utils._signal_handler(2, None)
        assert exc.value.code == 130
        assert not os.path.exists(path)

    def test_cleanup_before_exit(self) -> None:
        utils.reset_cleanup_state()
        path = utils.create_temp_env("before=exit\n")
        with pytest.raises(SystemExit):
            utils._signal_handler(15, None)
        assert not os.path.exists(path)


class TestSetupCleanup:
    def test_registers_atexit(self, mocker) -> None:
        atexit_register = mocker.patch("atexit.register")
        signal_signal = mocker.patch("signal.signal")
        utils.setup_cleanup()
        atexit_register.assert_called_once_with(utils._cleanup)
        if sys.platform == "win32":
            signal_signal.assert_called_once_with(2, utils._signal_handler)
        else:
            signal_signal.assert_any_call(15, utils._signal_handler)

    def test_registers_signal_sigint(self, mocker) -> None:
        mocker.patch("atexit.register")
        signal_signal = mocker.patch("signal.signal")
        utils.setup_cleanup()
        signal_signal.assert_any_call(2, utils._signal_handler)

    def test_registers_signal_sigterm_on_unix(self, mocker) -> None:
        mocker.patch("atexit.register")
        mocker.patch("sys.platform", "linux")
        signal_signal = mocker.patch("signal.signal")
        utils.setup_cleanup()
        signal_signal.assert_any_call(15, utils._signal_handler)


class TestResetCleanupState:
    def test_clears_path(self) -> None:
        utils.create_temp_env("data\n")
        assert utils.get_temp_path() is not None
        utils.reset_cleanup_state()
        assert utils.get_temp_path() is None
