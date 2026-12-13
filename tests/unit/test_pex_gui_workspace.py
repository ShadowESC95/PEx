import json
from pathlib import Path

from pex.gui.workspace import ProjectWorkspace, WorkspaceError


def test_workspace_create_save_and_reopen(tmp_path: Path):
    root = tmp_path / "hvac-project"
    workspace = ProjectWorkspace.create(root, "HVAC Study")
    workspace.document["brief"]["problem_statement"] = "Assess ventilation distribution."
    workspace.save()

    reopened = ProjectWorkspace.open(root)
    assert reopened.document["project"]["name"] == "HVAC Study"
    assert reopened.document["brief"]["problem_statement"] == "Assess ventilation distribution."


def test_workspace_validation_flags_invalid_geometry(tmp_path: Path):
    workspace = ProjectWorkspace.create(tmp_path / "bad-project", "Bad project")
    workspace.document["geometry"]["length_m"] = 0
    findings = workspace.validate()
    assert any(item.code == "GEOMETRY_DIMENSIONS" and item.severity == "error" for item in findings)


def test_workspace_export_and_markdown_report(tmp_path: Path):
    workspace = ProjectWorkspace.create(tmp_path / "report-project", "Report project")
    spec = workspace.export_specification()
    report = workspace.write_report()
    data = json.loads(spec.read_text(encoding="utf-8"))
    assert data["solver_executable"] is False
    assert "adapter" in data["notice"].lower()
    assert report.is_file()
    assert "project-definition validation" in report.read_text(encoding="utf-8").lower()


def test_workspace_rejects_unknown_schema(tmp_path: Path):
    root = tmp_path / "unknown"
    root.mkdir()
    (root / "pex-workspace.json").write_text('{"schema_version": 999}')
    try:
        ProjectWorkspace.open(root)
    except WorkspaceError:
        pass
    else:
        raise AssertionError("Unknown workspace schema should be rejected")
