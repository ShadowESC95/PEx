import json
from pathlib import Path

from typer.testing import CliRunner

from pex.model.cli import app


def test_model_cli_init_add_and_export(tmp_path: Path):
    runner = CliRunner()
    result = runner.invoke(app, ["init", str(tmp_path), "--name", "CLI ventilation project"])
    assert result.exit_code == 0, result.output
    assert (tmp_path / "pex-workspace.json").is_file()

    result = runner.invoke(app, [
        "add-box", str(tmp_path), "--name", "Fan casing",
        "--length-m", "1.2", "--width-m", "0.8", "--height-m", "0.7",
    ])
    assert result.exit_code == 0, result.output
    result = runner.invoke(app, ["list", str(tmp_path)])
    assert result.exit_code == 0, result.output
    assert "Fan casing" in result.output

    result = runner.invoke(app, ["preview", str(tmp_path)])
    assert result.exit_code == 0, result.output
    assert (tmp_path / "visualisation/model-plan-preview.svg").is_file()

    result = runner.invoke(app, ["export", str(tmp_path)])
    assert result.exit_code == 0, result.output
    payload = json.loads((tmp_path / "exports/engineering-model-spec.json").read_text())
    assert payload["solver_input_generated"] is False


def test_model_cli_help_exposes_guided_model_commands():
    result = CliRunner().invoke(app, ["--help"])
    assert result.exit_code == 0
    for command in ("wizard", "list", "add-box", "add-equipment", "add-region", "add-boundary", "validate", "studio"):
        assert command in result.output
