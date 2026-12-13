"""CAD import and OpenCASCADE operation planning for PEx.

Uses the Gmsh CLI as an optional external CAD kernel. Source files are copied
into the project; originals are never modified. CAD topology is not silently
converted into PEx named selections: explicit topology mapping remains a
review step.
"""
from __future__ import annotations

import hashlib
import json
import re
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable
from uuid import uuid4

CAD_MANIFEST = Path("geometry/cad-manifest.json")
SUPPORTED_CAD = {".step", ".stp", ".iges", ".igs", ".brep"}
BOOLEAN_OPERATORS = {
    "cut": "BooleanDifference",
    "union": "BooleanUnion",
    "intersection": "BooleanIntersection",
    "fragment": "BooleanFragments",
}


class CADError(RuntimeError):
    """Raised when a CAD operation cannot be prepared or completed."""


def _safe_stem(value: str) -> str:
    text = re.sub(r"[^A-Za-z0-9._-]+", "_", value.strip()).strip("._-")
    return (text or "cad_asset")[:72]


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _manifest_path(project_root: Path) -> Path:
    return Path(project_root).expanduser().resolve() / CAD_MANIFEST


def load_cad_manifest(project_root: Path) -> dict[str, Any]:
    path = _manifest_path(project_root)
    if not path.exists():
        return {"schema_version": 1, "assets": [], "operations": []}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise CADError(f"Cannot read CAD manifest {path}: {exc}") from exc
    if not isinstance(data, dict) or data.get("schema_version") != 1:
        raise CADError("Unsupported or invalid PEx CAD manifest.")
    data.setdefault("assets", [])
    data.setdefault("operations", [])
    return data


def save_cad_manifest(project_root: Path, manifest: dict[str, Any]) -> Path:
    path = _manifest_path(project_root)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".json.tmp")
    temp.write_text(json.dumps(manifest, indent=2, allow_nan=False), encoding="utf-8")
    temp.replace(path)
    return path


def find_gmsh(executable: str | None = None) -> str:
    candidate = executable or shutil.which("gmsh")
    if not candidate:
        raise CADError("Gmsh executable not found. Install Gmsh or pass --gmsh /path/to/gmsh.")
    resolved = shutil.which(candidate) or candidate
    if not Path(resolved).exists():
        raise CADError(f"Gmsh executable does not exist: {resolved}")
    return str(resolved)


