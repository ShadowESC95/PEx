"""Guided PEx terminal workflow.

Run with ``pex guide``. The terminal and desktop use the same stage catalogue
from :mod:`pex.workflow.flow` and the same versioned desktop workspace schema.
"""
from __future__ import annotations

import math
import re
from pathlib import Path
from typing import Optional

import typer

from pex.workflow.flow import PROFILES, WORKFLOW_STAGES

app = typer.Typer(
    name="guide",
    help="Guided engineering workflow from project brief to reproducible report.",
    no_args_is_help=False,
)


def _slug(value: str) -> str:
    value = re.sub(r"[^A-Za-z0-9._-]+", "-", value.strip()).strip("-.")
    return value or "pie-engineering-project"


def _prompt_text(label: str, default: str = "") -> str:
    return typer.prompt(label, default=default, show_default=bool(default))


def _prompt_float(label: str, default: float, minimum: float = 0.0) -> float:
    while True:
        value = typer.prompt(label, default=default, type=float, show_default=True)
        if math.isfinite(value) and value >= minimum:
            return value
        typer.echo(f"Enter a finite value greater than or equal to {minimum}.")


def _prompt_int(label: str, default: int, minimum: int = 0) -> int:
    while True:
        value = typer.prompt(label, default=default, type=int, show_default=True)
        if value >= minimum:
            return value
        typer.echo(f"Enter an integer greater than or equal to {minimum}.")


def _stage_header(index: int, profile: str) -> None:
    stage = WORKFLOW_STAGES[index]
    typer.secho(f"\n[{index + 1}/{len(WORKFLOW_STAGES)}] {stage.title}", fg=typer.colors.CYAN, bold=True)
    typer.echo(stage.purpose)
    if profile == "Basic":
        typer.echo(f"Guidance: {stage.basic_guidance}")
    elif profile == "Advanced":
        typer.echo("Advanced topics: " + ", ".join(stage.advanced_topics))
    else:
        typer.echo("Expert controls: " + ", ".join(stage.expert_topics))


def _add_equipment(document: dict) -> None:
    geometry = document["geometry"]
    equipment = geometry.setdefault("equipment", [])
    while typer.confirm("Add equipment / HVAC item?", default=False):
        typer.echo("Types: Fan, Air handling unit, Server rack, Diffuser, Return grille, Duct, Heat exchanger, Heat source, Pump, Valve, Porous equipment, Other")
        name = _prompt_text("Equipment name", f"Equipment {len(equipment) + 1}")
        kind = _prompt_text("Equipment type", "Fan")
        item = {
            "name": name,
            "equipment_type": kind,
            "quantity": _prompt_int("Quantity", 1, 1),
            "length_m": _prompt_float("Length (m)", 0.0, 0.0),
            "width_m": _prompt_float("Width (m)", 0.0, 0.0),
            "height_m": _prompt_float("Height (m)", 0.0, 0.0),
            "power_w": _prompt_float("Power / heat (W)", 0.0, 0.0),
            "airflow_m3_s": _prompt_float("Airflow (m³/s)", 0.0, 0.0),
            "pressure_rise_pa": _prompt_float("Fan pressure rise (Pa)", 0.0, 0.0),
            "rotational_speed_rpm": _prompt_float("Rotational speed (rpm)", 0.0, 0.0),
            "x_m": float(typer.prompt("X position (m)", default=0.0, type=float)),
            "y_m": float(typer.prompt("Y position (m)", default=0.0, type=float)),
            "z_m": float(typer.prompt("Z position (m)", default=0.0, type=float)),
        }
        equipment.append(item)


def _add_regions_and_boundaries(document: dict, profile: str) -> None:
    regions = document.setdefault("regions", [])
    if not regions:
        regions.append({"name": "Room air", "region_type": "Fluid", "material": "Air", "description": "Primary fluid region"})
    if profile != "Basic":
        while typer.confirm("Add another physical region?", default=False):
            regions.append({
                "name": _prompt_text("Region name", f"Region {len(regions) + 1}"),
                "region_type": _prompt_text("Region type (Fluid / Solid / Porous)", "Fluid"),
                "material": _prompt_text("Material", "Air"),
                "description": _prompt_text("Description", ""),
            })
    boundaries = document.setdefault("boundaries", [])
    while typer.confirm("Add a boundary condition?", default=not boundaries):
        boundaries.append({
            "name": _prompt_text("Boundary name", f"Boundary {len(boundaries) + 1}"),
            "region": _prompt_text("Adjacent region", regions[0].get("name", "Room air")),
            "boundary_type": _prompt_text("Boundary type (Inlet / Outlet / Wall / Symmetry / Interface)", "Inlet"),
            "condition": _prompt_text("Physical condition (e.g. Velocity, Pressure, Temperature)", "Velocity"),
            "value": _prompt_text("Value", "0.5"),
            "units": _prompt_text("Units", "m/s"),
        })


