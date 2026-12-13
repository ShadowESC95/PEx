import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from pex.model.schema import (
    BoxGeometry, EngineeringModel, Material, MaterialCategory, PhysicsConfiguration,
    PhysicsModel, Region, RegionRole,
)
from pex.model.service import ModelStore
from pex.physics.catalog import PHYSICS_CATALOG
from pex.physics.schema import (
    CouplingData, MaterialPropertyLaw, PhysicsCoupling, PhysicsInstance,
    PhysicsProjectConfig,
)
from pex.physics.service import (
    initialise_config, load_config, save_config, validate_physics_project,
)
from pex.solver.registry import compatibility_summary, probe_adapter


def make_project(root: Path) -> EngineeringModel:
    material = Material(
        name="Air", category=MaterialCategory.FLUID,
        density_kg_m3=1.204, dynamic_viscosity_pa_s=1.81e-5,
        specific_heat_j_kg_k=1006.0, thermal_conductivity_w_m_k=0.0257,
        reference_temperature_K=293.15,
    )
    box = BoxGeometry(name="Room", length_m=10, width_m=8, height_m=3)
    region = Region(name="Room air", role=RegionRole.FLUID, material_id=material.id, geometry_ids=[box.id])
    model = EngineeringModel(name="Test project", geometry=[box], materials=[material], regions=[region], physics=PhysicsConfiguration(models=[PhysicsModel.FLUID_FLOW, PhysicsModel.HEAT_TRANSFER], energy_equation=True))
    ModelStore(root).save(model)
    return model


def test_catalog_contains_equations_and_benchmark_suggestions():
    assert {"fluid_flow", "heat_transfer", "porous_media", "structural_mechanics"}.issubset(PHYSICS_CATALOG)
    assert "∇ · u = 0" in dict(PHYSICS_CATALOG["fluid_flow"].equations)["Continuity (incompressible)"]
    assert PHYSICS_CATALOG["heat_transfer"].benchmark_suggestions


def test_initialise_and_validate_starter_physics(tmp_path):
    model = make_project(tmp_path)
    config = initialise_config(tmp_path)
    assert config.project_model_id == model.model_id
    assert {item.model_key for item in config.instances} >= {"fluid_flow", "heat_transfer"}
    report = validate_physics_project(tmp_path)
    assert report["summary"]["blocking_errors"] == 0
    assert report["solver_input_generated"] is False
    assert report["solver_handoff_status"] == "mapping_review_required"
    assert (tmp_path / "reports/physics-solver-readiness.json").is_file()


def test_missing_material_property_is_reported_as_error(tmp_path):
    model = make_project(tmp_path)
    material = model.materials[0]
    material.dynamic_viscosity_pa_s = None
    ModelStore(tmp_path).save(model)
    initialise_config(tmp_path)
    report = validate_physics_project(tmp_path)
    codes = {item["code"] for item in report["findings"]}
    assert "MATERIAL_PROPERTY_MISSING" in codes
    assert report["summary"]["blocking_errors"] >= 1


def test_unknown_region_reference_is_blocking(tmp_path):
    make_project(tmp_path)
    config = initialise_config(tmp_path)
    config.instances[0].region_ids = ["not-a-region"]
    save_config(tmp_path, config)
    report = validate_physics_project(tmp_path)
    assert "PHYSICS_REGION_REFERENCE" in {x["code"] for x in report["findings"]}


def test_material_law_validates_temperature_table_order():
    with pytest.raises(ValidationError):
        MaterialPropertyLaw(
            material_id="mat", property_key="density_kg_m3", units="kg/m3",
            law_type="tabulated", table=[
                {"temperature_K": 300, "value": 1.2},
                {"temperature_K": 290, "value": 1.3},
            ],
        )


