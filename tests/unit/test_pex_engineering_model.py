import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from pex.model.schema import (
    BoundaryCondition, BoundaryKind, BoxGeometry, EngineeringModel, Equipment,
    EquipmentKind, Material, MaterialCategory, PhysicsModel, Point3D, Region,
    RegionRole,
)
from pex.model.service import (
    ModelStore, default_model, ensure_desktop_workspace, export_solver_neutral,
    validate_model, write_plan_preview,
)


def test_default_model_has_envelope_air_and_fluid_region():
    model = default_model("Test rig", (12.0, 7.0, 3.2))
    assert model.name == "Test rig"
    assert model.geometry[0].length_m == 12.0
    assert model.materials[0].name == "Air"
    assert model.regions[0].material_id == model.materials[0].id
    assert model.regions[0].geometry_ids == [model.geometry[0].id]


def test_model_store_round_trip(tmp_path: Path):
    store = ModelStore.open_or_create(tmp_path)
    model = store.load()
    model.geometry.append(BoxGeometry(name="AHU", length_m=2.0, width_m=1.0, height_m=1.5))
    store.save(model)
    reopened = ModelStore(tmp_path).load()
    assert len(reopened.geometry) == 2
    assert reopened.geometry[1].name == "AHU"


def test_workspace_migration_imports_equipment_and_regions(tmp_path: Path):
    workspace = {
        "project": {"name": "Legacy project"},
        "geometry": {
            "length_m": 20, "width_m": 10, "height_m": 4,
            "equipment": [{"name": "Supply fan", "equipment_type": "Fan", "airflow_m3_s": 2.4, "pressure_rise_pa": 400, "length_m": 1, "width_m": 1, "height_m": 0.8}],
        },
        "regions": [{"name": "Air domain", "region_type": "Fluid", "material": "Air"}],
    }
    store = ModelStore.open_or_create(tmp_path, workspace)
    model = store.load()
    assert model.name == "Legacy project"
    assert any(x.name == "Supply fan" for x in model.equipment)
    assert [x.name for x in model.regions] == ["Air domain"]


def test_model_validator_detects_stale_geometry_reference():
    model = default_model()
    model.regions[0].geometry_ids = ["not-a-geometry-id"]
    issues = validate_model(model)
    assert any(x.code == "REGION_GEOMETRY_REF" and x.severity == "error" for x in issues)


def test_model_validator_checks_fan_duty_and_boundaries():
    model = default_model()
    model.equipment.append(Equipment(name="Supply fan", kind=EquipmentKind.FAN))
    model.boundaries.append(BoundaryCondition(
        name="Supply", region_id=model.regions[0].id,
        kind=BoundaryKind.INLET, condition="uniform velocity", quantity="velocity",
        value=1.0, units="m/s",
    ))
    issues = validate_model(model)
    assert any(x.code == "FAN_DUTY_MISSING" for x in issues)
    assert not any(x.code == "BOUNDARY_REGION_REF" for x in issues)


def test_plan_preview_and_solver_neutral_export(tmp_path: Path):
    model = default_model("Preview model")
    svg = write_plan_preview(model, tmp_path / "plan.svg")
    exported = export_solver_neutral(model, tmp_path / "model.json")
    assert "Preview model" in svg.read_text()
    payload = json.loads(exported.read_text())
    assert payload["solver_input_generated"] is False
    assert payload["model"]["schema_version"] == 2


def test_transient_solver_requires_time_step():
    model = default_model()
    payload = model.model_dump(mode="json")
    payload["solver"]["run_mode"] = "transient"
    payload["solver"]["time_step_s"] = None
    with pytest.raises(ValidationError):
        EngineeringModel.model_validate(payload)


def test_model_init_workspace_document_has_desktop_contract(tmp_path: Path):
    document = ensure_desktop_workspace(tmp_path, "New PEx project", (15.0, 9.0, 4.0))
    assert document["schema_version"] == 1
    assert document["project"]["name"] == "New PEx project"
    assert document["geometry"]["length_m"] == 15.0
    assert (tmp_path / "pex-workspace.json").is_file()
