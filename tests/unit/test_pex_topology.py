import json
from pathlib import Path

from pex.model.schema import BoxGeometry, CylinderGeometry, EquipmentKind
from pex.model.service import ModelStore, default_model
from pex.model.topology import (
    TopologyError,
    classify_geometry,
    export_topology_geo,
    initialize_topology_plan,
    load_topology_plan,
    unassign_geometry,
    validate_topology,
)


def make_project(root: Path, *, overlapping: bool = False, outside: bool = False) -> Path:
    model = default_model("Topology test", (18.0, 12.0, 4.0))
    rack = BoxGeometry(
        name="Server rack R01",
        position={"x_m": 2.0, "y_m": 2.0, "z_m": 0.0},
        length_m=0.6,
        width_m=1.2,
        height_m=2.0,
    )
    fan = CylinderGeometry(
        name="Supply fan F01",
        position={"x_m": 9.0, "y_m": 0.5, "z_m": 2.5},
        radius_m=0.3,
        height_m=0.5,
        axis="y",
    )
    if outside:
        rack.position.x_m = 20.0
    if overlapping:
        fan.position.x_m = 2.2
        fan.position.y_m = 2.4
        fan.position.z_m = 1.0
    model.geometry.extend([rack, fan])
    store = ModelStore(root)
    store.save(model)
    return root


def prepare_classified_project(root: Path) -> Path:
    make_project(root)
    initialize_topology_plan(root)
    classify_geometry(
        root,
        geometry="Server rack R01",
        role="porous",
        material="Air",
        porous_model="darcy_forchheimer",
    )
    classify_geometry(
        root,
        geometry="Supply fan F01",
        role="actuator",
        material="Air",
    )
    return root


def test_topology_plan_classifies_porous_rack_and_fan_actuator(tmp_path):
    project = prepare_classified_project(tmp_path / "project")
    plan, summary, findings = __import__("pex.model.topology", fromlist=["topology_status"]).topology_status(project)

    roles = {item.geometry_id: item.role for item in plan.assignments}
    assert len(roles) == 2
    assert set(roles.values()) == {"porous", "actuator"}
    assert summary["geometry_ready"] is True
    assert summary["porous_regions"] == 1
    assert summary["actuator_regions"] == 1
    assert summary["solver_ready"] is False
    assert any(item.code == "DARCY_COEFFICIENTS_MISSING" for item in findings)
    assert any(item.code == "FAN_DUTY_MISSING" for item in findings)


def test_topology_geo_uses_boolean_fragments_and_physical_volume_groups(tmp_path):
    project = prepare_classified_project(tmp_path / "project")
    geo = export_topology_geo(project)
    text = geo.read_text()

    assert "BooleanFragments" in text
    assert 'Physical Volume("Room air / free-fluid"' in text
    assert 'Physical Volume("PEx CellZone / Porous / Server rack R01 porous region"' in text
    assert 'Physical Volume("PEx CellZone / Actuator / Supply fan F01 actuator fluid zone"' in text
    assert "Supply_Inlet" not in text  # This fixture has not created named surfaces.
    assert "PEx / all topology surfaces" in text


def test_unassigned_geometry_blocks_topology_export(tmp_path):
    project = make_project(tmp_path / "project")
    initialize_topology_plan(project)
    findings, summary = validate_topology(project)
    assert summary["errors"] >= 2
    assert any(item.code == "GEOMETRY_ROLE_UNASSIGNED" for item in findings)
    try:
        export_topology_geo(project)
    except TopologyError:
        pass
    else:
        raise AssertionError("Topology export must block unassigned child geometry.")


def test_outside_and_overlapping_children_are_blocked(tmp_path):
    outside = make_project(tmp_path / "outside", outside=True)
    initialize_topology_plan(outside)
    classify_geometry(outside, geometry="Server rack R01", role="porous", material="Air")
    classify_geometry(outside, geometry="Supply fan F01", role="actuator", material="Air")
    findings, _ = validate_topology(outside)
    assert any(item.code == "CHILD_OUTSIDE_CONTAINER" for item in findings)

    overlap = make_project(tmp_path / "overlap", overlapping=True)
    initialize_topology_plan(overlap)
    classify_geometry(overlap, geometry="Server rack R01", role="porous", material="Air")
    classify_geometry(overlap, geometry="Supply fan F01", role="actuator", material="Air")
    findings, _ = validate_topology(overlap)
    assert any(item.code == "CHILD_AABB_OVERLAP" for item in findings)


