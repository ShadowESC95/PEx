"""PEx cross-platform command-line interface."""

from pathlib import Path
import typer
from importlib.metadata import version, PackageNotFoundError

from rich import print
from rich.table import Table

from pex.core.platform_info import (
    detect_tools,
    hardware_profile,
    load_user_config,
    user_config_path,
)

from pex.adapters.openfoam.adapter import (
    inspect_case,
    run_check_mesh,
    OpenFOAMError,
)

from pex.core.project_registry import (
    load_project,
    inspect_assets,
    ProjectError,
)

app = typer.Typer(
    help="PEx - Physics/Engineering Computer-Aided",
    invoke_without_command=True,
    no_args_is_help=True,
)


@app.callback()
def root_options(
    version_flag: bool = typer.Option(
        False,
        "--version",
        is_eager=True,
        help="Show the installed PEx version and exit.",
    ),
) -> None:
    """PEx command-line options."""
    if version_flag:
        try:
            installed_version = version("pex-engineering-platform")
        except PackageNotFoundError:
            installed_version = "unknown (package metadata not installed)"
        print(f"PEx {installed_version}")
        raise typer.Exit()


@app.command()
def status():
    """Display platform status."""

    print("\n[bold cyan]PEx[/bold cyan]")
    print("Physics/Engineering Computer-Aided")
    try:
        platform_version = version("pex-engineering-platform")
    except PackageNotFoundError:
        platform_version = "0.4.0"
    print(f"Platform version: {platform_version}")
    print("Project model: implemented")
    print("Project validation: implemented")
    print("Portable software discovery: implemented")
    print("Hardware discovery: implemented")
    print("Solver adapters: under development")


@app.command()
def probe():
    """Detect available engineering software."""

    table = Table(title="PEx Engineering Software Inventory")

    table.add_column("Component")
    table.add_column("Executable")
    table.add_column("Status")
    table.add_column("Location")

    for name, executable in detect_tools().items():

        if executable:
            table.add_row(
                name,
                Path(executable).name,
                "[green]DETECTED[/green]",
                executable,
            )
        else:
            table.add_row(
                name,
                "-",
                "[yellow]NOT DETECTED[/yellow]",
                "-",
            )

    print(table)


@app.command("system-info")
def system_info():
    """Display OS and hardware capabilities."""

    data = hardware_profile()

    print("\n[bold cyan]PEx Hardware Profile[/bold cyan]")

    print(f"Operating system: {data['os']}")
    print(f"Architecture: {data['architecture']}")
    print(f"Python: {data['python']}")
    print(f"Logical CPU cores: {data['logical_cpus']}")

    for key, label in [
        ("ram_total", "Total RAM"),
        ("ram_available", "Available RAM"),
        ("disk_free", "Free disk space"),
    ]:
        value = data[key]

        if value is not None:
            print(f"{label}: {value / (1024 ** 3):.2f} GiB")

    print(f"WSL environment: {data['wsl']}")
    print(f"Container environment: {data['container']}")

    if data["gpus"]:
        for gpu in data["gpus"]:
            print(f"GPU: {gpu}")
    else:
        print("GPU: No supported GPU runtime detected")

    print(f"\nUser configuration: {data['config']}")


@app.command("validate-project")
def validate_project(
    manifest: Path = typer.Argument(
        ...,
        exists=True,
        readable=True
    ),
    hash_assets: bool = typer.Option(
        False,
        "--hash-assets",
        help="Calculate SHA-256 hashes of referenced assets."
    ),
):
    """Validate a project and inspect registered assets."""

    try:
        project, root = load_project(manifest)

        report = inspect_assets(
            project,
            root,
            hash_assets=hash_assets,
        )

    except ProjectError as exc:
        raise typer.BadParameter(str(exc)) from exc

    print("\n[bold green]PROJECT VALID[/bold green]")
    print(f"Name: {project.name}")
    print(f"ID: {project.project_id}")

    for asset in report:

        state = (
            "[green]PRESENT[/green]"
            if asset["exists"]
            else "[yellow]NOT FOUND[/yellow]"
        )

        print(f"\nAsset: {asset['id']}")
        print(f"Path: {asset['path']}")
        print(f"Status: {state}")
        print(f"Read only: {asset['read_only']}")


@app.command("config-path")
def config_path():
    """Show the per-user configuration location."""

    print(user_config_path())




