"""PEx managed OpenFOAM restart and execution."""

from __future__ import annotations

import json
import math
import os
import platform
import re
import shutil
import subprocess
import time

from datetime import datetime, timezone
from pathlib import Path

from .adapter import (
    inspect_case, OpenFOAMError, find_openfoam_executable, openfoam_command,
)


GIB = 1024 ** 3


def directory_bytes(path: Path) -> int:
    total = 0

    for item in path.rglob("*"):
        if item.is_file():
            total += item.stat().st_size

    return total


def update_end_time(control_dict: Path, end_time: float) -> None:
    """Change one active endTime entry in a copied controlDict."""

    text = control_dict.read_text(encoding="utf-8")

    pattern = re.compile(
        r"(?m)^([ \t]*endTime[ \t]+)([^;\r\n]+)(;[^\r\n]*)$"
    )

    matches = list(pattern.finditer(text))

    if len(matches) != 1:
        raise OpenFOAMError(
            "Expected exactly one active endTime entry in controlDict."
        )

    replacement = (
        matches[0].group(1)
        + format(end_time, ".12g")
        + matches[0].group(3)
    )

    text = pattern.sub(replacement, text, count=1)

    control_dict.write_text(text, encoding="utf-8")


def prepare_restart(
    source_case: str | Path,
    runs_root: str | Path,
    end_time: float,
    reserve_gib: float = 4.0,
) -> dict:
    """Create a selective, isolated restart case.

    Copies only system/, constant/ and the latest time directory.
    The registered source case is never modified.
    """

    source = Path(source_case).expanduser().resolve()
    root = Path(runs_root).expanduser().resolve()

    if not math.isfinite(end_time):
        raise OpenFOAMError("endTime must be a finite number.")

    data = inspect_case(source)

    if data["start_from"] != "latestTime":
        raise OpenFOAMError(
            "Selective restart currently requires startFrom latestTime."
        )

    if not data["mesh_complete"]:
        raise OpenFOAMError("Source mesh is incomplete.")

    latest_time = data["selected_initial_time"]

    try:
        initial_value = float(latest_time)
    except ValueError as exc:
        raise OpenFOAMError(
            f"Invalid latest time directory: {latest_time}"
        ) from exc

    if end_time <= initial_value:
        raise OpenFOAMError(
            f"New endTime must be greater than {initial_value}."
        )

    required = [
        source / "system",
        source / "constant",
        source / latest_time,
    ]

    for item in required:
        if not item.is_dir():
            raise OpenFOAMError(f"Required source directory missing: {item}")

    copied_bytes = sum(directory_bytes(item) for item in required)

    root.mkdir(parents=True, exist_ok=True)

    free_bytes = shutil.disk_usage(root).free
    reserve_bytes = int(reserve_gib * GIB)
    estimated_bytes = int(copied_bytes * 1.25)

    if free_bytes < estimated_bytes + reserve_bytes:
        raise OpenFOAMError(
            "Insufficient free disk space. "
            f"Need approximately {estimated_bytes / GIB:.2f} GiB "
            f"plus {reserve_gib:.1f} GiB reserved; "
            f"available {free_bytes / GIB:.2f} GiB."
        )

    run_id = (
        source.name
        + "_restart_"
        + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S_%fZ")
    )

    run_dir = root / run_id

    if run_dir.exists():
        raise OpenFOAMError(f"Run directory already exists: {run_dir}")

    try:
        run_dir.mkdir(parents=True)

        for name in ("system", "constant", latest_time):
            shutil.copytree(
                source / name,
                run_dir / name,
                symlinks=False,
            )

        update_end_time(
            run_dir / "system" / "controlDict",
            end_time,
        )

        metadata = {
            "schema_version": "1.0",
            "run_id": run_id,
            "platform": "PEx",
            "created_utc": datetime.now(timezone.utc).isoformat(),
            "host_os": platform.system(),
            "host_architecture": platform.machine(),
            "source_case": str(source),
            "source_latest_time": latest_time,
            "source_end_time": data["end_time"],
            "target_end_time": end_time,
            "application": data["application"],
            "solver_module": data["solver_module"],
            "execution_mode": "serial",
            "copied_components": [
                "system",
                "constant",
                latest_time,
            ],
            "initial_copy_bytes": copied_bytes,
            "state": "prepared",
        }

        (run_dir / "run.json").write_text(
            json.dumps(metadata, indent=2),
            encoding="utf-8",
        )

    except Exception:
        shutil.rmtree(run_dir, ignore_errors=True)
        raise

    return {
        "run_id": run_id,
        "run_dir": str(run_dir),
        "source_case": str(source),
        "source_latest_time": latest_time,
        "target_end_time": end_time,
        "initial_copy_bytes": copied_bytes,
        "available_disk_bytes": free_bytes,
    }


