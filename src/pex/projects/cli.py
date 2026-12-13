"""Project Manager commands shared with the PEx desktop application."""
from __future__ import annotations

from pathlib import Path
import typer
from rich import print
from rich.table import Table
from rich.console import Console
from rich.text import Text

from pex.core.project_manager import (
    detect_project,
    load_recent_projects,
    register_recent_project,
    scan_projects,
)
from pex.gui.workspace import ProjectWorkspace, WorkspaceError
from pex.projects.datacentre_v6 import DataCentreImportError, import_data_centre_v6

app = typer.Typer(help="Discover, create, inspect and import PEx engineering projects.")


@app.command("detect")
def detect(path: Path = typer.Argument(..., exists=True, readable=True)):
    """Detect the type of engineering project or source folder selected."""
    try:
        result = detect_project(path)
    except (OSError, ValueError) as exc:
        raise typer.BadParameter(str(exc)) from exc
    colour = "green" if result.confidence == "high" else "yellow" if result.confidence == "medium" else "red"
    print(f"\n[bold cyan]PEx Project Detection[/bold cyan]")
    print(f"Selected: {result.selected_path}")
    print(f"Detected root: {result.detected_root}")
    print(f"Type: [{colour}]{result.project_type}[/{colour}]")
    print(f"Confidence: {result.confidence}")
    for signal in result.signals:
        print(f"  • {signal}")
    print(f"\n[bold]Suggested action:[/bold] {result.suggested_action}")


@app.command("list")
def list_projects(
    root: list[Path] = typer.Option([], "--root", help="Directory to scan; may be supplied more than once."),
):
    """List recent workspaces and recognised projects under selected roots."""
    recent = load_recent_projects()
    table = Table(title="Recent PEx Projects")
    table.add_column("Project")
    table.add_column("Path")
    table.add_column("Last opened")
    for item in recent:
        table.add_row(item["name"], item["path"], item["opened_utc"])
    if recent:
        print(table)
    else:
        print("No recent PEx projects registered.")

    roots = root or [Path.cwd()]
    detections = scan_projects(roots)
    scan_table = Table(title="Detected Engineering Projects")
    scan_table.add_column("Type")
    scan_table.add_column("Confidence")
    scan_table.add_column("Root")
    for item in detections:
        scan_table.add_row(item.project_type, item.confidence, item.detected_root)
    print(scan_table if detections else "No recognised projects found under the selected roots.")


@app.command("recent")
def recent_projects():
    """Show valid recent PEx workspaces."""
    rows = load_recent_projects()
    if not rows:
        print("No recent PEx projects registered.")
        raise typer.Exit(0)
    table = Table(title="Recent PEx Projects")
    table.add_column("Name")
    table.add_column("Path")
    table.add_column("Opened (UTC)")
    for row in rows:
        table.add_row(row["name"], row["path"], row["opened_utc"])
    print(table)


@app.command("create")
def create_project(
    name: str = typer.Option(..., "--name", prompt=True),
    destination: Path = typer.Option(..., "--destination", prompt=True),
    template: str = typer.Option("general", "--template", help="general, cad, cfd, thermal, mechanical, electrical, electromagnetics, process, acoustics or multiphysics"),
):
    """Create a new PEx project with a discipline-oriented folder layout."""
    try:
        workspace = ProjectWorkspace.create(destination, name, template=template)
        register_recent_project(workspace.root, name)
    except (WorkspaceError, OSError) as exc:
        raise typer.BadParameter(str(exc)) from exc
    print(f"[green]Created PEx project:[/green] {workspace.root}")
    print(f"Workspace: {workspace.file}")
    print(f"Folder layout: {template}")
    print("Discipline folders were created below the project root; shared design data remains in design/ and shared/.")