# OpenFOAM adapter commands
openfoam_app = typer.Typer(
    help="OpenFOAM case inspection and validation"
)


@openfoam_app.command("inspect")
def openfoam_inspect(
    case: Path = typer.Argument(
        ...,
        exists=True,
        file_okay=False,
        dir_okay=True,
        readable=True,
    ),
):
    """Inspect an OpenFOAM case without modifying it."""

    try:
        data = inspect_case(case)
    except OpenFOAMError as exc:
        raise typer.BadParameter(str(exc)) from exc

    print("[bold cyan]OpenFOAM Case Inspection[/bold cyan]")
    print(f"Case: {data['case']}")
    print(f"Execution application: {data['application']}")
    print(f"Solver module: {data['solver_module'] or 'Not specified'}")
    print(f"Multi-region: {data['region_solvers_present']}")
    print(f"Solver executable: {data['solver_executable'] or 'Not detected'}")
    print(f"Start mode: {data['start_from']}")
    print(f"Start time: {data['start_time']}")
    print(f"Selected initial time: {data['selected_initial_time']}")
    print(f"End time: {data['end_time']}")
    print(f"Time step: {data['delta_t']}")
    print(f"Write control: {data['write_control']}")
    print(f"Write interval: {data['write_interval']}")
    print(f"Initial fields: {', '.join(data['initial_fields']) or 'None'}")
    print(f"Available time directories: {len(data['time_directories'])}")
    print(f"Mesh complete: {data['mesh_complete']}")
    print(f"fvSchemes present: {data['fv_schemes_present']}")
    print(f"fvSolution present: {data['fv_solution_present']}")

    for name, present in data["mesh_files"].items():
        state = "[green]PRESENT[/green]" if present else "[red]MISSING[/red]"
        print(f"Mesh file {name}: {state}")


@openfoam_app.command("patch-map-template")
def openfoam_patch_map_template(
    project: Path = typer.Argument(..., exists=True, file_okay=False, dir_okay=True),
    base_case: Path = typer.Option(..., "--base-case", exists=True, file_okay=False, dir_okay=True),
    output: Path = typer.Option(..., "--output", help="New JSON patch-map template path."),
):
    """Create an editable PEx-boundary to OpenFOAM-mesh-patch map template."""
    from pex.adapters.openfoam.compiler import (
        OpenFOAMMappingError, load_model, write_patch_map_template,
    )
    try:
        model = load_model(project)
        created = write_patch_map_template(model, base_case, output)
    except OpenFOAMMappingError as exc:
        raise typer.BadParameter(str(exc)) from exc
    print(f"[green]Patch-map template created:[/green] {created}")
    print("Review every boundary binding and save the completed JSON before compilation.")


@openfoam_app.command("compile-model")
def openfoam_compile_model(
    project: Path = typer.Argument(..., exists=True, file_okay=False, dir_okay=True),
    base_case: Path = typer.Option(..., "--base-case", exists=True, file_okay=False, dir_okay=True),
    patch_map: Path = typer.Option(..., "--patch-map", exists=True, file_okay=True, dir_okay=False),
    output: Path = typer.Option(..., "--output", help="New isolated generated-case directory."),
    apply: bool = typer.Option(False, "--apply", help="Write the generated case. Without this flag, run a no-write mapping preview."),
):
    """Map a bounded PEx model to a new OpenFOAM Foundation 14 case.

    This 0.6.0 compiler supports single-region laminar incompressible flow only.
    It copies an existing mesh, generates the supported input dictionaries and
    never runs the solver.
    """
    from pex.adapters.openfoam.compiler import (
        OpenFOAMMappingError, build_mapping_plan, generate_case,
        load_model, load_patch_map,
    )
    try:
        model = load_model(project)
        mapping = load_patch_map(patch_map)
        plan = build_mapping_plan(model, base_case, mapping)
        destination = output.expanduser().resolve()
        base = base_case.expanduser().resolve()
        if destination.exists():
            raise OpenFOAMMappingError(f"Refusing to overwrite existing output case: {destination}")
        if destination == base or base in destination.parents:
            raise OpenFOAMMappingError("Generated output must not be inside the base mesh case.")
        if apply:
            result = generate_case(model, base_case, mapping, destination)
    except OpenFOAMMappingError as exc:
        raise typer.BadParameter(str(exc)) from exc

    print("[bold cyan]PEx → OpenFOAM Foundation 14 mapping[/bold cyan]")
    print(f"Model: {plan['model_name']} [{plan['model_id']}]")
    print(f"Solver: {plan['executable']} / {plan['solver_module']}")
    print(f"Run mode: {plan['run_mode']}")
    print(f"Fluid region: {plan['region']['name']}")
    print(f"Material: {plan['material']['name']}")
    print(f"Kinematic viscosity: {plan['material']['kinematic_viscosity_m2_s']:.9g} m²/s")
    print(f"Boundary mappings: {len(plan['boundary_mappings'])}")
    for item in plan['boundary_mappings']:
        print(f"  {item['name']} → {item['patch']} ({item['kind']})")
    print(f"Mesh patches mapped: {len(plan['mesh']['patches'])}")
    print("Physics generated: fluid_flow only")
    print("Solver execution: [yellow]NOT RUN[/yellow]")
    print("Heat transfer, porous media, turbulence, multiregion and CAD/mesh generation are not supported by this compiler release.")
    if apply:
        print(f"[bold green]Generated case:[/bold green] {result['output_case']}")
        print(f"Manifest: {result['manifest']}")
        print(f"Generated dictionaries: {len(result['generated_files'])}")
        print("Generation status: generated_not_executed")
    else:
        print(f"[green]Mapping preview passed.[/green] No files written. Output target: {destination}")
        print("Re-run with --apply to generate the isolated case.")