def run_wizard(profile: str = "Basic", directory: Optional[Path] = None) -> Path:
    """Interactively create a project definition and report."""
    from pex.gui.workspace import ProjectWorkspace

    if profile not in PROFILES:
        raise typer.BadParameter(f"Profile must be one of: {', '.join(PROFILES)}")

    typer.secho("PEx — Guided Engineering Workflow", fg=typer.colors.BRIGHT_CYAN, bold=True)
    typer.echo("One workflow shared with the desktop application. Solver execution is enabled only where an adapter can map and validate the model.")
    project_name = _prompt_text("Project name", "New engineering project")
    root = Path(directory).expanduser() if directory else Path.cwd() / _slug(project_name)
    workspace = ProjectWorkspace.create(root, project_name)
    document = workspace.document

    _stage_header(0, profile)
    document["project"]["discipline"] = _prompt_text("Engineering discipline", "Thermal / fluids")
    document["project"]["application"] = _prompt_text("Application", "Building / HVAC / data-centre airflow")
    document["project"]["study_type"] = _prompt_text("Study type", "Steady-state CFD")
    document["brief"]["problem_statement"] = _prompt_text("What system are you modelling and what question must it answer?")
    document["brief"]["objectives"] = _prompt_text("Measurable engineering objectives")
    document["brief"]["acceptance_criteria"] = _prompt_text("Acceptance criteria / target limits")
    document["brief"]["operating_conditions"] = _prompt_text("Operating conditions", "Normal operating condition")
    document["brief"]["assumptions"] = _prompt_text("Known assumptions", "")
    document["brief"]["deliverables"] = _prompt_text("Expected deliverables", "Fields, plots and engineering report")
    while typer.confirm("Register an input dataset or reference file?", default=False):
        data_path = _prompt_text("Dataset / reference file path")
        if data_path:
            document["brief"].setdefault("data_sources", []).append({
                "name": Path(data_path).name,
                "role": _prompt_text("Data role (CAD / measurements / specifications / reference)", "reference"),
                "path": data_path,
                "status": "registered",
            })

    _stage_header(1, profile)
    geometry = document["geometry"]
    geometry["source_type"] = _prompt_text("Geometry source (Parametric envelope / Imported CAD / Existing solver case)", geometry.get("source_type", "Parametric envelope"))
    geometry["source_path"] = _prompt_text("Geometry / case path (leave blank if not available)", geometry.get("source_path", ""))
    geometry["length_m"] = _prompt_float("Overall length (m)", float(geometry.get("length_m", 10.0)), 1e-12)
    geometry["width_m"] = _prompt_float("Overall width (m)", float(geometry.get("width_m", 8.0)), 1e-12)
    geometry["height_m"] = _prompt_float("Overall height (m)", float(geometry.get("height_m", 3.0)), 1e-12)
    _add_equipment(document)
    _add_regions_and_boundaries(document, profile)

    _stage_header(2, profile)
    available_models = ["Fluid flow", "Heat transfer", "Structural mechanics", "Electromagnetics", "Species transport", "Porous media", "Radiation", "Acoustics"]
    typer.echo("Available physics: " + ", ".join(available_models))
    selected = _prompt_text("Select physics models (comma-separated)", ", ".join(document["physics"].get("models", ["Fluid flow"])))
    document["physics"]["models"] = [x.strip() for x in selected.split(",") if x.strip()]
    document["physics"]["turbulence_model"] = _prompt_text("Turbulence closure", document["physics"].get("turbulence_model", "k-omega SST"))
    document["physics"]["buoyancy_model"] = _prompt_text("Buoyancy model", document["physics"].get("buoyancy_model", "Off"))
    document["physics"]["radiation_model"] = _prompt_text("Radiation model", document["physics"].get("radiation_model", "Off"))
    document["physics"]["porous_media_model"] = _prompt_text("Porous-media model", document["physics"].get("porous_media_model", "Darcy-Forchheimer"))
    if profile == "Expert":
        document["physics"]["fluid_formulation"] = _prompt_text("Fluid formulation (Incompressible / Compressible / Low-Mach)", "Incompressible")
        document["physics"]["energy_equation"] = typer.confirm("Solve the energy equation?", default="Heat transfer" in document["physics"]["models"])
        document["physics"]["constitutive_law_notes"] = _prompt_text("Constitutive-law / material model notes", "Newtonian fluid; temperature-independent properties unless defined otherwise")
        document["physics"]["source_terms"] = _prompt_text("Volumetric source terms and units", "")
        document["physics"]["coupling_intent"] = _prompt_text("Coupling intent (e.g. conjugate heat transfer, FSI)", "")
        document["physics"]["reference_temperature_K"] = _prompt_float("Reference temperature (K)", float(document["physics"].get("reference_temperature_K", 293.15)), 1e-12)
        document["physics"]["gravity_m_s2"] = _prompt_float("Gravity magnitude (m/s²)", float(document["physics"].get("gravity_m_s2", 9.81)), 0.0)

    _stage_header(3, profile)
    mesh = document["mesh"]
    mesh["engine"] = _prompt_text("Meshing engine", mesh.get("engine", "Gmsh"))
    mesh["global_size_m"] = _prompt_float("Global target cell size (m)", float(mesh.get("global_size_m", 0.25)), 1e-12)
    mesh["minimum_size_m"] = _prompt_float("Minimum cell size (m)", float(mesh.get("minimum_size_m", 0.025)), 1e-12)
    mesh["growth_rate"] = _prompt_float("Mesh growth rate", float(mesh.get("growth_rate", 1.2)), 1.0)
    mesh["boundary_layers"] = _prompt_int("Boundary-layer count", int(mesh.get("boundary_layers", 3)), 0)
    mesh["first_layer_height_m"] = _prompt_float("First layer height (m)", float(mesh.get("first_layer_height_m", 0.003)), 1e-12)
    if profile != "Basic":
        mesh["quality_target"] = _prompt_text("Mesh quality objective", mesh.get("quality_target", "Balanced"))
        mesh["local_refinements"] = []
        while typer.confirm("Add a local mesh refinement region?", default=False):
            mesh["local_refinements"].append({
                "name": _prompt_text("Refinement name", f"Refinement {len(mesh['local_refinements']) + 1}"),
                "target_size_m": _prompt_float("Target size (m)", float(mesh["minimum_size_m"]), 1e-12),
                "reason": _prompt_text("Reason / physical feature", "Near-wall or equipment region"),
            })
    if profile == "Expert":
        mesh["target_y_plus"] = _prompt_float("Target y+ (0 if not applicable)", 1.0, 0.0)
        mesh["maximum_non_orthogonality_target_deg"] = _prompt_float("Maximum non-orthogonality target (deg)", 65.0, 0.0)
        mesh["maximum_skewness_target"] = _prompt_float("Maximum skewness target", 4.0, 0.0)

    _stage_header(4, profile)
    solver = document["solver"]
    solver["engine"] = _prompt_text("Solver engine", solver.get("engine", "OpenFOAM"))
    solver["solver"] = _prompt_text("Solver formulation", solver.get("solver", "foamRun / fluid"))
    solver["run_mode"] = _prompt_text("Run mode (Steady-state / Transient)", solver.get("run_mode", "Steady-state"))
    solver["end_time_s"] = _prompt_float("End time / maximum physical time (s)", float(solver.get("end_time_s", 100.0)))
    if solver["run_mode"].lower().startswith("trans"):
        solver["time_step_s"] = _prompt_float("Time step (s)", float(solver.get("time_step_s", 0.01)))
    if profile != "Basic":
        solver["maximum_iterations"] = _prompt_int("Maximum iterations", int(solver.get("maximum_iterations", 1000)), 1)
        solver["absolute_tolerance"] = _prompt_float("Absolute tolerance", float(solver.get("absolute_tolerance", 1e-8)), 1e-16)
        solver["relative_tolerance"] = _prompt_float("Relative tolerance", float(solver.get("relative_tolerance", 1e-4)), 1e-16)
        solver["pressure_linear_solver"] = _prompt_text("Pressure linear solver", "GAMG")
        solver["momentum_linear_solver"] = _prompt_text("Momentum linear solver", "smoothSolver")
        solver["pressure_discretisation"] = _prompt_text("Pressure discretisation scheme", "Second-order where stable")
        solver["momentum_discretisation"] = _prompt_text("Momentum discretisation scheme", "Second-order where stable")
        solver["under_relaxation_notes"] = _prompt_text("Under-relaxation / nonlinear strategy", "Use solver-appropriate defaults, then assess convergence")
    if profile == "Expert":
        solver["restart_policy"] = _prompt_text("Checkpoint / restart policy", "Write restart fields at regular intervals")
        solver["parallel_decomposition"] = _prompt_text("Parallel decomposition method", "scotch")
        solver["write_interval_s"] = _prompt_float("Result write interval (s)", float(solver.get("write_interval_s", 1.0)), 1e-12)
    solver["parallel"] = typer.confirm("Enable parallel execution?", default=bool(solver.get("parallel", False)))
    if solver["parallel"]:
        solver["cores"] = _prompt_int("CPU cores", int(solver.get("cores", 4)), 1)

    _stage_header(5, profile)
    verification = document["verification"]
    verification["required_checks"] = [
        "Geometry and region assignment reviewed",
        "Boundary conditions reviewed",
        "Mesh quality reviewed",
        "Solver convergence reviewed",
        "Mass conservation reviewed",
        "Energy conservation reviewed",
        "Sensitivity / grid independence assessed",
    ]
    verification["mass_balance_tolerance_percent"] = _prompt_float("Mass-balance tolerance (%)", float(verification.get("mass_balance_tolerance_percent", 1.0)), 1e-12)
    verification["energy_balance_tolerance_percent"] = _prompt_float("Energy-balance tolerance (%)", float(verification.get("energy_balance_tolerance_percent", 2.0)), 1e-12)

    _stage_header(6, profile)
    typer.echo("Result files can be attached after a solver run. Native field visualisation is a separate results capability and is not implied by attaching a file.")
    results = document.setdefault("results", {}).setdefault("files", [])
    while typer.confirm("Attach an existing result file?", default=False):
        p = _prompt_text("Result file path")
        if p:
            results.append({"name": Path(p).name, "type": Path(p).suffix.lstrip(".") or "file", "size": "", "path": p})

    _stage_header(7, profile)
    workspace.save()
    from pex.model.service import ModelStore
    engineering_model_store = ModelStore.open_or_create(workspace.root, workspace.document)
    typer.echo(f"Engineering model: {engineering_model_store.path}")
    findings = workspace.validate()
    specification = workspace.export_specification()
    report = workspace.write_report()
    errors = sum(x.severity == "error" for x in findings)
    warnings = sum(x.severity == "warning" for x in findings)
    typer.echo("\nProject definition saved.")
    typer.echo(f"Workspace: {workspace.file}")
    typer.echo(f"Specification: {specification}")
    typer.echo(f"Report: {report}")
    typer.echo(f"Validation findings: {errors} errors, {warnings} warnings")
    typer.echo("Solver input generation/execution has not been claimed; adapter mapping and capability validation are required.")
    return workspace.file


