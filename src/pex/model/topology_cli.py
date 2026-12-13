"""PEx Phase 7.2 physical-domain topology commands."""
from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Optional

import typer
from rich.console import Console
from rich.table import Table

from pex.model.service import ModelStore
from pex.model.topology import (
    TopologyError,
    build_topology_mesh,
    check_topology_geo,
    classify_geometry,
    export_topology_geo,
    initialize_topology_plan,
    load_topology_plan,
    topology_status,
    unassign_geometry,
    validate_topology,
)

app = typer.Typer(help="Assign physical domains, build conformal topology and prepare mesh regions.", no_args_is_help=True)
console = Console()


def _triple(value: str | None, option: str) -> tuple[float, float, float] | None:
    if value is None or not value.strip():
        return None
    try:
        parts = tuple(float(part.strip()) for part in value.split(","))
    except ValueError as exc:
        raise typer.BadParameter(f"{option} must be three comma-separated SI components, e.g. 1e8,1e8,1e7.") from exc
    if len(parts) != 3 or not all(math.isfinite(x) for x in parts):
        raise typer.BadParameter(f"{option} must contain exactly three finite components.")
    return parts  # type: ignore[return-value]


def _handle_error(exc: Exception) -> None:
    raise typer.BadParameter(str(exc)) from exc


@app.command("init")
def init_plan(
    project: Path = typer.Argument(..., exists=True, file_okay=False),
    container: str = typer.Option("Computational envelope", "--container", help="Enclosing geometry name or ID."),
    region: str = typer.Option("Room air", "--region", help="Background fluid region name or ID."),
    overwrite: bool = typer.Option(False, "--overwrite", help="Replace an existing topology plan; engineering-model entities are not deleted."),
) -> None:
    """Initialise a physical-domain topology plan from the enclosing fluid volume."""
    try:
        plan = initialize_topology_plan(project, container_geometry=container, container_region=region, overwrite=overwrite)
    except Exception as exc:
        _handle_error(exc)
    typer.echo(f"Topology plan: {project.resolve() / 'geometry/domain-topology.json'}")
    typer.echo(f"Container geometry ID: {plan.container_geometry_id}")
    typer.echo(f"Background fluid region ID: {plan.container_region_id}")
    typer.echo("Child geometry must be classified as porous, actuator, solid or reference-only before topology export.")