@openfoam_app.command("validate-generated")
def openfoam_validate_generated(
    case: Path = typer.Argument(..., exists=True, file_okay=False, dir_okay=True),
):
    """Verify PEx-generated OpenFOAM case file and mesh hashes; does not run a solver."""
    from pex.adapters.openfoam.compiler import OpenFOAMMappingError, validate_generated_case
    try:
        report = validate_generated_case(case)
    except OpenFOAMMappingError as exc:
        raise typer.BadParameter(str(exc)) from exc
    print("[bold green]Generated case integrity: PASS[/bold green]")
    print(f"Generated files checked: {report['generated_files_checked']}")
    print(f"Mesh files checked: {report['mesh_files_checked']}")
    print("Solver execution: NOT RUN")
    print("Solver execution validity: NOT ESTABLISHED")


@openfoam_app.command("check-mesh")
def openfoam_check_mesh(
    case: Path = typer.Argument(
        ...,
        exists=True,
        file_okay=False,
        dir_okay=True,
        readable=True,
    ),
    timeout: int = typer.Option(
        1800,
        "--timeout",
        min=1,
        help="Maximum checkMesh runtime in seconds.",
    ),
):
    """Validate a source case mesh and save logs inside PEx."""

    project_root = Path(__file__).resolve().parents[3]
    log_dir = project_root / "logs" / "openfoam"

    timestamp = __import__("datetime").datetime.now().strftime(
        "%Y%m%d_%H%M%S"
    )

    log_path = log_dir / f"checkMesh_{timestamp}.log"

    try:
        result = run_check_mesh(
            case,
            log_path,
            timeout=timeout,
        )
    except OpenFOAMError as exc:
        raise typer.BadParameter(str(exc)) from exc

    print("\n[bold]PEx OpenFOAM mesh validation[/bold]")
    print(f"Return code: {result['returncode']}")
    print(f"Mesh validation: {'[green]PASS[/green]' if result['mesh_ok'] else '[red]FAIL[/red]'}")
    print(f"Log: {result['log']}")

    if not result["mesh_ok"]:
        print(result["output"][-6000:])
        raise typer.Exit(code=1)


app.add_typer(openfoam_app, name="openfoam")



@openfoam_app.command("prepare-restart")
def openfoam_prepare_restart(
    case: Path = typer.Argument(
        ...,
        exists=True,
        file_okay=False,
        dir_okay=True,
    ),
    end_time: float = typer.Option(
        ...,
        "--end-time",
        help="New simulation end time, greater than the latest time."
    ),
    reserve_gib: float = typer.Option(
        4.0,
        "--reserve-gib",
        min=1.0,
        help="Minimum disk space to preserve after preparation."
    ),
):
    """Prepare an isolated continuation without copying historical times."""

    from pex.adapters.openfoam.run_manager import prepare_restart

    project_root = Path(__file__).resolve().parents[3]
    runs_root = project_root / "runs" / "openfoam"

    try:
        result = prepare_restart(
            case,
            runs_root,
            end_time,
            reserve_gib,
        )
    except Exception as exc:
        raise typer.BadParameter(str(exc)) from exc

    print("[bold green]PEx RUN PREPARED[/bold green]")
    print(f"Run ID: {result['run_id']}")
    print(f"Run directory: {result['run_dir']}")
    print(f"Source latest time: {result['source_latest_time']}")
    print(f"New end time: {result['target_end_time']}")
    print(
        f"Initial copy: "
        f"{result['initial_copy_bytes'] / (1024**2):.2f} MiB"
    )
    print(
        f"Free disk before preparation: "
        f"{result['available_disk_bytes'] / (1024**3):.2f} GiB"
    )


