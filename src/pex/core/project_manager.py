"""Project discovery and recent-project services for PEx.

These routines inspect folders without modifying source files.  They provide a
shared foundation for the desktop Project Manager and the ``pex project`` CLI.
"""
from __future__ import annotations

import json
import os
import tempfile
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable


NATIVE_WORKSPACE = "pex-workspace.json"
LEGACY_WORKSPACE = "pie-workspace.json"
SKIP_DIRS = {
    ".git", ".venv", "__pycache__", ".pytest_cache", "node_modules",
    "postProcessing", "processor0", "processor1", "processor2",
    "processor3", "processor4", "processor5", "processor6", "processor7",
    "runs", "results", "archive", "build", "dist",
}
CAD_SUFFIXES = {".step", ".stp", ".iges", ".igs", ".brep", ".brp", ".stl", ".obj", ".fcstd", ".3dm", ".sat", ".sab", ".x_t", ".x_b"}
BIM_SUFFIXES = {".ifc", ".ifczip", ".ifcxml"}


@dataclass(frozen=True)
class ProjectDetection:
    selected_path: str
    detected_root: str
    project_type: str
    confidence: str
    signals: tuple[str, ...]
    suggested_action: str

    def as_dict(self) -> dict:
        return asdict(self)


def _has_openfoam_signature(path: Path) -> bool:
    return (
        (path / "system" / "controlDict").is_file()
        and (
            (path / "constant" / "polyMesh" / "boundary").is_file()
            or (path / "system" / "blockMeshDict").is_file()
        )
    )


def _find_v6_case(root: Path) -> Path | None:
    preferred = root / "variants" / "ventilated_room_v6_porous_racks"
    if _has_openfoam_signature(preferred):
        return preferred
    # The known folder naming convention is intentionally checked before a
    # broader bounded search.  Do not recurse into time directories/results.
    candidates = sorted(root.glob("variants/*")) if (root / "variants").is_dir() else []
    for candidate in candidates:
        if "v6" in candidate.name.lower() and _has_openfoam_signature(candidate):
            return candidate
    return None


def detect_project(path: str | Path) -> ProjectDetection:
    """Classify a selected file/folder and recommend the next PEx action."""
    selected = Path(path).expanduser().resolve()
    if selected.is_file():
        selected = selected.parent
    if not selected.exists() or not selected.is_dir():
        raise FileNotFoundError(f"Project path does not exist or is not a directory: {selected}")

    signals: list[str] = []
    if (selected / NATIVE_WORKSPACE).is_file() or (selected / LEGACY_WORKSPACE).is_file():
        workspace = NATIVE_WORKSPACE if (selected / NATIVE_WORKSPACE).is_file() else LEGACY_WORKSPACE
        signals.append(f"PEx workspace marker: {workspace}")
        return ProjectDetection(str(path), str(selected), "pex_workspace", "high", tuple(signals), "Open this PEx workspace")

    if (selected / "engineering-model.json").is_file():
        signals.append("Canonical engineering-model.json")
        if (selected / NATIVE_WORKSPACE).is_file() or (selected / LEGACY_WORKSPACE).is_file():
            return ProjectDetection(str(path), str(selected), "pex_workspace", "high", tuple(signals), "Open this PEx workspace")
        return ProjectDetection(str(path), str(selected), "engineering_model", "high", tuple(signals), "Review and associate this engineering model with a PEx workspace")

    manifest = selected / "engineering" / "00_project_control" / "geometry_manifest.csv"
    register = selected / "engineering" / "00_project_control" / "GEOMETRY_SOURCE_REGISTER.md"
    v6_case = _find_v6_case(selected)
    if manifest.is_file() and v6_case:
        signals.extend(["Data Centre geometry_manifest.csv", "GEOMETRY_SOURCE_REGISTER.md" if register.is_file() else "Geometry manifest", f"OpenFOAM v6 case: {v6_case.relative_to(selected)}"])
        return ProjectDetection(str(path), str(selected), "data_centre_engineering_project", "high", tuple(signals), "Import the Data Centre engineering registers and v6 OpenFOAM case into a new PEx project")

    if _has_openfoam_signature(selected):
        signals.append("OpenFOAM system/controlDict and mesh/blockMesh signature")
        if (selected / "system" / "blockMeshDict").is_file():
            signals.append("system/blockMeshDict")
        return ProjectDetection(str(path), str(selected), "openfoam_case", "high", tuple(signals), "Inspect and register this existing OpenFOAM case as a read-only source")

    cad = sorted(p.name for p in selected.iterdir() if p.is_file() and p.suffix.lower() in CAD_SUFFIXES)
    bim = sorted(p.name for p in selected.iterdir() if p.is_file() and p.suffix.lower() in BIM_SUFFIXES)
    if bim:
        signals.append(f"BIM/IFC files: {', '.join(bim[:8])}")
        return ProjectDetection(str(path), str(selected), "bim_ifc_source", "high", tuple(signals), "Review IFC model and import through the BIM interoperability workflow")
    if cad:
        signals.append(f"CAD files: {', '.join(cad[:8])}")
        return ProjectDetection(str(path), str(selected), "cad_source", "high", tuple(signals), "Review units and coordinate system, then import CAD assets")

    if (selected / "geometry_manifest.csv").is_file() or register.is_file():
        if (selected / "geometry_manifest.csv").is_file():
            signals.append("geometry_manifest.csv")
        if register.is_file():
            signals.append("GEOMETRY_SOURCE_REGISTER.md")
        return ProjectDetection(str(path), str(selected), "engineering_source_register", "medium", tuple(signals), "Review source register and identify referenced CAD/solver assets")

    if any((selected / name).exists() for name in ("system", "constant", "0")):
        signals.append("Simulation-style directory structure")
    if not signals:
        signals.append("Directory exists; no recognised PEx/CAD/BIM/solver signature found")
    return ProjectDetection(str(path), str(selected), "unknown_directory", "low", tuple(signals), "Inspect contents or choose a more specific project folder")


