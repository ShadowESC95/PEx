"""PEx Data Centre v6 end-to-end workflow commands."""
from __future__ import annotations

from pathlib import Path
import typer
from rich import print
from rich.table import Table

from pex.adapters.openfoam.adapter import OpenFOAMError
from pex.projects.datacentre_workflow import (
    DataCentreWorkflowError,
    audit_mesh,
    cancel_run,
    generate_engineering_report,
    get_run_status,
    launch_visualisation,
    prepare_initial_run,
    resolve_imported_source_case,
    run_pipeline,
    solver_preflight,
)
from pex.projects.design_review import review_design_project

app = typer.Typer(help="Optional Data Centre v6 reference-template workflow (OpenFOAM example).")


def _project_root(path: Path) -> Path:
    root = path.expanduser().resolve()
    if not (root / "import" / "import-manifest.json").is_file():
        raise typer.BadParameter(
            f"{root} is not an imported Data Centre project. Run `pex project import-data-centre` first."
        )
    return root


def _run_path(project: Path, run: Path) -> Path:
    root = _project_root(project)
    selected = run.expanduser().resolve()
    allowed = (root / "runs" / "openfoam").resolve()
    if not selected.is_relative_to(allowed):
        raise typer.BadParameter(f"Run directory must be inside {allowed}.")
    if not (selected / "run.json").is_file():
        raise typer.BadParameter(f"PEx run.json not found in {selected}.")
    return selected


@app.command("source")
def source(project: Path = typer.Argument(..., exists=True, file_okay=False, dir_okay=True)):
    """Show the registered read-only OpenFOAM v6 source case."""
    try:
        resolved = resolve_imported_source_case(_project_root(project))
    except (DataCentreWorkflowError, OpenFOAMError, OSError, ValueError) as exc:
        raise typer.BadParameter(str(exc)) from exc
    print(f"[bold cyan]Data Centre v6 source case[/bold cyan]\n{resolved}")
    print("[green]Registered as read-only. PEx runs from isolated copies.[/green]")



@app.command("review")
def review(
    project: Path = typer.Argument(..., exists=True, file_okay=False, dir_okay=True),
    run: Path | None = typer.Option(None, "--run", help="Optional PEx-managed run directory for mesh/preflight/results stage review."),
    reserve_gib: float = typer.Option(4.0, "--reserve-gib", min=0.0, help="Minimum free-space reserve required before preparing a run."),
    allow_unmodelled_rack_physics: bool = typer.Option(False, "--allow-unmodelled-rack-physics", help="Review an explicitly authorised diagnostic baseline; missing rack models are reported as warnings."),
):
    """Run staged, non-destructive engineering design checks and write an evidence report."""
    root = _project_root(project)
    selected_run = _run_path(root, run) if run is not None else None
    try:
        result = review_design_project(
            root, run_dir=selected_run, reserve_gib=reserve_gib,
            allow_unmodelled_rack_physics=allow_unmodelled_rack_physics,
        )
    except (DataCentreWorkflowError, OpenFOAMError, OSError, ValueError) as exc:
        raise typer.BadParameter(str(exc)) from exc
    table = Table(title="PEx Engineering Design Review")
    table.add_column("Stage")
    table.add_column("Status")
    table.add_column("Checks", justify="right")
    for stage in result["stages"]:
        count = len(stage["checks"])
        state = stage["status"].upper().replace("_", " ")
        style = "green" if state == "PASS" else "yellow" if state in {"WARNING", "NOT RUN"} else "red"
        table.add_row(stage["title"], f"[{style}]{state}[/{style}]", str(count))
    print(table)
    summary = result["summary"]
    print(f"Overall: [bold]{result['overall_status'].upper()}[/bold] · {summary['passed']} passed · {summary['warnings']} warnings · {summary['blocked']} blocked · {summary['not_run']} not run")
    if result.get("report_path"):
        print(f"Evidence report: {result['report_path']}")
    for finding in result["blocking_findings"]:
        print(f"[red]BLOCKER:[/red] {finding['title']}: {finding['message']}")
    for finding in result["warnings"]:
        print(f"[yellow]REVIEW:[/yellow] {finding['title']}: {finding['message']}")
    if result["overall_status"] == "blocked":
        raise typer.Exit(code=2)