def test_unassign_preserves_engineering_region_and_equipment(tmp_path):
    project = prepare_classified_project(tmp_path / "project")
    before = ModelStore(project).load()
    plan_before = load_topology_plan(project)
    unassign_geometry(project, "Server rack R01")
    after = ModelStore(project).load()
    plan_after = load_topology_plan(project)

    assert len(plan_after.assignments) == len(plan_before.assignments) - 1
    assert len(after.regions) == len(before.regions)
    assert len(after.equipment) == len(before.equipment)


def test_unassign_then_reassign_reuses_existing_region_and_equipment(tmp_path):
    project = prepare_classified_project(tmp_path / "project")
    before = ModelStore(project).load()
    rack_before = next(x for x in before.geometry if x.name == "Server rack R01")
    region_before = next(x for x in before.regions if rack_before.id in x.geometry_ids)
    equipment_before = next(x for x in before.equipment if x.geometry_id == rack_before.id)

    unassign_geometry(project, "Server rack R01")
    classify_geometry(
        project,
        geometry="Server rack R01",
        role="porous",
        material="Air",
        porous_model="darcy_forchheimer",
    )

    after = ModelStore(project).load()
    rack_after = next(x for x in after.geometry if x.name == "Server rack R01")
    region_after = [x for x in after.regions if rack_after.id in x.geometry_ids]
    equipment_after = [x for x in after.equipment if x.geometry_id == rack_after.id]
    assert len(region_after) == 1
    assert len(equipment_after) == 1
    assert region_after[0].id == region_before.id
    assert equipment_after[0].id == equipment_before.id


def test_solid_topology_emits_only_internal_solid_interface_surfaces(tmp_path):
    from pex.model.schema import Material, MaterialCategory

    project = make_project(tmp_path / "solid-project")
    store = ModelStore(project)
    model = store.load()
    steel = Material(name="Steel", category=MaterialCategory.SOLID, density_kg_m3=7850.0)
    model.materials.append(steel)
    store.save(model)
    initialize_topology_plan(project)
    classify_geometry(project, geometry="Server rack R01", role="solid", material="Steel")
    classify_geometry(project, geometry="Supply fan F01", role="reference")

    geo = export_topology_geo(project)
    text = geo.read_text()
    assert 'Physical Surface("CHT Interface / Server rack R01 solid region"' in text
    assert 'Physical Volume("Room air / free-fluid"' in text
    assert "PEx CellZone /" not in text


def test_mesh_profile_local_refinement_is_included_in_topology_geo(tmp_path):
    from pex.model.mesh_pipeline import MeshProfile, RefinementBox, save_mesh_profile

    project = prepare_classified_project(tmp_path / "project")
    profile = MeshProfile(
        global_size_m=0.25,
        minimum_size_m=0.025,
        refinements=[RefinementBox(
            name="rack wake",
            xmin_m=1.5, ymin_m=3.0, zmin_m=0.0,
            xmax_m=4.0, ymax_m=8.0, zmax_m=3.0,
            target_size_m=0.08,
            transition_thickness_m=0.5,
        )],
    )
    save_mesh_profile(project, profile)
    text = export_topology_geo(project).read_text()
    assert "Field[1] = Box;" in text
    assert "Field[1].VIn = 0.08;" in text
    assert "Background Field = 2;" in text