@app.command("assign")
def assign_domain(
    project: Path = typer.Argument(..., exists=True, file_okay=False),
    geometry: str = typer.Option(..., "--geometry", help="Geometry name or ID."),
    role: str = typer.Option(..., "--role", help="porous, actuator, solid or reference."),
    region_name: str = typer.Option("", "--region-name", help="Name for the new physical region."),
    material: str = typer.Option("Air", "--material", help="Existing material name; solid regions require a solid material."),
    porous_model: str = typer.Option("none", "--porous-model", help="none, darcy or darcy_forchheimer."),
    darcy_resistance: Optional[str] = typer.Option(None, "--darcy-resistance", help="Directional 1/m² coefficients: x,y,z."),
    forchheimer_resistance: Optional[str] = typer.Option(None, "--forchheimer-resistance", help="Directional 1/m coefficients: x,y,z."),
    equipment_kind: Optional[str] = typer.Option(None, "--equipment-kind", help="Optional equipment kind; defaults to server_rack for porous or fan for actuator."),
    thermal_power_w: float = typer.Option(0.0, "--thermal-power-w", min=0),
    airflow_m3_s: float = typer.Option(0.0, "--airflow-m3-s", min=0),
    pressure_rise_pa: float = typer.Option(0.0, "--pressure-rise-pa", min=0),
    power_w: float = typer.Option(0.0, "--power-w", min=0),
    rpm: float = typer.Option(0.0, "--rpm", min=0),
    notes: str = typer.Option("", "--notes"),
) -> None:
    """Assign a child body to a porous, fan-actuator, solid or reference role."""
    role = role.strip().lower()
    if role not in {"porous", "actuator", "solid", "reference"}:
        raise typer.BadParameter("Role must be porous, actuator, solid or reference.")
    model_name = porous_model.strip().lower()
    if model_name not in {"none", "darcy", "darcy_forchheimer"}:
        raise typer.BadParameter("Porous model must be none, darcy or darcy_forchheimer.")
    if role != "porous" and (darcy_resistance or forchheimer_resistance or model_name != "none"):
        raise typer.BadParameter("Porous-model/resistance options are valid only with --role porous.")
    try:
        assignment = classify_geometry(
            project,
            geometry=geometry,
            role=role,  # type: ignore[arg-type]
            region_name=region_name or None,
            material=material,
            porous_model=model_name,  # type: ignore[arg-type]
            darcy_resistance_per_m2=_triple(darcy_resistance, "--darcy-resistance"),
            forchheimer_resistance_per_m=_triple(forchheimer_resistance, "--forchheimer-resistance"),
            equipment_kind=equipment_kind,
            thermal_power_w=thermal_power_w,
            airflow_m3_s=airflow_m3_s,
            pressure_rise_pa=pressure_rise_pa,
            power_w=power_w,
            rotational_speed_rpm=rpm,
            notes=notes,
        )
    except Exception as exc:
        _handle_error(exc)
    typer.echo(f"Assigned geometry {geometry!r} as {role}.")
    typer.echo(f"Topology assignment geometry ID: {assignment.geometry_id}")
    if assignment.region_id:
        typer.echo(f"Physical region ID: {assignment.region_id}")
    if assignment.equipment_id:
        typer.echo(f"Equipment ID: {assignment.equipment_id}")
    if role == "porous" and not darcy_resistance:
        typer.secho("WARNING: resistance coefficients were not supplied. Geometry can be fragmented, but physics/solver readiness remains blocked.", fg=typer.colors.YELLOW)
    if role == "actuator" and airflow_m3_s <= 0 and pressure_rise_pa <= 0:
        typer.secho("WARNING: no fan duty point/curve was supplied. The actuator zone is a geometric region only.", fg=typer.colors.YELLOW)
    typer.echo("No CAD Boolean, mesh, solver dictionary or solver run was generated.")


@app.command("porous-set")
def porous_set(
    project: Path = typer.Argument(..., exists=True, file_okay=False),
    geometry: str = typer.Option(..., "--geometry"),
    model_name: str = typer.Option("darcy_forchheimer", "--model", help="darcy or darcy_forchheimer."),
    darcy_resistance: str = typer.Option(..., "--darcy-resistance", help="Directional 1/m² coefficients: x,y,z."),
    forchheimer_resistance: Optional[str] = typer.Option(None, "--forchheimer-resistance", help="Directional 1/m coefficients: x,y,z."),
) -> None:
    """Set calibrated directional coefficients on an existing porous region."""
    from pex.model.schema import Point3D
    from pex.physics.schema import PhysicsInstance
    from pex.physics.service import load_config, save_config

    model_store = ModelStore(project)
    model = model_store.load()
    matches = [x for x in model.geometry if x.id == geometry or x.name.casefold() == geometry.casefold()]
    if len(matches) != 1:
        raise typer.BadParameter(f"Geometry not found uniquely: {geometry}")
    region = next((r for r in model.regions if matches[0].id in r.geometry_ids and str(r.role) == "porous"), None)
    if region is None:
        raise typer.BadParameter("No porous physical region is assigned to this geometry. Use `pex topology assign --role porous` first.")
    if model_name not in {"darcy", "darcy_forchheimer"}:
        raise typer.BadParameter("Model must be darcy or darcy_forchheimer.")
    try:
        d = _triple(darcy_resistance, "--darcy-resistance")
        f = _triple(forchheimer_resistance, "--forchheimer-resistance")
    except Exception as exc:
        _handle_error(exc)
    if any(v < 0 for v in d):
        raise typer.BadParameter("Darcy resistance components must be non-negative.")
    if not any(v > 0 for v in d):
        raise typer.BadParameter("At least one Darcy resistance component must be positive.")
    if model_name == "darcy_forchheimer" and f is None:
        raise typer.BadParameter("Darcy–Forchheimer requires --forchheimer-resistance x,y,z (zeros are valid when no inertial resistance is intended).")
    if f and any(v < 0 for v in f):
        raise typer.BadParameter("Forchheimer resistance components must be non-negative.")
    region.porous_model = model_name
    region.darcy_resistance_per_m2 = Point3D(x_m=d[0], y_m=d[1], z_m=d[2])
    region.forchheimer_resistance_per_m = Point3D(x_m=f[0], y_m=f[1], z_m=f[2]) if f else None
    model_store.save(model)
    try:
        config = load_config(project)
        physics = next((x for x in config.instances if x.model_key == "porous_media" and region.id in x.region_ids), None)
        if physics is None:
            config.instances.append(PhysicsInstance(
                model_key="porous_media",
                name=f"Porous media — {region.name}",
                formulation=model_name,
                region_ids=[region.id],
                assumptions=["Directional coefficients require a reviewed measurement or documented source."],
            ))
        else:
            physics.formulation = model_name
        save_config(project, config)
    except Exception as exc:
        raise typer.BadParameter(
            f"Porous coefficients were saved to engineering-model.json, but physics-config.json could not be updated: {exc}"
        ) from exc
    typer.echo(f"Updated porous coefficients for {region.name}.")
    typer.echo("Values are stored in SI; review their source, tensor orientation and velocity convention before solver handoff.")


