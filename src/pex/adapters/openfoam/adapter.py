"""Portable OpenFOAM case inspection and mesh validation."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import shlex

from pathlib import Path


class OpenFOAMError(RuntimeError):
    pass


def find_openfoam_executable(name: str) -> str | None:
    """Resolve an OpenFOAM executable from PATH or a standard local install.

    PEx does not assume that the OpenFOAM bashrc has been sourced in the
    desktop session. Common Debian/Ubuntu and user-local install locations are
    checked after PATH and the explicit FOAM_APPBIN/WM_PROJECT_DIR settings.
    """
    found = shutil.which(name)
    if found:
        return found
    candidates: list[Path] = []
    for key in ("FOAM_APPBIN", "FOAM_USER_APPBIN"):
        value = os.environ.get(key)
        if value:
            candidates.append(Path(value).expanduser() / name)
    roots: list[Path] = []
    for key in ("WM_PROJECT_DIR", "FOAM_INST_DIR"):
        value = os.environ.get(key)
        if value:
            roots.append(Path(value).expanduser())
    roots.extend([Path("/opt/openfoam14"), Path.home() / "opt" / "openfoam14"])
    for root in roots:
        candidates.extend((root / "bin" / name, root / "etc" / name))
        candidates.extend(root.glob(f"platforms/*/bin/{name}"))
        candidates.extend(root.glob(f"*/platforms/*/bin/{name}"))
    for candidate in candidates:
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return str(candidate.resolve())
    return None


def openfoam_command(executable: str, arguments: list[str]) -> list[str]:
    """Build a safe argv, sourcing a discovered OpenFOAM bashrc if needed."""
    if os.environ.get("WM_PROJECT_DIR") or os.environ.get("FOAM_APPBIN"):
        return [executable, *arguments]
    bashrc_candidates = [
        Path("/opt/openfoam14/etc/bashrc"),
        Path.home() / "opt" / "openfoam14" / "etc" / "bashrc",
    ]
    for bashrc in bashrc_candidates:
        if bashrc.is_file() and shutil.which("bash"):
            command = "source " + shlex.quote(str(bashrc)) + " >/dev/null 2>&1 && exec " + shlex.join([executable, *arguments])
            return [shutil.which("bash") or "bash", "-lc", command]
    return [executable, *arguments]


def _strip_comments(text: str) -> str:
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.DOTALL)
    return re.sub(r"//.*?$", "", text, flags=re.MULTILINE)


def _read_entry(text: str, name: str):
    match = re.search(
        rf"(?m)^\s*{re.escape(name)}\s+([^;]+);",
        text,
    )
    return match.group(1).strip() if match else None


def _foam_dictionary_value(case: Path, entry: str, text: str):
    """Use OpenFOAM's own dictionary reader where available."""

    value = _read_entry(text, entry)

    if value:
        return value

    executable = find_openfoam_executable("foamDictionary")

    if not executable:
        return None

    try:
        result = subprocess.run(
            [
                executable,
                "-entry", entry,
                "-value",
                "system/controlDict",
            ],
            cwd=case,
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )

        if result.returncode == 0 and result.stdout.strip():
            return result.stdout.strip()

    except (OSError, subprocess.SubprocessError):
        pass

    return None


