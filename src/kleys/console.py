def info(msg: str) -> None:
    import typer

    typer.secho(msg, fg=typer.colors.CYAN)


def success(msg: str) -> None:
    import typer

    typer.secho(msg, fg=typer.colors.GREEN)


def warn(msg: str) -> None:
    import typer

    typer.secho(msg, fg=typer.colors.YELLOW, err=True)


def error(msg: str) -> None:
    import typer

    typer.secho(msg, fg=typer.colors.RED, err=True)


def cmd(msg: str) -> None:
    import typer

    typer.secho(msg, fg=typer.colors.CYAN, bold=True)