def test_material_law_constant_and_linear_contracts():
    constant = MaterialPropertyLaw(
        material_id="mat", property_key="density_kg_m3", units="kg/m3",
        coefficients=[1.2], law_type="constant",
    )
    linear = MaterialPropertyLaw(
        material_id="mat", property_key="thermal_conductivity_w_m_k", units="W/m/K",
        coefficients=[0.02, 0.0001], law_type="linear",
    )
    assert constant.coefficients == [1.2]
    assert len(linear.coefficients) == 2
    with pytest.raises(ValidationError):
        MaterialPropertyLaw(
            material_id="mat", property_key="density_kg_m3", units="kg/m3",
            coefficients=[1.2, 0.1], law_type="constant",
        )


def test_implicit_coupling_requires_data_exchange():
    with pytest.raises(ValidationError):
        PhysicsCoupling(
            name="FSI", source_instance_id="a", target_instance_id="b",
            source_region_id="ra", target_region_id="rb", scheme="serial_implicit",
        )
    edge = PhysicsCoupling(
        name="CHT", source_instance_id="a", target_instance_id="b",
        source_region_id="ra", target_region_id="rb", scheme="serial_implicit",
        data=[CouplingData(name="Temperature", source_field="T", target_field="T", units="K")],
    )
    assert edge.scheme == "serial_implicit"


def test_solver_compatibility_distinguishes_native_from_pex_mapping():
    report = compatibility_summary("elmer-fem", ["heat_transfer", "structural_mechanics"])
    assert report["native_capability_candidates"] == ["heat_transfer", "structural_mechanics"]
    assert report["canonical_physics_not_mapped_by_pex"] == ["heat_transfer", "structural_mechanics"]
    assert report["solver_input_generation_ready"] is False


def test_solver_probe_discovers_executable_without_running_it(tmp_path, monkeypatch):
    fake = tmp_path / "foamRun"
    fake.write_text("#!/bin/sh\necho should-not-run\n")
    fake.chmod(0o755)
    result = probe_adapter("openfoam-foundation14", extra_paths=[str(tmp_path)])
    item = next(x for x in result["executables"] if x["command"] == "foamRun")
    assert item["available"] is True
    assert item["path"] == str(fake)
    assert "does not execute" in result["probe_scope"]


def test_formulation_requires_material_laws_for_solid_mechanics(tmp_path):
    material = Material(name="Aluminium", category=MaterialCategory.SOLID, density_kg_m3=2700)
    geometry = BoxGeometry(name="Bracket", length_m=0.2, width_m=0.05, height_m=0.1)
    region = Region(name="Bracket solid", role=RegionRole.SOLID, material_id=material.id, geometry_ids=[geometry.id])
    model = EngineeringModel(
        name="Structural project", geometry=[geometry], materials=[material], regions=[region],
        physics=PhysicsConfiguration(models=[PhysicsModel.STRUCTURAL_MECHANICS]),
    )
    ModelStore(tmp_path).save(model)
    config = initialise_config(tmp_path)

    report = validate_physics_project(tmp_path, config)
    missing = {x["message"] for x in report["findings"] if x["code"] == "MATERIAL_LAW_MISSING"}
    assert any("young_modulus_pa" in value for value in missing)
    assert any("poisson_ratio" in value for value in missing)

    config.material_laws.extend([
        MaterialPropertyLaw(material_id=material.id, property_key="young_modulus_pa", units="Pa", coefficients=[69e9]),
        MaterialPropertyLaw(material_id=material.id, property_key="poisson_ratio", units="1", coefficients=[0.33]),
    ])
    save_config(tmp_path, config)
    report = validate_physics_project(tmp_path)
    assert not [x for x in report["findings"] if x["code"] == "MATERIAL_LAW_MISSING"]


