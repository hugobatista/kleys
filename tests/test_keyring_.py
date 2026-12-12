from __future__ import annotations

import os

import keyring
import pytest
from pytest_mock import MockerFixture

from kleys import keyring_ as kr


class _FileBackend:
    __module__ = "keyrings.alt.file"
    file_path = "/tmp/keyring_pass.cfg"


class _FileBackendNoPath:
    __module__ = "keyrings.alt.file"
    file_path = None


class _BrokenPath:
    __module__ = "keyrings.alt.file"

    @property
    def file_path(self) -> str:
        raise RuntimeError("no path")


class _NonStringPath:
    __module__ = "keyrings.alt.file"
    file_path = 123


class _FailBackend:
    __module__ = "keyring.backends.fail"


class _Chainer:
    __module__ = "keyring.backends.chainer"

    def __init__(self, backends: list[object]) -> None:
        self.backends = backends


class TestApplicationId:
    def test_sets_application_id_env(self) -> None:
        assert os.environ.get("KEYRING_PROPERTY_APPID") == "kleys"


class TestModuleAvailable:
    def test_true(self) -> None:
        assert kr._module_available("keyring") is True

    def test_false(self) -> None:
        assert kr._module_available("kleys_missing_module") is False

    def test_handles_error(self, mocker: MockerFixture) -> None:
        mocker.patch.object(
            kr.importlib.util, "find_spec", side_effect=ValueError("bad")
        )
        assert kr._module_available("anything") is False


class TestSecretServiceState:
    def test_unsupported_platform(self, mocker: MockerFixture) -> None:
        mocker.patch.object(kr.sys, "platform", "darwin")
        assert kr._secret_service_state() == "unsupported"

    def test_missing_secretstorage(self, mocker: MockerFixture) -> None:
        mocker.patch.object(kr.sys, "platform", "linux")
        mocker.patch.object(kr, "_module_available", return_value=False)
        assert kr._secret_service_state() == "missing"

    def test_unavailable_when_dbus_init_fails(
        self, mocker: MockerFixture
    ) -> None:
        mocker.patch.object(kr.sys, "platform", "linux")
        mocker.patch.object(kr, "_module_available", return_value=True)
        fake = mocker.MagicMock()
        fake.dbus_init.side_effect = RuntimeError("no bus")
        mocker.patch.object(kr.importlib, "import_module", return_value=fake)
        assert kr._secret_service_state() == "unavailable"

    def test_unavailable_when_no_provider(self, mocker: MockerFixture) -> None:
        mocker.patch.object(kr.sys, "platform", "linux")
        mocker.patch.object(kr, "_module_available", return_value=True)
        fake = mocker.MagicMock()
        fake.check_service_availability.return_value = False
        mocker.patch.object(kr.importlib, "import_module", return_value=fake)
        assert kr._secret_service_state() == "unavailable"

    def test_available(self, mocker: MockerFixture) -> None:
        mocker.patch.object(kr.sys, "platform", "linux")
        mocker.patch.object(kr, "_module_available", return_value=True)
        fake = mocker.MagicMock()
        fake.check_service_availability.return_value = True
        mocker.patch.object(kr.importlib, "import_module", return_value=fake)
        assert kr._secret_service_state() == "available"


