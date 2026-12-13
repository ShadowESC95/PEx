"""Guided terminal access to the shared PEx engineering model."""
from __future__ import annotations

from pathlib import Path
from typing import Optional

import typer
from pydantic import ValidationError

from .schema import (
    BoundaryCondition, BoundaryKind, BoundaryPhysics, BoxGeometry, CylinderGeometry,
    Equipment, EquipmentKind, Material, MaterialCategory, PhysicsModel, Point3D,
    Region, RegionRole, Vector3D,
)
from .service import ModelStore, ModelStoreError, ensure_desktop_workspace, export_solver_neutral, validate_model, write_plan_preview

app = typer.Typer(name="model", help="Build and validate the solver-neutral physical engineering model.", no_args_is_help=True)


def _load(project: Path):
    try:
        return ModelStore(project).load(), ModelStore(project)
    except ModelStoreError as exc:
        raise typer.BadParameter(str(exc)) from exc


def _save(store: ModelStore, model) -> None:
    store.save(model)
    typer.echo(f"Saved engineering model: {store.path}")


@app.command("init")
def init_model(
    project: Path = typer.Argument(..., file_okay=False),
    name: str = typer.Option("Engineering model", "--name"),
    length: float = typer.Option(10.0, "--length-m", min=0.000001),
    width: float = typer.Option(8.0, "--width-m", min=0.000001),
    height: float = typer.Option(3.0, "--height-m", min=0.000001),
) -> None:
    """Create the engineering-model sidecar in an existing or new project directory."""
    store = ModelStore(project)
    if store.path.exists():
        raise typer.BadParameter(f"Engineering model already exists: {store.path}")
    store.root.mkdir(parents=True, exist_ok=True)
    workspace_document = ensure_desktop_workspace(store.root, name, (length, width, height))
    model = ModelStore.open_or_create(store.root, workspace_document).load()
    _save(store, model)
    typer.echo("Created the PEx workspace and engineering-model sidecar.")
    typer.echo("Added an envelope geometry, an Air material and a Room air fluid region.")
    typer.echo("The default envelope is a starting point, not a CAD model or solver-ready fluid volume.")


@app.command("show")
def show_model(project: Path = typer.Argument(..., exists=True, file_okay=False)) -> None:
    """Summarise the model entities and engineering controls."""
    model, _ = _load(project)
    typer.echo(f"Model: {model.name}")
    typer.echo(f"Geometry: {len(model.geometry)} | Equipment: {len(model.equipment)} | Materials: {len(model.materials)}")
    typer.echo(f"Regions: {len(model.regions)} | Boundaries: {len(model.boundaries)}")
    typer.echo("Physics: " + ", ".join(str(x.value if hasattr(x, "value") else x) for x in model.physics.models))
    typer.echo(f"Mesh: {model.mesh.engine}, global {model.mesh.global_size_m:g} m, min {model.mesh.minimum_size_m:g} m")
    typer.echo(f"Solver intent: {model.solver.adapter} / {model.solver.formulation} ({model.solver.run_mode})")
    typer.echo("Solver input generated: NO")




@app.command("list")
def list_model(project: Path = typer.Argument(..., exists=True, file_okay=False)) -> None:
    """List model entities and their stable IDs for cross-linking."""
    model, _ = _load(project)
    for title, items in (
        ("GEOMETRY", model.geometry),
        ("EQUIPMENT", model.equipment),
        ("MATERIALS", model.materials),
        ("REGIONS", model.regions),
        ("BOUNDARIES", model.boundaries),
    ):
        typer.secho(f"\n{title}", fg=typer.colors.CYAN, bold=True)
        if not items:
            typer.echo("  (none)")
            continue
        for item in items:
            typer.echo(f"  {item.name}  [{item.id}]")
            if title == "REGIONS":
                typer.echo(f"    role={item.role} material_id={item.material_id} geometry_ids={','.join(item.geometry_ids)}")
            elif title == "BOUNDARIES":
                typer.echo(f"    kind={item.kind} region_id={item.region_id} geometry_ids={','.join(item.geometry_ids)} condition={item.condition!r} {item.value} {item.units}")
            elif title == "EQUIPMENT":
                typer.echo(f"    kind={item.kind} geometry_id={item.geometry_id} airflow={item.airflow_m3_s:g} m3/s pressure_rise={item.pressure_rise_pa:g} Pa heat={item.thermal_power_w:g} W")


