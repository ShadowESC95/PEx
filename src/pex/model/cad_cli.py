"""PEx CAD import and OpenCASCADE operation commands."""
from __future__ import annotations

from pathlib import Path
import subprocess
import typer
from rich.table import Table
from rich.console import Console

from .cad import (
    CADError, build_boolean_script, execute_boolean_script,
    import_cad_asset, list_cad_assets,
)

app = typer.Typer(name="cad", help="Import and prepare STEP/IGES/BREP geometry with Gmsh OpenCASCADE.", no_args_is_help=True)
console = Console()


@app.command("import")
def cad_import(
    project: Path = typer.Argument(..., exists=True, file_okay=False),
    cad_file: Path = typer.Argument(..., exists=True, file_okay=True, dir_okay=False),
    name: str = typer.Option("", "--name"),
    assembly: str = typer.Option("Main assembly", "--assembly"),
    scale_to_m: float = typer.Option(1.0, "--scale-to-m", min=0.000000001),
    gmsh: str = typer.Option("", "--gmsh"),
    timeout_s: int = typer.Option(900, "--timeout-s", min=1, max=86400),
) -> None:
    """Import STEP/IGES/BREP to a project-local OpenCASCADE BREP asset."""
    try:
        item = import_cad_asset(
            project, cad_file, name=name or None, assembly=assembly,
            scale_to_m=scale_to_m, gmsh_executable=gmsh or None, timeout_s=timeout_s,
        )
    except (CADError, OSError) as exc:
        raise typer.BadParameter(str(exc)) from exc
    typer.echo(f"Imported CAD asset: {item['name']}")
    typer.echo(f"Asset ID: {item['id']}")
    typer.echo(f"Assembly: {item['assembly']}")
    typer.echo(f"Project BREP: {item['brep_project_path']}")
    typer.echo(f"Scale to metres: {item['scale_to_m']:g}")
    typer.echo("Review solids, shells, units and topology in Gmsh before assigning physics or named boundaries.")


@app.command("list")
def cad_list(project: Path = typer.Argument(..., exists=True, file_okay=False)) -> None:
    """List imported CAD assets and assembly labels."""
    try:
        items = list_cad_assets(project)
    except CADError as exc:
        raise typer.BadParameter(str(exc)) from exc
    if not items:
        typer.echo("No CAD assets registered. Use: pex cad import PROJECT FILE.step")
        return
    table = Table(title="PEx CAD Assets")
    for col in ("Name", "Assembly", "Format", "Scale to m", "Status"):
        table.add_column(col)
    for item in items:
        table.add_row(item["name"], item["assembly"], item["source_format"], f"{item['scale_to_m']:g}", item["status"])
    console.print(table)


@app.command("boolean-script")
def cad_boolean_script(
    project: Path = typer.Argument(..., exists=True, file_okay=False),
    assets: str = typer.Option(..., "--assets", help="Comma-separated CAD asset names or IDs to merge."),
    operation: str = typer.Option("fragment", "--operation", help="cut, union, intersection or fragment"),
    objects: str = typer.Option(..., "--objects", help="Object volume tags, comma-separated."),
    tools: str = typer.Option(..., "--tools", help="Tool volume tags, comma-separated."),
    name: str = typer.Option("boolean-result", "--name"),
    execute: bool = typer.Option(False, "--execute/--prepare-only"),
    gmsh: str = typer.Option("", "--gmsh"),
    timeout_s: int = typer.Option(900, "--timeout-s", min=1, max=86400),
) -> None:
    """Prepare or execute an explicit OpenCASCADE Boolean recipe.

    Volume tags are Gmsh elementary-entity tags after all selected assets are
    merged. Open the generated script in Gmsh and verify tags before execution.
    """
    try:
        parse = lambda value: [int(x.strip()) for x in value.split(",") if x.strip()]
        script = build_boolean_script(
            project, asset_refs=[x.strip() for x in assets.split(",") if x.strip()],
            operation=operation, object_volume_tags=parse(objects),
            tool_volume_tags=parse(tools), output_name=name,
        )
        typer.echo(f"Boolean recipe: {script}")
        typer.echo("Review merged entity tags in Gmsh before execution.")
        if execute:
            output = execute_boolean_script(project, script, output_name=name, gmsh_executable=gmsh or None, timeout_s=timeout_s)
            typer.echo(f"Boolean BREP: {output}")
            typer.echo("Topology and resulting regions still require engineering review.")
    except (CADError, ValueError, OSError) as exc:
        raise typer.BadParameter(str(exc)) from exc


@app.command("open")
def cad_open(
    project: Path = typer.Argument(..., exists=True, file_okay=False),
    asset: str = typer.Argument(..., help="CAD asset name or ID."),
    gmsh: str = typer.Option("", "--gmsh"),
) -> None:
    """Open an imported BREP in the Gmsh graphical application."""
    from .cad import get_cad_asset, find_gmsh
    try:
        item = get_cad_asset(project, asset)
        executable = find_gmsh(gmsh or None)
        path = Path(project).resolve() / item["brep_project_path"]
        subprocess.Popen([executable, str(path)])
    except (CADError, OSError) as exc:
        raise typer.BadParameter(str(exc)) from exc
    typer.echo(f"Opened {item['name']} in Gmsh.")
