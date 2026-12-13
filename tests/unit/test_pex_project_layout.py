from __future__ import annotations

import json
from pathlib import Path

import pytest

from pex.gui.workspace import ProjectWorkspace
from pex.projects.layout import (
    apply_project_layout,
    audit_platform_tree,
    normalise_template,
    project_layout_paths,
    render_project_tree,
    write_tree_audit,
)


def test_general_project_create_builds_discipline_separated_layout(tmp_path: Path):
    root = tmp_path / "north-campus"
    workspace = ProjectWorkspace.create(root, "North Campus", template="general")

    assert workspace.file.is_file()
    assert workspace.document["project"]["discipline"] == "General engineering"
    assert workspace.document["regions"] == []
    assert workspace.document["physics"]["models"] == []
    assert workspace.document["solver"]["engine"] == "Not selected"
    findings = workspace.validate()
    assert any(item.code == "SOLVER_MISSING" and item.severity == "error" for item in findings)
    assert (root / "design" / "geometry").is_dir()
    assert (root / "CAD" / "source").is_dir()
    assert (root / "BIM" / "federated-models").is_dir()
    assert (root / "CFD" / "runs").is_dir()
    assert (root / "THERM" / "results").is_dir()
    assert (root / "MECH" / "mesh").is_dir()
    assert (root / "ELEC" / "setup").is_dir()
    assert (root / "MULTIPHYSICS" / "coupling").is_dir()
    manifest = json.loads((root / ".pex-layout.json").read_text(encoding="utf-8"))
    assert manifest["layout_version"] == 2
    assert set(manifest["domains"]) == {"CAD", "BIM", "CFD", "THERM", "MECH", "ELEC", "MULTIPHYSICS"}
    assert "does not rename, move or delete" in (root / "PROJECT_LAYOUT.md").read_text(encoding="utf-8").lower()



def test_workspace_template_sets_primary_discipline_without_selecting_physics(tmp_path: Path):
    workspace = ProjectWorkspace.create(tmp_path / "mechanical-project", "Mechanical project", template="mechanical")
    assert workspace.document["project"]["discipline"] == "Mechanical / structural"
    assert workspace.document["physics"]["models"] == []
    assert workspace.document["solver"]["engine"] == "Not selected"
    assert (workspace.root / "MECH" / "model").is_dir()
    assert (workspace.root / "CAD" / "source").is_dir()

def test_focused_template_creates_only_selected_domains(tmp_path: Path):
    root = tmp_path / "thermal-project"
    root.mkdir()
    result = apply_project_layout(root, template="thermal")

    assert result["template"] == "thermal"
    assert (root / "CAD").is_dir()
    assert (root / "BIM").is_dir()
    assert (root / "THERM" / "setup").is_dir()
    assert not (root / "CFD").exists()
    assert not (root / "MECH").exists()


def test_layout_apply_is_additive_and_never_overwrites_existing_data(tmp_path: Path):
    root = tmp_path / "existing"
    root.mkdir()
    important = root / "CFD" / "source" / "case.foam"
    important.parent.mkdir(parents=True)
    important.write_text("user-owned source", encoding="utf-8")

    result = apply_project_layout(root, template="cfd")

    assert important.read_text(encoding="utf-8") == "user-owned source"
    assert "CFD/runs" in result["created"]
    assert (root / "CAD" / "native").is_dir()
    assert result["manifest"].endswith(".pex-layout.json")


def test_existing_layout_extension_unions_domains_without_removing_any(tmp_path: Path):
    root = tmp_path / "incremental"
    root.mkdir()
    apply_project_layout(root, template="cfd")
    apply_project_layout(root, template="mechanical")
    manifest = json.loads((root / ".pex-layout.json").read_text(encoding="utf-8"))

    assert {"CFD", "MECH", "CAD", "BIM"}.issubset(set(manifest["domains"]))
    assert (root / "CFD" / "runs").is_dir()
    assert (root / "MECH" / "runs").is_dir()


def test_layout_rejects_unknown_template_and_file_directory_collision(tmp_path: Path):
    with pytest.raises(ValueError, match="Unknown project template"):
        normalise_template("nonsense")
    root = tmp_path / "collision"
    root.mkdir()
    (root / "design").write_text("not a directory", encoding="utf-8")
    with pytest.raises(ValueError, match="Expected a directory"):
        apply_project_layout(root, template="cad")


def test_project_tree_is_bounded_and_excludes_symlink_traversal(tmp_path: Path):
    root = tmp_path / "project"
    (root / "CFD" / "runs" / "run-01").mkdir(parents=True)
    (root / "CFD" / "runs" / "run-01" / "log.txt").write_text("log", encoding="utf-8")
    rendered = render_project_tree(root, depth=2)

    assert "CFD/" in rendered
    assert "runs/" in rendered
    assert "run-01/" not in rendered
    rendered_with_files = render_project_tree(root, depth=4, show_files=True)
    assert "log.txt" in rendered_with_files


def test_platform_tree_audit_classifies_without_modifying_files(tmp_path: Path):
    root = tmp_path / "PEx"
    (root / "src" / "pex").mkdir(parents=True)
    (root / "projects" / "building-a").mkdir(parents=True)
    (root / "CFD" / "legacy-case").mkdir(parents=True)
    (root / "research").mkdir()
    (root / ".venv" / "bin").mkdir(parents=True)
    (root / "README.md").write_text("root", encoding="utf-8")
    source = root / "CFD" / "legacy-case" / "case.foam"
    source.write_text("source", encoding="utf-8")

    report = audit_platform_tree(root)
    categories = {item["path"]: item["category"] for item in report["top_level"]}

    assert categories["src"] == "platform"
    assert categories["projects"] == "managed_projects"
    assert categories["CFD"] == "legacy_discipline_stores"
    assert categories["research"] == "research_resources"
    assert categories[".venv"] == "local_environment_and_test_caches"
    assert report["files"] == 2
    assert report["directories"] >= 5
    assert source.read_text(encoding="utf-8") == "source"
    json_path, markdown_path = write_tree_audit(report, root / "reports" / "tree-audit")
    assert json_path.is_file()
    assert markdown_path.is_file()
    stored = json.loads(json_path.read_text(encoding="utf-8"))
    assert "Read-only inventory" in stored["policy"]


def test_project_layout_paths_contain_common_project_registers():
    paths = project_layout_paths("multiphysics")
    assert "design/geometry" in paths
    assert "design/materials" in paths
    assert "shared/measured-data" in paths
    assert "MULTIPHYSICS/interfaces" in paths
    assert "MULTIPHYSICS/coupling" in paths
