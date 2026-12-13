from __future__ import annotations

import os
from pathlib import Path

from pex.core.platform_info import detect_openfoam_installation, detect_tools


def test_openfoam_version_is_detected_from_sourced_foundation_environment(tmp_path: Path, monkeypatch):
    root = tmp_path / "OpenFOAM-14"
    bashrc = root / "etc" / "bashrc"
    bashrc.parent.mkdir(parents=True)
    bashrc.write_text("# test bashrc\n", encoding="utf-8")
    appbin = root / "platforms" / "linux64GccDPInt32Opt" / "bin"
    appbin.mkdir(parents=True)
    foam_run = appbin / "foamRun"
    foam_run.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    foam_run.chmod(0o755)

    monkeypatch.setenv("WM_PROJECT_VERSION", "14")
    monkeypatch.setenv("WM_PROJECT_DIR", str(root))
    monkeypatch.delenv("FOAM_APPBIN", raising=False)
    monkeypatch.setattr("pex.core.platform_info.load_user_config", lambda: {})

    info = detect_openfoam_installation()

    assert info["installed"] is True
    assert info["version"] == "14"
    assert info["version_verified"] is True
    assert info["version_source"] == "WM_PROJECT_VERSION"
    assert info["project_dir_exists"] is True
    assert info["solver_executable"] == str(foam_run.resolve())


def test_detect_tools_finds_foamrun_under_wm_project_dir(tmp_path: Path, monkeypatch):
    root = tmp_path / "openfoam14"
    appbin = root / "platforms" / "linux64GccDPInt32Opt" / "bin"
    appbin.mkdir(parents=True)
    foam_run = appbin / "foamRun"
    foam_run.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    foam_run.chmod(0o755)

    monkeypatch.setenv("WM_PROJECT_DIR", str(root))
    monkeypatch.delenv("FOAM_APPBIN", raising=False)
    monkeypatch.setenv("PEX_CONFIG", str(tmp_path / "missing-config.toml"))
    monkeypatch.setattr("pex.core.platform_info.shutil.which", lambda _name: None)

    tools = detect_tools()
    assert tools["OpenFOAM"] == str(foam_run.resolve())


def test_sourced_wm_project_dir_takes_precedence_over_path_solver(tmp_path: Path, monkeypatch):
    root = tmp_path / "OpenFOAM-14"
    appbin = root / "platforms" / "linux64GccDPInt32Opt" / "bin"
    appbin.mkdir(parents=True)
    env_solver = appbin / "foamRun"
    env_solver.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    env_solver.chmod(0o755)

    global_solver = tmp_path / "system" / "foamRun"
    global_solver.parent.mkdir()
    global_solver.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    global_solver.chmod(0o755)

    monkeypatch.setenv("WM_PROJECT_VERSION", "14")
    monkeypatch.setenv("WM_PROJECT_DIR", str(root))
    monkeypatch.delenv("FOAM_APPBIN", raising=False)
    monkeypatch.delenv("FOAM_USER_APPBIN", raising=False)
    monkeypatch.setattr("pex.core.platform_info.shutil.which", lambda name: str(global_solver) if name == "foamRun" else None)
    monkeypatch.setattr("pex.core.platform_info.load_user_config", lambda: {})

    info = detect_openfoam_installation()
    assert info["solver_executable"] == str(env_solver.resolve())
