"""Guided PEx project preparation commands shared with the desktop wizard."""
from __future__ import annotations

from pathlib import Path
from typing import Optional

import typer
from rich.console import Console
from rich.table import Table

from pex.model.service import ModelStore
from .preparation import (
    apply_guided_boundary_setup,
    inspect_project,
    run_geometry_parse,
    set_guidance_profile,
    update_mesh_profile,
    write_preparation_report,
)

app = typer.Typer(
    name="prepare",
    help="Guided engineering preparation: brief → model → physics → mesh → solve → verify → explore → deliver.",
    no_args_is_help=True,
)
console = Console()


def _enum(value) -> str:
    return str(value.value if hasattr(value, "value") else value)


def _default_index(items, predicate) -> int:
    for index, item in enumerate(items, start=1):
        if predicate(item):
            return index
    return 1


def _choose(items, title: str, default: int = 1) -> str:
    if not items:
        raise typer.BadParameter(f"No options are available for {title.lower()}.")
    typer.echo(f"\n{title}")
    for index, item in enumerate(items, start=1):
        typer.echo(f"  {index}. {item.name}  [{item.id[:8]}]")
    choice = typer.prompt("Enter a number", type=int, default=min(max(default, 1), len(items)))
    if choice < 1 or choice > len(items):
        raise typer.BadParameter(f"Choose a number between 1 and {len(items)}.")
    return items[choice - 1].id


def _render_report(report: dict) -> None:
    table = Table(title=f"PEx Preparation — {report['project_name']}")
    table.add_column("Stage", style="bold")
    table.add_column("Status", justify="center")
    table.add_column("Current state")
    for stage in report["stages"]:
        status = stage["status"].replace("_", " ").upper()
        if stage["status"] == "ready":
            status = f"[green]{status}[/green]"
        elif stage["status"] in {"blocked", "attention"}:
            status = f"[yellow]{status}[/yellow]" if stage["status"] == "attention" else f"[red]{status}[/red]"
        else:
            status = f"[dim]{status}[/dim]"
        table.add_row(stage["title"], status, stage["detail"])
    console.print(table)

    findings = report.get("findings", [])
    if findings:
        console.print("\n[bold]Engineering findings[/bold]")
        for finding in findings:
            severity = finding.get("severity", "info").upper()
            color = "red" if severity == "ERROR" else "yellow" if severity == "WARNING" else "cyan"
            console.print(f"[{color}]{severity}[/{color}] {finding.get('message', '')}")
            if finding.get("action"):
                console.print(f"  [dim]Next: {finding['action']}[/dim]")

    guidance = [stage for stage in report["stages"] if stage["status"] in {"attention", "blocked", "not_started"} and stage.get("guidance")]
    if guidance:
        console.print("\n[bold]Guidance for the next stages[/bold]")
        for stage in guidance[:4]:
            console.print(f"  [cyan]{stage['title']}:[/cyan] {stage['guidance']}")

    next_actions = report.get("next_actions", [])
    if next_actions:
        console.print("\n[bold]Recommended next actions[/bold]")
        for action in next_actions[:8]:
            console.print(f"  • {action}")

    console.print("\n[dim]This readiness review does not certify CAD topology, mesh quality, solver mapping or physical validity.[/dim]")


@app.command("status")
def status(project: Path = typer.Argument(..., exists=True, file_okay=False)) -> None:
    """Show an eight-stage project readiness dashboard and save its JSON report."""
    try:
        report = inspect_project(project)
        path = write_preparation_report(project, report)
    except Exception as exc:
        raise typer.BadParameter(str(exc)) from exc
    _render_report(report)
    console.print(f"\nReadiness report: {path}")


