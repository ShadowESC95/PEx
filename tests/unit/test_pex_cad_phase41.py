from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from pex.model import cad


def test_import_cad_asset_copies_hashes_and_records_manifest(tmp_path, monkeypatch):
    source = tmp_path / "sample.step"
    source.write_text("ISO-10303-21;\nEND-ISO-10303-21;\n", encoding="utf-8")
    project = tmp_path / "project"
    project.mkdir()
    monkeypatch.setattr(cad, "find_gmsh", lambda executable=None: "/fake/gmsh")

    def fake_run(command, cwd, timeout_s):
        output = Path(command[-1])
        output.write_bytes(b"BREP-placeholder")
        return subprocess.CompletedProcess(command, 0, "imported", "")

    monkeypatch.setattr(cad, "_run_gmsh", fake_run)
    record = cad.import_cad_asset(
        project, source, name="Room shell", assembly="Building",
        scale_to_m=0.001, gmsh_executable="/fake/gmsh",
    )

    assert record["name"] == "Room shell"
    assert record["scale_to_m"] == 0.001
    assert (project / record["brep_project_path"]).read_bytes() == b"BREP-placeholder"
    manifest = json.loads((project / cad.CAD_MANIFEST).read_text())
    assert manifest["assets"][0]["source_sha256"] == record["source_sha256"]


def test_rejects_unsupported_cad_extension(tmp_path):
    source = tmp_path / "model.stl"
    source.write_text("solid model\nendsolid model\n")
    with pytest.raises(cad.CADError, match="Unsupported CAD extension"):
        cad.import_cad_asset(tmp_path / "project", source)


def test_boolean_recipe_requires_disjoint_positive_volume_tags(tmp_path, monkeypatch):
    monkeypatch.setattr(cad, "load_cad_manifest", lambda root: {
        "schema_version": 1,
        "assets": [
            {"id": "a", "name": "Body", "brep_project_path": "geometry/body.brep"},
            {"id": "b", "name": "Tool", "brep_project_path": "geometry/tool.brep"},
        ],
        "operations": [],
    })
    (tmp_path / "geometry").mkdir()
    (tmp_path / "geometry/body.brep").write_text("b")
    (tmp_path / "geometry/tool.brep").write_text("t")

    with pytest.raises(cad.CADError, match="must not overlap"):
        cad.build_boolean_script(
            tmp_path, asset_refs=["Body", "Tool"], operation="cut",
            object_volume_tags=[1], tool_volume_tags=[1], output_name="cut",
        )


def test_boolean_recipe_contains_reviewed_volume_tags(tmp_path, monkeypatch):
    monkeypatch.setattr(cad, "load_cad_manifest", lambda root: {
        "schema_version": 1,
        "assets": [{"id": "a", "name": "Body", "brep_project_path": "geometry/body.brep"}],
        "operations": [],
    })
    (tmp_path / "geometry").mkdir()
    (tmp_path / "geometry/body.brep").write_text("b")
    script = cad.build_boolean_script(
        tmp_path, asset_refs=["Body"], operation="fragment",
        object_volume_tags=[1, 2], tool_volume_tags=[3], output_name="fragmented",
    )
    text = script.read_text()
    assert "BooleanFragments" in text
    assert "Volume{1, 2}" in text
    assert "Volume{3}" in text