@openfoam_app.command("run")
def openfoam_run(
    run_dir: Path = typer.Argument(
        ...,
        exists=True,
        file_okay=False,
        dir_okay=True,
    ),
    timeout: int = typer.Option(
        900,
        "--timeout",
        min=1,
        help="Maximum solver runtime in seconds."
    ),
):
    """Execute a prepared PEx OpenFOAM run in serial mode."""

    from pex.adapters.openfoam.run_manager import execute_run

    project_root = Path(__file__).resolve().parents[3]
    allowed_root = (project_root / "runs" / "openfoam").resolve()
    run_dir = run_dir.expanduser().resolve()

    if not run_dir.is_relative_to(allowed_root):
        raise typer.BadParameter(
            "Run directory must be inside PEx runs/openfoam."
        )

    try:
        result = execute_run(run_dir, timeout)
    except Exception as exc:
        raise typer.BadParameter(str(exc)) from exc

    print("[bold]PEx Solver Execution[/bold]")
    print(f"State: {result['state']}")
    print(f"Return code: {result['returncode']}")
    print(f"Log: {result['log']}")
    print(f"Time directories: {len(result['time_directories'])}")

    if result["state"] != "completed":
        print("[red]Solver execution failed or timed out.[/red]")
        raise typer.Exit(code=1)

    print("[bold green]Solver execution completed.[/bold green]")



# Shared guided workflow used by both the PEx terminal and desktop UI.
from pex.workflow.guided_cli import app as _pie_guide_app
app.add_typer(_pie_guide_app, name="guide")
from pex.model.cli import app as _pie_model_app
app.add_typer(_pie_model_app, name="model")

# PEx Phase 4.1/5 CAD and meshing command groups.
from pex.model.cad_cli import app as cad_app
from pex.model.mesh_cli import app as mesh_app
app.add_typer(cad_app, name="cad")
app.add_typer(mesh_app, name="mesh")

from pex.physics.cli import app as _pie_physics_app
from pex.solver.cli import app as _pie_solver_app
app.add_typer(_pie_physics_app, name="physics")
app.add_typer(_pie_solver_app, name="solver")

from pex.workflow.preparation_cli import app as _pie_preparation_app
app.add_typer(_pie_preparation_app, name="prepare")

from pex.model.topology_cli import app as _pie_topology_app
app.add_typer(_pie_topology_app, name="topology")