@app.callback(invoke_without_command=True)
def guide(
    ctx: typer.Context,
    profile: str = typer.Option("Basic", "--profile", help="Basic, Advanced or Expert workflow."),
    directory: Optional[Path] = typer.Option(None, "--directory", help="Target project directory. Created if it does not exist."),
) -> None:
    """Start the interactive project workflow when no subcommand is supplied."""
    if ctx.invoked_subcommand is None:
        normalized = profile.capitalize()
        if normalized not in PROFILES:
            raise typer.BadParameter(f"Profile must be one of: {', '.join(PROFILES)}")
        run_wizard(normalized, directory)


@app.command("stages")
def list_stages() -> None:
    """List the shared workflow stages and what each stage covers."""
    for index, stage in enumerate(WORKFLOW_STAGES, 1):
        typer.echo(f"{index}. {stage.title} — {stage.description}")


@app.command("validate")
def validate_project(project_directory: Path = typer.Argument(..., exists=True, file_okay=False, dir_okay=True)) -> None:
    """Validate an existing PEx desktop workspace."""
    from pex.gui.workspace import ProjectWorkspace

    workspace = ProjectWorkspace.open(project_directory)
    findings = workspace.validate()
    for item in findings:
        typer.echo(f"{item.severity.upper():7} [{item.stage}] {item.message} -> {item.action}")
    errors = sum(x.severity == "error" for x in findings)
    warnings = sum(x.severity == "warning" for x in findings)
    typer.echo(f"\n{errors} errors, {warnings} warnings, {len(findings)} total findings")
    raise typer.Exit(1 if errors else 0)
