from __future__ import annotations

import json
from pathlib import Path

import pytest

from pex.adapters.openfoam.compiler import (
    OpenFOAMMappingError,
    build_mapping_plan,
    build_patch_map_template,
    generate_case,
    validate_generated_case,
)
from pex.model.schema import (
    BoundaryCondition,
    BoundaryKind,
    BoundaryPhysics,
    EngineeringModel,
    Material,
    MaterialCategory,
    PhysicsConfiguration,
    PhysicsModel,
    Region,
    RegionRole,
    SolverConfiguration,
    Vector3D,
)


def make_model(*, physics=None, turbulence="laminar", run_mode="steady"):
    material = Material(
        id="material-air",
        name="Air",
        category=MaterialCategory.FLUID,
        density_kg_m3=2.0,
        dynamic_viscosity_pa_s=2.0e-5,
    )
    region = Region(
        id="region-fluid",
        name="Room air",
        role=RegionRole.FLUID,
        material_id=material.id,
    )
    boundaries = [
        BoundaryCondition(
            id="boundary-inlet",
            name="Supply",
            region_id=region.id,
            kind=BoundaryKind.INLET,
            physics=BoundaryPhysics.FLUID,
            condition="uniform velocity",
            quantity="velocity",
            vector_value=Vector3D(x=0.0, y=1.5, z=0.0),
            units="m/s",
        ),
        BoundaryCondition(
            id="boundary-outlet",
            name="Return",
            region_id=region.id,
            kind=BoundaryKind.OUTLET,
            physics=BoundaryPhysics.FLUID,
            condition="gauge pressure",
            quantity="gauge pressure",
            value=100.0,
            units="Pa",
        ),
        BoundaryCondition(
            id="boundary-wall",
            name="Enclosure walls",
            region_id=region.id,
            kind=BoundaryKind.WALL,
            physics=BoundaryPhysics.FLUID,
            condition="no-slip",
        ),
    ]
    return EngineeringModel(
        model_id="model-test",
        name="Compiler test model",
        materials=[material],
        regions=[region],
        boundaries=boundaries,
        physics=physics or PhysicsConfiguration(
            models=[PhysicsModel.FLUID_FLOW],
            fluid_formulation="incompressible",
            turbulence_model=turbulence,
            energy_equation=False,
            buoyancy_model="off",
            radiation_model="off",
            gravity_m_s2=Vector3D(x=0.0, y=0.0, z=0.0),
        ),
        solver=SolverConfiguration(
            adapter="openfoam",
            formulation="foamRun / incompressibleFluid",
            run_mode=run_mode,
            end_time_s=10.0,
            time_step_s=0.1 if run_mode == "transient" else None,
            maximum_iterations=100,
            parallel=False,
            cores=1,
            absolute_tolerance=1e-8,
        ),
    )


def make_base_case(root: Path) -> Path:
    mesh = root / "constant" / "polyMesh"
    mesh.mkdir(parents=True)
    for name in ("points", "faces", "owner", "neighbour"):
        (mesh / name).write_text(f"fixture-{name}\n", encoding="utf-8")
    (mesh / "boundary").write_text(
        """FoamFile { format ascii; class polyBoundaryMesh; object boundary; }
3
(
    inlet { type patch; nFaces 10; startFace 0; }
    outlet { type patch; nFaces 12; startFace 10; }
    walls { type wall; nFaces 20; startFace 22; }
)
""",
        encoding="utf-8",
    )
    (mesh / "cellZones").write_text("preserved mesh metadata\n", encoding="utf-8")
    return root


def make_patch_map():
    return {
        "schema_version": 1,
        "adapter_id": "openfoam-foundation14",
        "boundary_bindings": {
            "boundary-inlet": "inlet",
            "boundary-outlet": "outlet",
            "boundary-wall": "walls",
        },
    }


def test_mapping_plan_computes_kinematic_viscosity_and_pressure_conversion(tmp_path):
    base = make_base_case(tmp_path / "base")
    plan = build_mapping_plan(make_model(), base, make_patch_map())

    assert plan["solver_module"] == "incompressibleFluid"
    assert plan["material"]["kinematic_viscosity_m2_s"] == pytest.approx(1e-5)
    outlet = next(item for item in plan["boundary_mappings"] if item["kind"] == "outlet")
    assert outlet["p"]["value"] == pytest.approx(50.0)
    assert plan["solver_executed"] is False


def test_patch_map_template_suggests_exact_name_matches(tmp_path):
    base = make_base_case(tmp_path / "base")
    template = build_patch_map_template(make_model(), base)
    assert template["boundary_bindings"] == {
        "boundary-inlet": "",  # Supply is not the mesh patch name.
        "boundary-outlet": "",  # Return is not the mesh patch name.
        "boundary-wall": "",  # Enclosure walls is not the mesh patch name.
    }
    assert {item["name"] for item in template["available_mesh_patches"]} == {
        "inlet", "outlet", "walls"
    }


