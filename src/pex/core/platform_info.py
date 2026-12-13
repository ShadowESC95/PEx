"""Cross-platform PEx environment and hardware discovery."""

from pathlib import Path
import ctypes
import os
import platform
import re
import shlex
import shutil
import subprocess
import sys
import tomllib


def user_config_path():
    explicit = os.getenv("PIE_CONFIG")
    if explicit:
        return Path(explicit).expanduser()

    system = platform.system()

    if system == "Windows":
        base = Path(os.getenv("APPDATA", Path.home() / "AppData/Roaming"))
    elif system == "Darwin":
        base = Path.home() / "Library/Application Support"
    else:
        base = Path(os.getenv("XDG_CONFIG_HOME", Path.home() / ".config"))

    return base / "pie" / "config.toml"


def load_user_config():
    path = user_config_path()

    if not path.is_file():
        return {}

    try:
        with path.open("rb") as stream:
            return tomllib.load(stream)
    except (OSError, tomllib.TOMLDecodeError) as exc:
        print(f"PEx configuration warning: {exc}")
        return {}


def apply_user_environment():
    config = load_user_config()

    for key, value in config.get("environment", {}).items():
        value = os.path.expandvars(os.path.expanduser(str(value)))
        os.environ.setdefault(key, value)

    return config


def _resolve(value):
    if not value:
        return None

    value = os.path.expandvars(os.path.expanduser(str(value)))
    path = Path(value)

    if path.is_file():
        if os.name == "nt" or os.access(path, os.X_OK):
            return str(path.resolve())

    return shutil.which(value)


def _openfoam_solver_executable() -> str | None:
    """Find a solver, preferring the explicitly sourced OpenFOAM environment.

    WM_PROJECT_DIR/FOAM_APPBIN describe the user's active OpenFOAM installation
    and must take precedence over PATH or machine-wide fallback installations.
    This also makes discovery deterministic when several OpenFOAM versions are
    installed side by side.
    """
    names = ("foamRun", "foamMultiRun", "simpleFoam", "pimpleFoam")
    candidates: list[Path] = []

    # The sourced application directories are the most specific locations.
    for key in ("FOAM_APPBIN", "FOAM_USER_APPBIN"):
        value = os.getenv(key, "").strip()
        if value:
            app_bin = Path(value).expanduser()
            candidates.extend(app_bin / name for name in names)

    # Next search the active project tree, followed by any installation root.
    explicit_roots: list[Path] = []
    for key in ("WM_PROJECT_DIR", "FOAM_INST_DIR"):
        value = os.getenv(key, "").strip()
        if value:
            root = Path(value).expanduser()
            if root not in explicit_roots:
                explicit_roots.append(root)

    for root in explicit_roots:
        for name in names:
            candidates.extend((root / "bin" / name, root / "etc" / name))
            candidates.extend(root.glob(f"platforms/*/bin/{name}"))
            candidates.extend(root.glob(f"*/platforms/*/bin/{name}"))

    for candidate in candidates:
        try:
            if candidate.is_file() and os.access(candidate, os.X_OK):
                return str(candidate.resolve())
        except OSError:
            continue

    # PATH is useful when no sourced environment identifies an executable.
    for name in names:
        found = shutil.which(name)
        if found:
            return str(Path(found).resolve())

    # Last-resort defaults are deliberately lower priority than the environment.
    fallback_roots = (Path("/opt/openfoam14"), Path.home() / "opt" / "openfoam14")
    for root in fallback_roots:
        for name in names:
            for candidate in (root / "bin" / name, root / "etc" / name):
                try:
                    if candidate.is_file() and os.access(candidate, os.X_OK):
                        return str(candidate.resolve())
                except OSError:
                    continue
            for pattern in (f"platforms/*/bin/{name}", f"*/platforms/*/bin/{name}"):
                for candidate in root.glob(pattern):
                    try:
                        if candidate.is_file() and os.access(candidate, os.X_OK):
                            return str(candidate.resolve())
                    except OSError:
                        continue
    return None


