import json

import pytest

from pathlib import Path

from pex.adapters.openfoam.run_manager import (
    prepare_restart,
)
from pex.adapters.openfoam.adapter import OpenFOAMError


def make_restart_case(root: Path):
    (root / "system").mkdir(parents=True)
    (root / "constant/polyMesh").mkdir(parents=True)
    (root / "8").mkdir()
    (root / "7").mkdir()

    (root / "system/controlDict").write_text("""
application foamRun;
solver fluid;
startFrom latestTime;
startTime 0;
stopAt endTime;
endTime 8;
deltaT 0.01;
writeControl runTime;
writeInterval 0.02;
""")

    for name in [
        "points",
        "faces",
        "owner",
        "neighbour",
        "boundary",
    ]:
        (root / "constant/polyMesh" / name).write_text("mesh")

    (root / "constant/transportProperties").write_text("test")
    (root / "7/U").write_text("old")
    (root / "8/U").write_text("latest")
    (root / "8/T").write_text("latest")

    return root


def test_selective_restart_and_source_protection(tmp_path):
    source = make_restart_case(tmp_path / "source")
    runs = tmp_path / "runs"

    original = (
        source / "system/controlDict"
    ).read_text()

    result = prepare_restart(
        source,
        runs,
        end_time=8.1,
        reserve_gib=1,
    )

    run_dir = Path(result["run_dir"])

    assert run_dir.is_dir()
    assert (run_dir / "system").is_dir()
    assert (run_dir / "constant").is_dir()
    assert (run_dir / "8").is_dir()

    # Historical time directories are deliberately excluded.
    assert not (run_dir / "7").exists()

    # The source controlDict must remain unchanged.
    assert (
        source / "system/controlDict"
    ).read_text() == original

    copied_control = (
        run_dir / "system/controlDict"
    ).read_text()

    assert "endTime 8.1;" in copied_control

    metadata = json.loads(
        (run_dir / "run.json").read_text()
    )

    assert metadata["state"] == "prepared"
    assert metadata["source_latest_time"] == "8"
    assert metadata["target_end_time"] == 8.1


def test_restart_end_time_must_be_later(tmp_path):
    source = make_restart_case(tmp_path / "source")

    with pytest.raises(OpenFOAMError):
        prepare_restart(
            source,
            tmp_path / "runs",
            end_time=8.0,
            reserve_gib=1,
        )