@app.command("prepare")
def prepare(
    project: Path = typer.Argument(..., exists=True, file_okay=False, dir_okay=True),
    end_time: float | None = typer.Option(None, "--end-time", min=0.000001, help="Fresh-run end time in seconds. Defaults to the source controlDict value."),
    reserve_gib: float = typer.Option(4.0, "--reserve-gib", min=0.0),
    gravity_vector: str | None = typer.Option(None, "--gravity-vector", help="Engineer-confirmed OpenFOAM-frame gravity vector, e.g. '0 -9.81 0'. Writes only to the isolated run copy."),
    allow_unmodelled_rack_physics: bool = typer.Option(False, "--allow-unmodelled-rack-physics", help="Explicitly run the current native case as a baseline even though no active rack porous-resistance or heat-source model was found. Results must not be described as a calibrated porous/thermal rack simulation."),
    no_rack_metrics: bool = typer.Option(False, "--no-rack-metrics", help="Do not add the supplied six-rack volFieldValue objects to the run copy."),
):
    """Create a clean 0-start working copy; never edit the registered source."""
    try:
        result = prepare_initial_run(
            _project_root(project), end_time=end_time, reserve_gib=reserve_gib,
            enable_rack_metrics=not no_rack_metrics,
            gravity_vector=gravity_vector,
            allow_unmodelled_rack_physics=allow_unmodelled_rack_physics,
        )
    except (DataCentreWorkflowError, OpenFOAMError, OSError, ValueError) as exc:
        raise typer.BadParameter(str(exc)) from exc
    print("[bold green]PEx Data Centre run prepared[/bold green]")
    print(f"Run ID: {result['run_id']}")
    print(f"Run directory: {result['run_dir']}")
    print(f"Source: {result['source_case']} [green](unchanged)[/green]")
    print(f"Target end time: {result['target_end_time']} s")
    print(f"Working-copy size: {result['copy_bytes'] / 1024**2:.1f} MiB")
    print(f"Rack metrics: {result['rack_metrics_functions'].get('enabled')}")


@app.command("mesh-audit")
def mesh_audit(
    project: Path = typer.Argument(..., exists=True, file_okay=False, dir_okay=True),
    run: Path = typer.Argument(..., exists=True, file_okay=False, dir_okay=True),
    no_check_mesh: bool = typer.Option(False, "--no-check-mesh", help="Run static file/zone/patch checks only; does not satisfy the full mesh readiness gate."),
):
    """Audit polyMesh files, six rack cell zones, boundary patches and checkMesh."""
    try:
        result = audit_mesh(_run_path(project, run), execute_check_mesh=not no_check_mesh)
    except (DataCentreWorkflowError, OpenFOAMError, OSError, ValueError) as exc:
        raise typer.BadParameter(str(exc)) from exc
    table = Table(title="Data Centre Mesh Audit")
    table.add_column("Item")
    table.add_column("Result")
    table.add_row("Mesh files", "PASS" if result["mesh_complete"] else "MISSING")
    table.add_row("Rack cell zones", str(len(result["cell_zones"])) + " found")
    table.add_row("Boundary patches", str(len(result["patches"])) + " found")
    table.add_row("checkMesh", "PASS" if (result.get("check_mesh") or {}).get("mesh_ok") else "NOT PASSED")
    table.add_row("Overall", result["status"].upper())
    print(table)
    for finding in result["blocking_findings"]:
        print(f"[red]BLOCKER:[/red] {finding}")
    if result["status"] != "pass":
        raise typer.Exit(code=2)


@app.command("solver-preflight")
def preflight(
    project: Path = typer.Argument(..., exists=True, file_okay=False, dir_okay=True),
    run: Path = typer.Argument(..., exists=True, file_okay=False, dir_okay=True),
):
    """Validate the existing OpenFOAM case contract and executable availability."""
    try:
        result = solver_preflight(_run_path(project, run))
    except (DataCentreWorkflowError, OpenFOAMError, OSError, ValueError) as exc:
        raise typer.BadParameter(str(exc)) from exc
    print(f"[bold]Solver preflight: {result['status'].upper()}[/bold]")
    print(f"Command contract: {result['solver_contract']}")
    print(f"Executable: {result['solver_executable']}")
    for item in result["blockers"]:
        print(f"[red]BLOCKER:[/red] {item}")
    for item in result["warnings"]:
        print(f"[yellow]WARNING:[/yellow] {item}")
    if result["status"] != "pass":
        raise typer.Exit(code=2)


