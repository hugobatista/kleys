import re
import sys

_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]")


def _escape_control(text: str) -> str:
    return _CONTROL.sub(lambda m: f"\\x{ord(m.group()):02x}", text)


def _safe(text: str, *, stderr: bool = False) -> str:
    stream = sys.stderr if stderr else sys.stdout
    if not stream.isatty():
        return text
    return _escape_control(text)


def info(msg: str) -> None:
    import typer

    typer.secho(_safe(msg), fg=typer.colors.CYAN)


def success(msg: str) -> None:
    import typer

    typer.secho(_safe(msg), fg=typer.colors.GREEN)


def warn(msg: str) -> None:
    import typer

    typer.secho(_safe(msg, stderr=True), fg=typer.colors.YELLOW, err=True)


def error(msg: str) -> None:
    import typer

    typer.secho(_safe(msg, stderr=True), fg=typer.colors.RED, err=True)


def cmd(msg: str) -> None:
    import typer

    typer.secho(_safe(msg), fg=typer.colors.CYAN, bold=True)
