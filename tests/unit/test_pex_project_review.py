from __future__ import annotations

import json
from pathlib import Path

from pex.gui.workspace import ProjectWorkspace
from pex.model.service import ModelStore, default_model
from pex.projects.review import review_project


def test_generic_project_review_uses_shared_eight_stages_and_writes_evidence(tmp_path: Path):
    project = ProjectWorkspace.create(tmp_path / "sample-project", "Sample mechanical design")
    ModelStore(project.root).save(default_model("Sample mechanical design"))

    report = review_project(project.root, reserve_gib=0)

    assert report["overall_status"] in {"pass", "warning"}
    assert [stage["id"] for stage in report["stages"]] == [
        "define", "model", "physics", "mesh", "solve", "verify", "explore", "deliver"
    ]
    assert report["summary"]["stages"] == 8
    # The current adapters have no verified canonical mappings yet. A valid
    # design definition must not be reported as ready for solver handoff.
    assert report["ready_for_solver_handoff"] is False
    assert report["solver_handoff_status"] == "blocked_or_unverified"
    json_path = Path(report["report_path"])
    markdown_path = Path(report["markdown_path"])
    assert json_path.is_file()
    assert markdown_path.is_file()
    stored = json.loads(json_path.read_text(encoding="utf-8"))
    assert stored["project_root"] == str(project.root)
    assert stored["stages"][0]["id"] == "define"
    assert "does not certify physical correctness" in " ".join(stored["limitations"])


def test_project_review_blocks_dangling_model_references(tmp_path: Path):
    project = ProjectWorkspace.create(tmp_path / "bad-project", "Bad model")
    model = default_model("Bad model")
    model.regions[0].geometry_ids = ["missing-geometry"]
    ModelStore(project.root).save(model)

    report = review_project(project.root, reserve_gib=0, write_report=False)

    assert report["overall_status"] == "blocked"
    model_stage = next(stage for stage in report["stages"] if stage["id"] == "model")
    assert any(item["code"] == "model-references" and item["status"] == "blocked" for item in model_stage["checks"])


def test_project_review_marks_missing_assets_and_low_storage_as_blockers_or_warnings(tmp_path: Path, monkeypatch):
    project_root = tmp_path / "manifest-project"
    project_root.mkdir()
    (project_root / "project.yaml").write_text(
        """schema_version: '0.1'\nproject_id: review-test\nname: Review test\nunits:\n  length: m\n  mass: kg\n  time: s\n  temperature: K\ncoordinate_frame:\n  id: xyz\n  axes: [X, Y, Z]\n  handedness: right\nassets:\n  - id: main-mesh\n    kind: mesh\n    path: mesh/missing.msh\n    read_only: true\nstudies: []\n""",
        encoding="utf-8",
    )
    report = review_project(project_root, reserve_gib=0, write_report=False)
    mesh_stage = next(stage for stage in report["stages"] if stage["id"] == "mesh")
    assert any(item["code"] == "asset-main-mesh" and item["status"] == "blocked" for item in mesh_stage["checks"])


def test_project_cli_review_command_creates_report(tmp_path: Path):
    from typer.testing import CliRunner
    from pex.cli.main import app

    project = ProjectWorkspace.create(tmp_path / "cli-project", "CLI project")
    result = CliRunner().invoke(app, ["project", "review", str(project.root), "--reserve-gib", "0"])
    assert result.exit_code == 0, result.output
    assert "PEx Design Review" in result.output
    assert (project.root / "reports" / "design-review" / "latest.json").is_file()




def test_project_review_can_write_evidence_outside_the_project_without_mutating_it(tmp_path: Path):
    project = ProjectWorkspace.create(tmp_path / "external-report-project", "External report project")
    output = tmp_path / "migration-audit" / "review-data-centre"

    report = review_project(project.root, reserve_gib=0, report_dir=output)

    assert Path(report["report_path"]).parent == output
    assert Path(report["markdown_path"]).parent == output
    assert (output / "latest.json").is_file()
    assert (output / "latest.md").is_file()
    assert not (project.root / "reports" / "design-review").exists()


def test_project_review_rejects_an_explicit_report_directory_inside_project(tmp_path: Path):
    import pytest

    project = ProjectWorkspace.create(tmp_path / "in-project-report", "In project report")
    with pytest.raises(ValueError, match="outside the project root"):
        review_project(
            project.root,
            reserve_gib=0,
            report_dir=project.root / "reports" / "migration-review",
        )


