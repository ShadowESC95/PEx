import json
from pathlib import Path

import pytest

from pex.model.schema import BoxGeometry, NamedSelection, Point3D
from pex.model.service import ModelStore, validate_model
from pex.workflow.preparation import (
    apply_guided_boundary_setup,
    inspect_project,
    run_geometry_parse,
    write_preparation_report,
)


def make_project(root: Path):
    store = ModelStore.open_or_create(root)
    model = store.load()
    envelope = model.geometry[0]
    selections = [
        NamedSelection(name="Supply_Inlet", geometry_ids=[envelope.id], subentities=["y_min"]),
        NamedSelection(name="Exhaust_Outlet", geometry_ids=[envelope.id], subentities=["y_max"]),
        NamedSelection(name="Side_Walls", geometry_ids=[envelope.id], subentities=["x_min", "x_max"]),
        NamedSelection(name="Floor", geometry_ids=[envelope.id], subentities=["z_min"]),
        NamedSelection(name="Ceiling", geometry_ids=[envelope.id], subentities=["z_max"]),
    ]
    model.named_selections.extend(selections)
    store.save(model)
    return store, model, selections


def test_readiness_report_lists_shared_eight_stages(tmp_path):
    _, model, _ = make_project(tmp_path)
    report = inspect_project(tmp_path)
    assert [x["key"] for x in report["stages"]] == [
        "define", "model", "physics", "mesh", "solve", "verify", "explore", "deliver"
    ]
    assert report["counts"]["named_selections"] == 5
    assert report["solver_input_generated"] is False
    assert any(x["code"] == "FLOW_INLET_MISSING" for x in report["findings"])


def test_guided_boundary_setup_links_named_selection_ids_and_is_idempotent(tmp_path):
    store, model, selections = make_project(tmp_path)
    region = model.regions[0]
    result = apply_guided_boundary_setup(
        tmp_path,
        fluid_region=region.id,
        inlet_selection=selections[0].id,
        outlet_selection=selections[1].id,
        inlet_speed_m_s=0.5,
        direction="+Y",
        outlet_pressure_pa=0.0,
        wall_selections=[selections[2].id, selections[3].id, selections[4].id],
    )
    saved = store.load()
    assert len(saved.boundaries) == 5
    inlet = next(x for x in saved.boundaries if x.kind == "inlet")
    assert inlet.named_selection_ids == [selections[0].id]
    assert inlet.vector_value.y == pytest.approx(0.5)
    assert inlet.vector_value.x == pytest.approx(0.0)
    assert inlet.condition == "fixedVelocity"
    assert result["boundary_count"] == 5

    apply_guided_boundary_setup(
        tmp_path,
        fluid_region=region.id,
        inlet_selection=selections[0].id,
        outlet_selection=selections[1].id,
        inlet_speed_m_s=0.6,
        direction="+Y",
        outlet_pressure_pa=0.0,
        wall_selections=[selections[2].id, selections[3].id, selections[4].id],
    )
    saved_again = store.load()
    assert len(saved_again.boundaries) == 5
    inlet_again = next(x for x in saved_again.boundaries if x.kind == "inlet")
    assert inlet_again.vector_value.y == pytest.approx(0.6)


def test_guided_boundary_setup_rejects_same_inlet_and_outlet(tmp_path):
    store, model, selections = make_project(tmp_path)
    with pytest.raises(ValueError, match="different"):
        apply_guided_boundary_setup(
            tmp_path,
            fluid_region=model.regions[0].id,
            inlet_selection=selections[0].id,
            outlet_selection=selections[0].id,
        )


def test_geometry_parse_uses_read_only_parser_and_writes_report(tmp_path):
    (tmp_path / "geometry").mkdir()
    script = tmp_path / "geometry/model.geo"
    script.write_text('SetFactory("OpenCASCADE");\nBox(1)={0,0,0,1,1,1};\n')
    fake_gmsh = tmp_path / "gmsh"
    fake_gmsh.write_text('#!/bin/sh\necho "Info: Done reading geometry"\nexit 0\n')
    fake_gmsh.chmod(0o755)
    store = ModelStore.open_or_create(tmp_path)
    report = run_geometry_parse(tmp_path, gmsh_executable=str(fake_gmsh))
    assert report["passed"] is True
    assert report["command"][-1] == "-parse_and_exit"
    assert (tmp_path / "reports/geometry-parse-report.json").is_file()


def test_report_persistence_is_json(tmp_path):
    make_project(tmp_path)
    report = inspect_project(tmp_path)
    path = write_preparation_report(tmp_path, report)
    loaded = json.loads(path.read_text())
    assert loaded["project_name"] == report["project_name"]
    assert len(loaded["stages"]) == 8