class TestKeyringInstallHint:
    def test_available_state(self, mocker: MockerFixture) -> None:
        mocker.patch.object(
            kr, "_secret_service_state", return_value="available"
        )
        hint = kr.keyring_install_hint()
        assert "Secret Service provider is available" in hint
        assert "PYTHON_KEYRING_BACKEND" in hint
        assert "uvx" not in hint

    def test_missing_state(self, mocker: MockerFixture) -> None:
        mocker.patch.object(kr, "_secret_service_state", return_value="missing")
        hint = kr.keyring_install_hint()
        assert "SecretStorage is not installed" in hint
        assert "uvx --with secretstorage" in hint
        assert "uv tool install --force kleys --with secretstorage" in hint
        assert "apt install python3-secretstorage" in hint
        assert "system Python" in hint

    def test_unsupported_state(self, mocker: MockerFixture) -> None:
        mocker.patch.object(
            kr, "_secret_service_state", return_value="unsupported"
        )
        hint = kr.keyring_install_hint()
        assert "pip install keyrings.alt" in hint
        assert "apt install" not in hint

    def test_unavailable_state_mentions_install_methods(
        self, mocker: MockerFixture
    ) -> None:
        mocker.patch.object(
            kr, "_secret_service_state", return_value="unavailable"
        )
        hint = kr.keyring_install_hint()
        assert "uvx --with keyrings.alt" in hint
        assert 'uv tool install --force "kleys[headless]"' in hint
        assert 'pipx install --force "kleys[headless]"' in hint
        assert 'pip install "kleys[headless]"' in hint
        assert "apt installs packages for the system Python only" in hint
        assert "D-Bus session" in hint
        assert "GNOME Keyring/KWallet" in hint
        assert "docs/HEADLESS.md" in hint

    def test_unavailable_state_does_not_recommend_plain_pip_alt(
        self, mocker: MockerFixture
    ) -> None:
        mocker.patch.object(
            kr, "_secret_service_state", return_value="unavailable"
        )
        hint = kr.keyring_install_hint()
        assert "pip install keyrings.alt" not in hint


class TestKeyringUnavailableMessage:
    def test_includes_hint(self, mocker: MockerFixture) -> None:
        mocker.patch.object(
            kr, "_secret_service_state", return_value="unavailable"
        )
        message = kr.keyring_unavailable_message()
        assert "No keyring backend is available" in message
        assert "headless environments" in message
        assert "uvx --with keyrings.alt" in message


class TestLeafBackends:
    def test_single_backend(self) -> None:
        backend = _FileBackend()
        assert kr._leaf_backends(backend) == [backend]

    def test_chainer_flattens(self) -> None:
        first = _FileBackend()
        second = _FailBackend()
        chainer = _Chainer([first, _Chainer([second])])
        assert kr._leaf_backends(chainer) == [first, second]

    def test_empty_chainer_returns_itself(self) -> None:
        chainer = _Chainer([])
        assert kr._leaf_backends(chainer) == [chainer]


class TestBackendHelpers:
    def test_is_file_based(self) -> None:
        assert kr._is_file_based(_FileBackend()) is True
        assert kr._is_file_based(_FailBackend()) is False

    def test_is_fail_backend(self) -> None:
        assert kr._is_fail_backend(_FailBackend()) is True
        assert kr._is_fail_backend(_FileBackend()) is False

    def test_backend_label(self) -> None:
        assert kr._backend_label(_FileBackend()) == (
            "_FileBackend (keyrings.alt.file)"
        )

    def test_file_path(self) -> None:
        assert kr._file_backend_path(_FileBackend()) == (
            "/tmp/keyring_pass.cfg"
        )

    def test_file_path_none(self) -> None:
        assert kr._file_backend_path(_FileBackendNoPath()) is None

    def test_file_path_raises(self) -> None:
        assert kr._file_backend_path(_BrokenPath()) is None

    def test_file_path_non_string(self) -> None:
        assert kr._file_backend_path(_NonStringPath()) is None

    def test_is_usable(self) -> None:
        assert kr._is_usable(_FileBackend()) is True
        assert kr._is_usable(_FailBackend()) is False
        assert kr._is_usable(_Chainer([_FileBackend()])) is True
        assert kr._is_usable(_Chainer([_FailBackend()])) is False