@app.command("next")
def next_action(project: Path = typer.Argument(..., exists=True, file_okay=False)) -> None:
    """Recommend the next safe engineering action and print its exact command."""
    try:
        report = inspect_project(project)
    except Exception as exc:
        raise typer.BadParameter(str(exc)) from exc
    root = project.expanduser().resolve()
    model_stage = next(x for x in report["stages"] if x["key"] == "model")
    physics_stage = next(x for x in report["stages"] if x["key"] == "physics")
    mesh_stage = next(x for x in report["stages"] if x["key"] == "mesh")
    solve_stage = next(x for x in report["stages"] if x["key"] == "solve")
    if model_stage["status"] in {"blocked", "attention"}:
        console.print("[bold cyan]Next action: complete the physical model[/bold cyan]")
        console.print(f".venv/bin/pex prepare wizard {root} --profile {report['profile']}")
    elif physics_stage["status"] == "not_started":
        console.print("[bold cyan]Next action: initialise and review physics[/bold cyan]")
        console.print(f".venv/bin/pex physics init {root} --profile {report['profile']}")
    elif mesh_stage["status"] == "not_started":
        console.print("[bold cyan]Next action: prepare the mesh profile and resolve geometry ownership[/bold cyan]")
        console.print(f".venv/bin/pex mesh profile-init {root}")
        console.print(f".venv/bin/pex prepare check {root} --parse-geometry")
    elif mesh_stage["status"] == "attention":
        console.print("[bold yellow]Next action: inspect and correct the mesh/geometry findings[/bold yellow]")
        console.print(f".venv/bin/pex prepare status {root}")
    elif solve_stage["status"] == "blocked":
        console.print("[bold yellow]Next action: complete canonical solver mapping review[/bold yellow]")
        console.print(f".venv/bin/pex solver check {root}")
        console.print("Solver execution remains disabled while canonical mappings are missing.")
    else:
        remaining = next((x for x in report["stages"] if x["status"] != "ready"), None)
        if remaining:
            console.print(f"[bold cyan]Next stage: {remaining['title']}[/bold cyan]")
            for action in remaining.get("actions", []):
                console.print(f"  • {action}")
        else:
            console.print("[green]All currently assessed workflow stages are ready. Review verification and physical-validation evidence before engineering sign-off.[/green]")


