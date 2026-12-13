from pathlib import Path

from pex.adapters.openfoam.compiler import build_mapping_plan, load_model, load_patch_map


def _base_case(root: Path) -> Path:
    mesh = root / "constant" / "polyMesh"
    mesh.mkdir(parents=True)
    for name in ("points", "faces", "owner", "neighbour"):
        (mesh / name).write_text(f"fixture-{name}\n", encoding="utf-8")
    (mesh / "boundary").write_text(
        """FoamFile { format ascii; class polyBoundaryMesh; object boundary; }
3
(
    inlet { type patch; nFaces 10; startFace 0; }
    outlet { type patch; nFaces 10; startFace 10; }
    walls { type wall; nFaces 40; startFace 20; }
)
""",
        encoding="utf-8",
    )
    return root


def test_laminar_duct_example_model_and_patch_map_compile(tmp_path):
    template = Path(__file__).resolve().parents[2] / "examples" / "templates" / "openfoam_foundation14_laminar_duct"
    model = load_model(template)
    patch_map = load_patch_map(template / "patch-map.json")
    plan = build_mapping_plan(model, _base_case(tmp_path / "base-case"), patch_map)

    assert plan["adapter_id"] == "openfoam-foundation14"
    assert plan["supported_scope"]
    assert len(plan["boundary_mappings"]) == 3
    assert plan["material"]["kinematic_viscosity_m2_s"] > 0
    assert plan["gravity"]["applied"] is False
    assert {item["patch"] for item in plan["boundary_mappings"]} == {"inlet", "outlet", "walls"}


def test_laminar_duct_example_block_mesh_patch_names_match_patch_map():
    template = Path(__file__).resolve().parents[2] / "examples" / "templates" / "openfoam_foundation14_laminar_duct"
    text = (template / "base-case" / "system" / "blockMeshDict").read_text(encoding="utf-8")
    patch_map = load_patch_map(template / "patch-map.json")
    assert all(f"{name}\n    {{" in text for name in ("inlet", "outlet", "walls"))
    assert set(patch_map["boundary_bindings"].values()) == {"inlet", "outlet", "walls"}


def test_laminar_duct_base_case_contains_minimal_control_dict_for_mesh_utilities():
    template = Path(__file__).resolve().parents[2] / "examples" / "templates" / "openfoam_foundation14_laminar_duct"
    system = template / "base-case" / "system"
    control = system / "controlDict"

    assert (system / "blockMeshDict").is_file()
    assert control.is_file()
    text = control.read_text(encoding="utf-8")
    assert "class       dictionary;" in text
    assert "object      controlDict;" in text
    assert "application     blockMesh;" in text
    assert "startFrom       startTime;" in text
    assert "stopAt          endTime;" in text