def detect_openfoam_installation() -> dict[str, object]:
    """Identify OpenFOAM from its sourced environment or an executable probe.

    ``foamVersion`` is often a shell function in Foundation installations and
    therefore is not discoverable with ``shutil.which``.  The exported
    WM_PROJECT_VERSION/WM_PROJECT_DIR variables are the preferred evidence.
    """
    env_version = os.getenv("WM_PROJECT_VERSION", "").strip() or None
    root_value = os.getenv("WM_PROJECT_DIR", "").strip()
    project_dir = Path(root_value).expanduser() if root_value else None
    project_dir_exists = bool(project_dir and project_dir.is_dir())
    app_bin = os.getenv("FOAM_APPBIN", "").strip() or None

    version = env_version
    version_source = "WM_PROJECT_VERSION" if env_version else None
    version_probe_output = None
    version_probe_returncode = None

    foam_version_executable = shutil.which("foamVersion")
    if not version and foam_version_executable:
        try:
            probe = subprocess.run(
                [foam_version_executable],
                capture_output=True,
                text=True,
                timeout=5,
                check=False,
            )
            version_probe_returncode = probe.returncode
            version_probe_output = (probe.stdout + "\n" + probe.stderr).strip()
            match = re.search(r"(?i)OpenFOAM[-_ ]?([0-9]+(?:\.[0-9]+)*)", version_probe_output)
            if match and probe.returncode == 0:
                version = match.group(1)
                version_source = "foamVersion executable"
        except (OSError, subprocess.SubprocessError):
            pass

    solver_executable = _openfoam_solver_executable()
    version_verified = bool(version and (project_dir_exists or version_source == "foamVersion executable"))

    if not version and project_dir:
        match = re.search(r"(?i)openfoam[-_ ]?([0-9]+(?:\.[0-9]+)*)", project_dir.name)
        if match:
            version = match.group(1)
            version_source = "WM_PROJECT_DIR name"
            version_verified = project_dir_exists

    return {
        "installed": bool(version_verified or solver_executable),
        "version": version,
        "version_verified": version_verified,
        "version_source": version_source,
        "project_dir": str(project_dir.resolve()) if project_dir and project_dir_exists else (str(project_dir) if project_dir else None),
        "project_dir_exists": project_dir_exists,
        "foam_appbin": app_bin,
        "solver_executable": solver_executable,
        "foam_version_executable": foam_version_executable,
        "version_probe_output": version_probe_output,
        "version_probe_returncode": version_probe_returncode,
    }


def _desktop_freecad():
    """Find FreeCAD using standard Linux desktop launcher files."""

    locations = [
        Path.home() / "Desktop/FreeCAD.desktop",
        Path.home() / ".local/share/applications/FreeCAD.desktop",
        Path("/usr/share/applications/freecad.desktop"),
        Path("/usr/share/applications/FreeCAD.desktop"),
    ]

    for desktop in locations:
        if not desktop.is_file():
            continue

        try:
            content = desktop.read_text(errors="replace")

            match = re.search(
                r"(?m)^Exec=(.+)$",
                content
            )

            if not match:
                continue

            arguments = shlex.split(match.group(1))
            arguments = [
                arg for arg in arguments
                if not arg.startswith("%")
            ]

            if not arguments:
                continue

            executable = _resolve(arguments[0])

            if executable:
                return executable

        except (OSError, ValueError):
            continue

    return None


def _freecad_fallbacks():
    home = Path.home()

    if platform.system() == "Linux":
        roots = [
            home / "Applications",
            home / "opt",
            Path("/opt"),
        ]

        for root in roots:
            if root.exists():
                for app in root.glob("FreeCAD*.AppImage"):
                    result = _resolve(app)
                    if result:
                        return result

    elif platform.system() == "Darwin":
        for app in [
            Path("/Applications/FreeCAD.app/Contents/MacOS/FreeCAD"),
            home / "Applications/FreeCAD.app/Contents/MacOS/FreeCAD",
        ]:
            if app.is_file():
                return str(app)

    elif platform.system() == "Windows":
        roots = [
            Path(os.getenv("ProgramFiles", "C:/Program Files")),
            Path(os.getenv("LOCALAPPDATA", home)),
        ]

        for root in roots:
            for executable in root.glob("FreeCAD*/bin/FreeCAD.exe"):
                if executable.is_file():
                    return str(executable)

    return None


def _salome_fallbacks():
    home = Path.home()

    roots = [home / "opt", Path("/opt")]

    for root in roots:
        if root.exists():
            for app in root.glob("SALOME*/salome"):
                result = _resolve(app)
                if result:
                    return result

    return None


TOOLS = {
    "OpenFOAM": ("openfoam", [
        "foamVersion", "foamRun", "foamMultiRun", "simpleFoam", "pimpleFoam"
    ]),
    "Code_Saturne": ("code_saturne", [
        "code_saturne"
    ]),
    "Elmer FEM": ("elmer", [
        "ElmerSolver"
    ]),
    "preCICE": ("precice", [
        "precice-version", "precice-config"
    ]),
    "Gmsh": ("gmsh", [
        "gmsh"
    ]),
    "SALOME": ("salome", [
        "salome"
    ]),
    "FreeCAD": ("freecad", [
        "freecad", "FreeCAD", "FreeCADCmd", "freecadcmd"
    ]),
    "ParaView": ("paraview", [
        "pvpython", "paraview"
    ]),
    "Blender": ("blender", [
        "blender"
    ]),
}


