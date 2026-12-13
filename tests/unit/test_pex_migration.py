from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from pex.projects.migration import (
    MigrationError,
    apply_migration,
    build_migration_plan,
    dry_run_migration,
    rollback_migration,
    verify_migration,
)
from pex.projects.path_resolver import resolve_legacy_path
from pex.projects.datacentre_workflow import resolve_imported_source_case

LEGACY_ROOT = "/legacy/physics-guidance-main"


@pytest.fixture(autouse=True)
def _fixed_legacy_root(monkeypatch):
    monkeypatch.setenv("PEX_LEGACY_ROOT", LEGACY_ROOT)



def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _record_tree(path: Path) -> dict:
    dirs = []
    files = []
    total = 0
    for current, dirnames, filenames in __import__("os").walk(path):
        cur = Path(current)
        for name in sorted(dirnames):
            dirs.append((cur / name).relative_to(path).as_posix())
        for name in sorted(filenames):
            p = cur / name
            data = p.read_bytes()
            files.append({"path": p.relative_to(path).as_posix(), "size_bytes": len(data), "sha256": _sha(p)})
            total += len(data)
    return {
        "directories": sorted(dirs),
        "files": sorted(files, key=lambda x: x["path"]),
        "symlinks": [],
        "directory_count": len(dirs),
        "file_count": len(files),
        "symlink_count": 0,
        "logical_bytes": total,
        "source": path.relative_to(path.parents[len(path.parts)-1]).as_posix() if False else "",
        "device_id": path.stat().st_dev,
    }


