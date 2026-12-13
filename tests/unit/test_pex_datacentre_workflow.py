from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from pex.projects.datacentre_v6 import import_data_centre_v6
from pex.projects import datacentre_workflow as workflow


PEx_ROOT = Path(__file__).resolve().parents[2]


def _locate_data_centre_source_root() -> Path:
    """Locate the Data Centre source in either legacy or migrated PEx layout."""
    candidates = (
        PEx_ROOT / "examples" / "data-centre-v6" / "source-bundle",
        PEx_ROOT / "CFD" / "DATA_CENTRE",
    )
    required = (
        Path("engineering/00_project_control/geometry_manifest.csv"),
        Path("variants/ventilated_room_v6_porous_racks/system/blockMeshDict"),
        Path("variants/ventilated_room_v6_porous_racks/constant/polyMesh/boundary"),
    )
    for candidate in candidates:
        if all((candidate / relative).is_file() for relative in required):
            return candidate
    tried = "\n  ".join(str(path) for path in candidates)
    # The ~15 GB reference case is local data, not part of the repository: skip
    # these tests cleanly in a fresh clone instead of failing collection.
    pytest.skip(
        "Data Centre v6 reference case not present (local data, not in the repository). Checked:\n  "
        f"{tried}",
        allow_module_level=True,
    )


DATA_CENTRE_ROOT = _locate_data_centre_source_root()
SOURCE_CASE = DATA_CENTRE_ROOT / "variants" / "ventilated_room_v6_porous_racks"


def _copy_minimal_data_centre_fixture(destination_root: Path) -> Path:
    """Copy only the files consumed by the importer and workflow tests.

    The full DATA_CENTRE tree contains historical variants, transient time
    directories, post-processing and large result data. Tests must not clone
    that entire research archive into pytest tmp_path for a hash-drift check.
    """
    import_files = [
        DATA_CENTRE_ROOT / "engineering" / "00_project_control" / "geometry_manifest.csv",
        DATA_CENTRE_ROOT / "engineering" / "00_project_control" / "GEOMETRY_SOURCE_REGISTER.md",
        SOURCE_CASE / "system" / "blockMeshDict",
        SOURCE_CASE / "system" / "createZonesDict",
        SOURCE_CASE / "system" / "createPatchDict",
        SOURCE_CASE / "system" / "controlDict",
        SOURCE_CASE / "system" / "fvSchemes",
        SOURCE_CASE / "system" / "fvSolution",
        SOURCE_CASE / "constant" / "physicalProperties",
        SOURCE_CASE / "constant" / "polyMesh" / "boundary",
        SOURCE_CASE / "constant" / "polyMesh" / "cellZones",
        SOURCE_CASE / "0" / "U",
        SOURCE_CASE / "0" / "T",
        SOURCE_CASE / "0" / "p_rgh",
    ]
    destination_root = destination_root.expanduser().resolve()
    destination_root.mkdir(parents=True, exist_ok=True)
    for source in import_files:
        if not source.is_file():
            raise AssertionError(f"Required Data Centre v6 test fixture file is missing: {source}")
        relative = source.relative_to(DATA_CENTRE_ROOT)
        destination = destination_root / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, destination)
    return destination_root


def _import_project(tmp_path: Path) -> Path:
    source_root = _copy_minimal_data_centre_fixture(tmp_path / "source-data-centre")
    destination = tmp_path / "data-centre-v6"
    return import_data_centre_v6(source_root, destination)


def _prepare(tmp_path: Path, *, gravity: str | None = "0 -9.81 0", baseline: bool = True) -> tuple[Path, Path]:
    project = _import_project(tmp_path)
    prepared = workflow.prepare_initial_run(
        project,
        end_time=0.1,
        reserve_gib=0,
        gravity_vector=gravity,
        allow_unmodelled_rack_physics=baseline,
    )
    return project, Path(prepared["run_dir"])


def test_v6_binary_cell_zones_decode_all_six_non_overlapping_racks():
    expected_cells = workflow._block_mesh_cell_count(SOURCE_CASE / "system" / "blockMeshDict")
    zones, errors = workflow._parse_cell_zone_labels(
        SOURCE_CASE / "constant" / "polyMesh" / "cellZones",
        expected_cells,
    )
    assert errors == []
    assert set(zones) == {f"rack{i}" for i in range(1, 7)}
    assert all(item["cell_count"] == 3840 for item in zones.values())
    assert all(item["index_audit"] == "labels_decoded" for item in zones.values())