def test_source_term_requires_valid_physics_and_assigned_region(tmp_path):
    model = make_project(tmp_path)
    config = initialise_config(tmp_path)
    instance = config.instances[0]
    from pex.physics.schema import PhysicsSourceTerm

    term = PhysicsSourceTerm(
        physics_instance_id=instance.id,
        region_id="not-assigned",
        target_variable="energy",
        expression="1000 [W/m3]",
        units="W/m3",
        sign_convention="positive_adds_to_equation",
    )
    config.source_terms.append(term)
    save_config(tmp_path, config)
    report = validate_physics_project(tmp_path)
    codes = {x["code"] for x in report["findings"]}
    assert "SOURCE_REGION_NOT_ASSIGNED" in codes
    assert "SOURCE_REGION_REFERENCE" in codes


def test_material_law_physical_bounds_for_poisson_and_emissivity():
    with pytest.raises(ValidationError):
        MaterialPropertyLaw(
            material_id="mat", property_key="poisson_ratio", units="1",
            coefficients=[0.55],
        )
    with pytest.raises(ValidationError):
        MaterialPropertyLaw(
            material_id="mat", property_key="surface_emissivity", units="1",
            coefficients=[1.2],
        )


def test_formulation_selection_prefers_compatible_default_and_single_domain_alternatives():
    from pex.physics.catalog import choose_compatible_formulation

    assert choose_compatible_formulation("heat_transfer", {"fluid", "solid"}) == "conjugate_heat_transfer"
    assert choose_compatible_formulation("heat_transfer", {"fluid"}) == "fluid_energy"
    assert choose_compatible_formulation("heat_transfer", {"solid"}) == "solid_conduction"


def test_initialise_selects_conjugate_heat_transfer_when_fluid_and_solid_regions_exist(tmp_path):
    air = Material(
        name="Air", category=MaterialCategory.FLUID, density_kg_m3=1.2,
        dynamic_viscosity_pa_s=1.8e-5, specific_heat_j_kg_k=1000,
        thermal_conductivity_w_m_k=0.025,
    )
    aluminium = Material(
        name="Aluminium", category=MaterialCategory.SOLID,
        density_kg_m3=2700, specific_heat_j_kg_k=900,
        thermal_conductivity_w_m_k=205,
    )
    room = BoxGeometry(name="Room", length_m=10, width_m=8, height_m=3)
    rack = BoxGeometry(name="Rack", length_m=0.6, width_m=1.2, height_m=2)
    fluid = Region(name="Room air", role=RegionRole.FLUID, material_id=air.id, geometry_ids=[room.id])
    solid = Region(name="Rack solid", role=RegionRole.SOLID, material_id=aluminium.id, geometry_ids=[rack.id])
    model = EngineeringModel(
        name="Conjugate project", geometry=[room, rack], materials=[air, aluminium],
        regions=[fluid, solid],
        physics=PhysicsConfiguration(models=[PhysicsModel.HEAT_TRANSFER], energy_equation=True),
    )
    ModelStore(tmp_path).save(model)

    config = initialise_config(tmp_path)
    thermal = next(item for item in config.instances if item.model_key == "heat_transfer")
    assert thermal.formulation == "conjugate_heat_transfer"
    assert set(thermal.region_ids) == {fluid.id, solid.id}


def test_tabulated_material_law_respects_declared_temperature_validity_interval():
    with pytest.raises(ValidationError, match="extends below"):
        MaterialPropertyLaw(
            material_id="mat", property_key="mass_diffusivity_m2_s", units="m2/s",
            law_type="tabulated", valid_temperature_min_K=290,
            valid_temperature_max_K=330,
            table=[
                {"temperature_K": 280, "value": 2.0e-5},
                {"temperature_K": 320, "value": 2.5e-5},
            ],
        )
    with pytest.raises(ValidationError, match="Reference temperature"):
        MaterialPropertyLaw(
            material_id="mat", property_key="thermal_conductivity_w_m_k", units="W/m/K",
            law_type="linear", coefficients=[0.02, 0.0001],
            reference_temperature_K=280, valid_temperature_min_K=290,
            valid_temperature_max_K=330,
        )
