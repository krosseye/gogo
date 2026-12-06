import json
from datetime import datetime
from pathlib import Path
from typing import Annotated

import typer
from godotkit.engine import utils
from godotkit.project import GodotProject, VersionFileError
from rich.markup import escape

from gogo.core import engines, launcher, projects

from .shared import print_error, print_table, print_warning

project_app = typer.Typer(
    name="project",
    help="[bold blue]Manage Godot projects.[/bold blue]",
    short_help="Manage projects.",
)


@project_app.command("list")
def project_list(
    output_json: Annotated[bool, typer.Option("--json", help="Output JSON.")] = False,
) -> None:
    """List the projects registered in GoGo."""
    try:
        entries = projects.load()
    except OSError as error:
        print_error(escape(f"Couldn't read the project list: {error}"))

    if output_json:
        items = [
            {
                "path": str(entry.path),
                "favourite": entry.favourite,
                "last_opened": entry.last_opened,
            }
            for entry in entries
        ]
        typer.echo(json.dumps({"projects": items}, indent=2))
        return

    if not entries:
        print_warning("No projects registered in GoGo.")
        return

    print_table(
        ["Project Folder", "Favourite", "Last Opened"],
        [
            (
                escape(str(entry.path)),
                "Yes" if entry.favourite else "No",
                f"{datetime.fromtimestamp(entry.last_opened):%Y-%m-%d %H:%M}"
                if entry.last_opened is not None
                else "Never",
            )
            for entry in entries
        ],
    )


@project_app.command("open")
def project_open(
    path: Annotated[
        Path, typer.Argument(help="A registered folder or project.godot file.")
    ],
) -> None:
    """Open a registered project with its pinned Godot version."""
    try:
        entry = projects.find(path)
    except (OSError, RuntimeError) as error:
        print_error(escape(f"Couldn't look up the project: {error}"))
    if entry is None:
        print_error(
            escape(f"Project isn't registered: {path}. Import it in GoGo first.")
        )

    try:
        project = GodotProject(entry.project_file)
    except VersionFileError as error:
        print_error(
            escape(f"Couldn't read the engine pin: {error}. Repair it in GoGo.")
        )
    except (OSError, ValueError) as error:
        print_error(escape(f"Couldn't read the project: {error}"))

    version = project.engine_version
    if version is None:
        print_error("This project has no pinned engine version. Choose one in GoGo.")

    try:
        engine_dir = engines.list_installed(strict=True).get(str(version))
        if engine_dir is None:
            print_error(
                f"Godot {version} isn't installed. Run: gogo engine install {version}"
            )
        binary = utils.find_binary(engine_dir)
    except OSError as error:
        print_error(escape(f"Couldn't locate Godot {version}: {error}"))
    if binary is None:
        print_error(f"Couldn't find the Godot executable for {version}.")

    name = project.name or projects.UNNAMED_PROJECT
    try:
        log = launcher.start_project(binary, project.file_path, name)
    except OSError as error:
        print_error(escape(f"Couldn't open {name}: {error}"))

    try:
        projects.mark_opened(entry.path)
    except OSError as error:
        print_warning(escape(f"Couldn't save the last-opened time: {error}"))
    typer.echo(f"Opened {name} with Godot {version}.")
    typer.echo(f"Output goes to {log}")