class TestWarnIfFileBackend:
    def test_warns_once_with_path(self, mocker: MockerFixture) -> None:
        mocker.patch("keyring.get_keyring", return_value=_FileBackend())
        mock_warn = mocker.patch("kleys.keyring_.console.warn")
        kr._warn_if_file_backend()
        kr._warn_if_file_backend()
        mock_warn.assert_called_once()
        message = mock_warn.call_args[0][0]
        assert "file-backed keyring" in message
        assert "/tmp/keyring_pass.cfg" in message
        assert "docs/HEADLESS.md" in message

    def test_warns_without_path(self, mocker: MockerFixture) -> None:
        mocker.patch("keyring.get_keyring", return_value=_FileBackendNoPath())
        mock_warn = mocker.patch("kleys.keyring_.console.warn")
        kr._warn_if_file_backend()
        message = mock_warn.call_args[0][0]
        assert "file-backed keyring." in message

    def test_skips_system_backend(self, mocker: MockerFixture) -> None:
        mocker.patch("keyring.get_keyring", return_value=_FailBackend())
        mock_warn = mocker.patch("kleys.keyring_.console.warn")
        kr._warn_if_file_backend()
        mock_warn.assert_not_called()

    def test_skips_chainer_with_system_backend(
        self, mocker: MockerFixture
    ) -> None:
        chainer = _Chainer([_FileBackend(), _FailBackend()])
        mocker.patch("keyring.get_keyring", return_value=chainer)
        mock_warn = mocker.patch("kleys.keyring_.console.warn")
        kr._warn_if_file_backend()
        mock_warn.assert_not_called()

    def test_skips_when_get_keyring_fails(self, mocker: MockerFixture) -> None:
        mocker.patch("keyring.get_keyring", side_effect=RuntimeError("broken"))
        mock_warn = mocker.patch("kleys.keyring_.console.warn")
        kr._warn_if_file_backend()
        mock_warn.assert_not_called()


class TestDiagnose:
    def test_reports_file_backend(self, mocker: MockerFixture) -> None:
        mocker.patch("keyring.get_keyring", return_value=_FileBackend())
        mocker.patch.object(
            kr, "_secret_service_state", return_value="unavailable"
        )
        diag = kr.diagnose()
        assert diag.backend_usable is True
        assert diag.file_backed is True
        assert diag.file_path == "/tmp/keyring_pass.cfg"
        assert diag.backend_name == "_FileBackend (keyrings.alt.file)"
        assert diag.secret_service == "unavailable"

    def test_reports_mixed_chainer(self, mocker: MockerFixture) -> None:
        chainer = _Chainer([_FileBackend(), _FailBackend()])
        mocker.patch("keyring.get_keyring", return_value=chainer)
        mocker.patch.object(
            kr, "_secret_service_state", return_value="available"
        )
        diag = kr.diagnose()
        assert diag.backend_usable is True
        assert diag.file_backed is False
        assert diag.file_path == "/tmp/keyring_pass.cfg"
        assert "_FileBackend" in diag.backend_name
        assert "_FailBackend" in diag.backend_name

    def test_reports_fail_backend(self, mocker: MockerFixture) -> None:
        mocker.patch("keyring.get_keyring", return_value=_FailBackend())
        mocker.patch.object(
            kr, "_secret_service_state", return_value="unavailable"
        )
        diag = kr.diagnose()
        assert diag.backend_usable is False
        assert diag.file_backed is False
        assert diag.file_path is None

    def test_handles_get_keyring_error(self, mocker: MockerFixture) -> None:
        mocker.patch("keyring.get_keyring", side_effect=RuntimeError("broken"))
        mocker.patch.object(kr, "_secret_service_state", return_value="missing")
        mocker.patch.object(kr, "_module_available", return_value=False)
        diag = kr.diagnose()
        assert diag.backend_usable is False
        assert diag.backend_name == "<error: broken>"
        assert diag.secretstorage_installed is False
        assert diag.keyrings_alt_installed is False

    def test_reports_module_availability(self, mocker: MockerFixture) -> None:
        mocker.patch("keyring.get_keyring", return_value=_FileBackend())
        mocker.patch.object(
            kr, "_secret_service_state", return_value="available"
        )
        mocker.patch.object(kr, "_module_available", return_value=True)
        diag = kr.diagnose()
        assert diag.secretstorage_installed is True
        assert diag.keyrings_alt_installed is True


