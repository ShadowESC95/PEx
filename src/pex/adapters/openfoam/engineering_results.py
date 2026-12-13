"""Engineering measurement extraction from OpenFOAM function-object output."""

from __future__ import annotations

import csv
import json
import math
import re

from pathlib import Path


class EngineeringResultsError(Exception):
    """Invalid or incomplete engineering measurement output."""


NUMBER = r"[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?"

RACK_ROW = re.compile(
    # Some OpenFOAM versions/functions files write additional scalar fields
    # (for example mag(U)) after p_rgh. Capture the canonical U/T/p/p_rgh
    # columns and tolerate, but do not reinterpret, any trailing columns.
    rf"^\s*({NUMBER})\s+(\([^)]*\))\s+"
    rf"({NUMBER})\s+({NUMBER})\s+({NUMBER})(?:\s+{NUMBER})*\s*$"
)

RACKS = [f"rack{i}Metrics" for i in range(1, 7)]

PATCHES = [
    "supplyThermalFlux",
    "returnAThermalFlux",
    "returnBThermalFlux",
    "floorThermalFlux",
    "ceilingThermalFlux",
    "xWallsThermalFlux",
    "zWallsThermalFlux",
]


def _latest_data_file(run_dir: Path, function_name: str, filename: str):
    """Find the latest numeric-time output file for a function object."""

    parent = run_dir / "postProcessing" / function_name

    if not parent.is_dir():
        raise EngineeringResultsError(
            f"Missing function-object output directory: {parent}"
        )

    candidates = []

    for time_dir in parent.iterdir():
        if not time_dir.is_dir():
            continue

        try:
            time_value = float(time_dir.name)
        except ValueError:
            continue

        if math.isfinite(time_value):
            output = time_dir / filename
            if output.is_file():
                candidates.append((time_value, output))

    if not candidates:
        raise EngineeringResultsError(
            f"No {filename} output found for {function_name}."
        )

    return max(candidates, key=lambda item: item[0])


def _parse_rack_file(path: Path) -> dict:
    """Parse the latest volFieldValue output for one rack."""

    text = path.read_text(encoding="utf-8", errors="replace")

    cells_match = re.search(r"(?m)^#\s*Cells\s*:\s*(\d+)", text)
    volume_match = re.search(
        rf"(?m)^#\s*Volume\s*:\s*({NUMBER})", text
    )

    if not cells_match or not volume_match:
        raise EngineeringResultsError(
            f"Missing cell count or volume in {path}"
        )

    records = []

    for line in text.splitlines():
        match = RACK_ROW.match(line)

        if not match:
            continue

        time_value = float(match.group(1))
        vector_values = [
            float(value)
            for value in re.findall(NUMBER, match.group(2))
        ]

        if len(vector_values) != 3:
            continue

        ux, uy, uz = vector_values
        temperature = float(match.group(3))
        pressure = float(match.group(4))
        pressure_rgh = float(match.group(5))

        records.append({
            "time": time_value,
            "velocity_x": ux,
            "velocity_y": uy,
            "velocity_z": uz,
            "velocity_magnitude": math.sqrt(
                ux * ux + uy * uy + uz * uz
            ),
            "volume_average_temperature_K": temperature,
            "volume_average_temperature_C": temperature - 273.15,
            "volume_average_p": pressure,
            "volume_average_p_rgh": pressure_rgh,
        })

    if not records:
        raise EngineeringResultsError(
            f"No valid volFieldValue data rows in {path}"
        )

    return {
        "cells": int(cells_match.group(1)),
        "volume_m3_as_reported": float(volume_match.group(1)),
        "records": records,
        "latest": records[-1],
        "source_file": str(path),
    }