@app.command("add-box")
def add_box(
    project: Path = typer.Argument(..., exists=True, file_okay=False),
    name: str = typer.Option("Box", "--name"),
    length: float = typer.Option(..., "--length-m", min=0.000001),
    width: float = typer.Option(..., "--width-m", min=0.000001),
    height: float = typer.Option(..., "--height-m", min=0.000001),
    x: float = typer.Option(0.0, "--x-m"),
    y: float = typer.Option(0.0, "--y-m"),
    z: float = typer.Option(0.0, "--z-m"),
) -> None:
    """Add a parametric rectangular-prism geometry entity."""
    model, store = _load(project)
    obj = BoxGeometry(name=name, length_m=length, width_m=width, height_m=height, position=Point3D(x_m=x, y_m=y, z_m=z))
    model.geometry.append(obj)
    _save(store, model)
    typer.echo(f"Geometry ID: {obj.id}")


@app.command("add-cylinder")
def add_cylinder(
    project: Path = typer.Argument(..., exists=True, file_okay=False),
    name: str = typer.Option("Cylinder", "--name"),
    radius: float = typer.Option(..., "--radius-m", min=0.000001),
    height: float = typer.Option(..., "--height-m", min=0.000001),
    axis: str = typer.Option("z", "--axis", case_sensitive=False),
    x: float = typer.Option(0.0, "--x-m"),
    y: float = typer.Option(0.0, "--y-m"),
    z: float = typer.Option(0.0, "--z-m"),
) -> None:
    """Add a parametric cylinder (useful for fans, pipes and ducts)."""
    if axis.lower() not in {"x", "y", "z"}:
        raise typer.BadParameter("Axis must be x, y or z")
    model, store = _load(project)
    obj = CylinderGeometry(name=name, radius_m=radius, height_m=height, axis=axis.lower(), position=Point3D(x_m=x, y_m=y, z_m=z))
    model.geometry.append(obj)
    _save(store, model)
    typer.echo(f"Geometry ID: {obj.id}")


@app.command("add-equipment")
def add_equipment(
    project: Path = typer.Argument(..., exists=True, file_okay=False),
    name: str = typer.Option(..., "--name"),
    kind: str = typer.Option("fan", "--kind", help="fan, air_handling_unit, server_rack, diffuser, return_grille, duct, heat_exchanger, heat_source, pump, valve, porous_insert, other"),
    geometry_id: Optional[str] = typer.Option(None, "--geometry-id"),
    airflow: float = typer.Option(0.0, "--airflow-m3-s", min=0),
    pressure_rise: float = typer.Option(0.0, "--pressure-rise-pa", min=0),
    thermal_power: float = typer.Option(0.0, "--thermal-power-w", min=0),
    power: float = typer.Option(0.0, "--power-w", min=0),
    rpm: float = typer.Option(0.0, "--rpm", min=0),
    quantity: int = typer.Option(1, "--quantity", min=1),
) -> None:
    """Register equipment and its operating-point data."""
    try:
        equipment_kind = EquipmentKind(kind.lower())
    except ValueError as exc:
        raise typer.BadParameter(f"Unknown equipment kind: {kind}") from exc
    model, store = _load(project)
    if geometry_id and geometry_id not in {item.id for item in model.geometry}:
        raise typer.BadParameter(f"Geometry ID not found: {geometry_id}")
    item = Equipment(name=name, kind=equipment_kind, geometry_id=geometry_id, airflow_m3_s=airflow, pressure_rise_pa=pressure_rise, thermal_power_w=thermal_power, power_w=power, rotational_speed_rpm=rpm, quantity=quantity)
    model.equipment.append(item)
    _save(store, model)
    typer.echo(f"Equipment ID: {item.id}")
    if not geometry_id:
        typer.echo("Note: equipment is registered without geometry; assign a geometry entity in Model Studio before meshing.")


