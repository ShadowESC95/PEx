from __future__ import annotations

from pathlib import Path

from typer.testing import CliRunner

from pex.model.service import ModelStore, default_model

runner = CliRunner()


def test_geometry_cli_group_attaches_and_inspects_model(tmp_path: Path):
    from pex.model.geometry_cli import app as geometry_app
    store = ModelStore(tmp_path)
    store.save(default_model("CLI geometry"))

    result = runner.invoke(geometry_app, ["inspect", str(tmp_path)])
    assert result.exit_code == 0, result.output
    assert "CLI geometry" in result.output
    assert "x_min" in result.output


def test_geometry_cli_creates_named_selection(tmp_path: Path):
    from pex.model.geometry_cli import app as geometry_app
    store = ModelStore(tmp_path)
    model = default_model("CLI select")
    geometry_name = model.geometry[0].name
    store.save(model)

    result = runner.invoke(geometry_app, [
        "select", str(tmp_path),
        "--name", "Supply", "--geometry", geometry_name, "--faces", "x_min,z_min",
    ])
    assert result.exit_code == 0, result.output
    assert [x.name for x in store.load().named_selections] == ["Supply"]