@app.command("unassign")
def unassign(project: Path = typer.Argument(..., exists=True, file_okay=False), geometry: str = typer.Option(..., "--geometry")) -> None:
    """Remove a geometry's topology disposition without deleting model entities."""
    try:
        unassign_geometry(project, geometry)
    except Exception as exc:
        _handle_error(exc)
    typer.echo(f"Removed topology disposition for {geometry!r}. Model regions/equipment were preserved.")


@app.command("status")
def status(project: Path = typer.Argument(..., exists=True, file_okay=False)) -> None:
    """Show geometry-to-physical-domain assignments and readiness findings."""
    try:
        plan, summary, findings = topology_status(project)
        model = ModelStore(project).load()
    except Exception as exc:
        _handle_error(exc)
    geometry = {x.id: x for x in model.geometry}
    assignments = {x.geometry_id: x for x in plan.assignments}
    table = Table(title="PEx Physical Domain Ownership")
    table.add_column("Geometry")
    table.add_column("Physical role")
    table.add_column("Region")
    table.add_column("Equipment")
    container = geometry.get(plan.container_geometry_id)
    table.add_row(
        container.name if container else "MISSING CONTAINER",
        "background_fluid",
        next((x.name for x in model.regions if x.id == plan.container_region_id), "missing"),
        "—",
    )
    for item in model.geometry:
        if item.id == plan.container_geometry_id:
            continue
        assignment = assignments.get(item.id)
        if not assignment:
            table.add_row(item.name, "UNASSIGNED", "—", "—")
            continue
        region = next((x for x in model.regions if x.id == assignment.region_id), None)
        equipment = next((x for x in model.equipment if x.id == assignment.equipment_id), None)
        table.add_row(item.name, assignment.role, region.name if region else "—", equipment.name if equipment else "—")
    console.print(table)
    console.print(f"Geometry ready: {'YES' if summary['geometry_ready'] else 'NO'} | Solver ready: NO")
    console.print(f"Errors: {summary['errors']} | Warnings: {summary['warnings']}")
    for item in findings:
        style = "red" if item.severity == "error" else "yellow" if item.severity == "warning" else "cyan"
        console.print(f"[{style}]{item.severity.upper()} [{item.code}][/{style}] {item.message}")
        console.print(f"  Next: {item.action}")
    report = Path(project).expanduser().resolve() / "reports" / "domain-topology-readiness.json"
    report.parent.mkdir(parents=True, exist_ok=True)
    report.write_text(json.dumps({"summary": summary, "findings": [x.model_dump() for x in findings]}, indent=2), encoding="utf-8")
    console.print(f"Readiness report: {report}")


