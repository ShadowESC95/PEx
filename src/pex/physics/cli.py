"""Terminal workflow for physics, equations, materials and coupling definitions."""
from __future__ import annotations

import json
from pathlib import Path

import typer
from rich.console import Console
from rich.table import Table

from .catalog import PHYSICS_CATALOG, choose_compatible_formulation, get_spec, required_roles_for_formulation
from .schema import (
    CouplingData, MaterialPropertyLaw, MaterialTablePoint, PhysicsCoupling,
    PhysicsInstance, PhysicsSourceTerm,
)
from .service import (
    PhysicsServiceError, export_physics_project, initialise_config, load_config,
    save_config, validate_physics_project,
)

app = typer.Typer(name="physics", help="Configure governing equations, materials and multiphysics relationships.", no_args_is_help=True)
console = Console()


def _project_path(project: Path) -> Path:
    return Path(project).expanduser().resolve()


def _config(project: Path):
    try:
        return load_config(_project_path(project))
    except PhysicsServiceError as exc:
        raise typer.BadParameter(str(exc)) from exc


@app.command("catalog")
def catalog() -> None:
    """List available equation-system definitions and their assumptions."""
    table = Table(title="PEx Physics and Equation Catalogue")
    for name in ("ID", "Physics", "Default formulation", "Required region roles"):
        table.add_column(name)
    for key, spec in PHYSICS_CATALOG.items():
        table.add_row(key, spec.title, spec.default_formulation, ", ".join(spec.required_region_roles))
    console.print(table)
    typer.echo("Catalogue entries describe model intent. Actual solver support depends on adapter/version mapping.")


@app.command("init")
def init(project: Path = typer.Argument(..., exists=True, file_okay=False), profile: str = typer.Option("basic", "--profile", case_sensitive=False)) -> None:
    """Initialise physics and solver selection sidecars from engineering-model.json."""
    try:
        config = initialise_config(project, profile=profile.lower())
    except (PhysicsServiceError, ValueError) as exc:
        raise typer.BadParameter(str(exc)) from exc
    typer.echo(f"Physics configuration saved: {_project_path(project) / 'physics/physics-config.json'}")
    typer.echo(f"Initialised {len(config.instances)} physics instances; solver selection saved under solver/.")
    typer.echo("No solver input has been generated.")


@app.command("show")
def show(project: Path = typer.Argument(..., exists=True, file_okay=False)) -> None:
    """Show selected physics systems, formulations, regions and couplings."""
    config = _config(project)
    typer.echo(f"Project model: {config.project_model_id} | profile={config.profile}")
    table = Table(title="Configured Physics")
    for name in ("Name", "Model", "Formulation", "Enabled", "Regions"):
        table.add_column(name)
    for item in config.instances:
        table.add_row(item.name, item.model_key, item.formulation, "yes" if item.enabled else "no", str(len(item.region_ids)))
    console.print(table)
    typer.echo(f"Couplings: {len(config.couplings)} | temperature-dependent material laws: {len(config.material_laws)}")
    for item in config.instances:
        spec = PHYSICS_CATALOG.get(item.model_key)
        if spec:
            typer.echo(f"\n{spec.title}: {spec.summary}")
            for title, equation in spec.equations:
                typer.echo(f"  {title}: {equation}")


@app.command("add")
def add_model(
    project: Path = typer.Argument(..., exists=True, file_okay=False),
    model: str = typer.Option(..., "--model", help="Physics catalogue ID, e.g. fluid_flow or heat_transfer."),
    region_ids: str = typer.Option("", "--region-ids", help="Comma-separated physical region IDs; defaults to compatible roles."),
    name: str = typer.Option("", "--name"),
    formulation: str = typer.Option("", "--formulation"),
    notes: str = typer.Option("", "--notes"),
) -> None:
    """Add a physics instance linked to one or more physical regions."""
    root = _project_path(project)
    config = _config(root)
    try:
        spec = get_spec(model)
    except KeyError as exc:
        raise typer.BadParameter(str(exc)) from exc
    from pex.model.service import ModelStore
    engineering = ModelStore(root).load()
    regions = [x.strip() for x in region_ids.split(",") if x.strip()]
    available_roles = {str(getattr(r.role, "value", r.role)) for r in engineering.regions}
    chosen_formulation = formulation.strip() or choose_compatible_formulation(model, available_roles)
    if not regions:
        required_roles = set(required_roles_for_formulation(model, chosen_formulation))
        regions = [r.id for r in engineering.regions if str(getattr(r.role, "value", r.role)) in required_roles]
    try:
        item = PhysicsInstance(
            model_key=model, name=name.strip() or spec.title,
            formulation=chosen_formulation,
            region_ids=regions, notes=notes,
            assumptions=list(spec.assumptions[:1]),
        )
        config.instances.append(item)
        config = config.model_validate(config.model_dump())
    except Exception as exc:
        raise typer.BadParameter(str(exc)) from exc
    save_config(root, config)
    typer.echo(f"Added physics instance: {item.name} [{item.id}]")
    typer.echo(f"Regions: {', '.join(item.region_ids) or '(none; validation will block handoff)'}")