@app.command("wizard")
def wizard(
    project: Path = typer.Argument(..., exists=True, file_okay=False),
    profile: str = typer.Option("basic", "--profile", case_sensitive=False, help="basic, advanced or expert"),
    region: Optional[str] = typer.Option(None, "--region", help="Fluid region name or ID; omitted starts the interactive selector."),
    inlet: Optional[str] = typer.Option(None, "--inlet", help="Supply inlet surface selection name or ID."),
    outlet: Optional[str] = typer.Option(None, "--outlet", help="Exhaust outlet surface selection name or ID."),
    speed: Optional[float] = typer.Option(None, "--speed-m-s", min=0.000001, help="Uniform inlet velocity magnitude."),
    direction: Optional[str] = typer.Option(None, "--direction", help="Velocity direction: +X, -X, +Y, -Y, +Z or -Z."),
    pressure: Optional[float] = typer.Option(None, "--outlet-pressure-pa", help="Outlet gauge/reference pressure; confirm convention for the chosen solver."),
    walls: Optional[str] = typer.Option(None, "--walls", help="Comma-separated wall selection names/IDs; 'none' skips wall creation."),
    thermal_wall: Optional[str] = typer.Option(None, "--thermal-wall", help="Optional named surface selection for fixed wall temperature."),
    wall_temperature: float = typer.Option(293.15, "--wall-temperature-k", min=0.000001),
    mesh_profile: bool = typer.Option(True, "--mesh-profile/--no-mesh-profile", help="Offer to initialise/update mesh settings after boundary setup."),
    yes: bool = typer.Option(False, "--yes", help="Apply without the final confirmation prompt."),
    dry_run: bool = typer.Option(False, "--dry-run", help="Preview the proposed changes without saving."),
) -> None:
    """Guided setup of fluid region, inlet/outlet and optional walls using named selections."""
    root = project.expanduser().resolve()
    model = ModelStore(root).load()
    profile = profile.lower()
    if profile not in {"basic", "advanced", "expert"}:
        raise typer.BadParameter("--profile must be basic, advanced or expert.")
    fluid_regions = [r for r in model.regions if _enum(r.role) == "fluid"]
    selections = [s for s in getattr(model, "named_selections", []) if s.entity_dimension == "surface"]
    if not fluid_regions:
        raise typer.BadParameter("No fluid region exists. Create a fluid region in Model Studio or with `pex model add-region` first.")
    if len(selections) < 2 and (not inlet or not outlet):
        raise typer.BadParameter("At least two surface named selections are required. Create inlet and outlet selections in the Geometry Workbench first.")

    if region is None:
        default = _default_index(fluid_regions, lambda x: "room" in x.name.casefold() or "fluid" in x.name.casefold())
        region_id = _choose(fluid_regions, "Select the physical fluid region", default)
    else:
        region_id = region

    def select_or_resolve(reference: Optional[str], title: str, preferred: str) -> str:
        if reference:
            return reference
        default = _default_index(selections, lambda x: preferred in x.name.casefold())
        return _choose(selections, title, default)

    inlet_id = select_or_resolve(inlet, "Select the supply inlet surface", "inlet")
    outlet_id = select_or_resolve(outlet, "Select the exhaust outlet surface", "outlet")

    if speed is None:
        speed = typer.prompt("Uniform inlet velocity magnitude (m/s)", type=float, default=0.5)
    if direction is None:
        direction = typer.prompt("Velocity direction (+X/-X/+Y/-Y/+Z/-Z)", default="+Y")
    direction = direction.upper().replace(" ", "")
    if direction not in {"+X", "-X", "+Y", "-Y", "+Z", "-Z"}:
        raise typer.BadParameter("Direction must be +X, -X, +Y, -Y, +Z or -Z.")
    if pressure is None:
        pressure = typer.prompt("Outlet gauge/reference pressure (Pa)", type=float, default=0.0)

    if walls is None:
        suggested = [s for s in selections if any(key in s.name.casefold() for key in ("wall", "floor", "ceiling"))]
        if suggested and not yes and typer.confirm("Add no-slip wall boundaries for Side_Walls / Floor / Ceiling selections?", default=True):
            wall_ids = [s.id for s in suggested]
        else:
            wall_ids = []
    elif walls.strip().lower() == "none":
        wall_ids = []
    else:
        wall_refs = [value.strip() for value in walls.split(",") if value.strip()]
        wall_ids = wall_refs

    if thermal_wall is None and profile in {"advanced", "expert"} and not yes:
        if typer.confirm("Also define a fixed-temperature wall condition? (Only do this when physically justified.)", default=False):
            thermal_wall = _choose(selections, "Select a thermal wall surface", _default_index(selections, lambda x: "ceiling" in x.name.casefold()))
            wall_temperature = typer.prompt("Wall temperature (K)", type=float, default=wall_temperature)

    summary = {
        "profile": profile, "fluid_region": region_id, "inlet_selection": inlet_id,
        "outlet_selection": outlet_id, "inlet_speed_m_s": speed, "direction": direction,
        "outlet_pressure_pa": pressure, "wall_selections": wall_ids,
        "thermal_wall_selection": thermal_wall, "wall_temperature_K": wall_temperature,
    }
    console.print("\n[bold]Proposed engineering setup[/bold]")
    for key, value in summary.items():
        console.print(f"  {key}: {value}")
    if dry_run:
        console.print("\n[cyan]Dry run only. No project files were changed.[/cyan]")
        return
    if not yes and not typer.confirm("Apply these boundary conditions to engineering-model.json?", default=True):
        console.print("No changes applied.")
        raise typer.Exit(0)

    try:
        result = apply_guided_boundary_setup(
            root, fluid_region=region_id, inlet_selection=inlet_id, outlet_selection=outlet_id,
            inlet_speed_m_s=float(speed), direction=direction, outlet_pressure_pa=float(pressure),
            wall_selections=wall_ids, thermal_wall_selection=thermal_wall,
            wall_temperature_K=float(wall_temperature),
        )
        profile_path = set_guidance_profile(root, profile)
    except Exception as exc:
        raise typer.BadParameter(str(exc)) from exc

    if mesh_profile and not dry_run:
        if typer.confirm("Review/update the global mesh profile now? (No mesh will be generated.)", default=profile != "basic"):
            current = None
            try:
                from pex.model.mesh_pipeline import load_mesh_profile
                current = load_mesh_profile(root, ModelStore(root).load())
            except Exception:
                pass
            default_global = current.global_size_m if current else model.mesh.global_size_m
            default_min = current.minimum_size_m if current else model.mesh.minimum_size_m
            default_layers = current.requested_boundary_layers if current else model.mesh.boundary_layers
            global_size = typer.prompt("Global target size (m)", type=float, default=default_global)
            minimum_size = typer.prompt("Minimum target size (m)", type=float, default=default_min)
            layers = typer.prompt("Requested wall-layer count (intent only unless a 3D layer-capable mesher is used)", type=int, default=default_layers)
            first_height = None
            growth_rate = None
            target_y_plus = None
            if profile in {"advanced", "expert"}:
                first_height = typer.prompt("First layer height (m)", type=float, default=(current.first_layer_height_m or 0.003) if current else 0.003)
                growth_rate = typer.prompt("Wall-layer growth rate", type=float, default=current.layer_growth_rate if current else 1.2)
            if profile == "expert":
                target_y_plus = typer.prompt("Target y+ (0 = not specified)", type=float, default=(current.target_y_plus or 0.0) if current else 0.0)
            try:
                mesh_path = update_mesh_profile(
                    root, global_size_m=global_size, minimum_size_m=minimum_size, layers=layers,
                    first_layer_height_m=first_height, layer_growth_rate=growth_rate, target_y_plus=target_y_plus,
                )
                console.print(f"Mesh profile saved: {mesh_path}")
            except Exception as exc:
                raise typer.BadParameter(str(exc)) from exc

    report = inspect_project(root)
    report_path = write_preparation_report(root, report)
    console.print("\n[green]Guided setup saved.[/green]")
    console.print(f"Boundary operations: {', '.join(result['boundary_actions'])}")
    console.print(f"Engineering model: {result['engineering_model']}")
    if profile_path:
        console.print(f"Guidance profile: {profile_path}")
    console.print(f"Readiness report: {report_path}")
    console.print("Next: run `pex prepare status PROJECT` and resolve geometry/region topology before generating a mesh.")
    console.print("[yellow]No CAD Boolean, mesh, solver dictionary or solver run was generated.[/yellow]")


