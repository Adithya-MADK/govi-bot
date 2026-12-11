import typer

app = typer.Typer(help="Govi Bot data jobs")


@app.callback()
def main() -> None:
    """Govi Bot data jobs."""
