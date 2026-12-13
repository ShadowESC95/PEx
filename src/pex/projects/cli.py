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
    report_dir: Path | None = typer.Option(None, "--report-dir", help="Write review evidence outside the project root (recommended before migration)."),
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


@app.command("audit-tree")
def audit_tree_command(
    path: Path = typer.Argument(..., exists=True, file_okay=False, dir_okay=True),
    output: Path | None = typer.Option(None, "--output", help="Optional directory for JSON and Markdown audit reports."),
):
    """Inventory a PEx repository tree and classify top-level stores without moving anything."""
    from pex.projects.layout import audit_platform_tree, write_tree_audit
    try:
        result = audit_platform_tree(path)
    except (OSError, ValueError) as exc:
        raise typer.BadParameter(str(exc)) from exc
    table = Table(title=f"PEx Tree Audit — {Path(path).name}")
    table.add_column("Top-level area")
    table.add_column("Classification")
    table.add_column("Directories", justify="right")
    table.add_column("Files", justify="right")
    table.add_column("Logical size", justify="right")
    for item in result["top_level"]:
        size_gib = item["logical_bytes"] / (1024 ** 3)
        table.add_row(item["path"], item["category"], f"{item['directories']:,}", f"{item['files']:,}", f"{size_gib:.2f} GiB")
    print(table)
    print(f"Totals: {result['directories']:,} directories · {result['files']:,} files · {result['symlinks']:,} symlinks · {result['logical_bytes'] / (1024 ** 3):.2f} GiB logical size")
    print("Read-only audit: no content was moved, renamed or deleted.")
    if output:
        json_path, markdown_path = write_tree_audit(result, output)
        print(f"JSON report: {json_path}")
        print(f"Markdown report: {markdown_path}")



@app.command("migrate-plan")
def project_migrate_plan_command(
    inventory: Path = typer.Argument(..., exists=True, file_okay=True, dir_okay=False, readable=True),
    output: Path = typer.Option(..., "--output", help="Output path for migration-plan.json; Markdown is written beside it."),
    root: Path | None = typer.Option(None, "--root", help="PEx root. Defaults to the root embedded in the inventory."),
):
    """Build a reviewable, hash-backed migration plan. Does not move files."""
    from pex.projects.migration import MigrationError, build_migration_plan
    try:
        plan = build_migration_plan(inventory, root_override=root, output_path=output)
    except (MigrationError, OSError, ValueError) as exc:
        raise typer.BadParameter(str(exc)) from exc
    summary = plan["summary"]
    print(f"[bold cyan]PEx Migration Plan — {plan['plan_id']}[/bold cyan]")
    table = Table(title="Proposed directory moves")
    table.add_column("Source")
    table.add_column("Destination")
    table.add_column("Files", justify="right")
    table.add_column("Size", justify="right")
    for op in plan["operations"]:
        expected = op["expected"]
        table.add_row(op["source"], op["destination"], f"{expected['file_count']:,}", f"{expected['logical_bytes'] / (1024 ** 3):.2f} GiB")
    print(table)
    print(
        f"Totals: {summary['directory_count']:,} directories · {summary['file_count']:,} files · "
        f"{summary['logical_gib']:.2f} GiB · {summary['run_manifest_count']} run manifests · "
        f"{summary['legacy_path_reference_count']} legacy path references."
    )
    print(f"JSON plan: {Path(output).expanduser().resolve()}")
    print(f"Markdown plan: {Path(output).expanduser().resolve().with_suffix('.md')}")
    print("[yellow]Review required. No files have been moved.[/yellow]")