@app.command("run")
def run(
    project: Path = typer.Argument(..., exists=True, file_okay=False, dir_okay=True),
    run: Path = typer.Argument(..., exists=True, file_okay=False, dir_okay=True),
    timeout: int = typer.Option(7200, "--timeout", min=1),
):
    """Execute a preflight-approved Data Centre run and stream progress to status.json."""
    root = _project_root(project)
    selected = _run_path(root, run)
    try:
        readiness = solver_preflight(selected)
        if readiness["status"] != "pass":
            for item in readiness["blockers"]:
                print(f"[red]BLOCKER:[/red] {item}")
            raise typer.Exit(code=2)
        from pex.adapters.openfoam.run_manager import execute_run
        result = execute_run(selected, timeout=timeout)
    except (DataCentreWorkflowError, OSError, ValueError, RuntimeError) as exc:
        raise typer.BadParameter(str(exc)) from exc
    print(f"Run state: [bold]{result['state']}[/bold]")
    print(f"Exit code: {result['returncode']}")
    print(f"Log: {result['log']}")
    if result["state"] != "completed":
        raise typer.Exit(code=1)


@app.command("status")
def status(
    project: Path = typer.Argument(..., exists=True, file_okay=False, dir_okay=True),
    run: Path = typer.Argument(..., exists=True, file_okay=False, dir_okay=True),
):
    """Inspect the live or completed state of a managed run."""
    try:
        result = get_run_status(_run_path(project, run))
    except (DataCentreWorkflowError, OpenFOAMError, OSError, ValueError) as exc:
        raise typer.BadParameter(str(exc)) from exc
    print(f"Run: {result['run_id']}")
    print(f"State: {result['state']}")
    print(f"Latest logged time: {result['latest_logged_time']}")
    print(f"Target end time: {result['target_end_time']}")
    print(f"PID: {result['pid']}")
    print(f"Status detail: {result['status'].get('message', '')}")


@app.command("cancel")
def cancel(
    project: Path = typer.Argument(..., exists=True, file_okay=False, dir_okay=True),
    run: Path = typer.Argument(..., exists=True, file_okay=False, dir_okay=True),
):
    """Send a graceful interrupt to an active solver process group."""
    try:
        result = cancel_run(_run_path(project, run))
    except (DataCentreWorkflowError, OpenFOAMError, OSError, ValueError) as exc:
        raise typer.BadParameter(str(exc)) from exc
    print(f"Cancellation requested for run {result['run_id']} (PID {result['pid']}).")


@app.command("results")
def results(
    project: Path = typer.Argument(..., exists=True, file_okay=False, dir_okay=True),
    run: Path = typer.Argument(..., exists=True, file_okay=False, dir_okay=True),
):
    """Extract solver residuals, continuity and optional engineering metrics."""
    selected = _run_path(project, run)
    try:
        from pex.adapters.openfoam.run_manager import inspect_results
        solver_results = inspect_results(selected)
        print(f"Solver completion verified: {solver_results['report']['validated_completion']}")
        print(f"Results JSON: {solver_results['results_json']}")
        try:
            from pex.adapters.openfoam.engineering_results import inspect_engineering_results
            engineering = inspect_engineering_results(selected)
            summary = engineering["report"]["summary"]
            print(f"Rack results: {summary['rack_count']}")
            print(f"Mean rack volume-average temperature: {summary['rack_volume_average_temperature_C']['mean']:.3f} °C")
            print(f"Engineering results JSON: {engineering['engineering_results_json']}")
        except Exception as exc:
            print(f"[yellow]Rack/thermal function-object results not fully available:[/yellow] {exc}")
    except (OpenFOAMError, OSError, ValueError) as exc:
        raise typer.BadParameter(str(exc)) from exc


@app.command("visualise")
def visualise(
    project: Path = typer.Argument(..., exists=True, file_okay=False, dir_okay=True),
    run: Path = typer.Argument(..., exists=True, file_okay=False, dir_okay=True),
):
    """Open the managed run's .foam marker in ParaView."""
    try:
        result = launch_visualisation(_run_path(project, run))
    except (DataCentreWorkflowError, OpenFOAMError, OSError, ValueError) as exc:
        raise typer.BadParameter(str(exc)) from exc
    print(f"ParaView marker: {result['marker']}")
    if result["launched"]:
        print(f"[green]ParaView launched[/green] (PID {result['pid']}).")
    else:
        print(f"[yellow]{result['message']}[/yellow]")