def test_generate_case_copies_mesh_and_writes_only_supported_inputs(tmp_path):
    base = make_base_case(tmp_path / "base")
    output = tmp_path / "generated" / "case-a"
    output.parent.mkdir()
    model = make_model()

    result = generate_case(model, base, make_patch_map(), output)
    report = validate_generated_case(output)

    assert result["generation_status"] == "generated_not_executed"
    assert report["valid"] is True
    assert report["solver_executed"] is False
    assert (output / "constant/polyMesh/cellZones").read_text() == "preserved mesh metadata\n"
    assert "solver          incompressibleFluid;" in (output / "system/controlDict").read_text()
    assert "nu              1e-05;" in (output / "constant/physicalProperties").read_text()
    schemes = (output / "system/fvSchemes").read_text()
    assert "div(phi,U)      bounded Gauss linearUpwind grad(U);" in schemes
    assert "div((nuEff*dev2(T(grad(U))))) Gauss linear;" in schemes
    assert "value           uniform (0 1.5 0);" in (output / "0/U").read_text()
    assert "value           uniform 50;" in (output / "0/p").read_text()
    assert not (base / "system").exists()
    assert not (base / "0").exists()


def test_generation_refuses_to_overwrite_existing_output(tmp_path):
    base = make_base_case(tmp_path / "base")
    output = tmp_path / "already-there"
    output.mkdir()
    with pytest.raises(OpenFOAMMappingError, match="Refusing to overwrite"):
        generate_case(make_model(), base, make_patch_map(), output)


def test_generation_refuses_output_inside_base_case(tmp_path):
    base = make_base_case(tmp_path / "base")
    with pytest.raises(OpenFOAMMappingError, match="must not be inside"):
        generate_case(make_model(), base, make_patch_map(), base / "generated")


def test_unsupported_heat_transfer_is_rejected_without_writing(tmp_path):
    base = make_base_case(tmp_path / "base")
    model = make_model(physics=PhysicsConfiguration(
        models=[PhysicsModel.FLUID_FLOW, PhysicsModel.HEAT_TRANSFER],
        fluid_formulation="incompressible",
        turbulence_model="laminar",
        energy_equation=True,
    ))
    with pytest.raises(OpenFOAMMappingError, match="does not yet map"):
        build_mapping_plan(model, base, make_patch_map())


def test_unsupported_turbulence_is_rejected(tmp_path):
    base = make_base_case(tmp_path / "base")
    with pytest.raises(OpenFOAMMappingError, match="use 'laminar'"):
        build_mapping_plan(make_model(turbulence="k-omega SST"), base, make_patch_map())


def test_patch_map_must_cover_every_boundary_and_every_mesh_patch(tmp_path):
    base = make_base_case(tmp_path / "base")
    mapping = make_patch_map()
    mapping["boundary_bindings"].pop("boundary-wall")
    with pytest.raises(OpenFOAMMappingError, match="missing boundary IDs"):
        build_mapping_plan(make_model(), base, mapping)

    mapping = make_patch_map()
    mapping["boundary_bindings"]["boundary-wall"] = "unknownPatch"
    with pytest.raises(OpenFOAMMappingError, match="unknown mesh patch"):
        build_mapping_plan(make_model(), base, mapping)


def test_patch_type_must_match_declared_boundary_kind(tmp_path):
    base = make_base_case(tmp_path / "base")
    mapping = make_patch_map()
    mapping["boundary_bindings"]["boundary-wall"] = "inlet"
    with pytest.raises(OpenFOAMMappingError, match="more than once"):
        build_mapping_plan(make_model(), base, mapping)

    mapping = make_patch_map()
    mapping["boundary_bindings"]["boundary-wall"] = "outlet"
    mapping["boundary_bindings"]["boundary-outlet"] = "walls"
    with pytest.raises(OpenFOAMMappingError, match="must bind to a mesh patch of type"):
        build_mapping_plan(make_model(), base, mapping)


def test_transient_mapping_uses_euler_and_physical_end_time(tmp_path):
    base = make_base_case(tmp_path / "base")
    model = make_model(run_mode="transient")
    output = tmp_path / "transient-case"
    generate_case(model, base, make_patch_map(), output)
    assert "default         Euler;" in (output / "system/fvSchemes").read_text()
    control = (output / "system/controlDict").read_text()
    assert "endTime         10;" in control
    assert "deltaT          0.1;" in control


