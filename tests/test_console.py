from __future__ import annotations

import sys

import typer
from pytest_mock import MockerFixture

from kleys import console


class TestInfo:
    def test_calls_secho_with_cyan(self, mocker: MockerFixture) -> None:
        secho = mocker.patch("typer.secho")
        console.info("hello")
        secho.assert_called_once_with("hello", fg=typer.colors.CYAN)


class TestSuccess:
    def test_calls_secho_with_green(self, mocker: MockerFixture) -> None:
        secho = mocker.patch("typer.secho")
        console.success("done")
        secho.assert_called_once_with("done", fg=typer.colors.GREEN)


class TestWarn:
    def test_calls_secho_with_yellow(self, mocker: MockerFixture) -> None:
        secho = mocker.patch("typer.secho")
        console.warn("careful")
        secho.assert_called_once_with(
            "careful", fg=typer.colors.YELLOW, err=True
        )


class TestError:
    def test_calls_secho_with_red_and_err(self, mocker: MockerFixture) -> None:
        secho = mocker.patch("typer.secho")
        console.error("fail")
        secho.assert_called_once_with("fail", fg=typer.colors.RED, err=True)


class TestCmd:
    def test_secho_with_cyan_and_bold(self, mocker: MockerFixture) -> None:
        secho = mocker.patch("typer.secho")
        console.cmd("run")
        secho.assert_called_once_with("run", fg=typer.colors.CYAN, bold=True)


class TestSanitization:
    def test_escapes_controls_on_stdout_tty(
        self, mocker: MockerFixture
    ) -> None:
        mocker.patch.object(sys.stdout, "isatty", return_value=True)
        secho = mocker.patch("typer.secho")
        console.info("a\x1bb\r\nc\td\x07\x7f\x9b")
        secho.assert_called_once_with(
            "a\\x1bb\\x0d\nc\td\\x07\\x7f\\x9b",
            fg=typer.colors.CYAN,
        )

    def test_leaves_output_raw_when_piped(self, mocker: MockerFixture) -> None:
        mocker.patch.object(sys.stdout, "isatty", return_value=False)
        secho = mocker.patch("typer.secho")
        console.info("a\x1bb\r\nc\td")
        secho.assert_called_once_with("a\x1bb\r\nc\td", fg=typer.colors.CYAN)

    def test_escapes_controls_on_stderr_tty(
        self, mocker: MockerFixture
    ) -> None:
        mocker.patch.object(sys.stderr, "isatty", return_value=True)
        secho = mocker.patch("typer.secho")
        console.error("bad\x1bthing")
        secho.assert_called_once_with(
            "bad\\x1bthing", fg=typer.colors.RED, err=True
        )

    def test_warn_uses_stderr_tty(self, mocker: MockerFixture) -> None:
        mocker.patch.object(sys.stderr, "isatty", return_value=True)
        secho = mocker.patch("typer.secho")
        console.warn("warn\x07")
        secho.assert_called_once_with(
            "warn\\x07", fg=typer.colors.YELLOW, err=True
        )