@app.command("inspect")
def inspect_project(path: Path = typer.Argument(..., exists=True, readable=True)):
    """Inspect a project folder and report available PEx engineering records."""
    try:
        detection = detect_project(path)
    except (OSError, ValueError) as exc:
        raise typer.BadParameter(str(exc)) from exc
    root = Path(detection.detected_root)
    print(f"[bold cyan]{root.name}[/bold cyan]")
    print(f"Type: {detection.project_type} ({detection.confidence} confidence)")
    for filename in ("pex-workspace.json", "pie-workspace.json", "engineering-model.json", "project.yaml"):
        file = root / filename
        if file.is_file():
            print(f"[green]Present[/green] {filename} ({file.stat().st_size:,} bytes)")
    for directory in ("geometry", "physics", "mesh", "solver", "runs", "results", "reports", "import"):
        if (root / directory).is_dir():
            count = sum(1 for _ in (root / directory).iterdir())
            print(f"{directory}/: {count} direct entries")
    print(f"Suggested action: {detection.suggested_action}")


@app.command("import-data-centre")
def import_data_centre(
    source: Path = typer.Argument(..., exists=True, file_okay=False, dir_okay=True, readable=True),
    destination: Path | None = typer.Option(None, "--destination", help="New PEx project folder. Defaults to PEx/projects/data-centre-v6."),
    name: str = typer.Option("Data Centre v6 — airflow and thermal engineering", "--name"),
):
    """Import the Data Centre v6 OpenFOAM engineering model non-destructively."""
    pex_root = Path(__file__).resolve().parents[3]
    target = destination.expanduser().resolve() if destination else pex_root / "projects" / "data-centre-v6"
    try:
        created = import_data_centre_v6(source, target, project_name=name)
        register_recent_project(created, name)
    except (DataCentreImportError, WorkspaceError, OSError, ValueError) as exc:
        raise typer.BadParameter(str(exc)) from exc
    print("\n[bold green]Data Centre v6 imported into PEx[/bold green]")
    print(f"Project: {created}")
    print(f"Engineering model: {created / 'engineering-model.json'}")
    print(f"Topology plan: {created / 'geometry' / 'domain-topology.json'}")
    print(f"Import manifest: {created / 'import' / 'import-manifest.json'}")
    print(f"Import report: {created / 'reports' / 'data-centre-import-report.md'}")
    print("[yellow]Source OpenFOAM case remains read-only. PEx can now prepare and run an isolated native case after mesh and solver preflight; this import does not generate a solver deck from the canonical model.[/yellow]")