def test_project_cli_review_can_skip_report_writes(tmp_path: Path):
    from typer.testing import CliRunner
    from pex.cli.main import app

    project = ProjectWorkspace.create(tmp_path / "no-report-project", "No report project")
    result = CliRunner().invoke(
        app,
        ["project", "review", str(project.root), "--reserve-gib", "0", "--no-write-report"],
    )
    assert result.exit_code == 0, result.output
    assert "JSON evidence: not written" in result.output
    assert not (project.root / "reports" / "design-review").exists()


def test_project_cli_review_can_write_reports_outside_project(tmp_path: Path):
    from typer.testing import CliRunner
    from pex.cli.main import app

    project = ProjectWorkspace.create(tmp_path / "external-cli-project", "External CLI project")
    output = tmp_path / "migration-review-output"
    result = CliRunner().invoke(
        app,
        ["project", "review", str(project.root), "--reserve-gib", "0", "--report-dir", str(output)],
    )
    assert result.exit_code == 0, result.output
    assert (output / "latest.json").is_file()
    assert (output / "latest.md").is_file()
    assert not (project.root / "reports" / "design-review").exists()


def test_project_review_extension_adds_domain_checks_to_shared_stages(tmp_path: Path, monkeypatch):
    from pex.projects import review as review_module

    project = ProjectWorkspace.create(tmp_path / "extension-project", "Extension project")
    ModelStore(project.root).save(default_model("Extension project"))

    def example_provider(*, project_root, run_dir=None, reserve_gib=4.0):
        return {
            "stages": [{
                "id": "domain-review",
                "target_stage": "physics",
                "checks": [{
                    "code": "domain-specific-physics",
                    "title": "Domain constitutive model",
                    "status": "warning",
                    "message": "A domain-specific material model still needs calibration.",
                    "action": "Attach calibration evidence.",
                }],
            }]
        }

    monkeypatch.setattr(review_module, "_load_provider_entry_points", lambda: [("test-example", example_provider)])
    report = review_project(project.root, reserve_gib=0, write_report=False)
    physics_stage = next(item for item in report["stages"] if item["id"] == "physics")
    finding = next(item for item in physics_stage["checks"] if item["code"] == "domain-specific-physics")
    assert finding["provider"] == "test-example"
    assert physics_stage["status"] == "warning"


def test_project_cli_can_be_configured_as_warning_gate(tmp_path: Path):
    from typer.testing import CliRunner
    from pex.cli.main import app

    project = ProjectWorkspace.create(tmp_path / "warning-project", "Warning project")
    result = CliRunner().invoke(app, ["project", "review", str(project.root), "--reserve-gib", "0", "--fail-on-warning"])
    assert result.exit_code == 3, result.output
    assert "Solver handoff: NOT VERIFIED" in result.output


def test_example_plugin_does_not_claim_generic_projects(tmp_path: Path):
    from pex.projects.review_plugins.datacentre_v6 import review_data_centre_v6

    project = ProjectWorkspace.create(tmp_path / "ordinary-project", "Ordinary project")
    assert review_data_centre_v6(project_root=project.root) is None