def test_user_ventilation_named_boundaries_survive_boolean_topology_export(tmp_path):
    from pex.model.schema import (
        BoundaryCondition,
        BoundaryKind,
        BoundaryPhysics,
        NamedSelection,
        Vector3D,
    )

    project = make_project(tmp_path / "ventilation-project")
    store = ModelStore(project)
    model = store.load()
    envelope = next(x for x in model.geometry if x.name == "Computational envelope")
    room = next(x for x in model.regions if x.name == "Room air")
    selections = [
        NamedSelection(name="Supply_Inlet", geometry_ids=[envelope.id], subentities=["y_min"]),
        NamedSelection(name="Exhaust_Outlet", geometry_ids=[envelope.id], subentities=["y_max"]),
        NamedSelection(name="Side_Walls", geometry_ids=[envelope.id], subentities=["x_min", "x_max"]),
        NamedSelection(name="Floor", geometry_ids=[envelope.id], subentities=["z_min"]),
        NamedSelection(name="Ceiling", geometry_ids=[envelope.id], subentities=["z_max"]),
    ]
    model.named_selections.extend(selections)
    model.boundaries.extend([
        BoundaryCondition(
            name="Supply inlet", region_id=room.id,
            named_selection_ids=[selections[0].id], kind=BoundaryKind.INLET,
            physics=BoundaryPhysics.FLUID, condition="fixedVelocity",
            quantity="velocity", vector_value=Vector3D(y=0.5), units="m/s",
        ),
        BoundaryCondition(
            name="Exhaust outlet", region_id=room.id,
            named_selection_ids=[selections[1].id], kind=BoundaryKind.OUTLET,
            physics=BoundaryPhysics.FLUID, condition="fixedStaticPressure",
            quantity="pressure", value=0.0, units="Pa",
        ),
    ])
    store.save(model)
    initialize_topology_plan(project)
    classify_geometry(
        project, geometry="Server rack R01", role="porous", material="Air",
        porous_model="darcy_forchheimer",
    )
    classify_geometry(
        project, geometry="Supply fan F01", role="actuator", material="Air",
    )

    text = export_topology_geo(project).read_text()
    assert "BooleanFragments" in text
    assert "Solids remain separate; this export does not Boolean-fragment" not in text
    assert 'Physical Surface("Supply_Inlet"' in text
    assert 'Physical Surface("Exhaust_Outlet"' in text
    assert 'Physical Surface("Side_Walls"' in text
    assert 'Physical Surface("Floor"' in text
    assert 'Physical Surface("Ceiling"' in text
    assert 'Physical Volume("Room air / free-fluid"' in text
    assert 'PEx CellZone / Porous /' in text
    assert 'PEx CellZone / Actuator /' in text


def test_solid_assignment_promotes_existing_heat_transfer_to_conjugate(tmp_path):
    from pex.model.schema import Material, MaterialCategory
    from pex.physics.service import initialise_config, load_config

    project = make_project(tmp_path / "cht-project")
    store = ModelStore(project)
    model = store.load()
    model.materials.append(Material(
        name="Steel", category=MaterialCategory.SOLID,
        density_kg_m3=7850.0, specific_heat_j_kg_k=470.0,
        thermal_conductivity_w_m_k=45.0,
    ))
    store.save(model)
    initialise_config(project, profile="advanced")
    initialize_topology_plan(project)
    assignment = classify_geometry(
        project, geometry="Server rack R01", role="solid", material="Steel",
    )

    config = load_config(project)
    heat = next(x for x in config.instances if x.model_key == "heat_transfer")
    room = next(x for x in store.load().regions if x.name == "Room air")
    assert heat.formulation == "conjugate_heat_transfer"
    assert room.id in heat.region_ids
    assert assignment.region_id in heat.region_ids


def test_boundary_on_unsupported_cylinder_lateral_selection_blocks_topology(tmp_path):
    from pex.model.schema import BoundaryCondition, BoundaryKind, NamedSelection

    project = make_project(tmp_path / "unsupported-selection")
    store = ModelStore(project)
    model = store.load()
    fan = next(x for x in model.geometry if x.name == "Supply fan F01")
    room = next(x for x in model.regions if x.name == "Room air")
    lateral = NamedSelection(
        name="Fan_Lateral", geometry_ids=[fan.id], subentities=["lateral"],
    )
    model.named_selections.append(lateral)
    model.boundaries.append(BoundaryCondition(
        name="Fan interface", region_id=room.id,
        named_selection_ids=[lateral.id], kind=BoundaryKind.FAN,
        condition="fan", quantity="pressure_rise", value=100.0, units="Pa",
    ))
    store.save(model)
    initialize_topology_plan(project)
    classify_geometry(project, geometry="Server rack R01", role="porous", material="Air")
    classify_geometry(project, geometry="Supply fan F01", role="actuator", material="Air")

    findings, summary = validate_topology(project)
    assert summary["errors"] >= 1
    assert any(x.code == "BOUNDARY_SELECTION_FACE_UNSUPPORTED" for x in findings)