def _parse_surface_file(path: Path) -> dict:
    """Parse the latest surfaceFieldValue output."""

    text = path.read_text(encoding="utf-8", errors="replace")
    records = []

    for line in text.splitlines():
        parts = line.split()

        # Columns: time, faces, area, energyAdvectiveFlux, heatFlux, phi.
        if len(parts) != 6:
            continue

        try:
            time_value = float(parts[0])
            faces_value = int(parts[1])
            area_value = float(parts[2])
            energy_value = float(parts[3])
            heat_value = float(parts[4])
            phi_value = float(parts[5])
        except ValueError:
            continue

        if not all(math.isfinite(value) for value in (
            time_value, area_value, energy_value, heat_value, phi_value
        )):
            continue

        records.append({
            "time": time_value,
            "faces": faces_value,
            "area_m2_as_reported": area_value,
            "sum_energy_advective_flux": energy_value,
            "sum_heat_flux": heat_value,
            "sum_phi": phi_value,
        })

    if not records:
        raise EngineeringResultsError(
            f"No valid surfaceFieldValue data rows in {path}"
        )

    return {
        "records": records,
        "latest": records[-1],
        "source_file": str(path),
    }


RACK_PHI_FACES = ("xMin", "xMax", "yMin", "yMax", "zMin", "zMax")


def _parse_phi_surface_file(path: Path) -> dict:
    """Parse a surfaceFieldValue file containing orientedSum(phi)."""

    text = path.read_text(encoding="utf-8", errors="replace")
    records = []

    for line in text.splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue

        parts = line.split()
        if len(parts) != 4:
            continue

        try:
            time_value = float(parts[0])
            faces_value = int(parts[1])
            area_value = float(parts[2])
            phi_value = float(parts[3])
        except ValueError:
            continue

        if not all(math.isfinite(value) for value in (
            time_value, area_value, phi_value
        )):
            continue

        records.append({
            "time": time_value,
            "faces": faces_value,
            "area_m2_as_reported": area_value,
            "mass_flow_kg_s": phi_value,
        })

    if not records:
        raise EngineeringResultsError(
            f"No valid orientedSum(phi) rows in {path}"
        )

    return {
        "records": records,
        "latest": records[-1],
        "source_file": str(path),
    }


def _extract_rack_mass_balance(run_dir: Path) -> dict | None:
    """Extract outward-oriented native phi measurements for six racks.

    All 36 directional measurements and six aggregate control-volume
    measurements are required when this feature is present. Older runs
    without any of these outputs remain supported.
    """

    function_names = [
        f"rack{rack}_{face}Flux"
        for rack in range(1, 7)
        for face in RACK_PHI_FACES
    ] + [
        f"rack{rack}BoundaryFlux"
        for rack in range(1, 7)
    ]

    present = {
        name: (run_dir / "postProcessing" / name).is_dir()
        for name in function_names
    }

    if not any(present.values()):
        return None

    missing = [name for name, exists in present.items() if not exists]
    if missing:
        raise EngineeringResultsError(
            "Incomplete rack phi measurement set; missing output "
            "directories: " + ", ".join(missing)
        )

    rack_records = []

    for rack_number in range(1, 7):
        face_measurements = {}
        face_fluxes = {}
        times = []

        for face in RACK_PHI_FACES:
            function_name = f"rack{rack_number}_{face}Flux"
            _, output = _latest_data_file(
                run_dir, function_name, "surfaceFieldValue.dat"
            )
            parsed = _parse_phi_surface_file(output)
            latest = parsed["latest"]

            times.append(latest["time"])
            face_fluxes[face] = latest["mass_flow_kg_s"]
            face_measurements[face] = {
                "faces": latest["faces"],
                "area_m2_as_reported": latest["area_m2_as_reported"],
                "outward_oriented_mass_flow_kg_s": (
                    latest["mass_flow_kg_s"]
                ),
                "source_file": parsed["source_file"],
            }

        aggregate_name = f"rack{rack_number}BoundaryFlux"
        _, aggregate_output = _latest_data_file(
            run_dir, aggregate_name, "surfaceFieldValue.dat"
        )
        aggregate_parsed = _parse_phi_surface_file(aggregate_output)
        aggregate_latest = aggregate_parsed["latest"]
        times.append(aggregate_latest["time"])

        if max(times) - min(times) > 1e-8:
            raise EngineeringResultsError(
                f"Rack{rack_number} phi measurements have inconsistent "
                f"times: {times}"
            )

        net = sum(face_fluxes.values())
        gross_outward = sum(
            value for value in face_fluxes.values() if value > 0
        )
        gross_inward = -sum(
            value for value in face_fluxes.values() if value < 0
        )
        gross_total = gross_outward + gross_inward

        normalized_imbalance = (
            100.0 * abs(net) / gross_total if gross_total > 0 else 0.0
        )

        aggregate = aggregate_latest["mass_flow_kg_s"]
        aggregate_difference = net - aggregate
        aggregate_consistent = math.isclose(
            net, aggregate, rel_tol=1e-8, abs_tol=1e-12
        )

        rack_records.append({
            "rack": f"rack{rack_number}",
            "time": times[0],
            "face_measurements": face_measurements,
            "face_fluxes_kg_s": face_fluxes,
            "net_outward_mass_flow_kg_s": net,
            "gross_outward_mass_flow_kg_s": gross_outward,
            "gross_inward_mass_flow_kg_s": gross_inward,
            "normalized_imbalance_percent": normalized_imbalance,
            "aggregate_face_zone_mass_flow_kg_s": aggregate,
            "directional_minus_aggregate_kg_s": aggregate_difference,
            "aggregate_consistent": aggregate_consistent,
            "aggregate_faces": aggregate_latest["faces"],
            "aggregate_area_m2_as_reported": (
                aggregate_latest["area_m2_as_reported"]
            ),
            "aggregate_source_file": aggregate_parsed["source_file"],
        })

    return {
        "source_field": "phi",
        "source_field_dimensions": "[1 0 -1 0 0 0 0]",
        "units": "kg/s",
        "orientation": "outward from each rack control volume",
        "method": "six directional faceZone orientedSum(phi) measurements",
        "normalization": (
            "100 * abs(net outward mass flow) / "
            "(gross outward mass flow + gross inward mass flow)"
        ),
        "racks": rack_records,
        "summary": {
            "rack_count": len(rack_records),
            "all_aggregate_checks_pass": all(
                item["aggregate_consistent"] for item in rack_records
            ),
            "maximum_normalized_imbalance_percent": max(
                item["normalized_imbalance_percent"]
                for item in rack_records
            ),
            "maximum_absolute_net_outward_mass_flow_kg_s": max(
                abs(item["net_outward_mass_flow_kg_s"])
                for item in rack_records
            ),
        },
    }



