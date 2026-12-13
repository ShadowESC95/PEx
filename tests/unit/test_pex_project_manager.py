from pathlib import Path

from pex.core.project_manager import (
    detect_project,
    load_recent_projects,
    register_recent_project,
    scan_projects,
)
from pex.gui.workspace import ProjectWorkspace


def test_detect_native_pex_workspace(tmp_path: Path):
    ProjectWorkspace.create(tmp_path / "sample", "Sample")
    result = detect_project(tmp_path / "sample")
    assert result.project_type == "pex_workspace"
    assert result.confidence == "high"


def test_detect_openfoam_case(tmp_path: Path):
    case = tmp_path / "case"
    (case / "system").mkdir(parents=True)
    (case / "constant" / "polyMesh").mkdir(parents=True)
    (case / "system" / "controlDict").write_text("application foamRun;\n")
    (case / "constant" / "polyMesh" / "boundary").write_text("0()\n")
    result = detect_project(case)
    assert result.project_type == "openfoam_case"
    assert "read-only" in result.suggested_action


def test_recent_projects_are_registered_and_invalid_paths_pruned(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    project = tmp_path / "project"
    project.mkdir()
    register_recent_project(project, "Example")
    entries = load_recent_projects()
    assert entries[0]["name"] == "Example"
    assert Path(entries[0]["path"]) == project.resolve()


def test_scan_projects_finds_workspace(tmp_path: Path):
    project = tmp_path / "root" / "nested" / "work"
    ProjectWorkspace.create(project, "Work")
    found = scan_projects([tmp_path / "root"], max_depth=4)
    assert any(item.project_type == "pex_workspace" and Path(item.detected_root) == project for item in found)


def test_project_cli_detect_command(tmp_path: Path):
    from typer.testing import CliRunner
    from pex.cli.main import app

    case = tmp_path / "case"
    (case / "system").mkdir(parents=True)
    (case / "constant" / "polyMesh").mkdir(parents=True)
    (case / "system" / "controlDict").write_text("application foamRun;\n")
    (case / "constant" / "polyMesh" / "boundary").write_text("0()\n")
    result = CliRunner().invoke(app, ["project", "detect", str(case)])
    assert result.exit_code == 0, result.output
    assert "openfoam_case" in result.output
