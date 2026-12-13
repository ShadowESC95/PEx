from typer.testing import CliRunner

import pex
import pex.cli.main as cli
from pex.cli.main import app


def test_module_version_matches_release():
    assert pex.__version__ == "0.6.2"


def test_root_version_option_displays_installed_package_version(monkeypatch):
    monkeypatch.setattr(cli, "version", lambda _: "0.6.2")
    result = CliRunner().invoke(app, ["--version"])
    assert result.exit_code == 0, result.output
    assert "PEx 0.6.2" in result.output
