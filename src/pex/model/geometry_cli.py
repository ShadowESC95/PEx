"""Terminal commands for the PEx parametric 3D geometry workbench."""
from __future__ import annotations

from pathlib import Path

import typer

from pex.model.geometry import export_gmsh_geo, geometry_facets, run_gmsh_3d, semantic_subentities
from pex.model.schema import NamedSelection
from pex.model.service import ModelStore, ModelStoreError

app = typer.Typer(
    name="geometry",
    help="Inspect, select, export and mesh parametric 3D geometry.",
    no_args_is_help=True,
)


def _load(project: Path):
    try:
        store = ModelStore(project)
        return store.load(), store
    except ModelStoreError as exc:
        raise typer.BadParameter(str(exc)) from exc


@app.command("inspect")
def inspect_geometry(project: Path = typer.Argument(..., exists=True, file_okay=False)) -> None:
    """List solids, bounds and available semantic face labels."""
    from pex.model.geometry import model_bounds
    model, _ = _load(project)
    lo, hi = model_bounds(model)
    typer.echo(f"Model: {model.name}")
    typer.echo("Bounding box (m):")
    typer.echo(f"  min=({lo[0]:.6g}, {lo[1]:.6g}, {lo[2]:.6g})")
    typer.echo(f"  max=({hi[0]:.6g}, {hi[1]:.6g}, {hi[2]:.6g})")
    typer.echo(f"Solids: {len(model.geometry)} | Named selections: {len(model.named_selections)}")
    for obj in model.geometry:
        labels = ", ".join(semantic_subentities(obj))
        typer.echo(f"  {obj.name} [{obj.id}] shape={obj.shape}; faces: {labels}")
        typer.echo(f"    tessellated inspection facets={len(geometry_facets(obj))} (display only)")
    for selection in model.named_selections:
        typer.echo(f"  Selection: {selection.name} [{selection.id}] dim={selection.entity_dimension} geometry={','.join(selection.geometry_ids)} subentities={','.join(selection.subentities)}")


@app.command("faces")
def list_faces(
    project: Path = typer.Argument(..., exists=True, file_okay=False),
    geometry: str = typer.Argument(..., help="Geometry name or ID."),
) -> None:
    """List semantic face labels for a parametric solid."""
    model, _ = _load(project)
    obj = next((x for x in model.geometry if x.id == geometry or x.name.casefold() == geometry.casefold()), None)
    if obj is None:
        raise typer.BadParameter(f"Geometry not found: {geometry}")
    typer.echo(f"Geometry: {obj.name} ({obj.shape})")
    for label in semantic_subentities(obj):
        typer.echo(f"  {label}")


@app.command("select")
def create_named_selection(
    project: Path = typer.Argument(..., exists=True, file_okay=False),
    name: str = typer.Option(..., "--name"),
    geometry: str = typer.Option(..., "--geometry", help="Geometry name or ID."),
    faces: str = typer.Option(..., "--faces", help="Comma-separated semantic face labels."),
    notes: str = typer.Option("", "--notes"),
) -> None:
    """Create a persistent named surface selection for boundary assignment."""
    model, store = _load(project)
    obj = next((x for x in model.geometry if x.id == geometry or x.name.casefold() == geometry.casefold()), None)
    if obj is None:
        raise typer.BadParameter(f"Geometry not found: {geometry}")
    labels = [x.strip().lower() for x in faces.split(",") if x.strip()]
    allowed = set(semantic_subentities(obj))
    invalid = sorted(set(labels) - allowed)
    if not labels or invalid:
        raise typer.BadParameter(f"Invalid face labels: {invalid or 'no labels provided'}. Allowed: {', '.join(sorted(allowed))}")
    if any(x.name.casefold() == name.casefold() for x in model.named_selections):
        raise typer.BadParameter(f"A named selection already exists with name: {name}")
    selection = NamedSelection(name=name, entity_dimension="surface", geometry_ids=[obj.id], subentities=labels, notes=notes)
    model.named_selections.append(selection)
    store.save(model)
    typer.echo(f"Created named selection: {selection.name}")
    typer.echo(f"Selection ID: {selection.id}")
    typer.echo("Reference this selection ID from a boundary condition. Face labels are semantic model references, not persistent CAD kernel face numbers.")


@app.command("remove-selection")
def remove_named_selection(
    project: Path = typer.Argument(..., exists=True, file_okay=False),
    selection: str = typer.Argument(..., help="Named selection name or ID."),
) -> None:
    """Remove a named selection and clear any boundary references to it."""
    model, store = _load(project)
    target = next((x for x in model.named_selections if x.id == selection or x.name.casefold() == selection.casefold()), None)
    if target is None:
        raise typer.BadParameter(f"Named selection not found: {selection}")
    model.named_selections = [x for x in model.named_selections if x.id != target.id]
    for boundary in model.boundaries:
        boundary.named_selection_ids = [x for x in boundary.named_selection_ids if x != target.id]
    store.save(model)
    typer.echo(f"Removed named selection: {target.name}")


@app.command("export-gmsh")
def export_gmsh(
    project: Path = typer.Argument(..., exists=True, file_okay=False),
    output: Path = typer.Option(Path("geometry/model.geo"), "--output", "-o"),
) -> None:
    """Export parametric solids and supported physical groups to Gmsh .geo."""
    model, store = _load(project)
    destination = output if output.is_absolute() else store.root / output
    try:
        result = export_gmsh_geo(model, destination)
    except Exception as exc:
        raise typer.BadParameter(str(exc)) from exc
    typer.echo(f"Gmsh geometry: {result}")
    typer.echo("Kernel: OpenCASCADE")
    typer.echo("Includes physical volume groups for regions and supported named surface groups.")
    typer.echo("This is geometry export only; it is not a mesh-quality or solver validation.")


@app.command("mesh-gmsh")
def mesh_gmsh(
    project: Path = typer.Argument(..., exists=True, file_okay=False),
    output: Path = typer.Option(Path("mesh/model.msh"), "--output", "-o"),
    executable: str = typer.Option("", "--executable", help="Optional explicit Gmsh executable path."),
    timeout_s: int = typer.Option(1800, "--timeout-s", min=1, max=86400),
) -> None:
    """Generate a 3D MSH4 mesh with an installed Gmsh executable."""
    model, store = _load(project)
    destination = output if output.is_absolute() else store.root / output
    try:
        result = run_gmsh_3d(model, store.root, destination, executable or None, timeout_s)
    except (RuntimeError, OSError, TimeoutError) as exc:
        raise typer.BadParameter(str(exc)) from exc
    typer.echo(f"Gmsh executable: {result.executable}")
    typer.echo(f"Geometry script: {result.geometry_file}")
    typer.echo(f"Mesh: {result.mesh_file} ({result.mesh_file.stat().st_size} bytes)")
    typer.echo("Mesh generation completed. Run PEx mesh inspection and quality checks before solver handoff.")


@app.command("studio")
def geometry_studio(project: Path = typer.Argument(..., exists=True, file_okay=False)) -> None:
    """Open the interactive 3D parametric geometry workbench."""
    try:
        from PySide6.QtWidgets import QApplication
        from pex.gui.geometry_workbench import GeometryWorkbenchDialog
    except ImportError as exc:
        raise typer.BadParameter("The 3D Geometry Workbench requires PySide6.") from exc
    app_qt = QApplication.instance() or QApplication([])
    dialog = GeometryWorkbenchDialog(project)
    dialog.show()
    app_qt.exec()