def _write_reference_rack_case(case: Path, *, bad_heat_source: bool = False) -> Path:
    constant = case / "constant"
    initial = case / "0"
    system = case / "system"
    constant.mkdir(parents=True)
    initial.mkdir()
    system.mkdir()
    (system / "blockMeshDict").write_text(
        "blocks ( hex (0 1 2 3 4 5 6 7) (2 1 1) simpleGrading (1 1 1) );\n",
        encoding="utf-8",
    )
    model_entries = []
    for number in range(1, 7):
        zone = f"rack{number}"
        heat_zone = "rack99" if bad_heat_source and number == 4 else zone
        model_entries.append(
            f"""
{zone}Heat
{{
    type heatSource;
    cellZone {heat_zone};
    Q 1000;
}}
porosity{zone.title()}
{{
    type porosityForce;
    porosityForce
    {{
        cellZone {zone};
        type DarcyForchheimer;
        d (1.54e8 1.54e8 1.54e7);
        f (0 0 0);
        coordinateSystem rackAxes;
    }}
}}
"""
        )
    (constant / "fvModels").write_text("\n".join(model_entries), encoding="utf-8")
    (constant / "coordinateSystems").write_text(
        """rackAxes
{
    type cartesian;
    origin (0 0 0);
    coordinateRotation
    {
        type axesRotation;
        e1 (1 0 0);
        e2 (0 1 0);
    }
}
""",
        encoding="utf-8",
    )
    (constant / "physicalProperties").write_text(
        """thermoType
{
    equationOfState Boussinesq;
    energy sensibleEnthalpy;
}
mixture
{
    equationOfState
    {
        rho0 1;
        T0 300;
        beta 3e-3;
    }
    thermodynamics
    {
        Cp 1000;
    }
    transport
    {
        mu 1e-5;
        Pr 0.7;
    }
}
""",
        encoding="utf-8",
    )
    (constant / "g").write_text(
        "dimensions [0 1 -2 0 0 0 0];\nvalue (0 -9.81 0);\n", encoding="utf-8"
    )
    for field in ("U", "T", "p_rgh"):
        field_class = "volVectorField" if field == "U" else "volScalarField"
        dimensions = "[0 1 -1 0 0 0 0]" if field == "U" else "[0 0 0 1 0 0 0]" if field == "T" else "[1 -1 -2 0 0 0 0]"
        internal = "uniform (0 0 0)" if field == "U" else "uniform 293.15" if field == "T" else "uniform 0"
        supply_value = "uniform (0 0.5 0)" if field == "U" else "uniform 293.15" if field == "T" else "uniform 0"
        text = f"""FoamFile {{ class {field_class}; object {field}; }}
dimensions {dimensions};
internalField {internal};
boundaryField
{{
    coldAisleSupply
    {{
        type fixedValue;
        value {supply_value};
    }}
    hotReturnA
    {{
        type inletOutlet;
        value {supply_value};
    }}
    hotReturnB
    {{
        type inletOutlet;
        value {supply_value};
    }}
}}
"""
        (initial / field).write_text(text, encoding="utf-8")
    (initial / "h").write_text(
        """FoamFile { class volScalarField; object h; }
dimensions [0 2 -2 0 0 0 0];
internalField nonuniform List<scalar> 2(1 2);
""",
        encoding="utf-8",
    )
    return case


def test_data_centre_example_physics_review_checks_all_six_heat_and_porous_models(tmp_path: Path):
    from pex.projects.design_review import _physics_review

    case = _write_reference_rack_case(tmp_path / "reference-case")
    checks, summary = _physics_review(case)
    by_code = {item["code"]: item for item in checks}

    assert by_code["rack-models"]["status"] == "pass"
    assert summary["total_heat_W"] == 6000
    assert len(summary["heat_sources"]) == 6
    assert len(summary["porous_sources"]) == 6
    assert by_code["rack-axes"]["status"] == "pass"
    assert by_code["thermo"]["status"] == "pass"
    assert by_code["gravity"]["status"] == "pass"
    assert by_code["thermal-initial-consistency"]["status"] == "pass"
    assert by_code["thermal-initial-consistency"]["evidence"]["mesh_cell_count"] == 2
    assert by_code["thermal-initial-consistency"]["evidence"]["thermodynamic_equivalence_evaluated"] is False


def test_data_centre_initial_field_topology_flags_legacy_cell_count_mismatch(tmp_path: Path):
    from pex.projects.design_review import _initial_field_mesh_compatibility

    case = _write_reference_rack_case(tmp_path / "legacy-field-case")
    (case / "system" / "blockMeshDict").write_text(
        "blocks ( hex (0 1 2 3 4 5 6 7) (300000 1 1) simpleGrading (1 1 1) );\n",
        encoding="utf-8",
    )
    (case / "0" / "h").write_text(
        "FoamFile { format ascii; class volScalarField; object h; }\n"
        "internalField nonuniform List<scalar> 120040(0);\n",
        encoding="utf-8",
    )
    (case / "0" / "T.preRackHeat").write_text(
        "FoamFile { format ascii; class volScalarField; object T; }\n"
        "internalField nonuniform List<scalar> 120040(293.15);\n",
        encoding="utf-8",
    )
    (case / "system" / "controlDict").write_text(
        "startFrom latestTime;\nstartTime 0;\n", encoding="utf-8"
    )
    (case / "5").mkdir()
    (case / "8").mkdir()

    check = _initial_field_mesh_compatibility(case)

    assert check["status"] == "warning"
    assert "120040 values for 300000 declared cells" in check["message"]
    assert "latestTime (8)" in check["message"]
    assert check["evidence"]["restart_selection"]["selected_time"] == "8"
    assert check["evidence"]["fields"]["T"]["form"] == "uniform"
    assert check["evidence"]["non_current_backup_field"]["count"] == 120040
    assert check["evidence"]["thermodynamic_equivalence_evaluated"] is False


