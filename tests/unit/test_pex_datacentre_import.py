import csv
import json
from pathlib import Path

from pex.model.service import ModelStore, validate_model
from pex.model.topology import load_topology_plan, validate_topology
from pex.projects.datacentre_v6 import import_data_centre_v6


def _make_source(root: Path) -> Path:
    project = root / "DATA_CENTRE"
    control = project / "variants" / "ventilated_room_v6_porous_racks"
    (project / "engineering" / "00_project_control").mkdir(parents=True)
    (control / "system").mkdir(parents=True)
    (control / "constant" / "polyMesh").mkdir(parents=True)
    (control / "constant").mkdir(exist_ok=True)
    (control / "0").mkdir(parents=True)
    manifest_path = project / "engineering" / "00_project_control" / "geometry_manifest.csv"
    fields = ["kind", "name", "source", "coordinate_system", "x_min_m", "x_max_m", "y_min_m", "y_max_m", "z_min_m", "z_max_m", "nominal_area_m2", "volume_m3", "heat_source_W", "OpenFOAM_group", "notes"]
    rows = [{"kind": "room", "name": "FluidDomain", "source": "system/blockMeshDict", "coordinate_system": "global X=length Y=vertical Z=depth", "x_min_m": 0, "x_max_m": 10, "y_min_m": 0, "y_max_m": 3, "z_min_m": 0, "z_max_m": 5, "nominal_area_m2": "", "volume_m3": 150, "heat_source_W": "", "OpenFOAM_group": "fluid envelope", "notes": "Room envelope"}]
    rack_boxes = [
        ("R1", 1.0, 1.8, 1.0, 2.0),
        ("R2", 4.6, 5.4, 1.0, 2.0),
        ("R3", 8.2, 9.0, 1.0, 2.0),
        ("R4", 1.0, 1.8, 3.0, 4.0),
        ("R5", 4.6, 5.4, 3.0, 4.0),
        ("R6", 8.2, 9.0, 3.0, 4.0),
    ]
    for name, xmin, xmax, zmin, zmax in rack_boxes:
        rows.append({"kind": "rack_zone", "name": name, "source": "system/createZonesDict", "coordinate_system": "global X=length Y=vertical Z=depth", "x_min_m": xmin, "x_max_m": xmax, "y_min_m": 0.1, "y_max_m": 2.5, "z_min_m": zmin, "z_max_m": zmax, "nominal_area_m2": "", "volume_m3": 1.92, "heat_source_W": 1000, "OpenFOAM_group": f"rack{name[1:]}", "notes": "Porous cellZone"})
    rows.extend([
        {"kind": "boundary_patch", "name": "coldAisleSupply", "source": "system/createPatchDict", "coordinate_system": "global X=length Y=vertical Z=depth", "x_min_m": 0.5, "x_max_m": 9.5, "y_min_m": 0, "y_max_m": 0, "z_min_m": 2.1, "z_max_m": 2.9, "nominal_area_m2": 7.2, "volume_m3": "", "heat_source_W": "", "OpenFOAM_group": "coldAisleSupply", "notes": "inlet velocity (0,0.5,0) m/s"},
        {"kind": "boundary_patch", "name": "hotReturnA", "source": "system/createPatchDict", "coordinate_system": "global X=length Y=vertical Z=depth", "x_min_m": 0.5, "x_max_m": 9.5, "y_min_m": 3, "y_max_m": 3, "z_min_m": 0.2, "z_max_m": 0.8, "nominal_area_m2": 5.4, "volume_m3": "", "heat_source_W": "", "OpenFOAM_group": "hotReturnA", "notes": "pressure return"},
        {"kind": "boundary_patch", "name": "hotReturnB", "source": "system/createPatchDict", "coordinate_system": "global X=length Y=vertical Z=depth", "x_min_m": 0.5, "x_max_m": 9.5, "y_min_m": 3, "y_max_m": 3, "z_min_m": 4.2, "z_max_m": 4.8, "nominal_area_m2": 5.4, "volume_m3": "", "heat_source_W": "", "OpenFOAM_group": "hotReturnB", "notes": "pressure return"},
    ])
    with manifest_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader(); writer.writerows(rows)
    (project / "engineering" / "00_project_control" / "GEOMETRY_SOURCE_REGISTER.md").write_text("Authoritative v6 CFD geometry\nRoom 10 x 3 x 5 m\n", encoding="utf-8")
    (control / "system" / "controlDict").write_text("solver fluid;\nstartTime 0;\nendTime 8;\ndeltaT 0.01;\nwriteInterval 0.02;\n", encoding="utf-8")
    (control / "system" / "blockMeshDict").write_text("vertices ();\n", encoding="utf-8")
    (control / "system" / "createZonesDict").write_text("rack1 { type box; }\n", encoding="utf-8")
    (control / "system" / "createPatchDict").write_text("", encoding="utf-8")
    (control / "system" / "fvSchemes").write_text("", encoding="utf-8")
    (control / "system" / "fvSolution").write_text("", encoding="utf-8")
    (control / "constant" / "physicalProperties").write_text("equationOfState Boussinesq;\nrho0 1;\nT0 300;\nbeta 3e-3;\nCp 1000;\nmu 1e-5;\nPr 0.7;\n", encoding="utf-8")
    (control / "constant" / "polyMesh" / "boundary").write_text("2\n(\nfloor { type wall; }\nceiling { type wall; }\n)\n", encoding="utf-8")
    (control / "constant" / "polyMesh" / "cellZones").write_text("", encoding="utf-8")
    (control / "0" / "U").write_text("coldAisleSupply { type fixedValue; value uniform (0 0.5 0); }\n", encoding="utf-8")
    (control / "0" / "T").write_text("coldAisleSupply { type fixedValue; value uniform 293.15; }\n", encoding="utf-8")
    (control / "0" / "p_rgh").write_text("hotReturnA { type fixedValue; value uniform 0; }\nhotReturnB { type fixedValue; value uniform 0; }\n", encoding="utf-8")
    return project