@app.command("migrate")
def project_migrate_command(
    plan: Path = typer.Argument(..., exists=True, file_okay=True, dir_okay=False, readable=True),
    apply: bool = typer.Option(False, "--apply", help="Execute the reviewed plan. Without this flag the command is read-only."),
    verify_hashes: bool = typer.Option(False, "--verify-hashes", help="Hash every source file during dry-run preflight; mandatory during apply."),
    journal: Path | None = typer.Option(None, "--journal", help="Journal location outside the PEx root. Required with --apply."),
):
    """Dry-run or apply a planned migration. Execution requires explicit --apply and a journal."""
    from pex.projects.migration import MigrationError, apply_migration, dry_run_migration
    try:
        if apply:
            if journal is None:
                raise MigrationError("--journal is required with --apply. Keep the journal outside the PEx root.")
            result = apply_migration(plan, journal_path=journal, verify_hashes=True, progress=lambda message: print(f"[cyan]{message}[/cyan]"))
            print(f"[green]Migration moves completed and individually hash-verified.[/green]")
            print(f"Migration ID: {result['migration_id']}")
            print(f"Journal: {Path(journal).expanduser().resolve()}")
            print("Run the separate migrate-verify command before considering the migration accepted.")
        else:
            result = dry_run_migration(plan, verify_hashes=verify_hashes, progress=lambda message: print(f"[cyan]{message}[/cyan]"))
            table = Table(title=f"PEx Migration Dry Run — {result['plan_id']}")
            table.add_column("Source")
            table.add_column("Destination")
            table.add_column("Same filesystem")
            table.add_column("Shape")
            table.add_column("Status")
            for item in result["operations"]:
                table.add_row(item["source"], item["destination"], str(item["same_filesystem"]), str(item["shape_matches_inventory"]), item["status"].upper())
            print(table)
            if result["blockers"]:
                for blocker in result["blockers"]:
                    print(f"[red]BLOCKER[/red] {blocker}")
                raise typer.Exit(code=2)
            print("[green]Preflight READY.[/green] No files were moved or changed.")
            print("Review every source/destination pair before rerunning with --apply and --journal.")
    except MigrationError as exc:
        raise typer.BadParameter(str(exc)) from exc


@app.command("migrate-verify")
def project_migrate_verify_command(
    journal: Path = typer.Argument(..., exists=True, file_okay=True, dir_okay=False, readable=True),
):
    """Re-hash migrated trees and verify historical OpenFOAM run lineage."""
    from pex.projects.migration import MigrationError, verify_migration
    try:
        result = verify_migration(journal, progress=lambda message: print(f"[cyan]{message}[/cyan]"))
    except (MigrationError, OSError, ValueError) as exc:
        raise typer.BadParameter(str(exc)) from exc
    print(f"[green]Migration verification: {result['status'].upper()}[/green]")
    print(f"Trees hash-verified: {len(result['trees'])}")
    print(f"Metadata files verified: {len(result['metadata'])}")
    print(f"Run manifests checked: {result['run_manifest_count']}")
    for row in result["run_lineage"]:
        print(f"  {row['run_id']}: {len(row['resolved_fields'])} path references resolved")


@app.command("migrate-rollback")
def project_migrate_rollback_command(
    journal: Path = typer.Argument(..., exists=True, file_okay=True, dir_okay=False, readable=True),
):
    """Reverse a migration from its journal; modified destinations are protected."""
    from pex.projects.migration import MigrationError, rollback_migration
    try:
        result = rollback_migration(journal)
    except (MigrationError, OSError, ValueError) as exc:
        raise typer.BadParameter(str(exc)) from exc
    print(f"[green]Migration rollback completed: {result['migration_id']}[/green]")
    print(f"Journal: {Path(journal).expanduser().resolve()}")


@app.command("resolve-path")
def project_resolve_path_command(
    path: str = typer.Argument(..., help="Absolute historical path or path relative to the PEx root."),
    root: Path = typer.Option(Path.cwd(), "--root", help="PEx repository root."),
):
    """Resolve an old PEx path using the migration compatibility registry."""
    from pex.projects.migration import MigrationError, resolve_project_path
    try:
        resolved = resolve_project_path(path, root, must_exist=True)
    except (MigrationError, OSError, ValueError) as exc:
        raise typer.BadParameter(str(exc)) from exc
    print(resolved)