def test_data_centre_initial_field_parser_reads_binary_header_count(tmp_path: Path):
    from pex.projects.design_review import _foam_scalar_field_layout

    field = tmp_path / "T"
    field.write_bytes(
        b"FoamFile { format binary; class volScalarField; object T; }\n"
        b"dimensions [0 0 0 1 0 0 0];\n"
        b"internalField nonuniform List<scalar> 300000(\n"
        + bytes(range(32))
    )
    layout = _foam_scalar_field_layout(field)
    assert layout is not None
    assert layout["format"] == "binary"
    assert layout["form"] == "nonuniform"
    assert layout["count"] == 300000


def test_data_centre_existing_mesh_presence_is_separate_from_mesh_quality(tmp_path: Path):
    from pex.projects.design_review import _existing_mesh_files_check

    case = tmp_path / "mesh-case"
    mesh = case / "constant" / "polyMesh"
    mesh.mkdir(parents=True)
    for name in ("points", "faces", "owner", "neighbour", "boundary"):
        (mesh / name).write_text("placeholder", encoding="utf-8")

    check = _existing_mesh_files_check(case)
    assert check["status"] == "pass"
    assert "mesh quality requires a checkMesh audit" in check["message"]

    (mesh / "owner").unlink()
    blocked = _existing_mesh_files_check(case)
    assert blocked["status"] == "blocked"
    assert "owner" in blocked["message"]


def test_data_centre_example_physics_review_blocks_misassigned_rack_heat_source(tmp_path: Path):
    from pex.projects.design_review import _physics_review

    case = _write_reference_rack_case(tmp_path / "bad-reference-case", bad_heat_source=True)
    checks, summary = _physics_review(case)
    by_code = {item["code"]: item for item in checks}

    assert by_code["rack-models"]["status"] == "blocked"
    assert summary["status"] == "blocked"
    assert "rack4Heat" in by_code["rack-models"]["message"]


def test_data_centre_example_provider_maps_domain_checks_to_generic_stages(tmp_path: Path, monkeypatch):
    import pex.projects.design_review as design_review
    from pex.projects.review_plugins.datacentre_v6 import review_data_centre_v6

    project = ProjectWorkspace.create(tmp_path / "data-centre-template", "Reference example")
    manifest_dir = project.root / "import"
    manifest_dir.mkdir()
    (manifest_dir / "import-manifest.json").write_text(
        json.dumps({"importer": "PEx Data Centre v6 importer"}), encoding="utf-8"
    )

    monkeypatch.setattr(
        design_review,
        "review_design_project",
        lambda *args, **kwargs: {
            "stages": [{
                "id": "physics",
                "checks": [{
                    "code": "rack-models",
                    "title": "Rack source model",
                    "status": "pass",
                    "message": "Six reference-rack models passed.",
                }],
            }]
        },
    )
    extension = review_data_centre_v6(project_root=project.root, reserve_gib=0)
    assert extension is not None
    physics = next(stage for stage in extension["stages"] if stage["target_stage"] == "physics")
    assert physics["checks"][0]["code"] == "datacentre-rack-models"
    assert "Data Centre v6 example" in physics["checks"][0]["message"]


def test_project_cli_can_be_configured_as_blocker_gate(tmp_path: Path):
    from typer.testing import CliRunner
    from pex.cli.main import app

    project = ProjectWorkspace.create(tmp_path / "blocked-project", "Blocked project")
    result = CliRunner().invoke(
        app,
        ["project", "review", str(project.root), "--reserve-gib", "0", "--fail-on-blocker"],
    )
    assert result.exit_code == 2, result.output
    assert "Overall: BLOCKED" in result.output
    assert (project.root / "reports" / "design-review" / "latest.json").is_file()


def test_project_cli_blocker_gate_takes_precedence_over_warning_gate(tmp_path: Path):
    from typer.testing import CliRunner
    from pex.cli.main import app

    project = ProjectWorkspace.create(tmp_path / "both-gates-project", "Both gates project")
    result = CliRunner().invoke(
        app,
        [
            "project", "review", str(project.root), "--reserve-gib", "0",
            "--fail-on-warning", "--fail-on-blocker",
        ],
    )
    assert result.exit_code == 2, result.output
