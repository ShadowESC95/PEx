from pathlib import Path

from typer.testing import CliRunner

from pex.model.schema import BoxGeometry, CylinderGeometry
from pex.model.service import ModelStore, default_model
from pex.model.topology_cli import app


def project_fixture(root: Path) -> Path:
    model = default_model("CLI topology test", (18, 12, 4))
    model.geometry.extend([
        BoxGeometry(name="Server rack R01", position={"x_m": 2, "y_m": 2, "z_m": 0}, length_m=0.6, width_m=1.2, height_m=2),
        CylinderGeometry(name="Supply fan F01", position={"x_m": 9, "y_m": 0.5, "z_m": 2.5}, radius_m=0.3, height_m=0.5, axis="y"),
    ])
    ModelStore(root).save(model)
    return root


def test_topology_cli_init_assign_status_and_export(tmp_path):
    project = project_fixture(tmp_path / "project")
    runner = CliRunner()

    result = runner.invoke(app, ["init", str(project)])
    assert result.exit_code == 0, result.output

    result = runner.invoke(app, ["assign", str(project), "--geometry", "Server rack R01", "--role", "porous", "--material", "Air", "--porous-model", "darcy_forchheimer"])
    assert result.exit_code == 0, result.output

    result = runner.invoke(app, ["assign", str(project), "--geometry", "Supply fan F01", "--role", "actuator", "--material", "Air"])
    assert result.exit_code == 0, result.output

    result = runner.invoke(app, ["status", str(project)])
    assert result.exit_code == 0, result.output
    assert "porous" in result.output
    assert "actuator" in result.output

    result = runner.invoke(app, ["export", str(project)])
    assert result.exit_code == 0, result.output
    assert (project / "geometry/domain-topology.geo").is_file()


def test_topology_cli_help():
    result = CliRunner().invoke(app, ["--help"])
    assert result.exit_code == 0
    assert "BooleanFragments" in result.output or "conformal topology" in result.output.lower()