# Shared Project Manager services: discovery, recent projects and engineering import.
from pex.projects.cli import app as _pex_project_app
app.add_typer(_pex_project_app, name="project")
@openfoam_app.command("results")
def openfoam_results(
    run: Path = typer.Argument(
        ...,
        exists=True,
        file_okay=False,
        dir_okay=True,
        readable=True,
    ),
):
    """Extract solver metrics and verify a managed OpenFOAM run."""

    from pex.adapters.openfoam.run_manager import inspect_results

    try:
        result = inspect_results(run)
    except OpenFOAMError as exc:
        raise typer.BadParameter(str(exc)) from exc

    report = result["report"]

    print("\n[bold cyan]PEx OpenFOAM Results[/bold cyan]")
    print(f"Run ID: {report['run_id']}")
    print(f"Run state: {report['run_state']}")
    print(f"Return code: {report['returncode']}")
    print(f"Target end time: {report['target_end_time']}")
    print(f"Latest written time: {report['latest_written_time']}")
    print(f"Logged time steps: {report['logged_time_steps']}")

    completion = report["validated_completion"]
    status = "[green]PASS[/green]" if completion else "[yellow]NOT VERIFIED[/yellow]"
    print(f"Completion validation: {status}")
    print(f"Normal solver termination: {report['log_ended_normally']}")

    execution = report["execution"]
    if execution:
        print(
            "Execution time: "
            f"{execution['execution_time_seconds']:.3f} s"
        )
        print(
            "Clock time: "
            f"{execution['clock_time_seconds']:.3f} s"
        )

    continuity = report["continuity"]
    if continuity["last"]:
        print(
            "Last cumulative continuity error: "
            f"{continuity['last']['cumulative']:.6g}"
        )
        print(
            "Maximum absolute global continuity error: "
            f"{continuity['maximum_absolute_global_error']:.6g}"
        )

    courant = report["courant"]
    if courant["last"]:
        print(
            "Last maximum Courant number: "
            f"{courant['last']['max']:.6g}"
        )
        print(
            "Maximum observed Courant number: "
            f"{courant['maximum_observed']:.6g}"
        )

    table = Table(title="Residual Summary")
    table.add_column("Field")
    table.add_column("Samples", justify="right")
    table.add_column("Last initial residual", justify="right")
    table.add_column("Last final residual", justify="right")

    for field, values in report["residual_summary"].items():
        table.add_row(
            field,
            str(values["samples"]),
            f"{values['last_initial_residual']:.4e}",
            f"{values['last_final_residual']:.4e}",
        )

    print(table)
    print(f"Results JSON: {result['results_json']}")
    print(f"Residual CSV: {result['residuals_csv']}")
    print("Residual SVG:", result["residuals_svg"])


@openfoam_app.command("compare")
def openfoam_compare(
    runs: list[Path] = typer.Argument(
        ...,
        exists=True,
        file_okay=False,
        dir_okay=True,
        readable=True,
    ),
):
    """Compare metrics from two or more PEx-managed OpenFOAM runs."""

    import json
    from datetime import datetime, timezone

    from pex.adapters.openfoam.run_manager import compare_run_results

    try:
        result = compare_run_results(runs)
    except OpenFOAMError as exc:
        raise typer.BadParameter(str(exc)) from exc

    project_root = Path(__file__).resolve().parents[3]
    report_dir = project_root / "reports" / "openfoam"
    report_dir.mkdir(parents=True, exist_ok=True)

    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    report_path = report_dir / f"comparison_{timestamp}.json"

    report_path.write_text(
        json.dumps(result, indent=2),
        encoding="utf-8",
    )

    table = Table(title="PEx OpenFOAM Run Comparison")
    table.add_column("Run")
    table.add_column("Completion")
    table.add_column("Final / Target (s)")
    table.add_column("Steps", justify="right")
    table.add_column("Max Co", justify="right")
    table.add_column("Max |Global continuity|", justify="right")
    table.add_column("CPU time (s)", justify="right")

    for item in result["runs"]:
        completion = (
            "[green]PASS[/green]"
            if item["validated_completion"]
            else "[yellow]NOT VERIFIED[/yellow]"
        )

        final_time = item["latest_written_time"]
        target_time = item["target_end_time"]
        time_text = (
            f"{final_time} / {target_time}"
            if final_time is not None and target_time is not None
            else "Unavailable"
        )

        table.add_row(
            str(item["run_id"]),
            completion,
            time_text,
            str(item["logged_time_steps"]),
            (
                f"{item['maximum_courant']:.5g}"
                if item["maximum_courant"] is not None else "-"
            ),
            (
                f"{item['maximum_absolute_global_continuity_error']:.4e}"
                if item["maximum_absolute_global_continuity_error"] is not None
                else "-"
            ),
            (
                f"{item['execution_time_seconds']:.3f}"
                if item["execution_time_seconds"] is not None else "-"
            ),
        )

    print(table)
    print(f"Comparison JSON: {report_path}")


# Parametric study management
study_app = typer.Typer(
    help="Prepare and manage controlled OpenFOAM parametric studies."
)

openfoam_app.add_typer(study_app, name="study")