def detect_tools():
    config = load_user_config()
    executable_config = config.get("executables", {})
    results = {}

    for name, (key, candidates) in TOOLS.items():

        override = (
            os.getenv(f"PIE_EXECUTABLE_{key.upper()}")
            or executable_config.get(key)
        )

        executable = _resolve(override)

        if not executable:
            for candidate in candidates:
                executable = _resolve(candidate)
                if executable:
                    break

        if not executable and key == "openfoam":
            executable = _openfoam_solver_executable()

        if not executable and key == "freecad":
            executable = _desktop_freecad() or _freecad_fallbacks()

        if not executable and key == "salome":
            executable = _salome_fallbacks()

        results[name] = executable

    # MPI implementations are deliberately detected separately.
    mpi_config = config.get("mpi", {})

    for name, key, candidates in [
        ("MPI OpenMPI", "openmpi", ["mpirun.openmpi"]),
        ("MPI MPICH", "mpich", ["mpiexec.mpich"]),
    ]:
        override = (
            os.getenv(f"PIE_MPI_{key.upper()}")
            or mpi_config.get(key)
        )

        executable = _resolve(override)

        if not executable:
            for candidate in candidates:
                executable = _resolve(candidate)
                if executable:
                    break

        results[name] = executable

    intel_root = os.getenv("I_MPI_ROOT")

    if intel_root:
        results["MPI Intel"] = _resolve(
            Path(intel_root) / "bin/mpirun"
        )
    else:
        path_mpi = _resolve("mpirun")
        results["MPI Intel"] = (
            path_mpi
            if path_mpi and "intelmpi" in path_mpi.lower()
            else None
        )

    if platform.system() == "Windows":
        results["MPI Microsoft"] = _resolve("mpiexec.exe")

    return results


def _memory_bytes():
    system = platform.system()

    if system == "Linux":
        try:
            values = {}

            for line in Path("/proc/meminfo").read_text().splitlines():
                key, value = line.split(":", 1)
                values[key] = int(value.strip().split()[0]) * 1024

            return {
                "total": values.get("MemTotal"),
                "available": values.get("MemAvailable"),
            }
        except (OSError, ValueError):
            pass

    if system == "Darwin":
        try:
            total = int(subprocess.check_output(
                ["sysctl", "-n", "hw.memsize"], text=True
            ).strip())

            return {"total": total, "available": None}
        except (OSError, subprocess.SubprocessError, ValueError):
            pass

    if system == "Windows":
        try:
            class MemoryStatus(ctypes.Structure):
                _fields_ = [
                    ("length", ctypes.c_ulong),
                    ("memory_load", ctypes.c_ulong),
                    ("total", ctypes.c_ulonglong),
                    ("available", ctypes.c_ulonglong),
                    ("total_page", ctypes.c_ulonglong),
                    ("available_page", ctypes.c_ulonglong),
                    ("total_virtual", ctypes.c_ulonglong),
                    ("available_virtual", ctypes.c_ulonglong),
                    ("available_extended", ctypes.c_ulonglong),
                ]

            status = MemoryStatus()
            status.length = ctypes.sizeof(status)

            ctypes.windll.kernel32.GlobalMemoryStatusEx(
                ctypes.byref(status)
            )

            return {
                "total": status.total,
                "available": status.available,
            }
        except (AttributeError, OSError):
            pass

    return {"total": None, "available": None}


def hardware_profile():
    system = platform.system()
    memory = _memory_bytes()

    wsl = False

    if system == "Linux":
        try:
            wsl = "microsoft" in Path("/proc/version").read_text().lower()
        except OSError:
            pass

    container = (
        Path("/.dockerenv").exists()
        or Path("/run/.containerenv").exists()
    )

    try:
        free_disk = shutil.disk_usage(Path.home()).free
    except OSError:
        free_disk = None

    gpus = []

    for command, label, arguments in [
        ("nvidia-smi", "NVIDIA", [
            "--query-gpu=name", "--format=csv,noheader"
        ]),
        ("rocminfo", "AMD ROCm", []),
    ]:
        executable = shutil.which(command)

        if executable:
            try:
                result = subprocess.run(
                    [executable, *arguments],
                    capture_output=True,
                    text=True,
                    timeout=5,
                    check=False,
                )

                if result.returncode == 0:
                    gpus.append(
                        f"{label}: {result.stdout.strip().splitlines()[0][:100]}"
                    )
            except (OSError, subprocess.SubprocessError):
                gpus.append(f"{label}: detected; query unavailable")

    return {
        "os": platform.platform(),
        "system": system,
        "architecture": platform.machine(),
        "python": sys.version.split()[0],
        "logical_cpus": os.cpu_count(),
        "ram_total": memory["total"],
        "ram_available": memory["available"],
        "disk_free": free_disk,
        "wsl": wsl,
        "container": container,
        "gpus": gpus,
        "config": str(user_config_path()),
    }
