from pathlib import Path
import pytest
import csv
import json

from pex.adapters.openfoam.engineering_results import (
    inspect_engineering_results,
)


def test_engineering_results_extraction(tmp_path):
    run = tmp_path / "engineering_run"
    (run / "postProcessing").mkdir(parents=True)

    (run / "run.json").write_text(json.dumps({
        "run_id": "engineering_run",
        "study_id": "test_study",
        "variant_id": "baseline",
        "study_parameter": "supply_velocity_m_s",
        "study_value": 0.5,
        "state": "completed",
    }))

    for rack_number in range(1, 7):
        name = f"rack{rack_number}Metrics"
        output = run / "postProcessing" / name / "8.22"
        output.mkdir(parents=True)

        temperature = 296.0 + rack_number * 0.01

        (output / "volFieldValue.dat").write_text(
            "# Selection         : rack\n"
            "# Cells             : 3840\n"
            "# Volume            : 1.920000000000e+00\n"
            "# Time              volAverage(U) volAverage(T) "
            "volAverage(p) volAverage(p_rgh)\n"
            f"8.22 (1e-5 2e-5 3e-5) {temperature} -12.9 -0.008\n"
        )

    patches = [
        "supplyThermalFlux",
        "returnAThermalFlux",
        "returnBThermalFlux",
        "floorThermalFlux",
        "ceilingThermalFlux",
        "xWallsThermalFlux",
        "zWallsThermalFlux",
    ]

    for index, name in enumerate(patches):
        output = run / "postProcessing" / name / "8.22"
        output.mkdir(parents=True)

        (output / "surfaceFieldValue.dat").write_text(
            "# Time Faces Area sum(energyAdvectiveFlux) "
            "sum(heatFlux) sum(phi)\n"
            f"8.22 100 2.0 {1000 + index} {0.1 + index} {-2 + index}\n"
        )

    result = inspect_engineering_results(run)
    report = result["report"]

    assert report["run_id"] == "engineering_run"
    assert len(report["rack_metrics"]) == 6
    assert len(report["thermal_boundary_metrics"]) == 7

    first_rack = report["rack_metrics"][0]
    assert first_rack["rack"] == "rack1"
    assert first_rack["cells"] == 3840
    assert first_rack["volume_average_temperature_K"] == 296.01
    assert abs(
        first_rack["volume_average_temperature_C"] - 22.86
    ) < 1e-9

    assert (
        report["summary"]["rack_volume_average_temperature_C"]["mean"]
        > 22.8
    )

    assert (run / "engineering_results.json").is_file()
    assert (run / "rack_metrics.csv").is_file()
    assert (run / "thermal_boundary.csv").is_file()

    with (run / "rack_metrics.csv").open(newline="") as handle:
        rack_rows = list(csv.DictReader(handle))

    with (run / "thermal_boundary.csv").open(newline="") as handle:
        thermal_rows = list(csv.DictReader(handle))

    assert len(rack_rows) == 6
    assert len(thermal_rows) == 7
    assert rack_rows[0]["rack"] == "rack1"
    assert thermal_rows[0]["patch"] == "supplyThermalFlux"


def test_engineering_results_requires_all_rack_files(tmp_path):
    run = tmp_path / "incomplete_run"
    run.mkdir()

    (run / "run.json").write_text(json.dumps({
        "run_id": "incomplete_run",
        "state": "completed",
    }))

    from pex.adapters.openfoam.engineering_results import (
        EngineeringResultsError,
    )
    import pytest

    with pytest.raises(EngineeringResultsError):
        inspect_engineering_results(run)