@app.command("add-region")
def add_region(
    project: Path = typer.Argument(..., exists=True, file_okay=False),
    name: str = typer.Option(..., "--name"),
    role: str = typer.Option("fluid", "--role", help="fluid, solid or porous"),
    material: str = typer.Option("Air", "--material"),
    geometry_id: Optional[str] = typer.Option(None, "--geometry-id"),
) -> None:
    """Create a fluid, solid or porous physical domain."""
    try:
        region_role = RegionRole(role.lower())
    except ValueError as exc:
        raise typer.BadParameter("Region role must be fluid, solid or porous") from exc
    model, store = _load(project)
    if geometry_id and geometry_id not in {item.id for item in model.geometry}:
        raise typer.BadParameter(f"Geometry ID not found: {geometry_id}")
    material_obj = next((item for item in model.materials if item.name.casefold() == material.casefold()), None)
    if material_obj is None:
        category = MaterialCategory.FLUID if region_role == RegionRole.FLUID else MaterialCategory.SOLID if region_role == RegionRole.SOLID else MaterialCategory.POROUS
        material_obj = Material(name=material, category=category)
        model.materials.append(material_obj)
    region = Region(name=name, role=region_role, material_id=material_obj.id, geometry_ids=[geometry_id] if geometry_id else [])
    model.regions.append(region)
    _save(store, model)
    typer.echo(f"Region ID: {region.id} | Material ID: {material_obj.id}")


@app.command("add-boundary")
def add_boundary(
    project: Path = typer.Argument(..., exists=True, file_okay=False),
    name: str = typer.Option(..., "--name"),
    region_id: str = typer.Option(..., "--region-id"),
    kind: str = typer.Option("wall", "--kind"),
    condition: str = typer.Option("no-slip", "--condition"),
    quantity: str = typer.Option("velocity", "--quantity"),
    value: Optional[float] = typer.Option(None, "--value"),
    units: str = typer.Option("m/s", "--units"),
    geometry_id: Optional[str] = typer.Option(None, "--geometry-id"),
    selection_id: Optional[str] = typer.Option(None, "--selection-id", help="Named surface selection name or ID."),
    physics: str = typer.Option("fluid", "--physics", help="fluid, thermal, structural or electromagnetic."),
    vector: Optional[str] = typer.Option(None, "--vector", help="Optional vector in SI components, e.g. 0,0.5,0."),
    profile: str = typer.Option("uniform", "--profile", help="uniform, component, tabulated or field."),
    source_path: str = typer.Option("", "--source-path", help="Optional project-relative data file for tabulated/field conditions."),
) -> None:
    """Create a boundary condition linked to a region and optionally a named surface selection."""
    try:
        boundary_kind = BoundaryKind(kind.lower())
    except ValueError as exc:
        raise typer.BadParameter(f"Unknown boundary kind: {kind}") from exc
    try:
        boundary_physics = BoundaryPhysics(physics.lower())
    except ValueError as exc:
        raise typer.BadParameter(f"Unknown boundary physics: {physics}") from exc
    if profile not in {"uniform", "component", "tabulated", "field"}:
        raise typer.BadParameter("Profile must be uniform, component, tabulated or field.")

    model, store = _load(project)
    if region_id not in {item.id for item in model.regions}:
        raise typer.BadParameter(f"Region ID not found: {region_id}")
    if geometry_id and geometry_id not in {item.id for item in model.geometry}:
        raise typer.BadParameter(f"Geometry ID not found: {geometry_id}")

    selection = None
    if selection_id:
        matches = [
            item for item in model.named_selections
            if item.id == selection_id or item.name.casefold() == selection_id.casefold()
        ]
        if len(matches) != 1:
            raise typer.BadParameter(f"Named surface selection not found uniquely: {selection_id}")
        selection = matches[0]
        if selection.entity_dimension != "surface":
            raise typer.BadParameter("Boundary conditions require a surface named selection.")

    vector_value = None
    if vector:
        try:
            parts = [float(part.strip()) for part in vector.split(",")]
            if len(parts) != 3:
                raise ValueError("exactly three components are required")
            vector_value = Vector3D(x=parts[0], y=parts[1], z=parts[2])
        except (TypeError, ValueError) as exc:
            raise typer.BadParameter(f"Invalid --vector {vector!r}; use x,y,z (for example 0,0.5,0).") from exc

    from pex.model.schema import BoundaryCondition
    item = BoundaryCondition(
        name=name,
        region_id=region_id,
        geometry_ids=[geometry_id] if geometry_id else [],
        named_selection_ids=[selection.id] if selection else [],
        kind=boundary_kind,
        physics=boundary_physics,
        condition=condition,
        quantity=quantity,
        value=value,
        vector_value=vector_value,
        units=units,
        profile=profile,
        source_path=source_path,
    )
    model.boundaries.append(item)
    _save(store, model)
    typer.echo(f"Boundary ID: {item.id}")
    if selection:
        typer.echo(f"Named surface selection: {selection.name} [{selection.id}]")
    typer.echo(f"Physics: {boundary_physics.value} | kind: {boundary_kind.value} | profile: {profile}")