@app.command("remove")
def remove_model(
    project: Path = typer.Argument(..., exists=True, file_okay=False),
    instance: str = typer.Argument(..., help="Physics instance ID or exact name."),
) -> None:
    """Remove a physics instance and any coupling edges that reference it."""
    config = _config(project)
    target = next((x for x in config.instances if x.id == instance or x.name == instance), None)
    if target is None:
        raise typer.BadParameter(f"Physics instance not found: {instance}")
    config.instances = [x for x in config.instances if x.id != target.id]
    config.couplings = [x for x in config.couplings if x.source_instance_id != target.id and x.target_instance_id != target.id]
    save_config(project, config)
    typer.echo(f"Removed {target.name} and its associated coupling definitions.")


@app.command("coupling-add")
def coupling_add(
    project: Path = typer.Argument(..., exists=True, file_okay=False),
    name: str = typer.Option(..., "--name"),
    source_instance: str = typer.Option(..., "--source-instance"),
    target_instance: str = typer.Option(..., "--target-instance"),
    source_region: str = typer.Option(..., "--source-region"),
    target_region: str = typer.Option(..., "--target-region"),
    interface_selection: str = typer.Option("", "--interface-selection"),
    source_field: str = typer.Option(..., "--source-field"),
    target_field: str = typer.Option(..., "--target-field"),
    units: str = typer.Option(..., "--units"),
    conservative: bool = typer.Option(True, "--conservative/--consistent"),
    scheme: str = typer.Option("serial_implicit", "--scheme"),
    mapping: str = typer.Option("nearest_projection", "--mapping"),
    backend: str = typer.Option("precice", "--backend"),
    time_window: float = typer.Option(0.01, "--time-window-s", min=0.000000001),
) -> None:
    """Define a coupling edge; this records intent and does not launch preCICE."""
    config = _config(project)
    by_ref = {x.id: x for x in config.instances}
    source = by_ref.get(source_instance) or next((x for x in config.instances if x.name == source_instance), None)
    target = by_ref.get(target_instance) or next((x for x in config.instances if x.name == target_instance), None)
    if source is None or target is None:
        raise typer.BadParameter("Source and target must identify existing physics instance IDs or names.")
    try:
        edge = PhysicsCoupling(
            name=name, backend=backend, source_instance_id=source.id, target_instance_id=target.id,
            source_region_id=source_region, target_region_id=target_region,
            interface_selection_id=interface_selection or None, scheme=scheme,
            mapping_method=mapping, mapping_constraint="conservative" if conservative else "consistent",
            time_window_s=time_window,
            data=[CouplingData(name=f"{source_field}_to_{target_field}", source_field=source_field, target_field=target_field, units=units, conservative=conservative)],
        )
        config.couplings.append(edge)
        config = config.model_validate(config.model_dump())
    except Exception as exc:
        raise typer.BadParameter(str(exc)) from exc
    save_config(project, config)
    typer.echo(f"Saved coupling definition {edge.name} [{edge.id}].")
    typer.echo("This is a solver-neutral coupling specification; no coupled run or preCICE XML is generated.")