def recent_projects_path() -> Path:
    config_home = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")).expanduser()
    return config_home / "pex" / "recent-projects.json"


def load_recent_projects() -> list[dict[str, str]]:
    path = recent_projects_path()
    if not path.is_file():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    entries = data.get("projects", []) if isinstance(data, dict) else []
    valid: list[dict[str, str]] = []
    seen: set[str] = set()
    for entry in entries:
        if not isinstance(entry, dict) or not entry.get("path"):
            continue
        project_path = Path(entry["path"]).expanduser()
        if not project_path.is_dir():
            continue
        key = str(project_path.resolve())
        if key in seen:
            continue
        seen.add(key)
        valid.append({"name": str(entry.get("name") or project_path.name), "path": key, "opened_utc": str(entry.get("opened_utc") or "")})
    return valid


def register_recent_project(path: str | Path, name: str | None = None, limit: int = 20) -> Path:
    root = Path(path).expanduser().resolve()
    if not root.is_dir():
        raise FileNotFoundError(root)
    existing = load_recent_projects()
    stamp = datetime.now(timezone.utc).isoformat()
    row = {"name": name or root.name, "path": str(root), "opened_utc": stamp}
    rows = [row] + [item for item in existing if item["path"] != str(root)]
    target = recent_projects_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    temp_name: str | None = None
    try:
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=target.parent, prefix=".recent-", suffix=".tmp", delete=False) as handle:
            temp_name = handle.name
            json.dump({"schema_version": 1, "projects": rows[:limit]}, handle, indent=2)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_name, target)
    except OSError:
        if temp_name:
            Path(temp_name).unlink(missing_ok=True)
        raise
    return target


def scan_projects(roots: Iterable[str | Path], max_depth: int = 4) -> list[ProjectDetection]:
    """Find recognised project roots without descending into output/cache trees."""
    found: dict[str, ProjectDetection] = {}
    for raw_root in roots:
        root = Path(raw_root).expanduser().resolve()
        if not root.is_dir():
            continue
        stack: list[tuple[Path, int]] = [(root, 0)]
        while stack:
            current, depth = stack.pop()
            try:
                detection = detect_project(current)
            except OSError:
                detection = None
            if detection and detection.project_type != "unknown_directory":
                found[detection.detected_root] = detection
                if detection.project_type in {"pex_workspace", "data_centre_engineering_project", "openfoam_case"}:
                    continue
            if depth >= max_depth:
                continue
            try:
                children = [p for p in current.iterdir() if p.is_dir() and p.name not in SKIP_DIRS and not p.name.startswith(".")]
            except OSError:
                continue
            stack.extend((child, depth + 1) for child in reversed(sorted(children)))
    return sorted(found.values(), key=lambda item: (item.project_type, item.detected_root.casefold()))