def test_import_data_centre_v6_is_non_destructive_and_preserves_links(tmp_path: Path):
    source = _make_source(tmp_path / "source")
    case = source / "variants" / "ventilated_room_v6_porous_racks"
    original_manifest = (source / "engineering" / "00_project_control" / "geometry_manifest.csv").read_bytes()
    destination = tmp_path / "projects" / "data-centre-v6"

    imported = import_data_centre_v6(source, destination)
    model = ModelStore(imported).load()
    workspace = json.loads((imported / "pex-workspace.json").read_text())
    plan = load_topology_plan(imported)
    findings, summary = validate_topology(imported)

    assert imported == destination.resolve()
    assert len(model.geometry) == 7
    assert len(model.equipment) == 6
    assert len(model.regions) == 7
    assert len(plan.assignments) == 6
    assert model.geometry[0].name == "Computational envelope"
    assert model.geometry[0].length_m == 10
    assert model.geometry[0].width_m == 5
    assert model.geometry[0].height_m == 3
    assert all(abs(item.length_m * item.width_m * item.height_m - 1.92) < 1e-9 for item in model.geometry[1:])
    assert all(item.thermal_power_w == 1000 for item in model.equipment)
    assert not any(item.severity == "error" for item in findings)
    assert (imported / workspace["geometry"]["source_path"]).resolve().is_dir()
    assert (imported / "import" / "import-manifest.json").is_file()
    assert (imported / "reports" / "data-centre-import-report.md").is_file()
    assert (source / "engineering" / "00_project_control" / "geometry_manifest.csv").read_bytes() == original_manifest
    assert case.is_dir()
    # Resistance tensors are intentionally not fabricated.
    assert all(region.darcy_resistance_per_m2 is None for region in model.regions if str(region.role) == "porous")


def test_importer_refuses_nonempty_destination(tmp_path: Path):
    source = _make_source(tmp_path / "source")
    destination = tmp_path / "existing"
    destination.mkdir()
    (destination / "keep.txt").write_text("keep")
    try:
        import_data_centre_v6(source, destination)
    except Exception as exc:
        assert "not empty" in str(exc)
    else:
        raise AssertionError("Expected import to refuse an existing destination")
    assert (destination / "keep.txt").read_text() == "keep"


def test_importer_detects_wrong_room_dimensions(tmp_path: Path):
    source = _make_source(tmp_path / "source")
    manifest = source / "engineering" / "00_project_control" / "geometry_manifest.csv"
    text = manifest.read_text()
    text = text.replace("1.92", "99.0", 1)
    manifest.write_text(text)
    try:
        import_data_centre_v6(source, tmp_path / "project")
    except Exception as exc:
        assert "does not match manifest" in str(exc)
    else:
        raise AssertionError("Expected derived-volume discrepancy to fail")