@app.command("material-law-add")
def material_law_add(
    project: Path = typer.Argument(..., exists=True, file_okay=False),
    material_id: str = typer.Option(..., "--material-id"),
    property_key: str = typer.Option(..., "--property"),
    units: str = typer.Option(..., "--units"),
    coefficients: str = typer.Option("", "--coefficients", help="Comma-separated coefficients for constant, linear or polynomial laws."),
    law_type: str = typer.Option("constant", "--law", help="constant, linear, polynomial or tabulated"),
    table_json: str = typer.Option("", "--table-json", help='JSON array, e.g. [{"temperature_K":280,"value":1.25},{"temperature_K":320,"value":1.10}].'),
    reference_temperature: float = typer.Option(293.15, "--reference-temperature-K", min=0.000001),
    source: str = typer.Option("User supplied", "--source"),
    uncertainty: float = typer.Option(0.0, "--uncertainty-percent", min=0),
    valid_min: float | None = typer.Option(None, "--valid-min-K", min=0.000001),
    valid_max: float | None = typer.Option(None, "--valid-max-K", min=0.000001),
) -> None:
    """Attach a constant, linear, polynomial or tabulated material-property law."""
    config = _config(project)
    from pex.model.service import ModelStore
    model = ModelStore(project).load()
    if material_id not in {x.id for x in model.materials}:
        raise typer.BadParameter("Material ID does not exist in engineering-model.json")
    try:
        law_name = law_type.strip().lower()
        if law_name == "tabulated":
            if not table_json.strip():
                raise ValueError("Tabulated laws require --table-json with at least two temperature/value points.")
            raw_table = json.loads(table_json)
            if not isinstance(raw_table, list):
                raise ValueError("--table-json must be a JSON array of {temperature_K, value} objects.")
            table = [MaterialTablePoint.model_validate(point) for point in raw_table]
            values = []
        else:
            if not coefficients.strip():
                raise ValueError("This law type requires --coefficients.")
            values = [float(x.strip()) for x in coefficients.split(",") if x.strip()]
            table = []
        law = MaterialPropertyLaw(
            material_id=material_id, property_key=property_key, units=units,
            law_type=law_name, coefficients=values, table=table,
            reference_temperature_K=reference_temperature,
            valid_temperature_min_K=valid_min, valid_temperature_max_K=valid_max,
            source=source, uncertainty_percent=uncertainty or None,
        )
        config.material_laws.append(law)
        config = type(config).model_validate(config.model_dump())
    except Exception as exc:
        raise typer.BadParameter(str(exc)) from exc
    save_config(project, config)
    typer.echo(f"Saved {law_name} material law {property_key} [{law.id}] for material {material_id}.")


@app.command("source-add")
def source_add(
    project: Path = typer.Argument(..., exists=True, file_okay=False),
    physics_instance: str = typer.Option(..., "--physics-instance", help="Physics instance ID or name."),
    region: str = typer.Option(..., "--region", help="Physical region ID."),
    target_variable: str = typer.Option(..., "--target-variable"),
    expression: str = typer.Option(..., "--expression", help="Stored expression metadata; never evaluated by PEx."),
    units: str = typer.Option(..., "--units"),
    sign_convention: str = typer.Option("solver_specific", "--sign-convention"),
    reference: str = typer.Option("User supplied", "--reference"),
    notes: str = typer.Option("", "--notes"),
) -> None:
    """Record an explicit, non-executable physics source-term definition."""
    root = _project_path(project)
    config = _config(root)
    by_id = {item.id: item for item in config.instances}
    instance = by_id.get(physics_instance) or next((x for x in config.instances if x.name == physics_instance), None)
    if instance is None:
        raise typer.BadParameter("Physics instance was not found by ID or exact name.")
    if region not in instance.region_ids:
        raise typer.BadParameter("Source region must already be assigned to the selected physics instance.")
    from pex.model.service import ModelStore
    engineering = ModelStore(root).load()
    if region not in {item.id for item in engineering.regions}:
        raise typer.BadParameter("Source region ID does not exist in engineering-model.json.")
    try:
        term = PhysicsSourceTerm(
            physics_instance_id=instance.id,
            region_id=region,
            target_variable=target_variable,
            expression=expression,
            units=units,
            sign_convention=sign_convention,
            reference=reference,
            notes=notes,
        )
        config.source_terms.append(term)
        config = type(config).model_validate(config.model_dump())
    except Exception as exc:
        raise typer.BadParameter(str(exc)) from exc
    save_config(root, config)
    typer.echo(f"Saved source term [{term.id}] on {instance.name} / region {region}.")
    typer.echo("Expression stored as metadata only; PEx does not evaluate it or generate solver code.")