def inspect_case(case_path: str | Path) -> dict:
    """Inspect an OpenFOAM case without modifying it."""

    case = Path(case_path).expanduser().resolve()

    if not case.is_dir():
        raise OpenFOAMError(f"Case directory not found: {case}")

    control = case / "system" / "controlDict"

    if not control.is_file():
        raise OpenFOAMError("Missing system/controlDict")

    mesh_dir = case / "constant" / "polyMesh"

    required_mesh_files = [
        "points",
        "faces",
        "owner",
        "neighbour",
        "boundary",
    ]

    mesh_files = {
        name: (mesh_dir / name).is_file()
        for name in required_mesh_files
    }

    text = _strip_comments(
        control.read_text(encoding="utf-8", errors="replace")
    )

    # Support legacy application-based solver declarations.
    application_entry = _foam_dictionary_value(
        case, "application", text
    )

    # Support Foundation solver-module declarations.
    solver_module = _foam_dictionary_value(
        case, "solver", text
    )

    # Detect multi-region solver configuration.
    region_solvers_present = bool(
        re.search(r"(?m)^\s*regionSolvers\s*\{", text)
    )

    # Follow the OpenFOAM Foundation execution convention.
    if application_entry:
        application = application_entry
    elif solver_module:
        application = "foamRun"
    elif region_solvers_present:
        application = "foamMultiRun"
    else:
        raise OpenFOAMError(
            "No recognised solver configuration found. "
            "Expected application, solver or regionSolvers "
            "in system/controlDict."
        )

    solver_executable = find_openfoam_executable(application)

    if solver_module == "fluid":
        pass

    controls = {
        key: _read_entry(text, key)
        for key in [
            "startFrom",
            "startTime",
            "endTime",
            "deltaT",
            "stopAt",
            "writeControl",
            "writeInterval",
        ]
    }

    start_from = controls["startFrom"]
    start_time = controls["startTime"]

    if start_from == "latestTime":
        numeric_times = []

        for item in case.iterdir():
            if item.is_dir():
                try:
                    numeric_times.append(
                        (float(item.name), item.name)
                    )
                except ValueError:
                    pass

        initial_time = (
            max(numeric_times)[1]
            if numeric_times
            else start_time or "0"
        )
    else:
        initial_time = start_time or "0"

    initial_dir = case / initial_time

    initial_fields = (
        sorted(
            item.name
            for item in initial_dir.iterdir()
            if item.is_file()
        )
        if initial_dir.is_dir()
        else []
    )

    numeric_time_directories = []

    for item in case.iterdir():
        if not item.is_dir():
            continue

        try:
            float(item.name)
            numeric_time_directories.append(item.name)
        except ValueError:
            pass

    numeric_time_directories.sort(key=float)

    return {
        "case": str(case),
        "control_dict": str(control),
        "application": application,
        "solver_module": solver_module,
        "region_solvers_present": region_solvers_present,
        "solver_executable": solver_executable,
        "start_from": start_from,
        "start_time": start_time,
        "selected_initial_time": initial_time,
        "end_time": controls["endTime"],
        "delta_t": controls["deltaT"],
        "stop_at": controls["stopAt"],
        "write_control": controls["writeControl"],
        "write_interval": controls["writeInterval"],
        "initial_fields": initial_fields,
        "time_directories": numeric_time_directories,
        "mesh_files": mesh_files,
        "mesh_complete": all(mesh_files.values()),
        "fv_schemes_present": (case / "system/fvSchemes").is_file(),
        "fv_solution_present": (case / "system/fvSolution").is_file(),
        "initial_directory_present": initial_dir.is_dir(),
    }


def run_check_mesh(
    case_path: str | Path,
    log_path: str | Path,
    timeout: int = 1800,
    extra_args: list[str] | None = None,
) -> dict:
    """Run checkMesh and capture output outside the source case."""

    case = Path(case_path).expanduser().resolve()
    log = Path(log_path).expanduser().resolve()

    if not case.is_dir():
        raise OpenFOAMError(f"Case directory not found: {case}")

    executable = find_openfoam_executable("checkMesh")

    if not executable:
        raise OpenFOAMError("checkMesh not found.")

    command = openfoam_command(
        executable, ["-case", str(case), "-constant", *(extra_args or [])]
    )

    log.parent.mkdir(parents=True, exist_ok=True)

    try:
        result = subprocess.run(
            command,
            cwd=case,
            env=os.environ.copy(),
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )

        output = result.stdout + "\n" + result.stderr
        returncode = result.returncode
        timed_out = False

    except subprocess.TimeoutExpired as exc:
        stdout = exc.stdout or ""
        stderr = exc.stderr or ""

        if isinstance(stdout, bytes):
            stdout = stdout.decode(errors="replace")

        if isinstance(stderr, bytes):
            stderr = stderr.decode(errors="replace")

        output = stdout + "\n" + stderr
        output += "\nPEx: checkMesh timed out.\n"

        returncode = -1
        timed_out = True

    log.write_text(output, encoding="utf-8")

    mesh_ok = (
        not timed_out
        and returncode == 0
        and "Mesh OK" in output
    )

    return {
        "command": command,
        "returncode": returncode,
        "mesh_ok": mesh_ok,
        "timed_out": timed_out,
        "log": str(log),
        "output": output,
    }