def execute_run(
    run_path: str | Path,
    timeout: int = 900,
    poll_interval: float = 1.0,
    cancel_grace_seconds: float = 30.0,
) -> dict:
    """Execute a prepared OpenFOAM run with live state, timeout and cancel support.

    Foundation 14 uses ``foamRun -solver <module>`` for module-based cases.
    The run is launched in its own process group so PEx can send a graceful
    interrupt to the solver and any child processes without touching the
    registered source case.
    """
    import signal

    run_dir = Path(run_path).expanduser().resolve()
    manifest = run_dir / "run.json"
    if not manifest.is_file():
        raise OpenFOAMError("PEx run.json not found.")
    try:
        metadata = json.loads(manifest.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise OpenFOAMError(f"Cannot read PEx run manifest: {exc}") from exc
    if metadata.get("state") != "prepared":
        raise OpenFOAMError(
            f"Run is not prepared; current state: {metadata.get('state')}"
        )

    application = str(metadata.get("application") or "")
    solver_module = metadata.get("solver_module")
    executable = find_openfoam_executable(application)
    if not executable:
        raise OpenFOAMError(
            f"OpenFOAM executable unavailable: {application}. "
            "Load the OpenFOAM environment or configure the solver profile."
        )

    arguments: list[str] = []
    if application == "foamRun" and solver_module:
        arguments.extend(["-solver", str(solver_module)])
    arguments.extend(["-case", str(run_dir)])
    command = openfoam_command(executable, arguments)

    log_dir = run_dir / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    log_file = log_dir / "foamRun.log"
    status_file = run_dir / "status.json"
    metadata.update({
        "state": "running",
        "started_utc": datetime.now(timezone.utc).isoformat(),
        "command": command,
        "solver_executable": executable,
        "pid": None,
        "timed_out": False,
        "cancelled": False,
    })
    manifest.write_text(json.dumps(metadata, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    process = None
    timed_out = False
    cancelled = False
    started = time.monotonic()
    try:
        with log_file.open("w", encoding="utf-8", errors="replace") as log:
            process = subprocess.Popen(
                command,
                cwd=run_dir,
                env=os.environ.copy(),
                stdout=log,
                stderr=subprocess.STDOUT,
                start_new_session=(os.name == "posix"),
            )
            metadata["pid"] = process.pid
            manifest.write_text(json.dumps(metadata, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            cancel_request = run_dir / ".cancel-requested"
            while process.poll() is None:
                if cancel_request.is_file():
                    cancelled = True
                    break
                elapsed = time.monotonic() - started
                latest_time = None
                try:
                    with log_file.open("rb") as reader:
                        reader.seek(max(0, log_file.stat().st_size - 250_000))
                        tail = reader.read().decode("utf-8", errors="replace")
                    matches = re.findall(r"(?m)^\s*Time\s*=\s*([-+0-9.eE]+)", tail)
                    if matches:
                        latest_time = float(matches[-1])
                except OSError:
                    pass
                target = metadata.get("target_end_time")
                progress = None
                if latest_time is not None and target not in (None, 0):
                    progress = max(0.0, min(100.0, 100.0 * latest_time / float(target)))
                status_file.write_text(json.dumps({
                    "run_id": metadata.get("run_id"),
                    "state": "running",
                    "pid": process.pid,
                    "elapsed_seconds": elapsed,
                    "latest_logged_time": latest_time,
                    "target_end_time": target,
                    "progress_percent": progress,
                    "updated_utc": datetime.now(timezone.utc).isoformat(),
                }, indent=2) + "\n", encoding="utf-8")
                if timeout and elapsed >= timeout:
                    timed_out = True
                    break
                time.sleep(max(0.1, poll_interval))
            if cancel_request.is_file():
                cancelled = True
            if process.poll() is None:
                try:
                    if os.name == "posix":
                        os.killpg(process.pid, signal.SIGINT)
                    else:
                        process.send_signal(signal.CTRL_BREAK_EVENT)
                except (ProcessLookupError, OSError):
                    pass
                try:
                    process.wait(timeout=cancel_grace_seconds)
                except subprocess.TimeoutExpired:
                    try:
                        if os.name == "posix":
                            os.killpg(process.pid, signal.SIGTERM)
                        else:
                            process.terminate()
                    except (ProcessLookupError, OSError):
                        pass
                    try:
                        process.wait(timeout=10)
                    except subprocess.TimeoutExpired:
                        try:
                            if os.name == "posix":
                                os.killpg(process.pid, signal.SIGKILL)
                            else:
                                process.kill()
                        except (ProcessLookupError, OSError):
                            pass
                        process.wait()
                if timed_out:
                    log.write("\nPEx: execution timeout reached; termination signal sent.\n")
                else:
                    cancelled = True
                    log.write("\nPEx: cancellation requested; termination signal sent.\n")
        returncode = process.returncode if process is not None else -1
    except KeyboardInterrupt:
        cancelled = True
        if process is not None and process.poll() is None:
            try:
                if os.name == "posix":
                    os.killpg(process.pid, signal.SIGINT)
                else:
                    process.terminate()
                process.wait(timeout=cancel_grace_seconds)
            except (ProcessLookupError, OSError, subprocess.TimeoutExpired):
                try:
                    process.kill()
                    process.wait(timeout=10)
                except (OSError, subprocess.TimeoutExpired):
                    pass
        returncode = process.returncode if process is not None else -1
        with log_file.open("a", encoding="utf-8") as log:
            log.write("\nPEx: keyboard interruption received.\n")
    except OSError as exc:
        metadata.update({
            "state": "failed",
            "returncode": -1,
            "execution_error": str(exc),
            "completed_utc": datetime.now(timezone.utc).isoformat(),
        })
        manifest.write_text(json.dumps(metadata, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        raise OpenFOAMError(f"Could not start OpenFOAM: {exc}") from exc

    if timed_out:
        state = "timed_out"
    elif cancelled:
        state = "cancelled"
    elif returncode == 0:
        state = "completed"
    else:
        state = "failed"
    metadata.update({
        "returncode": returncode,
        "timed_out": timed_out,
        "cancelled": cancelled,
        "completed_utc": datetime.now(timezone.utc).isoformat(),
        "state": state,
    })
    manifest.write_text(json.dumps(metadata, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    time_directories = []
    for item in run_dir.iterdir():
        if item.is_dir():
            try:
                time_directories.append((float(item.name), item.name))
            except ValueError:
                pass
    time_directories.sort()
    status_file.write_text(json.dumps({
        "run_id": metadata.get("run_id"),
        "state": state,
        "returncode": returncode,
        "timed_out": timed_out,
        "cancelled": cancelled,
        "completed_utc": metadata["completed_utc"],
        "latest_written_time": time_directories[-1][0] if time_directories else None,
    }, indent=2) + "\n", encoding="utf-8")
    return {
        "run_dir": str(run_dir),
        "returncode": returncode,
        "timed_out": timed_out,
        "cancelled": cancelled,
        "state": state,
        "log": str(log_file),
        "time_directories": [name for _, name in time_directories],
        "command": command,
        "pid": metadata.get("pid"),
    }


def inspect_results(run_path: str | Path) -> dict:
    """Extract solver metrics and verify completion of a managed run."""

    import csv
    from collections import defaultdict

    run_dir = Path(run_path).expanduser().resolve()
    manifest = run_dir / "run.json"
    log_file = run_dir / "logs" / "foamRun.log"

    if not manifest.is_file():
        raise OpenFOAMError(f"PEx run.json not found: {manifest}")

    if not log_file.is_file():
        raise OpenFOAMError(f"OpenFOAM solver log not found: {log_file}")

    try:
        metadata = json.loads(manifest.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise OpenFOAMError(f"Cannot read run metadata: {exc}") from exc

    number = r"[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?"

    time_pattern = re.compile(rf"^\s*Time\s*=\s*({number})\s*s?\s*$")
    residual_pattern = re.compile(
        rf"Solving for\s+([^,]+),\s*"
        rf"Initial residual\s*=\s*({number}),\s*"
        rf"Final residual\s*=\s*({number}),\s*"
        rf"No Iterations\s+(\d+)"
    )
    continuity_pattern = re.compile(
        rf"time step continuity errors\s*:\s*"
        rf"sum local\s*=\s*({number}),\s*"
        rf"global\s*=\s*({number}),\s*"
        rf"cumulative\s*=\s*({number})"
    )
    courant_pattern = re.compile(
        rf"Courant Number mean:\s*({number})\s+max:\s*({number})"
    )
    execution_pattern = re.compile(
        rf"ExecutionTime\s*=\s*({number})\s*s\s+"
        rf"ClockTime\s*=\s*({number})\s*s"
    )

    residual_records = []
    continuity_records = []
    courant_records = []
    execution_records = []
    logged_times = []
    current_time = None
    log_text = log_file.read_text(encoding="utf-8", errors="replace")

    for line in log_text.splitlines():
        match = time_pattern.search(line)
        if match:
            current_time = float(match.group(1))
            logged_times.append(current_time)

        match = residual_pattern.search(line)
        if match:
            residual_records.append({
                "time": current_time,
                "field": match.group(1).strip(),
                "initial_residual": float(match.group(2)),
                "final_residual": float(match.group(3)),
                "iterations": int(match.group(4)),
            })

        match = continuity_pattern.search(line)
        if match:
            continuity_records.append({
                "time": current_time,
                "sum_local": float(match.group(1)),
                "global": float(match.group(2)),
                "cumulative": float(match.group(3)),
            })

        match = courant_pattern.search(line)
        if match:
            courant_records.append({
                "time": current_time,
                "mean": float(match.group(1)),
                "max": float(match.group(2)),
            })

        match = execution_pattern.search(line)
        if match:
            execution_records.append({
                "execution_time_seconds": float(match.group(1)),
                "clock_time_seconds": float(match.group(2)),
            })

    by_field = defaultdict(list)
    for record in residual_records:
        by_field[record["field"]].append(record)

    residual_summary = {}
    for field, records in sorted(by_field.items()):
        final_values = [record["final_residual"] for record in records]
        residual_summary[field] = {
            "samples": len(records),
            "first_initial_residual": records[0]["initial_residual"],
            "last_initial_residual": records[-1]["initial_residual"],
            "last_final_residual": records[-1]["final_residual"],
            "minimum_final_residual": min(final_values),
            "maximum_final_residual": max(final_values),
        }

    time_directories = []
    for item in run_dir.iterdir():
        if item.is_dir():
            try:
                value = float(item.name)
                if math.isfinite(value):
                    time_directories.append((value, item.name))
            except ValueError:
                continue

    time_directories.sort()
    latest_written_time = (
        time_directories[-1][0] if time_directories else None
    )

    target_end_time = metadata.get("target_end_time")
    reached_target = False

    if latest_written_time is not None and target_end_time is not None:
        target = float(target_end_time)
        tolerance = max(1e-9, abs(target) * 1e-9)
        reached_target = latest_written_time >= target - tolerance

    log_ended_normally = any(
        line.strip() == "End" for line in log_text.splitlines()
    )

    returncode = metadata.get("returncode")
    process_completed = (
        metadata.get("state") == "completed"
        and returncode == 0
    )

    validated_completion = (
        process_completed
        and reached_target
        and log_ended_normally
    )

    last_execution = execution_records[-1] if execution_records else None
    last_continuity = continuity_records[-1] if continuity_records else None
    last_courant = courant_records[-1] if courant_records else None

    report = {
        "schema_version": "1.0",
        "run_id": metadata.get("run_id"),
        "source_case": metadata.get("source_case"),
        "run_state": metadata.get("state"),
        "returncode": returncode,
        "target_end_time": target_end_time,
        "latest_written_time": latest_written_time,
        "reached_target_end_time": reached_target,
        "log_ended_normally": log_ended_normally,
        "validated_completion": validated_completion,
        "time_directories": [name for _, name in time_directories],
        "logged_time_steps": len(set(logged_times)),
        "residual_record_count": len(residual_records),
        "residual_summary": residual_summary,
        "continuity": {
            "samples": len(continuity_records),
            "last": last_continuity,
            "maximum_absolute_global_error": (
                max(abs(item["global"]) for item in continuity_records)
                if continuity_records else None
            ),
        },
        "courant": {
            "samples": len(courant_records),
            "last": last_courant,
            "maximum_observed": (
                max(item["max"] for item in courant_records)
                if courant_records else None
            ),
        },
        "execution": last_execution,
        "log": str(log_file),
    }

    results_path = run_dir / "results.json"
    results_path.write_text(
        json.dumps(report, indent=2, allow_nan=False),
        encoding="utf-8",
    )

    residuals_path = run_dir / "residuals.csv"
    with residuals_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=[
                "time",
                "field",
                "initial_residual",
                "final_residual",
                "iterations",
            ],
        )
        writer.writeheader()
        writer.writerows(residual_records)

    svg_path = run_dir / "residuals.svg"
    _write_residuals_svg(residual_records, svg_path)

    return {
        "report": report,
        "results_json": str(results_path),
        "residuals_csv": str(residuals_path),
        "residuals_svg": str(svg_path),
    }


def _write_residuals_svg(records: list[dict], output: Path) -> None:
    """Write a portable SVG plot of final solver residuals."""

    import html
    from collections import defaultdict

    width, height = 1200, 760
    left, right = 105, 900
    top, bottom = 85, 625

    palette = [
        "#0072B2", "#D55E00", "#009E73", "#CC79A7",
        "#E69F00", "#56B4E9", "#000000", "#8C564B",
        "#9467BD", "#17BECF",
    ]

    grouped = defaultdict(list)

    for index, record in enumerate(records):
        value = float(record["final_residual"])
        if value > 0:
            x_value = (
                float(record["time"])
                if record["time"] is not None
                else float(index)
            )
            grouped[record["field"]].append((x_value, value))

    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        f'<svg xmlns="http://www.w3.org/2000/svg" '
        f'width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
        '<rect width="100%" height="100%" fill="white"/>',
        '<text x="600" y="35" text-anchor="middle" '
        'font-family="sans-serif" font-size="23" font-weight="bold">'
        'OpenFOAM Solver Residuals</text>',
        f'<line x1="{left}" y1="{top}" x2="{left}" y2="{bottom}" '
        'stroke="black" stroke-width="2"/>',
        f'<line x1="{left}" y1="{bottom}" x2="{right}" y2="{bottom}" '
        'stroke="black" stroke-width="2"/>',
        f'<text x="500" y="710" text-anchor="middle" '
        'font-family="sans-serif" font-size="17">'
        'Simulation time (s)</text>',
        f'<text x="25" y="355" text-anchor="middle" '
        'transform="rotate(-90 25 355)" '
        'font-family="sans-serif" font-size="17">'
        'Final residual (log scale)</text>',
    ]

    if not grouped:
        lines.append(
            '<text x="600" y="350" text-anchor="middle" '
            'font-family="sans-serif" font-size="18">'
            'No positive residual values available for plotting.</text>'
        )
    else:
        all_x = [x for values in grouped.values() for x, _ in values]
        all_y = [v for values in grouped.values() for _, v in values]

        x_min, x_max = min(all_x), max(all_x)
        if x_min == x_max:
            x_min -= 0.5
            x_max += 0.5

        log_min = min(__import__("math").log10(v) for v in all_y)
        log_max = max(__import__("math").log10(v) for v in all_y)

        if log_min == log_max:
            log_min -= 1
            log_max += 1

        padding = (log_max - log_min) * 0.08
        log_min -= padding
        log_max += padding

        def map_x(value):
            return left + (value - x_min) / (x_max - x_min) * (right - left)

        def map_y(value):
            import math
            return top + (
                (log_max - math.log10(value)) / (log_max - log_min)
            ) * (bottom - top)

        import math

        first_tick = math.floor(log_min)
        last_tick = math.ceil(log_max)
        tick_values = list(range(first_tick, last_tick + 1))

        if len(tick_values) > 9:
            step = math.ceil(len(tick_values) / 9)
            tick_values = tick_values[::step]

        for exponent in tick_values:
            y = map_y(10 ** exponent)
            if top <= y <= bottom:
                lines.append(
                    f'<line x1="{left}" y1="{y:.2f}" x2="{right}" '
                    f'y2="{y:.2f}" stroke="#dddddd"/>'
                )
                lines.append(
                    f'<text x="{left - 12}" y="{y + 5:.2f}" '
                    'text-anchor="end" font-family="sans-serif" '
                    'font-size="13">'
                    f'10^{exponent}</text>'
                )

        for index in range(5):
            value = x_min + (x_max - x_min) * index / 4
            x = map_x(value)
            lines.append(
                f'<line x1="{x:.2f}" y1="{bottom}" '
                f'x2="{x:.2f}" y2="{bottom + 6}" stroke="black"/>'
            )
            lines.append(
                f'<text x="{x:.2f}" y="{bottom + 25}" '
                'text-anchor="middle" font-family="sans-serif" '
                'font-size="13">'
                f'{value:.4g}</text>'
            )

        for index, (field, values) in enumerate(sorted(grouped.items())):
            color = palette[index % len(palette)]
            points = " ".join(
                f"{map_x(x):.2f},{map_y(y):.2f}"
                for x, y in values
            )

            lines.append(
                f'<polyline points="{points}" fill="none" '
                f'stroke="{color}" stroke-width="2.5"/>'
            )

            for x, y in values:
                lines.append(
                    f'<circle cx="{map_x(x):.2f}" cy="{map_y(y):.2f}" '
                    f'r="3.5" fill="{color}"/>'
                )

            legend_y = 105 + index * 27
            safe_field = html.escape(field)
            lines.append(
                f'<line x1="940" y1="{legend_y}" x2="970" '
                f'y2="{legend_y}" stroke="{color}" stroke-width="3"/>'
            )
            lines.append(
                f'<text x="980" y="{legend_y + 5}" '
                'font-family="sans-serif" font-size="15">'
                f'{safe_field}</text>'
            )

        zero_count = sum(
            1 for record in records
            if float(record["final_residual"]) <= 0
        )
        if zero_count:
            lines.append(
                f'<text x="940" y="430" font-family="sans-serif" '
                f'font-size="12">{zero_count} zero-valued records omitted</text>'
            )

    lines.append("</svg>")
    output.write_text("\n".join(lines), encoding="utf-8")


def compare_run_results(run_paths: list[str | Path]) -> dict:
    """Load and compare results from two or more managed runs."""

    if len(run_paths) < 2:
        raise OpenFOAMError("At least two run directories are required.")

    comparisons = []

    for run_path in run_paths:
        run_dir = Path(run_path).expanduser().resolve()
        manifest = run_dir / "run.json"
        results_file = run_dir / "results.json"

        if not manifest.is_file():
            raise OpenFOAMError(f"Run metadata missing: {manifest}")

        if not results_file.is_file():
            raise OpenFOAMError(
                f"Results missing for {run_dir}. "
                "Run 'pex openfoam results' first."
            )

        try:
            metadata = json.loads(manifest.read_text(encoding="utf-8"))
            report = json.loads(results_file.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise OpenFOAMError(
                f"Cannot read run data in {run_dir}: {exc}"
            ) from exc

        continuity = report.get("continuity") or {}
        courant = report.get("courant") or {}
        execution = report.get("execution") or {}

        comparisons.append({
            "run_id": metadata.get("run_id"),
            "source_case": metadata.get("source_case"),
            "validated_completion": report.get(
                "validated_completion", False
            ),
            "latest_written_time": report.get("latest_written_time"),
            "target_end_time": report.get("target_end_time"),
            "logged_time_steps": report.get("logged_time_steps"),
            "maximum_courant": courant.get("maximum_observed"),
            "maximum_absolute_global_continuity_error": continuity.get(
                "maximum_absolute_global_error"
            ),
            "execution_time_seconds": execution.get(
                "execution_time_seconds"
            ),
            "residual_summary": report.get("residual_summary", {}),
        })

    return {
        "schema_version": "1.0",
        "comparison_count": len(comparisons),
        "runs": comparisons,
    }
