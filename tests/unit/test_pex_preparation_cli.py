from pathlib import Path

from typer.testing import CliRunner

from pex.model.schema import NamedSelection
from pex.model.service import ModelStore
from pex.workflow.preparation_cli import app


def test_prepare_status_cli_writes_report(tmp_path):
    store = ModelStore.open_or_create(tmp_path)
    report = CliRunner().invoke(app, ["status", str(tmp_path)])
    assert report.exit_code == 0, report.output
    assert (tmp_path / "reports/preparation-readiness.json").is_file()


def test_prepare_wizard_dry_run_does_not_change_boundaries(tmp_path):
    store = ModelStore.open_or_create(tmp_path)
    model = store.load()
    geometry_id = model.geometry[0].id
    model.named_selections.extend([
        NamedSelection(name="Supply_Inlet", geometry_ids=[geometry_id], subentities=["y_min"]),
        NamedSelection(name="Exhaust_Outlet", geometry_ids=[geometry_id], subentities=["y_max"]),
    ])
    store.save(model)
    result = CliRunner().invoke(app, [
        "wizard", str(tmp_path),
        "--region", model.regions[0].id,
        "--inlet", model.named_selections[0].id,
        "--outlet", model.named_selections[1].id,
        "--speed-m-s", "0.5",
        "--direction", "+Y",
        "--outlet-pressure-pa", "0",
        "--walls", "none",
        "--no-mesh-profile",
        "--dry-run",
    ])
    assert result.exit_code == 0, result.output
    assert store.load().boundaries == []