def _fixture(root: Path) -> Path:
    (root / "config").mkdir(parents=True)
    (root / "src" / "pex").mkdir(parents=True)
    (root / "examples").mkdir()
    (root / "projects").mkdir()
    specs = [
        "CFD/DATA_CENTRE",
        "projects/data-centre-v6",
        "projects/data-centre",
        "runs/openfoam",
        "projects/ventilation-study",
    ]
    trees = {}
    for rel in specs:
        folder = root / rel
        folder.mkdir(parents=True)
        (folder / "payload.txt").write_text(f"fixture:{rel}\n", encoding="utf-8")
        if rel == "CFD/DATA_CENTRE":
            case = folder / "variants" / "ventilated_room_v6_porous_racks"
            (case / "system").mkdir(parents=True)
            (case / "system" / "controlDict").write_text("application foamRun;\n")
        if rel == "projects/data-centre-v6":
            (folder / "import").mkdir()
            manifest = {
                "source_project": str(root / "CFD" / "DATA_CENTRE"),
                "source_case": "../../CFD/DATA_CENTRE/variants/ventilated_room_v6_porous_racks",
                "source_case_is_read_only": True,
            }
            (folder / "import" / "import-manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
        if rel == "runs/openfoam":
            run = folder / "baseline-run"
            run.mkdir()
            manifest = {
                "run_id": "baseline-run",
                "source_case": f"{LEGACY_ROOT}/CFD/DATA_CENTRE/variants/ventilated_room_v6_porous_racks",
                "study_source_run": "",
            }
            (run / "run.json").write_text(json.dumps(manifest), encoding="utf-8")
        trees[rel] = _record_tree(folder)
        trees[rel]["source"] = rel

    (root / "projects" / "catalog.json").write_text(json.dumps({
        "schema_version": 1,
        "projects": [
            {"id": "data-centre-v6-porous-racks", "name": "Data Centre v6", "kind": "cfd_engineering_project", "root_from_pex_root": "CFD/DATA_CENTRE"},
            {"id": "ventilation-study-demo", "name": "Ventilation Study", "kind": "pex_demo_workspace", "root_from_pex_root": "projects/ventilation-study"},
        ],
    }), encoding="utf-8")
    inventory = {
        "schema_version": 1,
        "generated_utc": "2026-12-12T00:00:00+00:00",
        "root": str(root),
        "read_only": True,
        "trees": trees,
        "run_manifest_count": 1,
        "legacy_path_reference_count": 1,
    }
    inv_path = root.parent / "inventory" / "source-hashes-and-tree-inventory.json"
    inv_path.parent.mkdir()
    inv_path.write_text(json.dumps(inventory), encoding="utf-8")
    (inv_path.parent / "run-lineage.json").write_text(json.dumps([{
        "manifest": "runs/openfoam/baseline-run/run.json",
        "run_id": "baseline-run",
        "source_case_original": manifest["source_case"],
        "study_source_run_original": "",
    }]), encoding="utf-8")
    (inv_path.parent / "legacy-path-references.json").write_text(json.dumps([{
        "path": "runs/openfoam/baseline-run/run.json", "line": "1", "text": manifest["source_case"]
    }]), encoding="utf-8")
    return inv_path


def test_migration_plan_contains_reference_moves_and_excludes_research(tmp_path):
    root = tmp_path / "PEx"
    inv = _fixture(root)
    out = tmp_path / "migration" / "migration-plan.json"
    plan = build_migration_plan(inv, output_path=out)
    assert len(plan["operations"]) == 5
    assert plan["summary"]["run_manifest_count"] == 1
    assert plan["summary"]["legacy_path_reference_count"] == 1
    assert any(item["path"] == "diffusion" for item in plan["excluded_from_automatic_migration"])
    assert out.is_file() and out.with_suffix(".md").is_file()


def test_dry_run_is_read_only_and_checks_same_filesystem(tmp_path):
    root = tmp_path / "PEx"
    inv = _fixture(root)
    plan_path = tmp_path / "migration-plan.json"
    build_migration_plan(inv, output_path=plan_path)
    result = dry_run_migration(plan_path)
    assert result["status"] == "ready"
    assert all(item["same_filesystem"] for item in result["operations"])
    assert (root / "CFD" / "DATA_CENTRE").is_dir()
    assert not (root / "examples" / "data-centre-v6").exists()


def test_apply_verify_and_rollback_preserve_source_bytes_and_catalogs(tmp_path):
    root = tmp_path / "PEx"
    inv = _fixture(root)
    plan_path = tmp_path / "migration-plan.json"
    plan = build_migration_plan(inv, output_path=plan_path)
    journal_path = tmp_path / "migration" / "journal.json"

    applied = apply_migration(plan_path, journal_path=journal_path)
    assert applied["status"] == "moved_and_verified"
    assert all(op.get("source_pre_move_verification", {}).get("sha256_verified") for op in applied["operations"])
    assert applied["verification"]["status"] == "all_destinations_verified_before_metadata"
    assert len(applied["verification"]["trees"]) == 5
    assert (root / "examples/data-centre-v6/source-bundle/variants/ventilated_room_v6_porous_racks/system/controlDict").is_file()
    assert not (root / "CFD/DATA_CENTRE").exists()
    assert json.loads((root / "examples/catalog.json").read_text())["examples"]

    checked = verify_migration(journal_path)
    assert checked["status"] == "verified"
    assert checked["run_manifest_count"] == 1
    imported_source = resolve_imported_source_case(root / "examples/data-centre-v6/workspace")
    assert imported_source.is_dir()
    resolved = resolve_legacy_path(
        f"{LEGACY_ROOT}/CFD/DATA_CENTRE/variants/ventilated_room_v6_porous_racks",
        root,
    )
    assert resolved.is_dir()

    rolled = rollback_migration(journal_path)
    assert rolled["status"] == "rolled_back"
    assert (root / "CFD/DATA_CENTRE").is_dir()
    assert (root / "projects/data-centre-v6").is_dir()
    assert not (root / "config/path-aliases.json").exists()
    assert not (root / "examples/catalog.json").exists()


def test_apply_refuses_inventory_drift_before_moving(tmp_path):
    root = tmp_path / "PEx"
    inv = _fixture(root)
    plan_path = tmp_path / "migration-plan.json"
    build_migration_plan(inv, output_path=plan_path)
    (root / "CFD/DATA_CENTRE/payload.txt").write_text("modified after inventory", encoding="utf-8")
    journal_path = tmp_path / "migration" / "journal.json"
    with pytest.raises(MigrationError, match="SHA-256 mismatch"):
        apply_migration(plan_path, journal_path=journal_path)
    assert (root / "CFD/DATA_CENTRE").is_dir()


def test_migration_refuses_destination_collision(tmp_path):
    root = tmp_path / "PEx"
    inv = _fixture(root)
    plan_path = tmp_path / "migration-plan.json"
    build_migration_plan(inv, output_path=plan_path)
    (root / "examples/data-centre-v6/source-bundle").mkdir(parents=True)
    result = dry_run_migration(plan_path)
    assert result["status"] == "blocked"
    assert any("Destination already exists" in item for item in result["blockers"])


def test_project_cli_migration_plan_and_dry_run(tmp_path):
    from typer.testing import CliRunner
    from pex.projects.cli import app

    root = tmp_path / "PEx"
    inv = _fixture(root)
    plan_path = tmp_path / "migration-plan.json"
    runner = CliRunner()
    generated = runner.invoke(app, ["migrate-plan", str(inv), "--output", str(plan_path)])
    assert generated.exit_code == 0, generated.output
    preview = runner.invoke(app, ["migrate", str(plan_path)])
    assert preview.exit_code == 0, preview.output
    assert "No files were moved" in preview.output
    assert (root / "CFD/DATA_CENTRE").is_dir()


def test_project_cli_apply_verify_and_rollback(tmp_path):
    from typer.testing import CliRunner
    from pex.projects.cli import app

    root = tmp_path / "PEx"
    inv = _fixture(root)
    plan_path = tmp_path / "migration-plan.json"
    journal_path = tmp_path / "journal" / "migration.json"
    runner = CliRunner()
    generated = runner.invoke(app, ["migrate-plan", str(inv), "--output", str(plan_path)])
    assert generated.exit_code == 0, generated.output
    applied = runner.invoke(app, ["migrate", str(plan_path), "--apply", "--journal", str(journal_path)])
    assert applied.exit_code == 0, applied.output
    verified = runner.invoke(app, ["migrate-verify", str(journal_path)])
    assert verified.exit_code == 0, verified.output
    rolled = runner.invoke(app, ["migrate-rollback", str(journal_path)])
    assert rolled.exit_code == 0, rolled.output
    assert (root / "CFD/DATA_CENTRE").is_dir()


def test_rollback_preflights_all_trees_before_restoring_metadata_or_moving(tmp_path):
    import json

    from pex.projects import migration as migration_module

    root = tmp_path / "PEx"
    inventory = _fixture(root)
    plan_path = tmp_path / "migration-plan.json"
    build_migration_plan(inventory, output_path=plan_path)
    journal_path = tmp_path / "migration" / "journal.json"
    apply_migration(plan_path, journal_path=journal_path)

    # Simulate a generated report written into a migrated project after apply.
    workspace = root / "examples/data-centre-v6/workspace"
    report_dir = workspace / "reports/design-review"
    report_dir.mkdir(parents=True)
    (report_dir / "latest.json").write_text('{"generated": true}\n', encoding="utf-8")

    before = json.loads(journal_path.read_text(encoding="utf-8"))
    with pytest.raises(MigrationError, match="Integrity verification failed"):
        rollback_migration(journal_path)
    after = json.loads(journal_path.read_text(encoding="utf-8"))

    # Preflight failure must not partially restore metadata or reverse later moves.
    assert after["metadata_actions"] == before["metadata_actions"]
    assert all(op["status"] == "verified" for op in after["operations"])
    assert not (root / "CFD/DATA_CENTRE").exists()
    assert (root / "examples/data-centre-v6/source-bundle").is_dir()
    assert not (root / "projects/data-centre").exists()
    assert (root / "examples/data-centre-v6/legacy-import").is_dir()


def test_rollback_resumes_after_partial_rollback_and_prior_metadata_restore(tmp_path):
    import json
    import os

    from pex.projects import migration as migration_module

    root = tmp_path / "PEx"
    inventory = _fixture(root)
    plan_path = tmp_path / "migration-plan.json"
    build_migration_plan(inventory, output_path=plan_path)
    journal_path = tmp_path / "migration" / "journal.json"
    apply_migration(plan_path, journal_path=journal_path)

    # Recreate the state left by the earlier rollback implementation: metadata
    # restored and the last three moves reversed, while move-01/02 remain moved.
    journal = json.loads(journal_path.read_text(encoding="utf-8"))
    migration_module._restore_metadata_actions(root, journal["metadata_actions"])
    for operation in reversed(journal["operations"][2:]):
        source = root / operation["source"]
        destination = root / operation["destination"]
        os.rename(destination, source)
        operation["status"] = "rolled_back"
    migration_module._write_journal(journal_path, journal)

    workspace = root / "examples/data-centre-v6/workspace"
    report_dir = workspace / "reports/design-review"
    report_dir.mkdir(parents=True)
    report_json = report_dir / "latest.json"
    report_md = report_dir / "latest.md"
    report_json.write_text('{"review": "generated"}\n', encoding="utf-8")
    report_md.write_text("Generated review report\n", encoding="utf-8")

    # The unrecorded report artefacts must block rollback without losing them.
    with pytest.raises(MigrationError, match="Integrity verification failed"):
        rollback_migration(journal_path)
    assert report_json.is_file() and report_md.is_file()
    blocked = json.loads(journal_path.read_text(encoding="utf-8"))
    assert blocked["operations"][2]["status"] == "rolled_back"
    assert blocked["operations"][1]["status"] == "verified"

    # Preserve the reports externally, as an operator would, and return the
    # workspace to its exact inventoried shape before retrying rollback.
    report_json.unlink()
    report_md.unlink()
    report_dir.rmdir()
    # The minimal fixture has no pre-existing reports directory.
    if report_dir.parent.exists() and not any(report_dir.parent.iterdir()):
        report_dir.parent.rmdir()

    rolled = rollback_migration(journal_path)
    assert rolled["status"] == "rolled_back"
    assert all(op["status"] in {"rolled_back", "rolled_back_noop"} for op in rolled["operations"])
    assert (root / "CFD/DATA_CENTRE").is_dir()
    assert (root / "projects/data-centre-v6").is_dir()
    assert (root / "projects/data-centre").is_dir()
    assert (root / "runs/openfoam").is_dir()
    assert (root / "projects/ventilation-study").is_dir()
    assert not (root / "config/path-aliases.json").exists()
    assert not (root / "examples/catalog.json").exists()


def test_apply_rehashes_each_source_immediately_before_its_rename(tmp_path, monkeypatch):
    from pex.projects import migration as migration_module

    root = tmp_path / "PEx"
    inv = _fixture(root)
    plan_path = tmp_path / "migration-plan.json"
    build_migration_plan(inv, output_path=plan_path)
    journal_path = tmp_path / "migration" / "journal.json"

    original_write_journal = migration_module._write_journal
    injected = False

    def write_journal(path, journal):
        nonlocal injected
        original_write_journal(path, journal)
        if journal.get("status") == "applying" and not injected:
            # This occurs after whole-plan preflight but before the second tree
            # is moved. Its per-operation hash barrier must catch the drift.
            (root / "projects/data-centre-v6" / "late-generated-report.txt").write_text(
                "generated after inventory", encoding="utf-8"
            )
            injected = True

    monkeypatch.setattr(migration_module, "_write_journal", write_journal)
    with pytest.raises(MigrationError, match="Integrity verification failed"):
        apply_migration(plan_path, journal_path=journal_path)

    journal = json.loads(journal_path.read_text(encoding="utf-8"))
    assert journal["status"] == "partial_failure"
    assert journal["operations"][0]["status"] == "verified"
    assert journal["operations"][1]["status"] == "moving"
    assert (root / "examples/data-centre-v6/source-bundle").is_dir()
    assert (root / "projects/data-centre-v6/late-generated-report.txt").is_file()
    assert not (root / "examples/data-centre-v6/workspace").exists()

    # Restore the second source to its frozen inventory state, then rollback
    # the first verified move. No catalogue mutation has started.
    (root / "projects/data-centre-v6/late-generated-report.txt").unlink()
    rolled = rollback_migration(journal_path)
    assert rolled["status"] == "rolled_back"
    assert (root / "CFD/DATA_CENTRE").is_dir()
    assert (root / "projects/data-centre-v6").is_dir()
    assert not (root / "examples/catalog.json").exists()


def test_apply_reverifies_all_destinations_before_catalogue_updates(tmp_path, monkeypatch):
    from pex.projects import migration as migration_module

    root = tmp_path / "PEx"
    inv = _fixture(root)
    plan_path = tmp_path / "migration-plan.json"
    build_migration_plan(inv, output_path=plan_path)
    journal_path = tmp_path / "migration" / "journal.json"

    original_rename = migration_module.os.rename
    injected = False

    def rename_and_inject(source, destination):
        nonlocal injected
        result = original_rename(source, destination)
        if str(source).endswith("projects/ventilation-study") and not injected:
            (root / "examples/data-centre-v6/source-bundle" / "late-write.txt").write_text(
                "changed after individual verification", encoding="utf-8"
            )
            injected = True
        return result

    monkeypatch.setattr(migration_module.os, "rename", rename_and_inject)
    with pytest.raises(MigrationError, match="Integrity verification failed"):
        apply_migration(plan_path, journal_path=journal_path)

    journal = json.loads(journal_path.read_text(encoding="utf-8"))
    assert journal["status"] == "partial_failure"
    assert journal["metadata_actions"] == []
    assert (root / "examples/data-centre-v6/source-bundle/late-write.txt").is_file()
    assert not (root / "examples/catalog.json").exists()

    # Preserve no user output in the moved source: remove the injected test
    # artefact and let the protected rollback restore all five original paths.
    (root / "examples/data-centre-v6/source-bundle/late-write.txt").unlink()
    rolled = rollback_migration(journal_path)
    assert rolled["status"] == "rolled_back"
    assert (root / "CFD/DATA_CENTRE").is_dir()
    assert (root / "projects/data-centre-v6").is_dir()
    assert (root / "projects/data-centre").is_dir()
    assert (root / "runs/openfoam").is_dir()
    assert (root / "projects/ventilation-study").is_dir()