@app.command("report")
def report(
    project: Path = typer.Argument(..., exists=True, file_okay=False, dir_okay=True),
    run: Path = typer.Argument(..., exists=True, file_okay=False, dir_okay=True),
):
    """Generate local HTML, Markdown and JSON engineering reports."""
    try:
        result = generate_engineering_report(_project_root(project), _run_path(project, run))
    except (DataCentreWorkflowError, OpenFOAMError, OSError, ValueError) as exc:
        raise typer.BadParameter(str(exc)) from exc
    print("[bold green]Engineering report generated[/bold green]")
    print(f"HTML: {result['html']}")
    print(f"Markdown: {result['markdown']}")
    print(f"JSON: {result['json']}")
    print(f"Rack metrics available: {result['rack_metrics_available']}")


@app.command("pipeline")
def pipeline(
    project: Path = typer.Argument(..., exists=True, file_okay=False, dir_okay=True),
    end_time: float | None = typer.Option(None, "--end-time", min=0.000001),
    timeout: int = typer.Option(7200, "--timeout", min=1),
    reserve_gib: float = typer.Option(4.0, "--reserve-gib", min=0.0),
    open_visualisation: bool = typer.Option(False, "--open-visualisation"),
    render_visualisation: bool = typer.Option(True, "--render-visualisation/--no-render-visualisation", help="Use pvpython to generate field screenshots and a ParaView state after a successful run."),
    gravity_vector: str | None = typer.Option(None, "--gravity-vector", help="Engineer-confirmed OpenFOAM-frame gravity vector, e.g. '0 -9.81 0'. Required for Boussinesq/p_rgh if the source case has no constant/g."),
    allow_unmodelled_rack_physics: bool = typer.Option(False, "--allow-unmodelled-rack-physics", help="Explicitly run a diagnostic baseline without active porous resistance or rack heat sources. Not suitable as a calibrated design case."),
):
    """Run prepare → mesh audit → solver preflight → OpenFOAM → results → report.

    This command starts the solver when all readiness gates pass. It runs only
    the existing native OpenFOAM case on an isolated copy; it does not generate
    solver dictionaries from the canonical PEx model.
    """
    try:
        result = run_pipeline(
            _project_root(project), end_time=end_time, timeout=timeout,
            reserve_gib=reserve_gib, open_visualisation=open_visualisation,
            render_visualisation=render_visualisation,
            gravity_vector=gravity_vector,
            allow_unmodelled_rack_physics=allow_unmodelled_rack_physics,
        )
    except (DataCentreWorkflowError, OpenFOAMError, OSError, ValueError) as exc:
        raise typer.BadParameter(str(exc)) from exc
    print(f"[bold]PEx Data Centre pipeline: {result['state'].upper()}[/bold]")
    if result.get("project_review"):
        review = result["project_review"]
        print(f"Project review: {review['overall_status']} · {review['summary']['blocked']} blockers · {review['summary']['warnings']} warnings")
        if review.get("report_path"):
            print(f"Design review: {review['report_path']}")
    if result.get("prepared"):
        print(f"Run directory: {result['prepared']['run_dir']}")
    if result.get("mesh_audit"):
        print(f"Mesh audit: {result['mesh_audit']['status']}")
    if result.get("solver_preflight"):
        print(f"Solver preflight: {result['solver_preflight']['status']}")
    if result.get("execution"):
        print(f"Solver execution: {result['execution']['state']} (return code {result['execution']['returncode']})")
    if result.get("report"):
        print(f"HTML report: {result['report']['html']}")
    if result.get("visualisation_render"):
        print(f"Visualisation render: {result['visualisation_render'].get('status')}")
        if result["visualisation_render"].get("script"):
            print(f"ParaView script: {result['visualisation_render']['script']}")
        if result["visualisation_render"].get("state"):
            print(f"ParaView state: {result['visualisation_render']['state']}")
    if result.get("visualisation"):
        print(f"Visualisation: {result['visualisation']}")
    if result["state"] == "blocked_project_review":
        print("[red]Run not prepared. Resolve the project review blockers before execution.[/red]")
        raise typer.Exit(code=2)
    if result["state"] == "completed_diagnostic_baseline":
        print("[yellow]Diagnostic baseline finished. This is not a calibrated or validated rack porous/thermal design case.[/yellow]")
    elif result["state"] != "completed":
        print("[yellow]Pipeline did not reach an engineering-complete state. Review the run manifest, audit report and solver log before retrying.[/yellow]")
        raise typer.Exit(code=2)
