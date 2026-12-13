from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from pex.model.mesh_pipeline import (
    MeshPipelineError, MeshProfile, RefinementBox, _parse_msh_counts,
    build_mesh_geo, run_mesh_check,
)
from pex.model.service import default_model


def test_mesh_profile_rejects_minimum_larger_than_global():
    with pytest.raises(ValueError, match="minimum_size_m"):
        MeshProfile(global_size_m=0.1, minimum_size_m=0.2)


def test_refinement_box_requires_increasing_bounds():
    with pytest.raises(ValueError, match="min bounds"):
        RefinementBox(
            name="bad", xmin_m=1, ymin_m=0, zmin_m=0,
            xmax_m=0, ymax_m=1, zmax_m=1, target_size_m=0.05,
        )


def test_build_mesh_geo_adds_local_box_field_and_marks_3d_layer_limit(tmp_path):
    model = default_model("Mesh script test")
    profile = MeshProfile(
        global_size_m=0.4,
        minimum_size_m=0.04,
        requested_boundary_layers=4,
        first_layer_height_m=0.002,
        refinements=[RefinementBox(
            name="Fan wake", xmin_m=1, ymin_m=2, zmin_m=0,
            xmax_m=3, ymax_m=4, zmax_m=2, target_size_m=0.08,
        )],
    )
    geo = build_mesh_geo(tmp_path, model, profile)
    text = geo.read_text()
    assert "Field[1] = Box;" in text
    assert "Field[2] = Min;" in text
    assert "Background Field = 2;" in text
    assert "boundary-layer intent is recorded but not generated" in text
    assert "Mesh.MshFileVersion = 4.1;" in text


def test_parse_msh4_header_counts(tmp_path):
    mesh = tmp_path / "mini.msh"
    mesh.write_text("""$MeshFormat
4.1 0 8
$EndMeshFormat
$Nodes
1 17 1 17
3 1 0 17
$EndNodes
$Elements
1 8 1 8
3 1 4 8
$EndElements
""")
    counts = _parse_msh_counts(mesh)
    assert counts == {
        "format_version": "4.1",
        "file_type": "ASCII",
        "node_count": 17,
        "element_count": 8,
        "count_status": "parsed",
    }


def test_parse_msh2_header_counts(tmp_path):
    mesh = tmp_path / "mini.msh"
    mesh.write_text("""$MeshFormat
2.2 0 8
$EndMeshFormat
$Nodes
4
$EndNodes
$Elements
2
$EndElements
""")
    counts = _parse_msh_counts(mesh)
    assert counts["node_count"] == 4
    assert counts["element_count"] == 2


def test_gmsh_consistency_report_distinguishes_tool_check_from_engineering_quality(tmp_path, monkeypatch):
    mesh = tmp_path / "mesh.msh"
    mesh.write_text("""$MeshFormat
4.1 0 8
$EndMeshFormat
$Nodes
1 9 1 9
3 1 0 9
$EndNodes
$Elements
1 3 1 3
3 1 4 3
$EndElements
""")
    monkeypatch.setattr("pex.model.mesh_pipeline.find_gmsh", lambda executable=None: "/fake/gmsh")
    monkeypatch.setattr(
        "pex.model.mesh_pipeline.subprocess.run",
        lambda *args, **kwargs: subprocess.CompletedProcess(args[0], 0, "Mesh is valid", ""),
    )
    report = run_mesh_check(mesh)
    assert report["consistency_check_passed"] is True
    assert report["node_count"] == 9
    assert report["solver_specific_quality"]["status"] == "not_evaluated"