def inspect_engineering_results(run_path: str | Path) -> dict:
    """Extract rack volume averages and signed patch measurements."""

    run_dir = Path(run_path).expanduser().resolve()

    manifest_path = run_dir / "run.json"
    if not manifest_path.is_file():
        raise EngineeringResultsError(
            f"Run metadata not found: {manifest_path}"
        )

    try:
        metadata = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise EngineeringResultsError(
            f"Cannot read run metadata: {exc}"
        ) from exc

    rack_metrics = []

    for name in RACKS:
        _, output = _latest_data_file(
            run_dir, name, "volFieldValue.dat"
        )
        parsed = _parse_rack_file(output)

        rack_id = name.removesuffix("Metrics")
        latest = parsed["latest"]

        rack_metrics.append({
            "rack": rack_id,
            "time": latest["time"],
            "cells": parsed["cells"],
            "volume_m3_as_reported": parsed["volume_m3_as_reported"],
            **{
                key: value
                for key, value in latest.items()
                if key != "time"
            },
            "source_file": parsed["source_file"],
        })

    thermal_metrics = []
    missing_thermal_outputs = []

    for name in PATCHES:
        try:
            _, output = _latest_data_file(
                run_dir, name, "surfaceFieldValue.dat"
            )
            parsed = _parse_surface_file(output)
        except EngineeringResultsError as exc:
            missing_thermal_outputs.append({"function": name, "reason": str(exc)})
            continue

        thermal_metrics.append({
            "patch": name,
            **parsed["latest"],
            "source_file": parsed["source_file"],
        })

    rack_mass_balance = _extract_rack_mass_balance(run_dir)

    temperatures = [
        item["volume_average_temperature_C"]
        for item in rack_metrics
    ]

    mean_temperature = sum(temperatures) / len(temperatures)

    patch_by_name = {
        item["patch"]: item for item in thermal_metrics
    }

    required_thermal_names = ("supplyThermalFlux", "returnAThermalFlux", "returnBThermalFlux")
    thermal_triplet_available = all(name in patch_by_name for name in required_thermal_names)
    supply = patch_by_name.get("supplyThermalFlux")
    return_a = patch_by_name.get("returnAThermalFlux")
    return_b = patch_by_name.get("returnBThermalFlux")

    report = {
        "schema_version": "1.0",
        "run_id": metadata.get("run_id"),
        "study_id": metadata.get("study_id"),
        "variant_id": metadata.get("variant_id"),
        "study_parameter": metadata.get("study_parameter"),
        "study_value": metadata.get("study_value"),
        "run_state": metadata.get("state"),
        "rack_metrics": rack_metrics,
        "thermal_boundary_metrics": thermal_metrics,
        "rack_mass_balance": rack_mass_balance,
        "summary": {
            "rack_count": len(rack_metrics),
            "rack_mass_balance_available": rack_mass_balance is not None,
            "maximum_rack_mass_balance_imbalance_percent": (
                rack_mass_balance["summary"]["maximum_normalized_imbalance_percent"]
                if rack_mass_balance is not None else None
            ),
            "rack_volume_average_temperature_C": {
                "mean": mean_temperature,
                "minimum": min(temperatures),
                "maximum": max(temperatures),
                "range": max(temperatures) - min(temperatures),
            },
            "signed_supply_plus_return_advective_flux": (
                supply["sum_energy_advective_flux"]
                + return_a["sum_energy_advective_flux"]
                + return_b["sum_energy_advective_flux"]
                if thermal_triplet_available else None
            ),
            "signed_supply_plus_return_phi": (
                supply["sum_phi"]
                + return_a["sum_phi"]
                + return_b["sum_phi"]
                if thermal_triplet_available else None
            ),
            "thermal_boundary_triplet_available": thermal_triplet_available,
            "missing_thermal_function_outputs": missing_thermal_outputs,
        },
        "interpretation_notes": [
            "Rack temperatures are volume averages over rack cell zones; "
            "they are not rack inlet or outlet temperatures.",
            "Rack velocity values are volume averages within rack cell zones; "
            "they are not rack through-flow measurements.",
            "Surface sums preserve OpenFOAM face-normal sign conventions.",
            "The signed supply and return sums are partial diagnostics, "
            "not a closed energy or mass balance.",
            "Flux units inherit the dimensions of the OpenFOAM fields. "
            "They are not assigned physical units by this parser.",
            "The rack temperature statistics summarize the latest written "
            "function-object record for each rack.",
        ],
    }

    if missing_thermal_outputs:
        report["interpretation_notes"].append(
            "One or more thermal boundary function-object outputs are not present. "
            "Patch heat/advective flux totals are reported only when their outputs exist; "
            "missing quantities are not inferred."
        )

    if rack_mass_balance is None:
        report["interpretation_notes"].append(
            "Native rack phi mass-balance measurements were not present "
            "in this run."
        )
    else:
        report["interpretation_notes"].extend([
            "Rack mass-balance values use native OpenFOAM phi face-zone "
            "orientedSum measurements.",
            "The six directional face-zone values are outward-oriented; "
            "positive values denote outward flow and negative values "
            "denote inward flow.",
            "Net rack boundary imbalance is not the same as gross "
            "through-flow or a steady-state rack airflow rating.",
            "Aggregate face-zone values are retained as an independent "
            "consistency check against the sum of the six directional "
            "measurements.",
            "The normalized imbalance is a boundary-flux diagnostic, "
            "not a universal solver convergence criterion."
        ])

    json_path = run_dir / "engineering_results.json"
    json_path.write_text(
        json.dumps(report, indent=2, allow_nan=False),
        encoding="utf-8",
    )

    rack_csv = run_dir / "rack_metrics.csv"
    rack_columns = [
        "rack",
        "time",
        "cells",
        "volume_m3_as_reported",
        "velocity_x",
        "velocity_y",
        "velocity_z",
        "velocity_magnitude",
        "volume_average_temperature_K",
        "volume_average_temperature_C",
        "volume_average_p",
        "volume_average_p_rgh",
    ]

    with rack_csv.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=rack_columns)
        writer.writeheader()
        writer.writerows([
            {key: item[key] for key in rack_columns}
            for item in rack_metrics
        ])

    thermal_csv = run_dir / "thermal_boundary.csv"
    thermal_columns = [
        "patch",
        "time",
        "faces",
        "area_m2_as_reported",
        "sum_energy_advective_flux",
        "sum_heat_flux",
        "sum_phi",
    ]

    with thermal_csv.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=thermal_columns)
        writer.writeheader()
        writer.writerows([
            {key: item[key] for key in thermal_columns}
            for item in thermal_metrics
        ])

    rack_mass_balance_csv_path = None

    if rack_mass_balance is not None:
        rack_mass_balance_csv_path = run_dir / "rack_mass_balance.csv"
        mass_balance_columns = [
            "rack",
            "time",
            "xMin_mass_flow_kg_s",
            "xMax_mass_flow_kg_s",
            "yMin_mass_flow_kg_s",
            "yMax_mass_flow_kg_s",
            "zMin_mass_flow_kg_s",
            "zMax_mass_flow_kg_s",
            "net_outward_mass_flow_kg_s",
            "gross_outward_mass_flow_kg_s",
            "gross_inward_mass_flow_kg_s",
            "normalized_imbalance_percent",
            "aggregate_face_zone_mass_flow_kg_s",
            "directional_minus_aggregate_kg_s",
            "aggregate_consistent",
        ]

        with rack_mass_balance_csv_path.open(
            "w", newline="", encoding="utf-8"
        ) as handle:
            writer = csv.DictWriter(
                handle, fieldnames=mass_balance_columns
            )
            writer.writeheader()

            for item in rack_mass_balance["racks"]:
                row = {
                    key: item[key]
                    for key in mass_balance_columns
                    if key in item
                }
                for face in RACK_PHI_FACES:
                    row[f"{face}_mass_flow_kg_s"] = (
                        item["face_fluxes_kg_s"][face]
                    )
                writer.writerow(row)

    return {
        "report": report,
        "engineering_results_json": str(json_path),
        "rack_metrics_csv": str(rack_csv),
        "thermal_boundary_csv": str(thermal_csv),
        "rack_mass_balance_csv": (
            str(rack_mass_balance_csv_path)
            if rack_mass_balance_csv_path is not None else None
        ),
    }