@app.command("geometry-check")
def geometry_check(
    project: Path = typer.Argument(..., exists=True, file_okay=False),
    script: Optional[Path] = typer.Option(None, "--script", help="Optional .geo path, relative to project or absolute."),
    gmsh: str = typer.Option("", "--gmsh", help="Optional Gmsh executable path."),
    timeout_s: int = typer.Option(120, "--timeout-s", min=1, max=3600),
) -> None:
    """Safely parse the exported Gmsh geometry with -parse_and_exit; does not mesh."""
    try:
        report = run_geometry_parse(project, script, gmsh or None, timeout_s)
    except Exception as exc:
        raise typer.BadParameter(str(exc)) from exc
    if report["passed"]:
        console.print(f"[green]Gmsh geometry parse: PASS[/green] — {report['script']}")
    else:
        console.print(f"[red]Gmsh geometry parse: FAIL[/red] — return code {report['return_code']}")
    console.print("Command: " + " ".join(report["command"]))
    console.print(report["scope"])
    console.print(f"Report: {Path(project).resolve() / 'reports/geometry-parse-report.json'}")
    if not report["passed"]:
        console.print((report["stdout_tail"] + "\n" + report["stderr_tail"])[-6000:])
        raise typer.Exit(1)


@app.command("check")
def check(
    project: Path = typer.Argument(..., exists=True, file_okay=False),
    parse_geometry: bool = typer.Option(False, "--parse-geometry", help="Also run the read-only Gmsh .geo parser."),
    script: Optional[Path] = typer.Option(None, "--script"),
    gmsh: str = typer.Option("", "--gmsh"),
) -> None:
    """Run the preparation review and optionally parse the latest Gmsh geometry script."""
    try:
        report = inspect_project(project)
        if parse_geometry:
            result = run_geometry_parse(project, script, gmsh or None)
            report["geometry_parse"] = result
            for stage in report["stages"]:
                if stage["key"] == "model":
                    if not result["passed"]:
                        stage["status"] = "blocked"
                        stage["actions"].insert(0, "Resolve Gmsh geometry-script parse errors before Boolean operations or meshing.")
                    else:
                        stage["detail"] += "; Gmsh script parser passed"
        path = write_preparation_report(project, report)
    except Exception as exc:
        raise typer.BadParameter(str(exc)) from exc
    _render_report(report)
    console.print(f"\nPreparation report: {path}")


@app.command("open")
def open_assistant(project: Path = typer.Argument(..., exists=True, file_okay=False)) -> None:
    """Open the graphical PEx Guided Preparation wizard for a project."""
    try:
        from PySide6.QtWidgets import QApplication
        from pex.gui.preparation_wizard import PreparationWizardDialog
    except ImportError as exc:
        raise typer.BadParameter("The graphical preparation wizard requires PySide6.") from exc
    qt_app = QApplication.instance() or QApplication([])
    dialog = PreparationWizardDialog(project)
    dialog.show()
    qt_app.exec()
