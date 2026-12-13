from __future__ import annotations

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from pex.model.geometry import box_facets, cylinder_facets, export_gmsh_geo, geometry_facets, model_bounds, semantic_subentities
from pex.model.schema import (
    BoundaryCondition, BoundaryKind, BoxGeometry, CylinderGeometry,
    EngineeringModel, NamedSelection, Point3D,
)
from pex.model.service import ModelStore, default_model, validate_model


def test_schema_v1_remains_loadable_with_new_named_selection_field():
    payload = default_model("Legacy v1").model_dump(mode="json")
    payload["schema_version"] = 1
    payload.pop("named_selections", None)
    for boundary in payload["boundaries"]:
        boundary.pop("named_selection_ids", None)
    model = EngineeringModel.model_validate(payload)
    assert model.schema_version == 1
    assert model.named_selections == []


def test_named_selection_requires_geometry_and_semantic_subentity():
    with pytest.raises(ValidationError):
        NamedSelection(name="Empty", geometry_ids=[])
    with pytest.raises(ValidationError):
        NamedSelection(name="No face", geometry_ids=["g1"], selection_method="semantic_labels")


def test_named_selection_reference_and_boundary_link_are_validated():
    model = default_model()
    box = model.geometry[0]
    selection = NamedSelection(name="Supply face", geometry_ids=[box.id], subentities=["x_min"])
    model.named_selections.append(selection)
    boundary = BoundaryCondition(
        name="Supply", region_id=model.regions[0].id,
        kind=BoundaryKind.INLET, condition="uniform velocity",
        quantity="velocity", value=0.5, units="m/s",
        named_selection_ids=[selection.id],
    )
    model.boundaries.append(boundary)
    issues = validate_model(model)
    assert not any(i.code in ("BOUNDARY_SELECTION_EMPTY", "BOUNDARY_SELECTION_REF") for i in issues)

    bad_payload = model.model_dump(mode="json")
    bad_payload["boundaries"][0]["named_selection_ids"] = ["missing"]
    bad = EngineeringModel.model_validate(bad_payload)
    assert any(i.code == "BOUNDARY_SELECTION_REF" for i in validate_model(bad))


def test_box_and_cylinder_create_expected_semantic_facets():
    box = BoxGeometry(name="Room", length_m=4, width_m=3, height_m=2)
    facets = box_facets(box)
    assert len(facets) == 6
    assert {x.subentity for x in facets} == set(semantic_subentities(box))

    cylinder = CylinderGeometry(name="Fan", radius_m=0.5, height_m=1.2, axis="x")
    facets = cylinder_facets(cylinder, segments=12)
    assert len(facets) == 14
    assert {x.subentity for x in facets} == {"lateral", "cap_min", "cap_max"}
    assert len(geometry_facets(cylinder)) == 34


def test_rotated_box_model_bounds_expand_correctly():
    model = default_model()
    box = model.geometry[0]
    box.length_m, box.width_m, box.height_m = 2.0, 1.0, 1.0
    box.rotation_deg.z_deg = 90
    lo, hi = model_bounds(model)
    assert hi[0] - lo[0] == pytest.approx(1.0)
    assert hi[1] - lo[1] == pytest.approx(2.0)


def test_gmsh_export_includes_occ_solids_physical_regions_and_named_surface(tmp_path: Path):
    model = default_model("Gmsh export")
    geom = model.geometry[0]
    model.named_selections.append(NamedSelection(
        name="Supply", entity_dimension="surface", geometry_ids=[geom.id],
        subentities=["x_min"],
    ))
    out = export_gmsh_geo(model, tmp_path / "model.geo")
    text = out.read_text()
    assert 'SetFactory("OpenCASCADE")' in text
    assert "Box(1)" in text
    assert 'Physical Volume("Room air"' in text
    assert 'Physical Surface("PEx / all model surfaces"' in text
    assert 'Physical Surface("Supply"' in text
    assert "Surface In BoundingBox" in text
    assert "Mesh.MeshSizeMin" in text


def test_model_store_round_trip_named_selection(tmp_path: Path):
    store = ModelStore(tmp_path)
    model = default_model("Selection round-trip")
    model.named_selections.append(NamedSelection(
        name="Outlet face", geometry_ids=[model.geometry[0].id], subentities=["z_max"]
    ))
    store.save(model)
    loaded = store.load()
    assert loaded.schema_version == 2
    assert loaded.named_selections[0].name == "Outlet face"
    payload = json.loads(store.path.read_text())
    assert payload["named_selections"][0]["subentities"] == ["z_max"]


def test_export_skips_unsupported_cylinder_lateral_group_with_explicit_note(tmp_path: Path):
    model = default_model()
    cylinder = CylinderGeometry(name="Fan barrel", radius_m=0.25, height_m=0.4)
    model.geometry.append(cylinder)
    model.named_selections.append(NamedSelection(
        name="Fan shell", geometry_ids=[cylinder.id], subentities=["lateral"]
    ))
    output = export_gmsh_geo(model, tmp_path / "model.geo")
    text = output.read_text()
    assert "curved cylinder lateral selection needs a topology-aware mapping; not emitted" in text
    assert 'Physical Surface("Fan shell"' not in text


def test_model_store_upgrades_v1_sidecar_on_load_and_save(tmp_path: Path):
    store = ModelStore(tmp_path)
    payload = default_model("On-disk schema v1").model_dump(mode="json")
    payload["schema_version"] = 1
    payload.pop("named_selections", None)
    store.path.parent.mkdir(parents=True, exist_ok=True)
    store.path.write_text(json.dumps(payload))

    loaded = store.load()
    assert loaded.schema_version == 2
    assert loaded.named_selections == []
    store.save(loaded)
    assert json.loads(store.path.read_text())["schema_version"] == 2