@app.command("review")
def review_project_command(
    path: Path = typer.Argument(..., exists=True, file_okay=False, dir_okay=True),
    run: Path | None = typer.Option(None, "--run", help="Optional managed run directory to include in execution-stage review."),
    reserve_gib: float = typer.Option(4.0, "--reserve-gib", min=0.0, help="Minimum free storage reserve for downstream work."),
    hash_assets: bool = typer.Option(False, "--hash-assets", help="Calculate SHA-256 for registered assets. May take time for large meshes / solver cases."),
    report_dir: Path | None = typer.Option(None, "--report-dir", help="Write review evidence outside the project root."),
    no_write_report: bool = typer.Option(False, "--no-write-report", help="Run checks without writing report files."),
    fail_on_warning: bool = typer.Option(False, "--fail-on-warning", help="Return exit code 3 when any review warning remains (useful in CI / release gates)."),
    fail_on_blocker: bool = typer.Option(False, "--fail-on-blocker", help="Return exit code 2 when any review blocker remains (useful in CI / release gates)."),
):
    """Run the shared, non-destructive, eight-stage engineering project review."""
    from pex.projects.review import review_project
    from rich.table import Table

    try:
        if no_write_report and report_dir is not None:
            raise ValueError("--report-dir cannot be used with --no-write-report.")
        result = review_project(
            path, run_dir=run, reserve_gib=reserve_gib,
            hash_assets=hash_assets, write_report=not no_write_report,
            report_dir=report_dir,
        )
    except (OSError, ValueError, RuntimeError) as exc:
        raise typer.BadParameter(str(exc)) from exc

    table = Table(title=f"PEx Design Review — {Path(path).name}")
    table.add_column("Stage")
    table.add_column("Status")
    table.add_column("Checks", justify="right")
    table.add_column("Next action")
    for stage in result["stages"]:
        state = stage["status"].upper().replace("_", " ")
        colour = "green" if state == "PASS" else "yellow" if state in {"WARNING", "NOT RUN"} else "red"
        actionable = next((item.get("action") for item in stage["checks"] if item.get("status") in {"blocked", "warning"} and item.get("action")), "—")
        table.add_row(stage["title"], f"[{colour}]{state}[/{colour}]", str(len(stage["checks"])), actionable)
    print(table)

    summary = result["summary"]
    overall = result["overall_status"].upper()
    colour = "green" if overall == "PASS" else "yellow" if overall == "WARNING" else "red"
    print(f"\nOverall: [{colour}]{overall}[/{colour}] · {summary['passed']} passed · {summary['warnings']} warnings · {summary['blocked']} blockers · {summary['not_run']} not run")
    print(f"Solver handoff: {'READY' if result.get('ready_for_solver_handoff') else 'NOT VERIFIED'}")
    print(f"JSON evidence: {result.get('report_path', 'not written')}")
    print(f"Markdown report: {result.get('markdown_path', 'not written')}")
    print("\nA passing review validates declared structure and evidence; it does not certify physical correctness or imply solver-input generation.")
    # This command is a diagnostic/reporting operation by default. Exit 0
    # means the review ran and its evidence was written; it does not mean the
    # engineering design is solver-ready. CI/release gates opt into enforcing
    # readiness with explicit flags.
    if fail_on_blocker and summary["blocked"] > 0:
        raise typer.Exit(code=2)
    if fail_on_warning and summary["warnings"] > 0:
        raise typer.Exit(code=3)

@app.command("layout")
def project_layout_command(
    path: Path = typer.Argument(..., exists=True, file_okay=False, dir_okay=True),
    template: str = typer.Option("general", "--template", help="Project layout profile (default: general)."),
    apply: bool = typer.Option(False, "--apply", help="Create missing standard folders additively. Never moves or deletes existing data."),
):
    """Preview or add the standard CAD/CFD/THERM/MECH/ELEC project folders."""
    from pex.projects.layout import apply_project_layout, normalise_template, project_layout_paths

    try:
        key = normalise_template(template)
        root = path.expanduser().resolve()
        if apply:
            result = apply_project_layout(root, template=key)
            print(f"[green]Project layout applied additively:[/green] {root}")
            print(f"Template: {result['template']} · Domains: {', '.join(result['domains'])}")
            print(f"Created {len(result['created'])} directories; {len(result['existing'])} already existed.")
            print(f"Layout manifest: {result['manifest']}")
        else:
            expected = project_layout_paths(key)
            missing = [item for item in expected if not (root / item).is_dir()]
            print(f"Project: {root}")
            print(f"Template: {key}")
            print(f"Expected folders: {len(expected)} · Existing: {len(expected) - len(missing)} · Missing: {len(missing)}")
            for item in missing:
                print(f"  [yellow]missing[/yellow] {item}/")
            print("Preview only. Use --apply to add missing folders; existing files are not moved or overwritten.")
    except (OSError, ValueError) as exc:
        raise typer.BadParameter(str(exc)) from exc


@app.command("tree")
def project_tree_command(
    path: Path = typer.Argument(..., exists=True, file_okay=False, dir_okay=True),
    depth: int = typer.Option(4, "--depth", min=1, max=14, help="Maximum directory depth to display."),
    show_files: bool = typer.Option(False, "--files", help="Include file names at the displayed levels."),
):
    """Display a bounded directory tree for an engineering project."""
    from pex.projects.layout import render_project_tree
    try:
        Console().print(Text(render_project_tree(path, depth=depth, show_files=show_files)))
    except (OSError, ValueError) as exc:
        raise typer.BadParameter(str(exc)) from exc