@study_app.command("prepare")
def openfoam_study_prepare(
    study_file: Path = typer.Argument(
        ...,
        exists=True,
        file_okay=True,
        dir_okay=False,
        readable=True,
    ),
    base_run: Path = typer.Option(
        ...,
        "--base-run",
        exists=True,
        file_okay=False,
        dir_okay=True,
        readable=True,
        help="Validated PEx OpenFOAM run used as the restart source.",
    ),
):
    """Prepare isolated variants from a YAML parametric study."""

    from pex.adapters.openfoam.parametric import (
        prepare_velocity_study,
        ParametricStudyError,
    )

    project_root = Path(__file__).resolve().parents[3]
    runs_root = project_root / "runs" / "openfoam"

    try:
        result = prepare_velocity_study(
            base_run=base_run,
            study_file=study_file,
            runs_root=runs_root,
        )
    except (ParametricStudyError, OpenFOAMError) as exc:
        raise typer.BadParameter(str(exc)) from exc

    study = result["study"]

    print("\n[bold cyan]PEx Parametric Study Prepared[/bold cyan]")
    print(f"Study ID: {study['study_id']}")
    print(f"Source run: {study['source_run']}")
    print(f"Source time: {study['source_latest_time']}")
    print(f"Target end time: {study['target_end_time']}")

    table = Table(title="Prepared Variants")
    table.add_column("Variant")
    table.add_column("Supply velocity", justify="right")
    table.add_column("Run directory")

    for variant in study["variants"]:
        table.add_row(
            variant["variant_id"],
            f"{variant['supply_velocity_m_s']:.3f} m/s",
            variant["run_dir"],
        )

    print(table)
    print(f"Study manifest: {result['manifest']}")
    print("State: prepared; solver execution has not started.")


@openfoam_app.command("engineering-results")
def openfoam_engineering_results(
    run: Path = typer.Argument(
        ...,
        exists=True,
        file_okay=False,
        dir_okay=True,
        readable=True,
    ),
):
    """Extract rack volume averages and thermal patch measurements."""

    from pex.adapters.openfoam.engineering_results import (
        inspect_engineering_results,
        EngineeringResultsError,
    )

    try:
        result = inspect_engineering_results(run)
    except EngineeringResultsError as exc:
        raise typer.BadParameter(str(exc)) from exc

    report = result["report"]
    summary = report["summary"]

    print("\n[bold cyan]PEx Engineering Results[/bold cyan]")
    print(f"Run ID: {report['run_id']}")
    print(f"Study: {report['study_id'] or 'Not part of a study'}")
    print(f"Variant: {report['variant_id'] or 'Not specified'}")

    temperatures = summary["rack_volume_average_temperature_C"]

    print("\n[bold]Rack volume-average temperature[/bold]")
    print(f"Mean: {temperatures['mean']:.4f} °C")
    print(f"Minimum: {temperatures['minimum']:.4f} °C")
    print(f"Maximum: {temperatures['maximum']:.4f} °C")
    print(f"Range: {temperatures['range']:.4f} °C")

    rack_table = Table(title="Rack Volume Averages")
    rack_table.add_column("Rack")
    rack_table.add_column("Time (s)", justify="right")
    rack_table.add_column("Temperature (°C)", justify="right")
    rack_table.add_column("|U| volume average", justify="right")
    rack_table.add_column("Volume", justify="right")

    for item in report["rack_metrics"]:
        rack_table.add_row(
            item["rack"],
            f"{item['time']:.6g}",
            f"{item['volume_average_temperature_C']:.4f}",
            f"{item['velocity_magnitude']:.6e}",
            f"{item['volume_m3_as_reported']:.6g}",
        )

    print(rack_table)

    flux_table = Table(title="Thermal Boundary Measurements")
    flux_table.add_column("Patch")
    flux_table.add_column("Advective flux sum", justify="right")
    flux_table.add_column("Heat flux sum", justify="right")
    flux_table.add_column("Phi sum", justify="right")

    for item in report["thermal_boundary_metrics"]:
        flux_table.add_row(
            item["patch"],
            f"{item['sum_energy_advective_flux']:.6g}",
            f"{item['sum_heat_flux']:.6g}",
            f"{item['sum_phi']:.6g}",
        )

    print(flux_table)

    print(
        "\nSigned supply + return advective flux sum: "
        f"{summary['signed_supply_plus_return_advective_flux']:.6g}"
    )
    print(
        "Signed supply + return phi sum: "
        f"{summary['signed_supply_plus_return_phi']:.6g}"
    )

    print("\n[bold]Interpretation notes[/bold]")
    for note in report["interpretation_notes"]:
        print(f"- {note}")

    print(f"\nEngineering JSON: {result['engineering_results_json']}")
    print(f"Rack metrics CSV: {result['rack_metrics_csv']}")
    print(f"Thermal boundary CSV: {result['thermal_boundary_csv']}")