@app.command("validate")
def validate(project: Path = typer.Argument(..., exists=True, file_okay=False)) -> None:
    """Run topology, region ownership, containment and overlap preflight."""
    try:
        findings, summary = validate_topology(project)
    except Exception as exc:
        _handle_error(exc)
    for item in findings:
        color = typer.colors.RED if item.severity == "error" else typer.colors.YELLOW if item.severity == "warning" else typer.colors.CYAN
        typer.secho(f"{item.severity.upper():7} [{item.code}] {item.location}: {item.message}", fg=color)
        typer.echo(f"         Action: {item.action}")
    typer.echo(f"\nTopology preflight: {summary['errors']} errors, {summary['warnings']} warnings")
    typer.echo("Geometry ready: " + ("YES" if summary["geometry_ready"] else "NO"))
    typer.echo("Solver ready: NO (canonical solver mapping is a separate gate)")


@app.command("export")
def export(project: Path = typer.Argument(..., exists=True, file_okay=False), output: Optional[Path] = typer.Option(None, "--output", "-o")) -> None:
    """Generate a reviewable Gmsh OpenCASCADE BooleanFragments recipe."""
    try:
        path = export_topology_geo(project, output=output)
    except Exception as exc:
        _handle_error(exc)
    typer.echo(f"Conformal topology recipe: {path}")
    typer.echo("The recipe uses BooleanFragments; inspect it before meshing. It does not generate a mesh.")


@app.command("check")
def check(project: Path = typer.Argument(..., exists=True, file_okay=False), gmsh: Optional[str] = typer.Option(None, "--gmsh"), timeout_s: int = typer.Option(300, "--timeout-s", min=1, max=86400)) -> None:
    """Export the latest recipe and run Gmsh's read-only parse/geometry check."""
    try:
        geo = export_topology_geo(project)
        result = check_topology_geo(project, gmsh_executable=gmsh, timeout_s=timeout_s)
    except Exception as exc:
        _handle_error(exc)
    typer.echo(f"Geometry recipe: {geo}")
    typer.echo(f"Gmsh parse: {'PASS' if result['parse_passed'] else 'FAIL'}")
    typer.echo(f"Report: {Path(project).resolve() / 'reports/domain-topology-report.json'}")
    typer.echo("No mesh or solver case was generated.")


@app.command("mesh")
def mesh(
    project: Path = typer.Argument(..., exists=True, file_okay=False),
    output: Optional[Path] = typer.Option(None, "--output", "-o"),
    gmsh: Optional[str] = typer.Option(None, "--gmsh"),
    timeout_s: int = typer.Option(1800, "--timeout-s", min=1, max=86400),
) -> None:
    """Generate a conformal MSH4 volume mesh and run Gmsh consistency checks."""
    try:
        # build_topology_mesh regenerates from the current canonical records;
        # never trust a stale .geo recipe.
        result = build_topology_mesh(project, output=output, gmsh_executable=gmsh, timeout_s=timeout_s)
    except Exception as exc:
        _handle_error(exc)
    typer.echo(f"Mesh: {result['mesh_file']}")
    typer.echo(f"Nodes: {result['mesh_counts'].get('node_count')} | Elements: {result['mesh_counts'].get('element_count')}")
    typer.echo(f"Gmsh consistency: {'PASS' if result['mesh_check']['consistency_check_passed'] else 'FAIL'}")
    typer.echo(f"Physical groups: {len(result['physical_groups'])}")
    typer.echo(f"Report: {Path(project).resolve() / 'mesh/domain-topology-report.json'}")
    typer.echo("Solver handoff remains BLOCKED until solver mapping and solver-specific quality checks pass.")


@app.command("studio")
def studio(project: Path = typer.Argument(..., exists=True, file_okay=False)) -> None:
    """Open the graphical physical-domain and topology workbench."""
    try:
        from PySide6.QtWidgets import QApplication
        from pex.gui.topology_workbench import TopologyWorkbenchDialog
    except ImportError as exc:
        raise typer.BadParameter("Topology Studio requires PySide6. Install it in the PEx virtual environment.") from exc
    app_qt = QApplication.instance() or QApplication([])
    dialog = TopologyWorkbenchDialog(project)
    dialog.show()
    app_qt.exec()