def test_generated_case_validation_detects_modified_dictionary(tmp_path):
    base = make_base_case(tmp_path / "base")
    output = tmp_path / "generated"
    generate_case(make_model(), base, make_patch_map(), output)
    with (output / "0/U").open("a", encoding="utf-8") as stream:
        stream.write("// modified after generation\n")
    with pytest.raises(OpenFOAMMappingError, match="generated file hash mismatch"):
        validate_generated_case(output)


def test_nonzero_gravity_is_rejected_instead_of_silently_ignored(tmp_path):
    base = make_base_case(tmp_path / "base")
    model = make_model()
    model.physics.gravity_m_s2 = Vector3D(x=0.0, y=0.0, z=-9.81)
    with pytest.raises(OpenFOAMMappingError, match="Non-zero gravity/body-force mapping"):
        build_mapping_plan(model, base, make_patch_map())


def test_solver_formulation_must_explicitly_select_foundation_module(tmp_path):
    base = make_base_case(tmp_path / "base")
    model = make_model()
    model.solver.formulation = "foamRun / fluid"
    with pytest.raises(OpenFOAMMappingError, match="foamRun / incompressibleFluid"):
        build_mapping_plan(model, base, make_patch_map())


def test_unsupported_linear_solver_is_rejected_in_preview(tmp_path):
    base = make_base_case(tmp_path / "base")
    model = make_model()
    model.solver.pressure_linear_solver = "unsupportedSolver"
    with pytest.raises(OpenFOAMMappingError, match="Pressure linear solver"):
        build_mapping_plan(model, base, make_patch_map())


def test_porous_region_properties_are_rejected(tmp_path):
    base = make_base_case(tmp_path / "base")
    model = make_model()
    model.regions[0].porous_model = "darcy"
    with pytest.raises(OpenFOAMMappingError, match="Porous region properties"):
        build_mapping_plan(model, base, make_patch_map())


def test_generated_case_validation_detects_unmanifested_mesh_file(tmp_path):
    base = make_base_case(tmp_path / "base")
    output = tmp_path / "generated"
    generate_case(make_model(), base, make_patch_map(), output)
    (output / "constant/polyMesh/unexpected-file").write_text("extra", encoding="utf-8")
    with pytest.raises(OpenFOAMMappingError, match="mesh file inventory differs"):
        validate_generated_case(output)


def test_fv_schemes_always_include_incompressible_viscous_stress_divergence(tmp_path):
    base = make_base_case(tmp_path / "base")
    for run_mode in ("steady", "transient"):
        output = tmp_path / f"generated-{run_mode}"
        generate_case(make_model(run_mode=run_mode), base, make_patch_map(), output)
        schemes = (output / "system/fvSchemes").read_text()
        assert "div((nuEff*dev2(T(grad(U))))) Gauss linear;" in schemes


def test_steady_fv_solution_generates_relaxation_defaults(tmp_path):
    base = make_base_case(tmp_path / "base")
    output = tmp_path / "generated"

    generate_case(make_model(), base, make_patch_map(), output)

    fv = (output / "system/fvSolution").read_text()

    assert "fields\n    {\n        p               0.3;" in fv
    assert "equations\n    {\n        U               0.7;" in fv

    manifest = (output / "pex-openfoam-generation.json").read_text()

    assert '"pressure_relaxation": 0.3' in manifest
    assert '"momentum_relaxation": 0.7' in manifest
    assert '"adapter_version": "0.6.4"' in manifest


def test_custom_relaxation_values_are_generated(tmp_path):
    base = make_base_case(tmp_path / "base")
    output = tmp_path / "generated"

    model = make_model()
    model.solver.pressure_relaxation = 0.25
    model.solver.momentum_relaxation = 0.55

    generate_case(model, base, make_patch_map(), output)

    fv = (output / "system/fvSolution").read_text()

    assert "p               0.25;" in fv
    assert "U               0.55;" in fv


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("pressure_relaxation", 0.0),
        ("pressure_relaxation", -0.1),
        ("pressure_relaxation", 1.01),
        ("momentum_relaxation", 0.0),
        ("momentum_relaxation", -0.1),
        ("momentum_relaxation", 1.01),
    ],
)
def test_relaxation_values_must_be_in_valid_range(field, value):
    with pytest.raises(ValueError):
        SolverConfiguration(**{field: value})


def test_transient_relaxation_configuration_remains_unchanged(tmp_path):
    base = make_base_case(tmp_path / "base")
    output = tmp_path / "transient"

    generate_case(
        make_model(run_mode="transient"),
        base,
        make_patch_map(),
        output,
    )

    fv = (output / "system/fvSolution").read_text()

    assert "PIMPLE" in fv
    assert '        ".*" 1;' in fv
    assert "fields" not in fv