@app.command("validate")
def validate(project: Path = typer.Argument(..., exists=True, file_okay=False)) -> None:
    """Run cross-reference and physical-definition checks."""
    model, _ = _load(project)
    issues = validate_model(model)
    for issue in issues:
        color = typer.colors.RED if issue.severity == "error" else typer.colors.YELLOW if issue.severity == "warning" else typer.colors.CYAN
        typer.secho(f"{issue.severity.upper():7} [{issue.location}] {issue.message}", fg=color)
        typer.echo(f"         Action: {issue.action}")
    counts = {level: sum(item.severity == level for item in issues) for level in ("error", "warning", "info")}
    typer.echo(f"\nModel validation: {counts['error']} errors, {counts['warning']} warnings, {counts['info']} information items")
    typer.echo("This validates model structure and references; it does not certify CAD topology, mesh quality, numerical convergence or physical validity.")
    raise typer.Exit(1 if counts["error"] else 0)


@app.command("preview")
def preview(
    project: Path = typer.Argument(..., exists=True, file_okay=False),
    output: Optional[Path] = typer.Option(None, "--output", "-o"),
) -> None:
    """Generate a 2D plan-view SVG schematic of parametric geometry."""
    model, store = _load(project)
    destination = output or (store.root / "visualisation" / "model-plan-preview.svg")
    path = write_plan_preview(model, destination)
    typer.echo(f"Plan preview: {path}")
    typer.echo("Note: this is a schematic XY projection, not CAD, topology validation or a computational mesh.")


@app.command("export")
def export(
    project: Path = typer.Argument(..., exists=True, file_okay=False),
    output: Optional[Path] = typer.Option(None, "--output", "-o"),
) -> None:
    """Export the solver-neutral model specification with validation findings."""
    model, store = _load(project)
    destination = output or (store.root / "exports" / "engineering-model-spec.json")
    path = export_solver_neutral(model, destination)
    typer.echo(f"Exported: {path}")
    typer.echo("solver_input_generated=false")