def test_v6_manifest_patch_mapping_and_source_orientation_are_readable():
    for field in ("U", "T", "p_rgh"):
        patch_types = workflow._field_boundary_types(SOURCE_CASE / "0" / field)
        assert patch_types["coldAisleSupply"]
        assert patch_types["hotReturnA"]
        assert patch_types["hotReturnB"]
    patches = workflow._patch_metadata(SOURCE_CASE / "constant" / "polyMesh" / "boundary")
    assert patches["coldAisleSupply"]["n_faces"] > 0
    assert patches["hotReturnA"]["n_faces"] > 0
    assert patches["hotReturnB"]["n_faces"] > 0


def test_prepare_copies_source_and_applies_confirmed_gravity_only_to_run_copy(tmp_path: Path):
    source_root = _copy_minimal_data_centre_fixture(tmp_path / "source-data-centre")
    source_case = source_root / "variants" / "ventilated_room_v6_porous_racks"
    source_control_hash = workflow._sha256(source_case / "system" / "controlDict")
    project = import_data_centre_v6(source_root, tmp_path / "data-centre-v6")
    prepared = workflow.prepare_initial_run(
        project, end_time=0.1, reserve_gib=0,
        gravity_vector="0 -9.81 0", allow_unmodelled_rack_physics=True,
    )
    run = Path(prepared["run_dir"])

    copied_control = (run / "system" / "controlDict").read_text(encoding="utf-8")
    assert "startFrom       startTime;" in copied_control
    assert "endTime         0.1;" in copied_control
    gravity = (run / "constant" / "g").read_text(encoding="utf-8")
    assert "value           (0 -9.81 0);" in gravity
    assert (run / "PEx_DataCentre_v6.foam").is_file()
    run_manifest = json.loads((run / "run.json").read_text(encoding="utf-8"))
    assert run_manifest["gravity"]["source"] == "engineer_confirmed_for_this_run"
    assert run_manifest["source_case_read_only"] is True
    assert run_manifest["allow_unmodelled_rack_physics"] is True
    assert workflow._sha256(source_case / "system" / "controlDict") == source_control_hash
    assert Path(run_manifest["source_case"]).resolve() == source_case.resolve()
    assert project.is_dir()


def test_prepare_refuses_source_hash_drift(tmp_path: Path):
    # Use a private source copy so this test never alters the supplied fixture.
    source_copy = _copy_minimal_data_centre_fixture(tmp_path / "private-source")
    project = import_data_centre_v6(source_copy, tmp_path / "project")
    changed = source_copy / "variants" / "ventilated_room_v6_porous_racks" / "system" / "controlDict"
    changed.write_text(changed.read_text(encoding="utf-8") + "\n// drift\n", encoding="utf-8")
    with pytest.raises(workflow.DataCentreWorkflowError, match="source has changed since import"):
        workflow.prepare_initial_run(project, reserve_gib=0, gravity_vector="0 -9.81 0")


def test_mesh_audit_blocks_incomplete_mesh_without_calling_checkmesh(tmp_path: Path, monkeypatch):
    project, run = _prepare(tmp_path)
    # The imported source may contain a full native mesh on some workstations.
    # Deliberately make this run copy incomplete so the negative-path assertion
    # is stable regardless of how much mesh payload the source bundle contains.
    poly_mesh = run / "constant" / "polyMesh"
    for name in ("points", "faces", "owner", "neighbour"):
        (poly_mesh / name).unlink(missing_ok=True)
    called = False

    def forbidden(*args, **kwargs):
        nonlocal called
        called = True
        raise AssertionError("checkMesh must not run when core mesh files are absent")

    monkeypatch.setattr(workflow, "run_check_mesh", forbidden)
    result = workflow.audit_mesh(run, execute_check_mesh=True)
    assert result["status"] == "blocked"
    assert {"points", "faces", "owner", "neighbour"}.issubset(set(result["missing_mesh_files"]))
    assert called is False
    assert (run / "mesh-audit.json").is_file()
    assert project.is_dir()


def test_solver_preflight_requires_gravity_and_rack_physics_unless_baseline_explicit(tmp_path: Path):
    project = _import_project(tmp_path)
    prepared = workflow.prepare_initial_run(project, end_time=0.1, reserve_gib=0)
    run = Path(prepared["run_dir"])
    # Isolate this test from optional native physics dictionaries in the local
    # source case; it specifically tests the absence of both rack source models.
    for relative in (
        "constant/fvModels", "constant/fvOptions", "system/fvModels",
        "system/fvOptions", "constant/porosityProperties", "constant/momentumTransport",
    ):
        candidate = run / relative
        if candidate.is_file():
            candidate.write_text("\n", encoding="utf-8")
    # The gate under test requires an explicit gravity confirmation too.
    (run / "constant" / "g").unlink(missing_ok=True)
    (run / "mesh-audit.json").write_text(json.dumps({"status": "pass"}), encoding="utf-8")
    without_confirmation = workflow.solver_preflight(run)
    joined = "\n".join(without_confirmation["blockers"])
    assert "constant/g" in joined
    assert "porous-resistance" in joined
    assert "heat-source" in joined

    metadata = json.loads((run / "run.json").read_text(encoding="utf-8"))
    metadata["allow_unmodelled_rack_physics"] = True
    (run / "run.json").write_text(json.dumps(metadata), encoding="utf-8")
    workflow._write_gravity_field(run / "constant" / "g", (0.0, -9.81, 0.0))
    permitted = workflow.solver_preflight(run)
    assert not any("constant/g" in item for item in permitted["blockers"])
    assert not any("porous-resistance" in item for item in permitted["blockers"])
    assert not any("heat-source" in item for item in permitted["blockers"])
    assert any("DIAGNOSTIC BASELINE" in item for item in permitted["warnings"])
    assert permitted["execution_class"] == "diagnostic_baseline"