def test_compare_engineering_study_and_update_state(tmp_path):
    study_dir = tmp_path / "study"
    study_dir.mkdir()

    variants = []

    for variant_id, velocity, temperature in (
        ("baseline", 0.5, 22.89),
        ("low_velocity", 0.4, 22.90),
        ("high_velocity", 0.6, 22.88),
    ):
        run_dir = study_dir / variant_id
        run_dir.mkdir()

        run_metadata = {
            "run_id": variant_id,
            "study_id": "test_velocity_study",
            "variant_id": variant_id,
            "study_value": velocity,
            "state": "completed",
        }

        (run_dir / "run.json").write_text(json.dumps(run_metadata))

        solver_results = {
            "validated_completion": True,
            "target_end_time": 8.2,
            "latest_written_time": 8.2,
            "logged_time_steps": 5,
            "continuity": {
                "maximum_absolute_global_error": 1e-9,
            },
            "courant": {
                "maximum_observed": 0.25,
            },
            "execution": {
                "execution_time_seconds": 10.0,
            },
        }

        (run_dir / "results.json").write_text(
            json.dumps(solver_results)
        )

        rack_metrics = []
        for number in range(1, 7):
            rack_metrics.append({
                "rack": f"rack{number}",
                "volume_average_temperature_C": temperature,
            })

        thermal_metrics = []
        for name, advective, phi in (
            ("supplyThermalFlux", 100.0, -2.0),
            ("returnAThermalFlux", -50.0, 1.0),
            ("returnBThermalFlux", -49.0, 1.0),
        ):
            thermal_metrics.append({
                "patch": name,
                "sum_energy_advective_flux": advective,
                "sum_phi": phi,
            })

        engineering_results = {
            "summary": {
                "rack_volume_average_temperature_C": {
                    "mean": temperature,
                    "minimum": temperature - 0.02,
                    "maximum": temperature + 0.02,
                    "range": 0.04,
                },
            },
            "rack_metrics": rack_metrics,
            "thermal_boundary_metrics": thermal_metrics,
        }

        (run_dir / "engineering_results.json").write_text(
            json.dumps(engineering_results)
        )

        variants.append({
            "variant_id": variant_id,
            "run_dir": str(run_dir),
        })

    study_path = study_dir / "study.json"
    study_path.write_text(json.dumps({
        "study_id": "test_velocity_study",
        "parameter": "supply_velocity_m_s",
        "source_run": "source",
        "target_end_time": 8.2,
        "state": "prepared",
        "variants": variants,
    }))

    from pex.adapters.openfoam.engineering_results import (
        compare_engineering_study,
    )

    result = compare_engineering_study(study_path)
    report = result["report"]

    assert report["state"] == "completed"
    assert report["completed_variants"] == 3

    high = next(
        item for item in report["runs"]
        if item["variant_id"] == "high_velocity"
    )
    assert abs(
        high["mean_rack_temperature_delta_from_baseline_C"] + 0.01
    ) < 1e-10

    updated = json.loads(study_path.read_text())
    assert updated["state"] == "completed"
    assert updated["completed_variants"] == 3

    assert (study_dir / "engineering_comparison.json").is_file()
    assert (study_dir / "engineering_comparison.csv").is_file()


def test_engineering_results_extracts_native_rack_phi_balance(tmp_path):
    run = tmp_path / "rack_phi_run"
    (run / "postProcessing").mkdir(parents=True)

    (run / "run.json").write_text(json.dumps({
        "run_id": "rack_phi_run",
        "state": "completed",
    }))

    for rack_number in range(1, 7):
        output = (
            run / "postProcessing"
            / f"rack{rack_number}Metrics" / "8.22"
        )
        output.mkdir(parents=True)
        (output / "volFieldValue.dat").write_text(
            "# Cells : 3840\n"
            "# Volume : 1.92\n"
            "8.22 (0 0 0) 296 -12.9 -0.008\n"
        )

    patches = [
        "supplyThermalFlux",
        "returnAThermalFlux",
        "returnBThermalFlux",
        "floorThermalFlux",
        "ceilingThermalFlux",
        "xWallsThermalFlux",
        "zWallsThermalFlux",
    ]

    for name in patches:
        output = run / "postProcessing" / name / "8.22"
        output.mkdir(parents=True)
        (output / "surfaceFieldValue.dat").write_text(
            "# Time Faces Area sum(energyAdvectiveFlux) "
            "sum(heatFlux) sum(phi)\n"
            "8.22 100 2.0 10.0 0.1 -0.5\n"
        )

    face_values = {
        "xMin": 0.20,
        "xMax": -0.10,
        "yMin": 0.05,
        "yMax": -0.02,
        "zMin": 0.03,
        "zMax": 0.00,
    }

    for rack_number in range(1, 7):
        for face, value in face_values.items():
            name = f"rack{rack_number}_{face}Flux"
            output = run / "postProcessing" / name / "8.22"
            output.mkdir(parents=True)
            (output / "surfaceFieldValue.dat").write_text(
                "# Time Faces Area orientedSum(phi)\n"
                f"8.22 80 1.0 {value}\n"
            )

        name = f"rack{rack_number}BoundaryFlux"
        output = run / "postProcessing" / name / "8.22"
        output.mkdir(parents=True)
        (output / "surfaceFieldValue.dat").write_text(
            "# Time Faces Area orientedSum(phi)\n"
            "8.22 1888 10.24 0.16\n"
        )

    result = inspect_engineering_results(run)
    report = result["report"]
    balance = report["rack_mass_balance"]

    assert balance["source_field"] == "phi"
    assert balance["units"] == "kg/s"
    assert len(balance["racks"]) == 6

    rack1 = balance["racks"][0]

    assert rack1["net_outward_mass_flow_kg_s"] == pytest.approx(0.16)
    assert rack1["gross_outward_mass_flow_kg_s"] == pytest.approx(0.28)
    assert rack1["gross_inward_mass_flow_kg_s"] == pytest.approx(0.12)
    assert rack1["normalized_imbalance_percent"] == pytest.approx(40.0)
    assert rack1["aggregate_consistent"] is True
    assert rack1["directional_minus_aggregate_kg_s"] == pytest.approx(0.0)

    assert Path(result["rack_mass_balance_csv"]).is_file()

    with Path(result["rack_mass_balance_csv"]).open(newline="") as handle:
        rows = list(csv.DictReader(handle))

    assert len(rows) == 6
    assert rows[0]["rack"] == "rack1"
    assert float(rows[0]["xMin_mass_flow_kg_s"]) == pytest.approx(0.20)