@app.command("wizard")
def wizard(project: Path = typer.Argument(..., exists=True, file_okay=False)) -> None:
    """Guided model-building prompts for geometry and physical domains."""
    workspace_document = ensure_desktop_workspace(project, Path(project).name, (10.0, 8.0, 3.0))
    store = ModelStore.open_or_create(project, workspace_document)
    model = store.load()
    typer.secho("\nPEx Model Builder", fg=typer.colors.CYAN, bold=True)
    typer.echo("This guided builder defines the physical model; it does not generate CAD or solver input.")
    if typer.confirm("Add a rectangular-prism geometry?", default=True):
        name = typer.prompt("Geometry name", default=f"Geometry {len(model.geometry) + 1}")
        length = typer.prompt("Length (m)", default=1.0, type=float)
        width = typer.prompt("Width (m)", default=1.0, type=float)
        height = typer.prompt("Height (m)", default=1.0, type=float)
        x = typer.prompt("X origin (m)", default=0.0, type=float)
        y = typer.prompt("Y origin (m)", default=0.0, type=float)
        z = typer.prompt("Z origin (m)", default=0.0, type=float)
        model.geometry.append(BoxGeometry(name=name, length_m=length, width_m=width, height_m=height, position=Point3D(x_m=x, y_m=y, z_m=z)))
    if typer.confirm("Add a physical region?", default=True):
        name = typer.prompt("Region name", default=f"Fluid region {len(model.regions) + 1}")
        role_text = typer.prompt("Region role (fluid/solid/porous)", default="fluid").lower()
        try:
            role = RegionRole(role_text)
        except ValueError as exc:
            raise typer.BadParameter("Region role must be fluid, solid or porous") from exc
        material_name = typer.prompt("Material name", default="Air" if role == RegionRole.FLUID else "User material")
        material = next((m for m in model.materials if m.name.casefold() == material_name.casefold()), None)
        if material is None:
            category = MaterialCategory.FLUID if role == RegionRole.FLUID else MaterialCategory.SOLID if role == RegionRole.SOLID else MaterialCategory.POROUS
            material = Material(name=material_name, category=category)
            model.materials.append(material)
        choices = {str(i + 1): obj for i, obj in enumerate(model.geometry)}
        geometry_ids = []
        if choices:
            typer.echo("Geometry selections:")
            for index, obj in enumerate(model.geometry, 1):
                typer.echo(f" {index}. {obj.name} [{obj.id}]")
            chosen = typer.prompt("Geometry number (blank for unassigned)", default="1")
            if chosen.strip() and chosen in choices:
                geometry_ids = [choices[chosen].id]
        model.regions.append(Region(name=name, role=role, material_id=material.id, geometry_ids=geometry_ids))
    if typer.confirm("Add a boundary condition?", default=False):
        if not model.regions:
            typer.echo("No region exists. Add a region before creating a boundary.")
        else:
            region = model.regions[0]
            name = typer.prompt("Boundary name", default="Inlet")
            kind_text = typer.prompt("Boundary kind (inlet/outlet/wall/fan)", default="inlet").lower()
            try:
                kind = BoundaryKind(kind_text)
            except ValueError as exc:
                raise typer.BadParameter("Use inlet, outlet, wall or fan") from exc
            condition = typer.prompt("Condition", default="uniform velocity")
            quantity = typer.prompt("Physical quantity", default="velocity")
            value = typer.prompt("Value", default=0.5, type=float)
            units = typer.prompt("Units", default="m/s")
            model.boundaries.append(BoundaryCondition(name=name, region_id=region.id, kind=kind, condition=condition, quantity=quantity, value=value, units=units))
    _save(store, model)
    issues = validate_model(model)
    typer.echo(f"Validation summary: {sum(i.severity == 'error' for i in issues)} errors, {sum(i.severity == 'warning' for i in issues)} warnings")


@app.command("studio")
def studio(project: Path = typer.Argument(..., exists=True, file_okay=False)) -> None:
    """Open the graphical Engineering Model Studio for a project."""
    try:
        from PySide6.QtWidgets import QApplication
        from pex.gui.model_studio import ModelStudioDialog
    except ImportError as exc:
        raise typer.BadParameter("Model Studio requires PySide6. Install with: .venv/bin/python -m pip install 'PySide6>=6.10.1,<7'") from exc
    app_qt = QApplication.instance() or QApplication([])
    dialog = ModelStudioDialog(project)
    dialog.show()
    app_qt.exec()

from pex.model.geometry_cli import app as _pie_geometry_app
app.add_typer(_pie_geometry_app, name="geometry")