def compare_engineering_study(study_path: str | Path) -> dict:
    """Aggregate solver and engineering results for every study variant."""

    import csv
    from datetime import datetime, timezone

    path = Path(study_path).expanduser().resolve()

    if not path.is_file():
        raise EngineeringResultsError(f"Study manifest not found: {path}")

    try:
        study = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise EngineeringResultsError(
            f"Cannot read study manifest: {exc}"
        ) from exc

    variants = study.get("variants")
    if not isinstance(variants, list) or not variants:
        raise EngineeringResultsError("Study has no variants.")

    expected_rack_names = [f"rack{i}" for i in range(1, 7)]
    records = []
    statuses = []
    
    for variant in variants:
        run_dir = Path(variant["run_dir"]).expanduser().resolve()
        run_manifest = run_dir / "run.json"
        solver_file = run_dir / "results.json"
        engineering_file = run_dir / "engineering_results.json"

        status = {
            "variant_id": variant.get("variant_id"),
            "run_dir": str(run_dir),
            "state": "incomplete",
            "solver_validated": False,
            "engineering_results_available": False,
            "rack_mass_balance_available": False,
        }

        if not run_manifest.is_file():
            status["state"] = "missing_run_manifest"
            statuses.append(status)
            continue

        try:
            run_metadata = json.loads(run_manifest.read_text())
        except (OSError, json.JSONDecodeError):
            status["state"] = "invalid_run_manifest"
            statuses.append(status)
            continue

        if not solver_file.is_file():
            status["state"] = "missing_solver_results"
            statuses.append(status)
            continue

        if not engineering_file.is_file():
            status["state"] = "missing_engineering_results"
            statuses.append(status)
            continue

        try:
            solver = json.loads(solver_file.read_text())
            engineering = json.loads(engineering_file.read_text())
        except (OSError, json.JSONDecodeError):
            status["state"] = "invalid_results_file"
            statuses.append(status)
            continue

        validated = (
            run_metadata.get("state") == "completed"
            and solver.get("validated_completion") is True
        )

        temperature = engineering.get("summary", {}).get(
            "rack_volume_average_temperature_C", {}
        )

        if not all(
            key in temperature
            for key in ("mean", "minimum", "maximum", "range")
        ):
            status["state"] = "missing_temperature_summary"
            statuses.append(status)
            continue

        rack_metrics = engineering.get("rack_metrics", [])
        thermal_metrics = engineering.get("thermal_boundary_metrics", [])

        rack_by_name = {
            item["rack"]: item
            for item in rack_metrics
        }

        if len(rack_by_name) != 6:
            status["state"] = "incomplete_rack_metrics"
            statuses.append(status)
            continue

        thermal_by_patch = {
            item["patch"]: item
            for item in thermal_metrics
        }

        required_patches = {
            "supplyThermalFlux",
            "returnAThermalFlux",
            "returnBThermalFlux",
        }

        if not required_patches.issubset(thermal_by_patch):
            status["state"] = "incomplete_thermal_metrics"
            statuses.append(status)
            continue

        continuity = solver.get("continuity") or {}
        courant = solver.get("courant") or {}
        execution = solver.get("execution") or {}

        supply_return_advective = sum(
            thermal_by_patch[name]["sum_energy_advective_flux"]
            for name in sorted(required_patches)
        )

        supply_return_phi = sum(
            thermal_by_patch[name]["sum_phi"]
            for name in sorted(required_patches)
        )

        mass_balance = engineering.get("rack_mass_balance")
        raw_balance_racks = (
            mass_balance.get("racks", [])
            if isinstance(mass_balance, dict)
            else []
        )
        if not isinstance(raw_balance_racks, list):
            raw_balance_racks = []

        balance_by_name = {
            row.get("rack"): row
            for row in raw_balance_racks
            if isinstance(row, dict) and isinstance(row.get("rack"), str)
        }

        rack_mass_balance_available = (
            len(raw_balance_racks) == 6
            and set(balance_by_name) == set(expected_rack_names)
        )
        rack_mass_balance_by_rack = {}
        normalized_imbalance_values = []
        net_outward_values = []
        aggregate_check_values = []

        if rack_mass_balance_available:
            try:
                for rack_name in expected_rack_names:
                    row = balance_by_name[rack_name]
                    normalized = float(row["normalized_imbalance_percent"])
                    net_outward = float(row["net_outward_mass_flow_kg_s"])
                    gross_outward = float(row["gross_outward_mass_flow_kg_s"])
                    gross_inward = float(row["gross_inward_mass_flow_kg_s"])
                    aggregate_flow = float(
                        row["aggregate_face_zone_mass_flow_kg_s"]
                    )
                    aggregate_consistent = row["aggregate_consistent"]

                    numeric_values = (
                        normalized,
                        net_outward,
                        gross_outward,
                        gross_inward,
                        aggregate_flow,
                    )
                    if not all(math.isfinite(value) for value in numeric_values):
                        raise ValueError("Non-finite rack mass-balance value")
                    if not isinstance(aggregate_consistent, bool):
                        raise ValueError("Invalid aggregate consistency flag")

                    rack_mass_balance_by_rack[rack_name] = {
                        "normalized_imbalance_percent": normalized,
                        "net_outward_mass_flow_kg_s": net_outward,
                        "gross_outward_mass_flow_kg_s": gross_outward,
                        "gross_inward_mass_flow_kg_s": gross_inward,
                        "aggregate_face_zone_mass_flow_kg_s": aggregate_flow,
                        "aggregate_consistent": aggregate_consistent,
                    }
                    normalized_imbalance_values.append(normalized)
                    net_outward_values.append(net_outward)
                    aggregate_check_values.append(aggregate_consistent)

            except (KeyError, TypeError, ValueError):
                rack_mass_balance_available = False
                rack_mass_balance_by_rack = {}
                normalized_imbalance_values = []
                net_outward_values = []
                aggregate_check_values = []

        if rack_mass_balance_available:
            rack_mean_normalized_imbalance = (
                sum(normalized_imbalance_values)
                / len(normalized_imbalance_values)
            )
            rack_maximum_normalized_imbalance = max(
                normalized_imbalance_values
            )
            rack_mean_net_outward_mass_flow = (
                sum(net_outward_values) / len(net_outward_values)
            )
            summary_claim = (
                mass_balance.get("summary", {}).get(
                    "all_aggregate_checks_pass"
                )
                if isinstance(mass_balance.get("summary"), dict)
                else None
            )
            rack_all_aggregate_checks_pass = (
                all(aggregate_check_values) and summary_claim is not False
            )
        else:
            rack_mean_normalized_imbalance = None
            rack_maximum_normalized_imbalance = None
            rack_mean_net_outward_mass_flow = None
            rack_all_aggregate_checks_pass = None

        rack_mass_balance_report = {
            "available": rack_mass_balance_available,
            "source_field": (
                mass_balance.get("source_field")
                if isinstance(mass_balance, dict) else None
            ),
            "units": (
                mass_balance.get("units")
                if isinstance(mass_balance, dict) else None
            ),
            "mean_normalized_imbalance_percent": (
                rack_mean_normalized_imbalance
            ),
            "maximum_normalized_imbalance_percent": (
                rack_maximum_normalized_imbalance
            ),
            "mean_net_outward_mass_flow_kg_s": (
                rack_mean_net_outward_mass_flow
            ),
            "all_aggregate_checks_pass": rack_all_aggregate_checks_pass,
            "racks": rack_mass_balance_by_rack,
        }

        record = {
            "variant_id": variant.get("variant_id"),
            "run_id": run_metadata.get("run_id"),
            "run_dir": str(run_dir),
            "supply_velocity_m_s": run_metadata.get("study_value"),
            "run_state": run_metadata.get("state"),
            "solver_validated": validated,
            "target_end_time": solver.get("target_end_time"),
            "latest_written_time": solver.get("latest_written_time"),
            "logged_time_steps": solver.get("logged_time_steps"),
            "execution_time_seconds": execution.get(
                "execution_time_seconds"
            ),
            "maximum_courant": courant.get("maximum_observed"),
            "maximum_absolute_global_continuity_error": continuity.get(
                "maximum_absolute_global_error"
            ),
            "rack_temperature_mean_C": temperature["mean"],
            "rack_temperature_minimum_C": temperature["minimum"],
            "rack_temperature_maximum_C": temperature["maximum"],
            "rack_temperature_range_C": temperature["range"],
            "signed_supply_return_advective_flux_sum": supply_return_advective,
            "signed_supply_return_phi_sum": supply_return_phi,
            "rack_mass_balance": rack_mass_balance_report,
            "rack_mass_balance_available": rack_mass_balance_available,
            "rack_mean_normalized_imbalance_percent": (
                rack_mean_normalized_imbalance
            ),
            "rack_maximum_normalized_imbalance_percent": (
                rack_maximum_normalized_imbalance
            ),
            "rack_mean_net_outward_mass_flow_kg_s": (
                rack_mean_net_outward_mass_flow
            ),
            "rack_all_aggregate_checks_pass": (
                rack_all_aggregate_checks_pass
            ),
            **{
                f"{rack_name}_normalized_imbalance_percent":
                    rack_mass_balance_by_rack.get(rack_name, {}).get(
                        "normalized_imbalance_percent"
                    )
                for rack_name in expected_rack_names
            },
            **{
                f"{rack_name}_net_outward_mass_flow_kg_s":
                    rack_mass_balance_by_rack.get(rack_name, {}).get(
                        "net_outward_mass_flow_kg_s"
                    )
                for rack_name in expected_rack_names
            },
            "racks": rack_by_name,
            "thermal_patches": thermal_by_patch,
            "engineering_results_file": str(engineering_file),
        }

        records.append(record)

        status.update({
            "state": "completed" if validated else "solver_not_validated",
            "solver_validated": validated,
            "engineering_results_available": True,
            "rack_mass_balance_available": rack_mass_balance_available,
        })
        statuses.append(status)

    baseline = next(
        (
            item for item in records
            if item["variant_id"] == "baseline"
        ),
        None,
    )

    if baseline:
        baseline_temperature = baseline["rack_temperature_mean_C"]
        for item in records:
            item["mean_rack_temperature_delta_from_baseline_C"] = (
                item["rack_temperature_mean_C"] - baseline_temperature
            )

            item["rack_temperature_delta_C"] = {
                rack: (
                    item["racks"][rack]["volume_average_temperature_C"]
                    - baseline["racks"][rack]["volume_average_temperature_C"]
                )
                for rack in sorted(item["racks"])
            }
    else:
        for item in records:
            item["mean_rack_temperature_delta_from_baseline_C"] = None
            item["rack_temperature_delta_C"] = {}

    expected_count = len(variants)
    complete_count = sum(
        1 for item in statuses
        if item["state"] == "completed"
    )

    if complete_count == expected_count:
        study_state = "completed"
    elif complete_count:
        study_state = "partially_completed"
    else:
        study_state = "failed"

    report = {
        "schema_version": "1.0",
        "study_id": study.get("study_id"),
        "parameter": study.get("parameter"),
        "source_run": study.get("source_run"),
        "target_end_time": study.get("target_end_time"),
        "generated_utc": datetime.now(timezone.utc).isoformat(),
        "state": study_state,
        "expected_variants": expected_count,
        "completed_variants": complete_count,
        "baseline_variant": baseline["variant_id"] if baseline else None,
        "variant_status": statuses,
        "runs": records,
        "interpretation_notes": [
            "The rack temperatures are volume averages, not inlet or outlet temperatures.",
            "Rack velocity magnitudes are volume averages in porous rack zones, not through-flow rates.",
            "Signed supply and return flux sums are partial diagnostics, not a closed energy balance.",
            "The short continuation is an orchestration and measurement pilot, not a steady-state sensitivity study.",
            "Solver completion validation does not establish physical validation.",
            "Normalized rack imbalance is a snapshot diagnostic based on net outward "
            "mass flow divided by total gross inward and outward flow; it is not a "
            "solver residual or proof of steady-state rack balance.",
        ],
    }

    json_output = path.parent / "engineering_comparison.json"
    csv_output = path.parent / "engineering_comparison.csv"

    json_output.write_text(
        json.dumps(report, indent=2, allow_nan=False),
        encoding="utf-8",
    )

    columns = [
        "variant_id",
        "supply_velocity_m_s",
        "solver_validated",
        "latest_written_time",
        "rack_temperature_mean_C",
        "mean_rack_temperature_delta_from_baseline_C",
        "rack_temperature_minimum_C",
        "rack_temperature_maximum_C",
        "rack_temperature_range_C",
        "maximum_courant",
        "maximum_absolute_global_continuity_error",
        "execution_time_seconds",
        "signed_supply_return_advective_flux_sum",
        "signed_supply_return_phi_sum",
        "rack_mass_balance_available",
        "rack_mean_normalized_imbalance_percent",
        "rack_maximum_normalized_imbalance_percent",
        "rack_mean_net_outward_mass_flow_kg_s",
        "rack_all_aggregate_checks_pass",
        *[
            column
            for rack_name in expected_rack_names
            for column in (
                f"{rack_name}_normalized_imbalance_percent",
                f"{rack_name}_net_outward_mass_flow_kg_s",
            )
        ],
    ]

    with csv_output.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns)
        writer.writeheader()
        for item in records:
            writer.writerow({
                key: item.get(key)
                for key in columns
            })

    study["state"] = study_state
    study["completed_variants"] = complete_count
    study["expected_variants"] = expected_count
    study["last_report_utc"] = report["generated_utc"]
    study["engineering_comparison_json"] = str(json_output)
    study["engineering_comparison_csv"] = str(csv_output)

    status_by_id = {
        item["variant_id"]: item
        for item in statuses
    }

    for variant in study["variants"]:
        status = status_by_id.get(variant.get("variant_id"), {})
        variant["execution_state"] = status.get("state", "unknown")
        variant["solver_validated"] = status.get("solver_validated", False)
        variant["engineering_results_available"] = status.get(
            "engineering_results_available", False
        )

    path.write_text(
        json.dumps(study, indent=2),
        encoding="utf-8",
    )

    return {
        "report": report,
        "json": str(json_output),
        "csv": str(csv_output),
        "study_manifest": str(path),
    }