@app.command("wizard")
def wizard(project: Path = typer.Argument(..., exists=True, file_okay=False)) -> None:
    """Guided interactive selection of physics, formulation and region assignments."""
    root = _project_path(project)
    config = _config(root)
    from pex.model.service import ModelStore
    model = ModelStore(root).load()
    available_roles = {str(getattr(r.role, "value", r.role)) for r in model.regions}
    typer.echo("PEx guided physics setup — select a physics model and compatible formulation.")
    for key, spec in PHYSICS_CATALOG.items():
        typer.echo(f"  {key}: {spec.title} — {spec.summary}")
    key = typer.prompt("Physics model ID", default="fluid_flow")
    try:
        spec = get_spec(key)
    except KeyError as exc:
        raise typer.BadParameter(str(exc)) from exc

    guided_default = choose_compatible_formulation(key, available_roles)
    typer.echo("Formulations: " + ", ".join(spec.formulations))
    formulation = typer.prompt("Formulation", default=guided_default)
    if formulation not in spec.formulations:
        raise typer.BadParameter("Choose one of the listed formulations: " + ", ".join(spec.formulations))

    required_roles = set(required_roles_for_formulation(key, formulation))
    compatible = [
        region for region in model.regions
        if str(getattr(region.role, "value", region.role)) in required_roles
    ]
    represented_roles = {
        str(getattr(region.role, "value", region.role)) for region in compatible
    }
    missing_roles = required_roles - represented_roles
    if missing_roles:
        typer.echo("This formulation is not ready. Missing region roles: " + ", ".join(sorted(missing_roles)))
        typer.echo("Create the required physical domains with `pex model add-region`, then run the wizard again.")
        raise typer.Exit(2)

    typer.echo("Compatible region assignments:")
    for region in compatible:
        typer.echo(f"  {region.name} [{region.id}] ({region.role})")
    item = PhysicsInstance(
        model_key=key, name=spec.title, formulation=formulation,
        region_ids=[region.id for region in compatible],
        assumptions=list(spec.assumptions[:1]),
    )
    config.instances.append(item)
    save_config(root, config)
    typer.echo(f"Saved {item.name} using {formulation}; {len(item.region_ids)} compatible region(s) assigned.")
    typer.echo("Next: `pex physics validate PROJECT` to check materials, boundaries and solver mapping readiness.")


@app.command("validate")
def validate(project: Path = typer.Argument(..., exists=True, file_okay=False)) -> None:
    """Validate physics references, material properties, coupling and solver screening."""
    try:
        report = validate_physics_project(project)
    except PhysicsServiceError as exc:
        raise typer.BadParameter(str(exc)) from exc
    summary = report["summary"]
    typer.echo(f"Physics validation: {report['solver_handoff_status']}")
    typer.echo(f"Active physics: {summary['active_physics_instances']} | couplings: {summary['couplings']} | material laws: {summary['material_laws']}")
    typer.echo(f"Errors: {summary['blocking_errors']} | warnings: {summary['warnings']} | info: {summary['information']}")
    for finding in report["findings"]:
        color = typer.colors.RED if finding["severity"] == "error" else typer.colors.YELLOW if finding["severity"] == "warning" else typer.colors.CYAN
        typer.secho(f"{finding['severity'].upper()} [{finding['code']}] {finding['message']}", fg=color)
        typer.echo(f"  Action: {finding['action']}")
    typer.echo(f"Report: {Path(project).resolve() / 'reports/physics-solver-readiness.json'}")
    typer.echo("Solver input generated: NO")
    if summary["blocking_errors"]:
        raise typer.Exit(1)


@app.command("export")
def export(project: Path = typer.Argument(..., exists=True, file_okay=False)) -> None:
    """Export physics, coupling, materials and solver screening as JSON."""
    try:
        path = export_physics_project(project)
    except PhysicsServiceError as exc:
        raise typer.BadParameter(str(exc)) from exc
    typer.echo(f"Exported: {path}")
    typer.echo("solver_input_generated=false")