class TestStore:
    def test_stores_with_fixed_username(self, mocker: MockerFixture) -> None:
        kr.store("myapp", "secret-content")
        keyring.set_password.assert_called_once_with(
            "kleys:myapp", "secrets", "secret-content"
        )

    def test_raises_keyring_unavailable_on_error(
        self, mocker: MockerFixture
    ) -> None:
        mocker.patch.object(
            kr, "_secret_service_state", return_value="unavailable"
        )
        keyring.set_password.side_effect = keyring.errors.KeyringError("fail")
        with pytest.raises(kr.KeyringUnavailableError):
            kr.store("myapp", "secret")

    def test_raises_keyring_unavailable_on_backend_crash(
        self, mocker: MockerFixture
    ) -> None:
        mocker.patch.object(
            kr, "_secret_service_state", return_value="unavailable"
        )
        keyring.set_password.side_effect = OSError("dbus down")
        with pytest.raises(kr.KeyringUnavailableError):
            kr.store("myapp", "secret")


class TestLookup:
    def test_returns_value_when_found(self, mocker: MockerFixture) -> None:
        keyring.get_password.return_value = "found-secret"
        result = kr.lookup("myapp")
        assert result == "found-secret"
        keyring.get_password.assert_called_once_with("kleys:myapp", "secrets")

    def test_returns_none_when_missing(self) -> None:
        keyring.get_password.return_value = None
        result = kr.lookup("myapp")
        assert result is None

    def test_raises_when_keyring_unavailable(
        self, mocker: MockerFixture
    ) -> None:
        mocker.patch.object(
            kr, "_secret_service_state", return_value="unavailable"
        )
        keyring.get_password.side_effect = keyring.errors.KeyringError("fail")
        with pytest.raises(kr.KeyringUnavailableError):
            kr.lookup("myapp")

    def test_raises_when_backend_crashes(self, mocker: MockerFixture) -> None:
        mocker.patch.object(
            kr, "_secret_service_state", return_value="unavailable"
        )
        keyring.get_password.side_effect = OSError("dbus down")
        with pytest.raises(kr.KeyringUnavailableError):
            kr.lookup("myapp")


class TestDelete:
    def test_returns_true_when_deleted(self, mocker: MockerFixture) -> None:
        keyring.delete_password.return_value = True
        result = kr.delete("myapp")
        assert result is True
        keyring.delete_password.assert_called_once_with(
            "kleys:myapp", "secrets"
        )

    def test_returns_false_on_delete_error(self, mocker: MockerFixture) -> None:
        keyring.delete_password.side_effect = (
            keyring.errors.PasswordDeleteError("fail")
        )
        result = kr.delete("myapp")
        assert result is False

    def test_raises_when_backend_crashes(self, mocker: MockerFixture) -> None:
        mocker.patch.object(
            kr, "_secret_service_state", return_value="unavailable"
        )
        keyring.delete_password.side_effect = OSError("dbus down")
        with pytest.raises(kr.KeyringUnavailableError):
            kr.delete("myapp")


class TestSecretServiceTimeout:
    def test_timeout_returns_unavailable(self, mocker: MockerFixture) -> None:
        import threading

        release = threading.Event()

        def probe() -> str:
            release.wait(1)
            return "available"

        mocker.patch.object(kr, "_probe_secret_service", side_effect=probe)
        try:
            assert kr._secret_service_state(timeout=0.01) == "unavailable"
        finally:
            release.set()