def _run_gmsh(command: list[str], cwd: Path, timeout_s: int) -> subprocess.CompletedProcess[str]:
    try:
        result = subprocess.run(
            command, cwd=cwd, capture_output=True, text=True,
            timeout=timeout_s, check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise CADError(f"Gmsh timed out after {timeout_s}s: {' '.join(command)}") from exc
    except OSError as exc:
        raise CADError(f"Could not execute Gmsh: {exc}") from exc
    if result.returncode != 0:
        raise CADError(
            f"Gmsh failed with exit code {result.returncode}.\n"
            f"STDOUT:\n{result.stdout[-4000:]}\nSTDERR:\n{result.stderr[-4000:]}"
        )
    return result


def import_cad_asset(
    project_root: Path,
    source_file: Path,
    *,
    name: str | None = None,
    assembly: str = "Main assembly",
    scale_to_m: float = 1.0,
    gmsh_executable: str | None = None,
    timeout_s: int = 900,
) -> dict[str, Any]:
    """Copy and import a STEP/IGES/BREP asset to an OpenCASCADE BREP file."""
    source = Path(source_file).expanduser().resolve()
    if not source.is_file():
        raise CADError(f"CAD source file not found: {source}")
    if source.suffix.lower() not in SUPPORTED_CAD:
        raise CADError(f"Unsupported CAD extension {source.suffix!r}. Supported: {', '.join(sorted(SUPPORTED_CAD))}")
    if not (scale_to_m > 0):
        raise CADError("--scale-to-m must be greater than zero; use 0.001 for millimetres to metres.")

    root = Path(project_root).expanduser().resolve()
    asset_name = name or source.stem
    existing_manifest = load_cad_manifest(root)
    if any(str(x.get("name", "")).casefold() == asset_name.casefold() for x in existing_manifest["assets"]):
        raise CADError(f"CAD asset name already exists: {asset_name}")

    imports = root / "geometry" / "imports"
    imports.mkdir(parents=True, exist_ok=True)
    asset_id = str(uuid4())
    asset_stem = f"{_safe_stem(asset_name)}_{asset_id[:8]}"
    copied = imports / f"{asset_stem}{source.suffix.lower()}"
    brep = imports / f"{asset_stem}.brep"
    script = imports / f"{asset_stem}_import.geo"
    shutil.copy2(source, copied)

    relative_source = copied.relative_to(root).as_posix()
    relative_brep = brep.relative_to(root).as_posix()
    script_text = "\n".join([
        "// PEx CAD import recipe - generated, review before production use.",
        'SetFactory("OpenCASCADE");',
        f"Geometry.OCCScaling = {scale_to_m:.12g};",
        "Geometry.OCCSewFaces = 1;",
        "Geometry.OCCMakeSolids = 1;",
        f'Merge "{copied.name}";',
        "HealShapes;",
        "Coherence;",
        "// Exported as OpenCASCADE BREP by the Gmsh -0 batch operation.",
        "",
    ])
    script.write_text(script_text, encoding="utf-8")

    gmsh = find_gmsh(gmsh_executable)
    result = _run_gmsh([gmsh, str(script), "-0", "-o", str(brep)], imports, timeout_s)
    if not brep.is_file() or brep.stat().st_size == 0:
        raise CADError(
            "Gmsh reported success but did not create a non-empty BREP. "
            "Review the CAD import log and source units/topology."
        )

    entry = {
        "id": asset_id,
        "name": asset_name,
        "assembly": assembly or "Main assembly",
        "source_original_path": str(source),
        "source_project_path": relative_source,
        "brep_project_path": relative_brep,
        "import_script_project_path": script.relative_to(root).as_posix(),
        "source_format": source.suffix.lower().lstrip("."),
        "source_size_bytes": source.stat().st_size,
        "source_sha256": _sha256(copied),
        "scale_to_m": float(scale_to_m),
        "gmsh_executable": gmsh,
        "imported_utc": datetime.now(timezone.utc).isoformat(),
        "status": "imported_to_brep",
        "topology_review": "required_in_gmsh_before_named-selection_mapping",
        "log_tail": (result.stdout + "\n" + result.stderr)[-6000:],
    }
    manifest = load_cad_manifest(root)
    manifest["assets"].append(entry)
    save_cad_manifest(root, manifest)
    return entry


def list_cad_assets(project_root: Path) -> list[dict[str, Any]]:
    return list(load_cad_manifest(project_root)["assets"])


def get_cad_asset(project_root: Path, reference: str) -> dict[str, Any]:
    for item in list_cad_assets(project_root):
        if item.get("id") == reference or item.get("name", "").casefold() == reference.casefold():
            return item
    raise CADError(f"CAD asset not found: {reference}")


def build_boolean_script(
    project_root: Path,
    *,
    asset_refs: Iterable[str],
    operation: str,
    object_volume_tags: Iterable[int],
    tool_volume_tags: Iterable[int],
    output_name: str,
) -> Path:
    """Create an explicit Gmsh OCC Boolean recipe; volume tags require review."""
    if operation not in BOOLEAN_OPERATORS:
        raise CADError(f"Unsupported Boolean operation: {operation}")
    objects = sorted(set(int(x) for x in object_volume_tags))
    tools = sorted(set(int(x) for x in tool_volume_tags))
    if not objects or not tools or any(x <= 0 for x in objects + tools):
        raise CADError("Boolean operations require positive object and tool volume tags.")
    if set(objects) & set(tools):
        raise CADError("Object and tool volume tag sets must not overlap.")

    root = Path(project_root).expanduser().resolve()
    assets = [get_cad_asset(root, ref) for ref in asset_refs]
    if not assets:
        raise CADError("Select at least one imported CAD asset.")
    script_dir = root / "geometry" / "operations"
    script_dir.mkdir(parents=True, exist_ok=True)
    safe_name = _safe_stem(output_name)
    lines = ["// PEx OpenCASCADE Boolean operation recipe.", 'SetFactory("OpenCASCADE");']
    for asset in assets:
        brep_path = root / asset["brep_project_path"]
        if not brep_path.is_file():
            raise CADError(f"Imported BREP is missing: {brep_path}")
        lines.append(f'Merge "{brep_path.as_posix()}";')
    lines.extend([
        "// IMPORTANT: volume tags below refer to the merged Gmsh model.",
        "// Open the script in Gmsh and confirm tags before executing.",
        f"result[] = {BOOLEAN_OPERATORS[operation]}{{ Volume{{{', '.join(map(str, objects))}}}; Delete; }}"
        f"{{ Volume{{{', '.join(map(str, tools))}}}; Delete; }};",
        "Coherence;",
        "",
    ])
    script = script_dir / f"{safe_name}.geo"
    script.write_text("\n".join(lines), encoding="utf-8")
    return script


def execute_boolean_script(
    project_root: Path,
    script: Path,
    *,
    output_name: str,
    gmsh_executable: str | None = None,
    timeout_s: int = 900,
) -> Path:
    root = Path(project_root).expanduser().resolve()
    geo = Path(script).resolve()
    if not geo.is_file() or root not in geo.parents:
        raise CADError("Boolean script must be an existing file inside the project directory.")
    gmsh = find_gmsh(gmsh_executable)
    out_dir = root / "geometry" / "operations"
    out_dir.mkdir(parents=True, exist_ok=True)
    brep = out_dir / f"{_safe_stem(output_name)}.brep"
    _run_gmsh([gmsh, str(geo), "-0", "-o", str(brep)], out_dir, timeout_s)
    if not brep.is_file() or brep.stat().st_size == 0:
        raise CADError("Gmsh returned success but no Boolean BREP was created.")
    manifest = load_cad_manifest(root)
    manifest["operations"].append({
        "id": str(uuid4()), "operation": "boolean_recipe_executed",
        "script_project_path": geo.relative_to(root).as_posix(),
        "result_project_path": brep.relative_to(root).as_posix(),
        "executed_utc": datetime.now(timezone.utc).isoformat(),
        "status": "brep_created_topology_review_required",
    })
    save_cad_manifest(root, manifest)
    return brep
