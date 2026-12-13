"""Terminal solver capability catalog, discovery and compatibility screening."""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

import typer
from rich.console import Console
from rich.table import Table

from pex.physics.service import (
    PhysicsServiceError, load_config, load_solver_selection, save_solver_selection,
    validate_physics_project,
)
from .registry import ADAPTERS, COUPLING_BACKENDS, get_adapter, probe_adapter
from pex.physics.schema import SolverSelection

app = typer.Typer(name="solver", help="Discover solver tools and screen project/adapter compatibility.", no_args_is_help=True)
console = Console()


@app.command("catalog")
def catalog() -> None:
    """List solver families, declared native capabilities and PEx mapping status."""
    table = Table(title="PEx Solver Adapter Catalogue")
    for column in ("Adapter ID", "Solver", "Version family", "Native candidates", "PEx integration"):
        table.add_column(column)
    for key, item in ADAPTERS.items():
        table.add_row(key, item.display_name, item.version_family, ", ".join(item.native_physics), item.integration_status)
    console.print(table)
    typer.echo("Native solver functionality and PEx canonical-model mapping are separate. See the evidence/limits before handoff.")


@app.command("coupling-catalog")
def coupling_catalog() -> None:
    """List coupling backends and the extent of PEx integration."""
    table = Table(title="PEx Coupling Backend Catalogue")
    for column in ("Backend", "Integration", "Schemes", "Mapping methods"):
        table.add_column(column)
    for key, item in COUPLING_BACKENDS.items():
        table.add_row(
            f"{item['display_name']} ({key})",
            item["integration_status"],
            ", ".join(item["schemes"]) or "—",
            ", ".join(item["mapping_methods"]) or "—",
        )
    console.print(table)
    typer.echo("Coupling definitions are metadata only; no participant adapters or coupling configuration files are generated.")


@app.command("probe")
def probe(adapter: str = typer.Option("", "--adapter", help="Optional adapter ID; omit to probe all.")) -> None:
    """Discover executable paths only; does not execute solver calculations."""
    keys = [adapter] if adapter else list(ADAPTERS)
    for key in keys:
        try:
            result = probe_adapter(key)
        except KeyError as exc:
            raise typer.BadParameter(str(exc)) from exc
        typer.echo(f"\n{result['display_name']} ({key})")
        for executable in result["executables"]:
            status = "FOUND" if executable["available"] else "NOT FOUND"
            typer.echo(f"  {status}: {executable['command']} {executable['path'] or ''}")
        if result.get("detected_version"):
            typer.echo(f"  Detected version: {result['detected_version']}")
        typer.echo(f"  PEx integration: {result['integration_status']}")
        typer.echo(f"  Scope: {result['probe_scope']}")


@app.command("select")
def select(
    project: Path = typer.Argument(..., exists=True, file_okay=False),
    adapter: str = typer.Option(..., "--adapter"),
    executable: str = typer.Option("", "--executable"),
    version: str = typer.Option("", "--version"),
    notes: str = typer.Option("", "--notes"),
) -> None:
    """Select a solver profile for this project; selection does not enable execution."""
    try:
        profile = get_adapter(adapter)
    except KeyError as exc:
        raise typer.BadParameter(str(exc)) from exc
    current = load_solver_selection(project)
    current.adapter_id = adapter
    current.executable_override = executable
    current.version_override = version
    current.selected_utc = datetime.now(timezone.utc).isoformat()
    current.notes = notes
    path = save_solver_selection(project, current)
    typer.echo(f"Selected: {profile.display_name} ({adapter})")
    typer.echo(f"Saved: {path}")
    typer.echo("No solver input or execution has been enabled by this selection.")


@app.command("check")
def check(project: Path = typer.Argument(..., exists=True, file_okay=False)) -> None:
    """Screen current physics against the selected solver catalogue entry."""
    try:
        report = validate_physics_project(project)
    except PhysicsServiceError as exc:
        raise typer.BadParameter(str(exc)) from exc
    compatibility = report["compatibility"]
    typer.echo(f"Selected adapter: {compatibility.get('display_name', compatibility['adapter_id'])}")
    typer.echo(f"Native capability candidates: {', '.join(compatibility.get('native_capability_candidates', [])) or '(none)'}")
    typer.echo(f"Not declared natively: {', '.join(compatibility.get('not_declared_natively', [])) or '(none)'}")
    typer.echo(f"PEx canonical mappings missing: {', '.join(compatibility.get('canonical_physics_not_mapped_by_pex', [])) or '(none)'}")
    typer.echo(f"PEx integration status: {compatibility.get('integration_status')}")
    typer.echo(f"Solver input generation ready: {compatibility.get('solver_input_generation_ready')}")
    typer.echo(compatibility.get("warning", ""))
    typer.echo(f"Full report: {Path(project).resolve() / 'reports/physics-solver-readiness.json'}")
    typer.echo("This is a screening report, not a validated solver case.")