class TestCallWithTimeout:
    def test_returns_value(self) -> None:
        result = kr._call_with_timeout(
            lambda: "ok", timeout=1, operation="test"
        )
        assert result == "ok"

    def test_propagates_exception(self) -> None:
        def fail() -> None:
            raise ValueError("bad")

        with pytest.raises(ValueError, match="bad"):
            kr._call_with_timeout(fail, timeout=1, operation="test")

    def test_timeout_raises(self) -> None:
        import threading

        release = threading.Event()
        try:
            with pytest.raises(
                kr.KeyringUnavailableError, match="did not respond"
            ):
                kr._call_with_timeout(
                    lambda: release.wait(1),
                    timeout=0.01,
                    operation="lookup",
                )
        finally:
            release.set()

    def test_timeout_mentions_background_for_writes(self) -> None:
        import threading

        release = threading.Event()
        try:
            with pytest.raises(
                kr.KeyringUnavailableError, match="may still complete"
            ):
                kr._call_with_timeout(
                    lambda: release.wait(1),
                    timeout=0.01,
                    operation="store",
                    may_complete=True,
                )
        finally:
            release.set()


class TestCallKeyring:
    def test_non_linux_calls_directly(self, mocker: MockerFixture) -> None:
        mocker.patch.object(kr.sys, "platform", "darwin")
        timeout = mocker.patch.object(kr, "_call_with_timeout")
        result = kr._call_keyring(lambda: "ok", timeout=1, operation="test")
        assert result == "ok"
        timeout.assert_not_called()


class TestKeyringOperationTimeout:
    def test_store_timeout_keeps_message(self, mocker: MockerFixture) -> None:
        import threading

        release = threading.Event()
        mocker.patch.object(kr, "_KEYRING_WRITE_TIMEOUT", 0.01)
        mocker.patch(
            "keyring.set_password",
            side_effect=lambda *args: release.wait(1),
        )
        try:
            with pytest.raises(kr.KeyringUnavailableError, match="store"):
                kr.store("myapp", "secret")
        finally:
            release.set()

    def test_lookup_timeout_keeps_message(self, mocker: MockerFixture) -> None:
        import threading

        release = threading.Event()
        mocker.patch.object(kr, "_KEYRING_READ_TIMEOUT", 0.01)
        mocker.patch(
            "keyring.get_password",
            side_effect=lambda *args: release.wait(1),
        )
        try:
            with pytest.raises(kr.KeyringUnavailableError, match="lookup"):
                kr.lookup("myapp")
        finally:
            release.set()

    def test_delete_timeout_keeps_message(self, mocker: MockerFixture) -> None:
        import threading

        release = threading.Event()
        mocker.patch.object(kr, "_KEYRING_WRITE_TIMEOUT", 0.01)
        mocker.patch(
            "keyring.delete_password",
            side_effect=lambda *args: release.wait(1),
        )
        try:
            with pytest.raises(kr.KeyringUnavailableError, match="delete"):
                kr.delete("myapp")
        finally:
            release.set()

    def test_diagnose_timeout_reports_error(
        self, mocker: MockerFixture
    ) -> None:
        import threading

        release = threading.Event()
        mocker.patch.object(kr, "_KEYRING_SELECT_TIMEOUT", 0.01)
        mocker.patch.object(
            kr, "_secret_service_state", return_value="unavailable"
        )
        mocker.patch(
            "keyring.get_keyring",
            side_effect=lambda: release.wait(1),
        )
        try:
            diag = kr.diagnose()
        finally:
            release.set()
        assert diag.backend_usable is False
        assert "did not respond" in diag.backend_name

    def test_warn_skips_on_timeout(self, mocker: MockerFixture) -> None:
        import threading

        release = threading.Event()
        mocker.patch.object(kr, "_KEYRING_SELECT_TIMEOUT", 0.01)
        mocker.patch(
            "keyring.get_keyring",
            side_effect=lambda: release.wait(1),
        )
        warn = mocker.patch("kleys.keyring_.console.warn")
        try:
            kr._warn_if_file_backend()
        finally:
            release.set()
        warn.assert_not_called()
