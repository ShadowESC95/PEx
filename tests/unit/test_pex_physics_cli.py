from pathlib import Path
from typer.testing import CliRunner

from pex.model.schema import BoxGeometry, EngineeringModel, Material, MaterialCategory, Region, RegionRole
from pex.model.service import ModelStore
from pex.physics.cli import app as physics_app
from pex.solver.cli import app as solver_app


def build_project(path: Path):
    mat = Material(name="Air", category=MaterialCategory.FLUID, density_kg_m3=1.2, dynamic_viscosity_pa_s=1.8e-5, specific_heat_j_kg_k=1000, thermal_conductivity_w_m_k=0.025)
    geom = BoxGeometry(name="Room", length_m=10, width_m=8, height_m=3)
    region = Region(name="Air region", role=RegionRole.FLUID, material_id=mat.id, geometry_ids=[geom.id])
    ModelStore(path).save(EngineeringModel(name="CLI test", geometry=[geom], materials=[mat], regions=[region]))


def test_physics_cli_init_catalog_and_validate(tmp_path):
    build_project(tmp_path)
    runner = CliRunner()
    result = runner.invoke(physics_app, ["init", str(tmp_path)])
    assert result.exit_code == 0, result.output
    result = runner.invoke(physics_app, ["catalog"])
    assert result.exit_code == 0 and "fluid_flow" in result.output
    result = runner.invoke(physics_app, ["validate", str(tmp_path)])
    assert result.exit_code == 0, result.output
    assert "Solver input generated: NO" in result.output


def test_solver_cli_catalog_probe_and_select(tmp_path):
    build_project(tmp_path)
    CliRunner().invoke(physics_app, ["init", str(tmp_path)])
    runner = CliRunner()
    result = runner.invoke(solver_app, ["catalog"])
    assert result.exit_code == 0 and "Elmer FEM" in result.output
    result = runner.invoke(solver_app, ["select", str(tmp_path), "--adapter", "elmer-fem"])
    assert result.exit_code == 0, result.output
    result = runner.invoke(solver_app, ["check", str(tmp_path)])
    assert result.exit_code == 0, result.output
    assert "canonical mappings missing" in result.output


def test_physics_source_add_and_validate_exit_code(tmp_path):
    build_project(tmp_path)
    runner = CliRunner()
    assert runner.invoke(physics_app, ["init", str(tmp_path)]).exit_code == 0

    from pex.physics.service import load_config
    config = load_config(tmp_path)
    instance = config.instances[0]
    region_id = instance.region_ids[0]

    result = runner.invoke(physics_app, [
        "source-add", str(tmp_path),
        "--physics-instance", instance.id,
        "--region", region_id,
        "--target-variable", "momentum",
        "--expression", "-12 [kg/(m2 s2)] * U",
        "--units", "kg/(m2 s2)",
        "--sign-convention", "solver_specific",
    ])
    assert result.exit_code == 0, result.output
    updated = load_config(tmp_path)
    assert len(updated.source_terms) == 1
    assert updated.source_terms[0].expression.startswith("-12")

    # Add a deliberately invalid reference and ensure the CLI returns a failing status.
    updated.source_terms[0].region_id = "missing-region"
    from pex.physics.service import save_config
    save_config(tmp_path, updated)
    result = runner.invoke(physics_app, ["validate", str(tmp_path)])
    assert result.exit_code == 1, result.output
    assert "SOURCE_REGION_REFERENCE" in result.output


def test_material_law_cli_accepts_tabulated_temperature_data(tmp_path):
    import json
    from pex.physics.service import load_config

    build_project(tmp_path)
    runner = CliRunner()
    assert runner.invoke(physics_app, ["init", str(tmp_path)]).exit_code == 0
    model = ModelStore(tmp_path).load()
    material_id = model.materials[0].id
    points = [
        {"temperature_K": 280.0, "value": 2.0e-5},
        {"temperature_K": 320.0, "value": 2.5e-5},
    ]
    result = runner.invoke(physics_app, [
        "material-law-add", str(tmp_path),
        "--material-id", material_id,
        "--property", "mass_diffusivity_m2_s",
        "--units", "m2/s",
        "--law", "tabulated",
        "--table-json", json.dumps(points),
    ])
    assert result.exit_code == 0, result.output
    config = load_config(tmp_path)
    assert len(config.material_laws) == 1
    assert config.material_laws[0].law_type == "tabulated"
    assert [point.temperature_K for point in config.material_laws[0].table] == [280.0, 320.0]


def test_material_law_cli_rejects_unsorted_table(tmp_path):
    import json

    build_project(tmp_path)
    runner = CliRunner()
    assert runner.invoke(physics_app, ["init", str(tmp_path)]).exit_code == 0
    model = ModelStore(tmp_path).load()
    points = [
        {"temperature_K": 320.0, "value": 2.5e-5},
        {"temperature_K": 280.0, "value": 2.0e-5},
    ]
    result = runner.invoke(physics_app, [
        "material-law-add", str(tmp_path),
        "--material-id", model.materials[0].id,
        "--property", "mass_diffusivity_m2_s",
        "--units", "m2/s",
        "--law", "tabulated",
        "--table-json", json.dumps(points),
    ])
    assert result.exit_code != 0
    assert "strictly increasing" in result.output


def test_guided_wizard_selects_fluid_energy_for_fluid_only_project(tmp_path):
    from pex.physics.service import load_config

    build_project(tmp_path)
    runner = CliRunner()
    assert runner.invoke(physics_app, ["init", str(tmp_path)]).exit_code == 0
    result = runner.invoke(physics_app, ["wizard", str(tmp_path)], input="heat_transfer\nfluid_energy\n")
    assert result.exit_code == 0, result.output
    config = load_config(tmp_path)
    thermal = next(item for item in config.instances if item.model_key == "heat_transfer")
    assert thermal.formulation == "fluid_energy"
    assert thermal.region_ids

