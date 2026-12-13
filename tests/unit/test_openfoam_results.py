import csv
import json

from pex.adapters.openfoam.run_manager import inspect_results


def make_completed_run(tmp_path, target_end_time=8.02):
    run_dir = tmp_path / "example_run"
    (run_dir / "logs").mkdir(parents=True)
    (run_dir / "8.00").mkdir()
    (run_dir / "8.02").mkdir()

    metadata = {
        "run_id": "example_run",
        "source_case": "/example/source",
        "state": "completed",
        "returncode": 0,
        "target_end_time": target_end_time,
    }

    (run_dir / "run.json").write_text(json.dumps(metadata))

    log = """\
Time = 8.02s
Courant Number mean: 0.05 max: 0.21
DILUPBiCGStab: Solving for Ux, Initial residual = 0.0019, Final residual = 3.1e-09, No Iterations 1
time step continuity errors : sum local = 5.8e-09, global = 1.2e-09, cumulative = 6.4e-09
ExecutionTime = 11.4 s  ClockTime = 12 s

End
"""

    (run_dir / "logs" / "foamRun.log").write_text(log)
    return run_dir


def test_results_extraction_and_completion(tmp_path):
    run_dir = make_completed_run(tmp_path)

    result = inspect_results(run_dir)
    report = result["report"]

    assert report["validated_completion"] is True
    assert report["reached_target_end_time"] is True
    assert report["log_ended_normally"] is True
    assert report["latest_written_time"] == 8.02
    assert report["residual_record_count"] == 1
    assert report["residual_summary"]["Ux"]["last_final_residual"] == 3.1e-09
    assert report["continuity"]["samples"] == 1
    assert report["courant"]["samples"] == 1
    assert report["execution"]["clock_time_seconds"] == 12

    assert (run_dir / "results.json").is_file()
    assert (run_dir / "residuals.csv").is_file()

    with (run_dir / "residuals.csv").open(newline="") as handle:
        rows = list(csv.DictReader(handle))

    assert len(rows) == 1
    assert rows[0]["field"] == "Ux"


def test_results_do_not_validate_short_run(tmp_path):
    run_dir = make_completed_run(tmp_path, target_end_time=8.1)

    result = inspect_results(run_dir)

    assert result["report"]["reached_target_end_time"] is False
    assert result["report"]["validated_completion"] is False


def test_compare_two_completed_runs(tmp_path):
    from pex.adapters.openfoam.run_manager import (
        compare_run_results,
    )

    first = make_completed_run(tmp_path / "first")
    second = make_completed_run(tmp_path / "second")

    inspect_results(first)
    inspect_results(second)

    comparison = compare_run_results([first, second])

    assert comparison["comparison_count"] == 2
    assert len(comparison["runs"]) == 2
    assert comparison["runs"][0]["validated_completion"] is True
    assert comparison["runs"][1]["maximum_courant"] == 0.21