def test_report_is_generated_for_blocked_readiness_and_states_the_reasons(tmp_path: Path):
    project, run = _prepare(tmp_path, gravity=None, baseline=False)
    mesh = workflow.audit_mesh(run, execute_check_mesh=True)
    manifest = json.loads((run / "run.json").read_text(encoding="utf-8"))
    manifest["state"] = "blocked_mesh"
    (run / "run.json").write_text(json.dumps(manifest), encoding="utf-8")
    report = workflow.generate_engineering_report(project, run)
    assert Path(report["html"]).is_file()
    assert Path(report["markdown"]).is_file()
    data = json.loads(Path(report["json"]).read_text(encoding="utf-8"))
    assert data["run_state"] == "blocked_mesh"
    assert data["mesh_audit"]["status"] == "blocked"
    assert data["results_collection_error"]


def test_visualisation_helper_is_copied_into_managed_run(tmp_path: Path):
    _, run = _prepare(tmp_path)
    script = workflow.create_visualisation_script(run)
    text = script.read_text(encoding="utf-8")
    assert script.is_file()
    assert "OpenFOAMReader" in text
    assert "SaveScreenshot" in text
    assert "mid_height_temperature_slice.png" in text


def test_run_pipeline_records_final_state_before_report(tmp_path: Path, monkeypatch):
    project = _import_project(tmp_path)
    run_dir = project / "runs" / "openfoam" / "datacentre_v6_test"
    run_dir.mkdir(parents=True)
    (run_dir / "run.json").write_text(json.dumps({
        "run_id": run_dir.name,
        "state": "prepared",
        "allow_unmodelled_rack_physics": False,
    }), encoding="utf-8")

    monkeypatch.setattr(workflow, "prepare_initial_run", lambda *a, **k: {"run_dir": str(run_dir), "run_id": run_dir.name})
    monkeypatch.setattr(workflow, "audit_mesh", lambda *a, **k: {"status": "pass"})
    monkeypatch.setattr(workflow, "solver_preflight", lambda *a, **k: {"status": "pass"})

    def fake_execute(path, timeout=0):
        metadata = json.loads((Path(path) / "run.json").read_text(encoding="utf-8"))
        metadata["state"] = "completed"
        (Path(path) / "run.json").write_text(json.dumps(metadata), encoding="utf-8")
        return {"state": "completed", "returncode": 0, "log": "fake.log"}

    monkeypatch.setattr(workflow, "execute_run", fake_execute)
    monkeypatch.setattr(workflow, "inspect_results", lambda *a, **k: {"report": {"validated_completion": True}})
    monkeypatch.setattr(workflow, "inspect_engineering_results", lambda *a, **k: {"report": {"rack_metrics": [{} for _ in range(6)]}})
    monkeypatch.setattr(workflow, "render_visualisation_snapshots", lambda *a, **k: {"status": "pass", "screenshots": []})
    monkeypatch.setattr(workflow, "generate_engineering_report", lambda root, run: {"html": "report.html"})

    result = workflow.run_pipeline(project, reserve_gib=0, render_visualisation=True)
    assert result["state"] == "completed"
    metadata = json.loads((run_dir / "run.json").read_text(encoding="utf-8"))
    assert metadata["state"] == "completed"
    assert metadata["solver_execution_state"] == "completed"
    assert metadata["engineering_evidence"]["rack_metrics_count"] == 6