@study_app.command("report")
def openfoam_study_report(
    study_file: Path = typer.Argument(
        ...,
        exists=True,
        file_okay=True,
        dir_okay=False,
        readable=True,
    ),
):
    """Compare engineering and solver results across study variants."""

    from pex.adapters.openfoam.engineering_results import (
        compare_engineering_study,
        EngineeringResultsError,
    )

    try:
        result = compare_engineering_study(study_file)
    except EngineeringResultsError as exc:
        raise typer.BadParameter(str(exc)) from exc

    report = result["report"]

    print("\n[bold cyan]PEx Engineering Study Report[/bold cyan]")
    print(f"Study: {report['study_id']}")
    print(f"State: {report['state']}")
    print(
        f"Completed variants: {report['completed_variants']} / "
        f"{report['expected_variants']}"
    )
    print(f"Baseline: {report['baseline_variant']}")

    table = Table(title="Engineering Study Comparison")
    table.add_column("Variant")
    table.add_column("Velocity (m/s)", justify="right")
    table.add_column("Mean rack T (°C)", justify="right")
    table.add_column("Delta T (°C)", justify="right")
    table.add_column("Rack range (°C)", justify="right")
    table.add_column("Max Co", justify="right")
    table.add_column("Continuity error", justify="right")
    table.add_column("Mean rack imbalance (%)", justify="right")
    table.add_column("Max rack imbalance (%)", justify="right")
    table.add_column("Mean net flow (kg/s)", justify="right")
    table.add_column("Flux checks", justify="center")
    table.add_column("Validated")

    for item in report["runs"]:
        delta = item["mean_rack_temperature_delta_from_baseline_C"]

        table.add_row(
            str(item["variant_id"]),
            f"{item['supply_velocity_m_s']:.3f}",
            f"{item['rack_temperature_mean_C']:.4f}",
            f"{delta:+.4f}" if delta is not None else "-",
            f"{item['rack_temperature_range_C']:.4f}",
            (
                f"{item['maximum_courant']:.5g}"
                if item["maximum_courant"] is not None else "-"
            ),
            (
                f"{item['maximum_absolute_global_continuity_error']:.4e}"
                if item["maximum_absolute_global_continuity_error"] is not None
                else "-"
            ),
            (
                f"{item['rack_mean_normalized_imbalance_percent']:.3f}"
                if item.get("rack_mass_balance_available")
                and item.get("rack_mean_normalized_imbalance_percent") is not None
                else "-"
            ),
            (
                f"{item['rack_maximum_normalized_imbalance_percent']:.3f}"
                if item.get("rack_mass_balance_available")
                and item.get("rack_maximum_normalized_imbalance_percent") is not None
                else "-"
            ),
            (
                f"{item['rack_mean_net_outward_mass_flow_kg_s']:.6g}"
                if item.get("rack_mass_balance_available")
                and item.get("rack_mean_net_outward_mass_flow_kg_s") is not None
                else "-"
            ),
            (
                "[green]PASS[/green]"
                if item.get("rack_all_aggregate_checks_pass") is True
                else "[red]FAIL[/red]"
                if item.get("rack_all_aggregate_checks_pass") is False
                else "-"
            ),
            "[green]PASS[/green]"
            if item["solver_validated"] else "[red]FAIL[/red]",
        )

    print(table)

    print("\n[bold]Per-rack temperature changes from baseline[/bold]")

    rack_table = Table()
    rack_table.add_column("Variant")
    for rack in ("rack1", "rack2", "rack3", "rack4", "rack5", "rack6"):
        rack_table.add_column(rack, justify="right")

    for item in report["runs"]:
        rack_table.add_row(
            item["variant_id"],
            *[
                (
                    f"{item['rack_temperature_delta_C'][rack]:+.4f}"
                    if rack in item["rack_temperature_delta_C"] else "-"
                )
                for rack in ("rack1", "rack2", "rack3", "rack4", "rack5", "rack6")
            ],
        )

    print(rack_table)

    print(f"\nJSON report: {result['json']}")
    print(f"CSV report: {result['csv']}")
    print(f"Updated study manifest: {result['study_manifest']}")


# Optional end-to-end Data Centre reference-template workflow (domain example plug-in).
from pex.projects.datacentre_workflow_cli import app as _pex_datacentre_app
app.add_typer(_pex_datacentre_app, name="datacentre")

if __name__ == "__main__":
    app()