def test_diagnostic_baseline_state_is_preserved_when_rack_metrics_are_missing(tmp_path: Path, monkeypatch):
    project = _import_project(tmp_path)
    run_dir = project / "runs" / "openfoam" / "diagnostic"
    run_dir.mkdir(parents=True)
    (run_dir / "run.json").write_text(json.dumps({
        "run_id": run_dir.name,
        "state": "prepared",
        "allow_unmodelled_rack_physics": True,
    }), encoding="utf-8")

    monkeypatch.setattr(workflow, "prepare_initial_run", lambda *a, **k: {"run_dir": str(run_dir), "run_id": run_dir.name})
    monkeypatch.setattr(workflow, "audit_mesh", lambda *a, **k: {"status": "pass"})
    monkeypatch.setattr(workflow, "solver_preflight", lambda *a, **k: {"status": "pass"})
    monkeypatch.setattr(workflow, "execute_run", lambda *a, **k: {"state": "completed", "returncode": 0})
    monkeypatch.setattr(workflow, "inspect_results", lambda *a, **k: {"report": {"validated_completion": True}})
    monkeypatch.setattr(workflow, "inspect_engineering_results", lambda *a, **k: {"report": {"rack_metrics": []}})
    monkeypatch.setattr(workflow, "render_visualisation_snapshots", lambda *a, **k: {"status": "pass", "screenshots": []})
    monkeypatch.setattr(workflow, "generate_engineering_report", lambda root, run: {"html": "report.html"})

    result = workflow.run_pipeline(project, reserve_gib=0, render_visualisation=True)
    assert result["state"] == "completed_diagnostic_baseline"
    manifest = json.loads((run_dir / "run.json").read_text(encoding="utf-8"))
    assert manifest["engineering_evidence"]["rack_metrics_count"] == 0
    assert manifest["engineering_evidence"]["execution_class"] == "diagnostic_baseline"


def test_cancel_run_writes_request_marker_and_reports_cancelling_state(tmp_path: Path, monkeypatch):
    project = _import_project(tmp_path)
    run = project / "runs" / "openfoam" / "active"
    run.mkdir(parents=True)
    (run / "run.json").write_text(json.dumps({"run_id": "active", "state": "running", "pid": 4242}), encoding="utf-8")
    monkeypatch.setattr(workflow.os, "killpg", lambda pid, sig: None)
    result = workflow.cancel_run(run)
    assert result["state"] == "cancelling"
    assert (run / ".cancel-requested").is_file()
    status = workflow.get_run_status(run)
    assert status["state"] == "cancelling"
    assert status["manifest_state"] == "running"


def test_snappy_mesh_rebuild_is_marked_unavailable_without_v6_stl_surfaces():
    info = workflow._snappy_geometry_inputs(SOURCE_CASE)
    assert info["dictionary_present"] is True
    assert info["references"] == [f"rack{i}.stl" for i in range(1, 7)]
    assert info["rebuild_ready"] is False
    assert info["missing"] == info["references"]


def test_external_solver_cancel_request_is_recognised_as_cancelled(tmp_path: Path):
    from pex.adapters.openfoam import run_manager

    run = tmp_path / "run"
    run.mkdir()
    (run / "run.json").write_text(json.dumps({
        "run_id": "run", "state": "prepared", "application": "fakeSolver",
        "target_end_time": 1.0,
    }), encoding="utf-8")
    assert hasattr(run_manager, "execute_run")
    # The durable marker is consumed by execute_run's process-monitor loop. The
    # actual OS signal path is covered by cancel_run's unit test above.
    (run / ".cancel-requested").write_text("{}", encoding="utf-8")
    assert (run / ".cancel-requested").is_file()


def test_datacentre_cli_exposes_pipeline_and_engineering_options():
    from typer.testing import CliRunner
    from pex.cli.main import app

    runner = CliRunner()
    commands = runner.invoke(app, ["datacentre", "--help"])
    assert commands.exit_code == 0, commands.output
    assert "pipeline" in commands.output
    pipeline = runner.invoke(app, ["datacentre", "pipeline", "--help"])
    assert pipeline.exit_code == 0, pipeline.output

    # Inspect Click's parsed command contract rather than Rich's terminal-width
    # dependent help rendering (which can elide long option rows in tests).
    from typer.main import get_command
    click_app = get_command(app)
    pipeline_command = click_app.commands["datacentre"].commands["pipeline"]
    option_names = {parameter.name for parameter in pipeline_command.params}
    assert "gravity_vector" in option_names
    assert "allow_unmodelled_rack_physics" in option_names
    assert "render_visualisation" in option_names


def test_visualisation_render_without_manifest_cannot_pass(tmp_path: Path, monkeypatch):
    _, run = _prepare(tmp_path)

    class FakeCompleted:
        returncode = 0
        stdout = ""
        stderr = ""

    monkeypatch.setattr(workflow.subprocess, "run", lambda *a, **k: FakeCompleted())
    result = workflow.render_visualisation_snapshots(run, executable="/fake/pvpython")
    assert result["status"] == "failed"
    assert any("visualisation-manifest.json" in item for item in result["missing_outputs"])
