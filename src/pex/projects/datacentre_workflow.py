"""End-to-end, provenance-aware workflow for the Data Centre v6 OpenFOAM project.

The workflow never edits the registered source case. It prepares a clean PEx
working copy, audits the existing mesh/zones, checks the native OpenFOAM case
contract, executes the declared Foundation solver, collects available evidence,
creates a local HTML/Markdown report and exposes a ParaView-compatible marker.

It deliberately does not generate a solver deck from the canonical model. The
solver input remains the user's existing OpenFOAM case and is identified as
such in every run/report record.
"""
from __future__ import annotations

import csv
import hashlib
import html
import json
import math
import os
import re
import shutil
import struct
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from pex.adapters.openfoam.adapter import (
    OpenFOAMError,
    inspect_case,
    run_check_mesh,
)
from pex.adapters.openfoam.run_manager import (
    execute_run,
    inspect_results,
)
from pex.adapters.openfoam.engineering_results import (
    EngineeringResultsError,
    inspect_engineering_results,
)


class DataCentreWorkflowError(RuntimeError):
    """An invalid or incomplete Data Centre workflow operation."""


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _read_json(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise DataCentreWorkflowError(f"Cannot read {path}: {exc}") from exc
    if not isinstance(value, dict):
        raise DataCentreWorkflowError(f"Expected a JSON object in {path}.")
    return value


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def resolve_imported_source_case(project_root: str | Path) -> Path:
    """Resolve the registered source case from the PEx import manifest."""
    root = Path(project_root).expanduser().resolve()
    manifest_path = root / "import" / "import-manifest.json"
    if not manifest_path.is_file():
        raise DataCentreWorkflowError(
            f"This is not an imported Data Centre project: missing {manifest_path}. "
            "Import the v6 source first with `pex project import-data-centre`."
        )
    manifest = _read_json(manifest_path)
    relative = manifest.get("source_case") or manifest.get("source_case_relative")
    absolute = manifest.get("source_case_absolute")
    candidates: list[Path] = []
    if relative:
        candidates.append((root / str(relative)).resolve())
    if absolute:
        candidates.append(Path(str(absolute)).expanduser().resolve())

    # After a repository migration, the original relative path is interpreted
    # against the pre-migration workspace location, then resolved through the
    # central alias registry.  Original manifest fields remain untouched.
    try:
        from pex.projects.path_resolver import (
            find_pex_root,
            legacy_path_for_canonical,
            resolve_legacy_path,
        )
        pex_root = find_pex_root(root)
        if pex_root is not None:
            if relative:
                legacy_root = legacy_path_for_canonical(root, pex_root)
                if legacy_root is not None:
                    candidates.append((legacy_root / str(relative)).resolve(strict=False))
            if manifest.get("source_project"):
                candidates.append(Path(str(manifest["source_project"])).expanduser().resolve(strict=False))
    except (ImportError, OSError, ValueError):
        pex_root = None

    tried_candidates: list[Path] = []
    for candidate in candidates:
        tried_candidates.append(candidate)
        if candidate.is_dir() and (candidate / "system" / "controlDict").is_file():
            return candidate
        if pex_root is not None:
            try:
                aliased = resolve_legacy_path(candidate, pex_root, must_exist=True)
            except Exception:
                continue
            tried_candidates.append(aliased)
            if aliased.is_dir() and (aliased / "system" / "controlDict").is_file():
                return aliased
    tried = "\n  ".join(str(path) for path in tried_candidates) or "No source path recorded"
    raise DataCentreWorkflowError(
        "The registered Data Centre source case cannot be found. Relink the read-only "
        f"source in import/import-manifest.json. Checked:\n  {tried}"
    )


def _set_control_entry(path: Path, key: str, value: str) -> None:
    """Replace exactly one active scalar controlDict entry."""
    text = path.read_text(encoding="utf-8")
    # Match only a complete line, avoiding commented examples and nested values.
    pattern = re.compile(rf"(?m)^([ \t]*{re.escape(key)}[ \t]+)([^;\r\n]+)(;[^\r\n]*)$")
    matches = list(pattern.finditer(text))
    if len(matches) != 1:
        raise DataCentreWorkflowError(
            f"Expected exactly one active '{key}' entry in {path}; found {len(matches)}."
        )
    match = matches[0]
    text = text[:match.start()] + match.group(1) + value + match.group(3) + text[match.end():]
    path.write_text(text, encoding="utf-8")


def _extract_foam_file_body(text: str) -> str:
    """Remove a leading FoamFile header from a dictionary of function objects."""
    match = re.search(r"(?m)^\s*FoamFile\s*\{", text)
    if not match:
        return text.strip()
    open_brace = text.find("{", match.start())
    depth = 1
    index = open_brace + 1
    while index < len(text) and depth:
        if text[index] == "{":
            depth += 1
        elif text[index] == "}":
            depth -= 1
        index += 1
    if depth:
        raise DataCentreWorkflowError("Malformed FoamFile header in rack metrics dictionary.")
    return text[index:].strip()


def _inject_rack_metrics_functions(run_dir: Path) -> dict[str, Any]:
    """Enable the documented six-rack volFieldValue objects in the working copy.

    This is applied only to the PEx run copy. Existing function blocks are
    preserved; if a block is already present, no duplicate is added.
    """
    control = run_dir / "system" / "controlDict"
    definitions = run_dir / "system" / "functions.allRackMetrics"
    if not definitions.is_file():
        return {"enabled": False, "reason": "functions.allRackMetrics not supplied"}
    text = control.read_text(encoding="utf-8")
    body = _extract_foam_file_body(definitions.read_text(encoding="utf-8", errors="replace"))
    required_names = [f"rack{i}Metrics" for i in range(1, 7)]
    present = [name for name in required_names if re.search(rf"(?m)^\s*{name}\s*\{{", text)]
    if len(present) == len(required_names):
        return {"enabled": True, "added": [], "already_present": present}
    if present:
        # A partial pre-existing functions block is ambiguous. Do not duplicate
        # half the objects or overwrite the user's custom function definitions.
        return {
            "enabled": False,
            "reason": "partial rack metrics function block exists; manual review required",
            "present": present,
        }
    # Verify the source dictionary actually defines the six expected objects.
    missing = [name for name in required_names if not re.search(rf"(?m)^\s*{name}\s*\{{", body)]
    if missing:
        return {"enabled": False, "reason": f"source function dictionary is missing {missing}"}

    cleaned = re.sub(r"/\*.*?\*/", "", body, flags=re.DOTALL)
    cleaned = _normalise_rack_metric_objects(cleaned)
    # Do not silently add an additional top-level functions dictionary.
    if re.search(r"(?m)^\s*functions\s*\{", text):
        block_match = re.search(r"(?m)^\s*functions\s*\{", text)
        assert block_match is not None
        brace = text.find("{", block_match.start())
        depth = 1
        end = brace + 1
        while end < len(text) and depth:
            if text[end] == "{":
                depth += 1
            elif text[end] == "}":
                depth -= 1
            end += 1
        if depth:
            return {"enabled": False, "reason": "existing functions block is malformed"}
        replacement = text[:end - 1] + "\n\n" + cleaned + "\n" + text[end - 1:]
        text = replacement
    else:
        text = text.rstrip() + "\n\nfunctions\n{\n" + cleaned + "\n}\n"
    control.write_text(text, encoding="utf-8")
    return {"enabled": True, "added": required_names, "source_dictionary": str(definitions.name)}



def _parse_vector3(value: str | tuple[float, float, float] | list[float] | None) -> tuple[float, float, float] | None:
    if value is None:
        return None
    if isinstance(value, str):
        parts = re.findall(r"[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?", value)
    else:
        parts = list(value)
    if len(parts) != 3:
        raise DataCentreWorkflowError("Gravity must contain exactly three components, for example '0 -9.81 0'.")
    try:
        vector = tuple(float(part) for part in parts)
    except (TypeError, ValueError) as exc:
        raise DataCentreWorkflowError("Gravity components must be finite numbers.") from exc
    if not all(math.isfinite(component) for component in vector):
        raise DataCentreWorkflowError("Gravity components must be finite numbers.")
    if math.isclose(math.sqrt(sum(component * component for component in vector)), 0.0):
        raise DataCentreWorkflowError("Gravity vector cannot be zero for this Boussinesq/p_rgh case.")
    return vector  # type: ignore[return-value]


def _write_gravity_field(path: Path, vector: tuple[float, float, float]) -> None:
    """Write a user-confirmed gravity vector to the isolated run copy only."""
    x, y, z = (format(component, ".12g") for component in vector)
    document = (
        "FoamFile\n{\n"
        "    version     2.0;\n"
        "    format      ascii;\n"
        "    class       uniformDimensionedVectorField;\n"
        "    location    \"constant\";\n"
        "    object      g;\n"
        "}\n\n"
        "dimensions      [0 1 -2 0 0 0 0];\n"
        # OpenFOAM uniformDimensionedVectorField syntax uses a dimensioned
        # vector value directly (without the field `uniform` keyword).
        f"value           ({x} {y} {z});\n"
    )
    path.write_text(document, encoding="utf-8")


def verify_imported_source_hashes(project_root: str | Path, source_case: str | Path) -> dict[str, Any]:
    """Compare source control-file hashes with the immutable import record."""
    root = Path(project_root).expanduser().resolve()
    case = Path(source_case).expanduser().resolve()
    manifest = _read_json(root / "import" / "import-manifest.json")
    expected = manifest.get("source_hashes_sha256") or {}
    if not isinstance(expected, dict) or not expected:
        return {"status": "not_recorded", "checked": 0, "changed": [], "missing": []}
    source_project = case.parents[1] if case.parent.name == "variants" else case.parent
    changed: list[dict[str, str]] = []
    missing: list[str] = []
    for relative, expected_hash in expected.items():
        candidate = (source_project / str(relative)).resolve()
        if not candidate.is_file():
            missing.append(str(relative))
            continue
        actual = _sha256(candidate)
        if actual != str(expected_hash):
            changed.append({"path": str(relative), "expected_sha256": str(expected_hash), "actual_sha256": actual})
    return {"status": "pass" if not changed and not missing else "changed", "checked": len(expected), "changed": changed, "missing": missing}


def _normalise_rack_metric_objects(body: str) -> str:
    """Restrict rack metrics to registered fields and output at written times."""
    body = re.sub(r"(?m)^([ \t]*fields[ \t]+)\([^;]*\)([ \t]*;)", r"\1(U T p p_rgh)\2", body)
    for index in range(1, 7):
        name = f"rack{index}Metrics"
        match = re.search(rf"(?m)^([ \t]*{re.escape(name)}[ \t]*)\{{", body)
        if not match:
            continue
        brace = body.find("{", match.start())
        depth = 1
        end = brace + 1
        while end < len(body) and depth:
            if body[end] == "{": depth += 1
            elif body[end] == "}": depth -= 1
            end += 1
        if depth:
            raise DataCentreWorkflowError(f"Malformed {name} function-object block.")
        block = body[brace + 1:end - 1]
        if not re.search(r"(?m)^\s*executeControl\s+", block):
            block = "\n    executeControl  writeTime;" + block
        if not re.search(r"(?m)^\s*writeControl\s+", block):
            block = "\n    writeControl    writeTime;" + block
        body = body[:brace + 1] + block + body[end - 1:]
    return body

def prepare_initial_run(
    project_root: str | Path,
    *,
    end_time: float | None = None,
    reserve_gib: float = 4.0,
    enable_rack_metrics: bool = True,
    gravity_vector: str | tuple[float, float, float] | list[float] | None = None,
    allow_unmodelled_rack_physics: bool = False,
) -> dict[str, Any]:
    """Prepare a clean 0-start working copy of the imported Data Centre case.

    Only ``system/``, ``constant/`` and ``0/`` are copied. The source case and
    historical time directories/postProcessing are left untouched. This creates
    a new transient baseline from the supplied initial fields.
    """
    import math as _math
    source = resolve_imported_source_case(project_root)
    root = Path(project_root).expanduser().resolve()
    source_integrity = verify_imported_source_hashes(root, source)
    if source_integrity["status"] == "changed":
        raise DataCentreWorkflowError(
            "The registered Data Centre source has changed since import. "
            "Review/re-import the source before preparing a run. "
            f"Changed files: {source_integrity['changed']}; missing: {source_integrity['missing']}"
        )
    source_info = inspect_case(source)
    confirmed_gravity = _parse_vector3(gravity_vector)
    for directory in ("system", "constant", "0"):
        if not (source / directory).is_dir():
            raise DataCentreWorkflowError(f"Source case is missing required directory: {directory}/")
    if not (source / "system" / "controlDict").is_file():
        raise DataCentreWorkflowError("Source case has no system/controlDict.")
    control_source = (source / "system" / "controlDict").read_text(encoding="utf-8", errors="replace")
    raw_end = re.search(r"(?m)^\s*endTime\s+([^;]+);", re.sub(r"/\*.*?\*/", "", control_source, flags=re.DOTALL))
    source_end = float(raw_end.group(1).strip()) if raw_end else 8.0
    target_end = source_end if end_time is None else float(end_time)
    if not _math.isfinite(target_end) or target_end <= 0:
        raise DataCentreWorkflowError("The target end time must be a positive finite number.")
    if target_end <= float(source_info.get("start_time") or 0.0):
        raise DataCentreWorkflowError("The target end time must be greater than the initial time (0 s).")

    runs_root = root / "runs" / "openfoam"
    runs_root.mkdir(parents=True, exist_ok=True)
    estimated_bytes = sum(
        sum(item.stat().st_size for item in (source / name).rglob("*") if item.is_file())
        for name in ("system", "constant", "0")
    )
    free_bytes = shutil.disk_usage(runs_root).free
    reserve_bytes = int(max(0.0, reserve_gib) * 1024**3)
    if free_bytes < int(estimated_bytes * 1.15) + reserve_bytes:
        raise DataCentreWorkflowError(
            f"Insufficient disk space for isolated run copy: approx {estimated_bytes / 1024**3:.2f} GiB "
            f"plus {reserve_gib:.1f} GiB reserve; free {free_bytes / 1024**3:.2f} GiB."
        )

    run_id = "datacentre_v6_" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S_%fZ")
    run_dir = runs_root / run_id
    if run_dir.exists():
        raise DataCentreWorkflowError(f"Run directory already exists: {run_dir}")
    try:
        run_dir.mkdir(parents=True)
        for name in ("system", "constant", "0"):
            shutil.copytree(source / name, run_dir / name, symlinks=False)
        control_copy = run_dir / "system" / "controlDict"
        _set_control_entry(control_copy, "startFrom", "startTime")
        _set_control_entry(control_copy, "startTime", "0")
        _set_control_entry(control_copy, "endTime", format(target_end, ".12g"))
        metrics_setup = _inject_rack_metrics_functions(run_dir) if enable_rack_metrics else {
            "enabled": False, "reason": "disabled by user"
        }
        gravity_path = run_dir / "constant" / "g"
        source_gravity_present = gravity_path.is_file()
        gravity_source = "source_case" if source_gravity_present else "missing_engineer_confirmation_required"
        # An explicit engineer confirmation applies to this isolated run even when
        # the source case already contains a gravity field. Never mutate the source.
        if confirmed_gravity is not None:
            _write_gravity_field(gravity_path, confirmed_gravity)
            gravity_source = "engineer_confirmed_for_this_run"
        # ParaView's OpenFOAM reader recognises this conventional marker.
        (run_dir / "PEx_DataCentre_v6.foam").write_text("", encoding="utf-8")

        import_manifest = _read_json(root / "import" / "import-manifest.json")
        hashes = import_manifest.get("source_hashes_sha256", {})
        run_manifest = {
            "schema_version": "1.1",
            "platform": "PEx",
            "workflow": "datacentre-v6-end-to-end",
            "run_id": run_id,
            "project_root": str(root),
            "run_dir": str(run_dir),
            "source_case": str(source),
            "source_case_read_only": True,
            "source_case_hashes_sha256": hashes,
            "source_case_config_hashes": {},
            "execution_mode": "native_existing_openfoam_case",
            "solver_input_generated_from_pex_model": False,
            "application": source_info["application"],
            "solver_module": source_info.get("solver_module"),
            "target_end_time": target_end,
            "source_start_time": source_info.get("start_time"),
            "start_from": "startTime",
            "started_utc": None,
            "completed_utc": None,
            "returncode": None,
            "state": "prepared",
            "copy_components": ["system", "constant", "0"],
            "copy_bytes": estimated_bytes,
            "rack_metrics_functions": metrics_setup,
            "source_integrity": source_integrity,
            "gravity": {
                "vector_m_s2": list(confirmed_gravity) if confirmed_gravity else None,
                "source": gravity_source,
                "source_case_g_present": (source / "constant" / "g").is_file(),
                "run_copy_overridden_by_confirmation": confirmed_gravity is not None,
            },
            "allow_unmodelled_rack_physics": bool(allow_unmodelled_rack_physics),
            "mesh_audit": None,
            "solver_preflight": None,
            "warnings": [
                "This run uses the existing OpenFOAM case dictionaries; PEx did not generate a new solver deck.",
                "Rack resistance coefficients and fan-system performance must be confirmed from source physics before interpreting results as a validated design.",
                "The existing polyMesh is audited and reused; mesh regeneration is not attempted when the snappyHexMeshDict references STL surfaces absent from constant/triSurface. Historical v4/v5 STL files are not substituted.",
            ],
        }
        # Hash the copied case's small, controlling files for run provenance.
        for rel in (
            "system/controlDict", "system/fvSchemes", "system/fvSolution",
            "system/blockMeshDict", "system/createZonesDict", "system/createPatchDict",
            "system/snappyHexMeshDict", "system/fvModels", "system/fvOptions",
            "constant/physicalProperties", "constant/g", "constant/momentumTransport",
            "constant/turbulenceProperties", "constant/thermophysicalTransport",
            "constant/fvModels", "constant/fvOptions", "constant/porosityProperties",
            "constant/polyMesh/boundary", "constant/polyMesh/cellZones",
            "0/U", "0/T", "0/p", "0/p_rgh", "0/k", "0/epsilon",
        ):
            path = source / rel
            if path.is_file():
                run_manifest["source_case_config_hashes"][rel] = _sha256(path)
        (run_dir / "run.json").write_text(json.dumps(run_manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        (run_dir / "status.json").write_text(json.dumps({
            "run_id": run_id, "state": "prepared", "updated_utc": _utc_now(),
            "message": "Isolated initial-condition working copy created; original case untouched.",
        }, indent=2) + "\n", encoding="utf-8")
    except Exception:
        shutil.rmtree(run_dir, ignore_errors=True)
        raise
    return {
        "run_id": run_id,
        "run_dir": str(run_dir),
        "source_case": str(source),
        "target_end_time": target_end,
        "copy_bytes": estimated_bytes,
        "available_disk_bytes": free_bytes,
        "rack_metrics_functions": metrics_setup,
        "source_integrity": source_integrity,
        "gravity": {"vector_m_s2": list(confirmed_gravity) if confirmed_gravity else None, "source": gravity_source},
    }


def _parse_top_level_blocks(text: str) -> dict[str, str]:
    """Return simple top-level OpenFOAM dictionary block bodies."""
    cleaned = re.sub(r"/\*.*?\*/", "", text, flags=re.DOTALL)
    cleaned = re.sub(r"//.*?$", "", cleaned, flags=re.MULTILINE)
    blocks: dict[str, str] = {}
    pattern = re.compile(r"(?m)^\s*([A-Za-z_][A-Za-z0-9_]*)\s*\{")
    for match in pattern.finditer(cleaned):
        name = match.group(1)
        # Do not let a nested block be treated as top-level.
        prefix = cleaned[:match.start()]
        if prefix.count("{") != prefix.count("}"):
            continue
        start = cleaned.find("{", match.start()) + 1
        depth = 1
        index = start
        while index < len(cleaned) and depth:
            if cleaned[index] == "{":
                depth += 1
            elif cleaned[index] == "}":
                depth -= 1
            index += 1
        if depth == 0:
            blocks[name] = cleaned[start:index - 1]
    return blocks


def _parse_cell_zone_labels(path: Path, max_cells: int | None) -> tuple[dict[str, dict[str, Any]], list[str]]:
    """Read ASCII or common OpenFOAM binary cellZone label lists.

    OpenFOAM Foundation 14 Linux installations commonly use 32-bit labels.
    We infer width and byte order by range/uniqueness checks when the binary
    header does not carry an explicit ``arch`` declaration.
    """
    if not path.is_file():
        return {}, ["constant/polyMesh/cellZones is missing"]
    raw = path.read_bytes()
    pattern = re.compile(rb"(?m)^\s*([A-Za-z_][A-Za-z0-9_]*)\s*\{\s*cellLabels\s+List<label>\s+(\d+)\s*\(")
    zones: dict[str, dict[str, Any]] = {}
    errors: list[str] = []
    for match in pattern.finditer(raw):
        name = match.group(1).decode("ascii", errors="replace")
        count = int(match.group(2))
        offset = match.end()
        entry: dict[str, Any] = {"cell_count": count, "index_audit": "not_checked"}
        if count <= 0:
            errors.append(f"Cell zone {name} has no cells.")
            zones[name] = entry
            continue
        # ASCII list: bytes until the next closing parenthesis contain integers.
        ascii_end = raw.find(b")", offset)
        ascii_payload = raw[offset:ascii_end] if ascii_end >= 0 else b""
        ascii_text = ascii_payload.decode("ascii", errors="ignore")
        ascii_values = re.findall(rb"[-+]?\d+", ascii_text.encode("ascii"))
        labels: list[int] | None = None
        if len(ascii_values) == count:
            try:
                labels = [int(value) for value in ascii_values]
            except ValueError:
                labels = None
        if labels is None:
            candidates: list[list[int]] = []
            for width in (4, 8):
                end = offset + count * width
                if end > len(raw):
                    continue
                block = raw[offset:end]
                for endian in ("<", ">"):
                    try:
                        values = list(struct.unpack(endian + ("i" if width == 4 else "q") * count, block))
                    except struct.error:
                        continue
                    if len(set(values)) != count:
                        continue
                    if min(values) < 0:
                        continue
                    if max_cells is not None and max(values) >= max_cells:
                        continue
                    candidates.append(values)
            if candidates:
                labels = candidates[0]
                entry["index_audit"] = "binary_labels_decoded"
        if labels is not None:
            if len(set(labels)) != len(labels):
                errors.append(f"Cell zone {name} contains duplicate cell labels.")
            if max_cells is not None and any(value < 0 or value >= max_cells for value in labels):
                errors.append(f"Cell zone {name} contains cell labels outside [0, {max_cells}).")
            entry["index_audit"] = "labels_decoded"
            entry["minimum_cell_label"] = min(labels)
            entry["maximum_cell_label"] = max(labels)
            entry["_labels"] = labels
        zones[name] = entry
    if not zones:
        errors.append("No cell zone headers could be read from constant/polyMesh/cellZones.")

    # Detect overlaps when the source binary label lists could be decoded.
    seen: dict[int, str] = {}
    all_decoded = all("_labels" in item for item in zones.values())
    if all_decoded:
        for name, item in zones.items():
            for label in item.pop("_labels"):
                if label in seen:
                    errors.append(f"Cell overlap: cell {label} occurs in both {seen[label]} and {name}.")
                else:
                    seen[label] = name
    else:
        for item in zones.values():
            item.pop("_labels", None)
    for item in zones.values():
        item.setdefault("index_audit", "counts_only")
    return zones, errors


def _block_mesh_cell_count(path: Path) -> int | None:
    if not path.is_file():
        return None
    text = re.sub(r"/\*.*?\*/", "", path.read_text(encoding="utf-8", errors="replace"), flags=re.DOTALL)
    match = re.search(r"\bhex\s*\([^)]*\)\s*\(\s*(\d+)\s+(\d+)\s+(\d+)\s*\)", text)
    if not match:
        return None
    return math.prod(int(match.group(index)) for index in (1, 2, 3))


def _patch_metadata(path: Path) -> dict[str, dict[str, Any]]:
    if not path.is_file():
        return {}
    text = path.read_text(encoding="utf-8", errors="replace")
    blocks = _parse_top_level_blocks(text)
    output: dict[str, dict[str, Any]] = {}
    for name, body in blocks.items():
        type_match = re.search(r"(?m)^\s*type\s+(\w+)\s*;", body)
        faces_match = re.search(r"(?m)^\s*nFaces\s+(\d+)\s*;", body)
        if type_match or faces_match:
            output[name] = {
                "type": type_match.group(1) if type_match else None,
                "n_faces": int(faces_match.group(1)) if faces_match else None,
            }
    return output



def _parse_mesh_quality(output: str) -> dict[str, Any]:
    """Extract common checkMesh quality metrics without imposing universal limits."""
    patterns = {
        "max_non_orthogonality_deg": [r"Max non-orthogonality\s*=\s*([-+0-9.eE]+)", r"Mesh non-orthogonality Max:\s*([-+0-9.eE]+)"],
        "max_skewness": [r"Max skewness\s*=\s*([-+0-9.eE]+)", r"Mesh max skewness\s*=\s*([-+0-9.eE]+)"],
        "max_aspect_ratio": [r"Max aspect ratio\s*=\s*([-+0-9.eE]+)", r"Mesh max aspect ratio\s*=\s*([-+0-9.eE]+)"],
        "min_cell_volume_m3": [r"Min volume\s*=\s*([-+0-9.eE]+)", r"Minimum cell volume\s*=\s*([-+0-9.eE]+)"],
        "max_cell_volume_m3": [r"Max volume\s*=\s*([-+0-9.eE]+)", r"Maximum cell volume\s*=\s*([-+0-9.eE]+)"],
    }
    result: dict[str, Any] = {}
    for key, candidates in patterns.items():
        for pattern in candidates:
            match = re.search(pattern, output, re.IGNORECASE)
            if match:
                try:
                    result[key] = float(match.group(1))
                except ValueError:
                    pass
                break
    cells = re.search(r"(?im)^\s*(?:cells|nCells)\s*[:=]\s*(\d+)", output)
    if cells:
        result["cell_count"] = int(cells.group(1))
    return result

def audit_mesh(
    run_dir: str | Path,
    *,
    execute_check_mesh: bool = True,
    timeout: int = 1800,
) -> dict[str, Any]:
    """Audit mesh files, named physical zones/patches and optional checkMesh evidence."""
    run = Path(run_dir).expanduser().resolve()
    if not (run / "run.json").is_file():
        raise DataCentreWorkflowError(f"Not a PEx-managed run directory: {run}")
    case_info = inspect_case(run)
    required_mesh_files = ["points", "faces", "owner", "neighbour", "boundary"]
    poly_mesh = run / "constant" / "polyMesh"
    missing_mesh_files = [name for name in required_mesh_files if not (poly_mesh / name).is_file()]
    block_cells = _block_mesh_cell_count(run / "system" / "blockMeshDict")
    zones, zone_errors = _parse_cell_zone_labels(poly_mesh / "cellZones", block_cells)
    required_zones = [f"rack{i}" for i in range(1, 7)]
    missing_zones = [name for name in required_zones if name not in zones]
    if missing_zones:
        zone_errors.append("Missing expected rack cell zones: " + ", ".join(missing_zones))
    for zone_name in required_zones:
        item = zones.get(zone_name)
        if item and item.get("index_audit") != "labels_decoded":
            zone_errors.append(f"Rack zone {zone_name} labels could not be fully decoded; disjointness and cell-index bounds are not verified.")

    patch_info = _patch_metadata(poly_mesh / "boundary")
    required_patches = ["coldAisleSupply", "hotReturnA", "hotReturnB"]
    missing_patches = [name for name in required_patches if name not in patch_info]
    patch_errors = [f"Missing required boundary patch: {name}" for name in missing_patches]
    for name in required_patches:
        if name in patch_info and (patch_info[name].get("n_faces") or 0) <= 0:
            patch_errors.append(f"Required boundary patch {name} has no faces.")

    check_result: dict[str, Any] | None = None
    check_error = None
    if execute_check_mesh and not missing_mesh_files:
        log = run / "logs" / "checkMesh.log"
        try:
            check_result = run_check_mesh(
                run, log, timeout=timeout,
                extra_args=["-allTopology", "-allGeometry"],
            )
        except OpenFOAMError as exc:
            check_error = str(exc)
    elif execute_check_mesh:
        check_error = "checkMesh not run because required polyMesh files are missing."

    blocking: list[str] = []
    blocking.extend(f"Missing mesh file: constant/polyMesh/{name}" for name in missing_mesh_files)
    blocking.extend(zone_errors)
    blocking.extend(patch_errors)
    if execute_check_mesh and (check_result is None or not check_result.get("mesh_ok")):
        blocking.append(check_error or "checkMesh did not report 'Mesh OK'.")

    result = {
        "schema_version": "1.0",
        "created_utc": _utc_now(),
        "run_id": _read_json(run / "run.json").get("run_id"),
        "mesh_complete": not missing_mesh_files,
        "block_mesh_expected_cells": block_cells,
        "missing_mesh_files": missing_mesh_files,
        "cell_zones": {name: {key: value for key, value in item.items() if not key.startswith("_")} for name, item in zones.items()},
        "required_cell_zones": required_zones,
        "patches": patch_info,
        "required_patches": required_patches,
        "check_mesh": ({key: value for key, value in check_result.items() if key != "output"} if check_result else None),
        "mesh_quality_metrics": _parse_mesh_quality(check_result.get("output", "")) if check_result else {},
        "check_mesh_error": check_error,
        "blocking_findings": blocking,
        "status": "pass" if not blocking else "blocked",
        "interpretation": [
            "Cell-zone counts and disjointness are checked against the existing mesh cellZones file when its labels can be decoded.",
            "Required patch names and face counts are checked from polyMesh/boundary.",
            "checkMesh was requested with full topology/geometry checks; parsed metrics are reported without universal pass limits.",
            "checkMesh consistency is not equivalent to solver-specific mesh quality, grid independence or physical validation.",
            "No mesh is regenerated by this audit.",
        ],
    }
    (run / "mesh-audit.json").write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    run_manifest = _read_json(run / "run.json")
    run_manifest["mesh_audit"] = {key: value for key, value in result.items() if key not in {"cell_zones", "patches"}}
    (run / "run.json").write_text(json.dumps(run_manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    _write_status(run, "mesh_audited" if result["status"] == "pass" else "blocked", "Mesh audit complete.", details={"mesh_audit": result["status"]})
    return result


def _remove_foam_comments(text: str) -> str:
    """Remove OpenFOAM block and line comments for conservative inspection."""
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.DOTALL)
    return re.sub(r"//.*?$", "", text, flags=re.MULTILINE)


def _field_boundary_types(field_path: Path) -> dict[str, str]:
    """Return boundary patch -> condition type from an OpenFOAM field file."""
    if not field_path.is_file():
        return {}
    top = _parse_top_level_blocks(field_path.read_text(encoding="utf-8", errors="replace"))
    boundary_body = top.get("boundaryField")
    if boundary_body is None:
        return {}
    output: dict[str, str] = {}
    for patch, body in _parse_top_level_blocks(boundary_body).items():
        type_match = re.search(r"(?m)^\s*type\s+([^;]+);", body)
        if type_match:
            output[patch] = type_match.group(1).strip().strip('"')
    return output


def _active_physics_configuration(run: Path) -> dict[str, Any]:
    """Inspect active source dictionaries for porous and energy source models.

    This is a conservative recogniser, not a full OpenFOAM dictionary parser.
    A positive result is still surfaced as a mapping-review item.
    """
    candidate_paths = [
        run / "constant" / "fvModels",
        run / "constant" / "fvOptions",
        run / "system" / "fvModels",
        run / "system" / "fvOptions",
        run / "constant" / "porosityProperties",
        run / "constant" / "momentumTransport",
    ]
    documents: dict[str, str] = {}
    for path in candidate_paths:
        if path.is_file():
            documents[str(path.relative_to(run))] = _remove_foam_comments(
                path.read_text(encoding="utf-8", errors="replace")
            )
    combined = "\n".join(documents.values())
    porous_patterns = (
        r"explicitPorositySource", r"DarcyForchheimer", r"porosityModel",
        r"porosityProperties", r"porousZone", r"porositySource",
    )
    heat_patterns = (
        r"heatSource", r"energySource", r"scalarSemiImplicitSource",
        r"semiImplicitSource", r"heatGeneration", r"powerDensity",
    )
    porous_matches = [pattern for pattern in porous_patterns if re.search(pattern, combined, re.IGNORECASE)]
    heat_matches = [pattern for pattern in heat_patterns if re.search(pattern, combined, re.IGNORECASE)]
    rack_names = [f"rack{i}" for i in range(1, 7)]
    rack_references = [name for name in rack_names if re.search(rf"\b{name}\b", combined, re.IGNORECASE)]
    return {
        "active_dictionary_files": list(documents),
        "porous_model_detected": bool(porous_matches),
        "porous_model_signatures": porous_matches,
        "heat_source_detected": bool(heat_matches),
        "heat_source_signatures": heat_matches,
        "rack_zone_references": rack_references,
        "all_six_racks_referenced": len(rack_references) == 6,
    }


def _snappy_geometry_inputs(run: Path) -> dict[str, Any]:
    """Report whether snappyHexMesh STL references are present in this case."""
    dictionary = run / "system" / "snappyHexMeshDict"
    if not dictionary.is_file():
        return {"dictionary_present": False, "references": [], "missing": []}
    text = _remove_foam_comments(dictionary.read_text(encoding="utf-8", errors="replace"))
    references = re.findall(r"(?m)^\s*file\s+\"([^\"]+)\"\s*;", text)
    geometry_root = run / "constant" / "triSurface"
    missing = [name for name in references if not (geometry_root / name).is_file()]
    return {
        "dictionary_present": True,
        "geometry_directory": str(geometry_root),
        "references": references,
        "missing": missing,
        "rebuild_ready": bool(references) and not missing,
    }


def _native_mapping_report(run: Path, case: dict[str, Any], metadata: dict[str, Any]) -> dict[str, Any]:
    """Report solver-native field/patch and model mapping coverage."""
    required_patches = ("coldAisleSupply", "hotReturnA", "hotReturnB")
    required_fields = ("U", "T", "p", "p_rgh")
    field_mapping: dict[str, Any] = {}
    errors: list[str] = []
    warnings: list[str] = []
    for field in required_fields:
        path = run / "0" / field
        patch_types = _field_boundary_types(path)
        missing = [patch for patch in required_patches if patch not in patch_types]
        field_mapping[field] = {"file_present": path.is_file(), "patch_types": patch_types, "missing_required_patches": missing}
        if not path.is_file():
            errors.append(f"Required field file is missing: 0/{field}.")
        if missing:
            errors.append(f"Field 0/{field} does not define required patches: {', '.join(missing)}.")
    cell_zone_path = run / "constant" / "polyMesh" / "cellZones"
    zones, zone_errors = _parse_cell_zone_labels(cell_zone_path, _block_mesh_cell_count(run / "system" / "blockMeshDict"))
    expected_racks = [f"rack{i}" for i in range(1, 7)]
    missing_racks = [name for name in expected_racks if name not in zones]
    if missing_racks:
        errors.append("Native case is missing imported rack cell zones: " + ", ".join(missing_racks) + ".")
    if zone_errors:
        errors.extend(zone_errors)

    physical_path = run / "constant" / "physicalProperties"
    physical_text = _remove_foam_comments(physical_path.read_text(encoding="utf-8", errors="replace")) if physical_path.is_file() else ""
    is_boussinesq = bool(re.search(r"\bBoussinesq\b", physical_text, re.IGNORECASE))
    gravity_path = run / "constant" / "g"
    gravity_present = gravity_path.is_file()
    if is_boussinesq and not gravity_present:
        errors.append("Boussinesq/p_rgh case has no constant/g. Confirm gravity direction and supply --gravity-vector before execution.")
    elif gravity_present:
        gravity_text = _remove_foam_comments(gravity_path.read_text(encoding="utf-8", errors="replace"))
        gravity_match = re.search(
            r"value\s+(?:uniform\s+)?\(\s*([-+0-9.eE]+)\s+([-+0-9.eE]+)\s+([-+0-9.eE]+)\s*\)\s*;",
            gravity_text,
        )
        gravity_vector = None
        if gravity_match:
            try:
                gravity_vector = tuple(float(gravity_match.group(index)) for index in (1, 2, 3))
            except ValueError:
                gravity_vector = None
        if (
            gravity_vector is None
            or not all(math.isfinite(component) for component in gravity_vector)
            or math.isclose(math.sqrt(sum(component * component for component in gravity_vector)), 0.0)
        ):
            errors.append("constant/g exists but does not contain a recognised finite, non-zero 3-component gravity vector; inspect it manually.")

    snappy_inputs = _snappy_geometry_inputs(run)
    if snappy_inputs.get("missing"):
        warnings.append(
            "Mesh rebuild from the supplied snappyHexMeshDict is not ready because these referenced surfaces are absent from constant/triSurface: "
            + ", ".join(snappy_inputs["missing"])
            + ". PEx will only audit/use the existing polyMesh; historical v4/v5 rack STL files are not substituted."
        )

    transport_files = [
        run / "constant" / "momentumTransport",
        run / "constant" / "turbulenceProperties",
        run / "constant" / "thermophysicalTransport",
    ]
    present_transport = [str(path.relative_to(run)) for path in transport_files if path.is_file()]
    if not present_transport:
        warnings.append("No momentumTransport/turbulenceProperties/thermophysicalTransport dictionary was found in the copied bundle. Confirm the full installed source case contains the solver-version-appropriate transport/turbulence configuration before relying on solver execution.")

    physics = _active_physics_configuration(run)
    if not physics["porous_model_detected"]:
        if metadata.get("allow_unmodelled_rack_physics"):
            warnings.append("DIAGNOSTIC BASELINE: no active porous-resistance model was detected. Rack cell zones are present, but this run does not model calibrated porous resistance.")
        else:
            errors.append("No active porous-resistance source was detected in fvModels/fvOptions/porosityProperties. Supply and review rack resistance, or explicitly authorise a diagnostic baseline.")
    elif not physics["all_six_racks_referenced"]:
        warnings.append("A porous-resistance declaration was detected, but the inspected dictionaries do not explicitly reference all six rack zones. Review zone-to-source mapping.")

    if not physics["heat_source_detected"]:
        if metadata.get("allow_unmodelled_rack_physics"):
            warnings.append("DIAGNOSTIC BASELINE: no active rack heat-source model was detected. The 1 kW/rack values in the geometry manifest are metadata only and are not applied by this run.")
        else:
            errors.append("No active rack heat-source model was detected in fvModels/fvOptions. Imported 1 kW/rack metadata is not automatically applied to the solver; configure and review the source term or explicitly authorise a diagnostic baseline.")

    if case.get("application") != "foamRun" or case.get("solver_module") != "fluid":
        errors.append("The imported native mapping currently supports OpenFOAM Foundation foamRun with the fluid module; this case declares a different solver contract.")
    if not case.get("solver_executable"):
        errors.append("The declared OpenFOAM executable is not available in the active environment.")

    return {
        "status": "pass" if not errors else "blocked",
        "solver_contract": "foamRun -solver fluid -case <isolated-run-directory>",
        "solver_mapping_source": "existing OpenFOAM native case; no solver deck generated from PEx model",
        "required_fields": list(required_fields),
        "required_patches": list(required_patches),
        "field_patch_mapping": field_mapping,
        "rack_cell_zones": {name: {key: value for key, value in item.items() if not key.startswith("_")} for name, item in zones.items()},
        "gravity": {"boussinesq": is_boussinesq, "field_present": gravity_present, "record": metadata.get("gravity")},
        "rack_physics": physics,
        "transport_dictionaries": present_transport,
        "mesh_rebuild_inputs": snappy_inputs,
        "errors": errors,
        "warnings": warnings,
    }


def solver_preflight(run_dir: str | Path) -> dict[str, Any]:
    """Check solver, field, patch, mesh and physics readiness before execution."""
    run = Path(run_dir).expanduser().resolve()
    manifest_path = run / "run.json"
    if not manifest_path.is_file():
        raise DataCentreWorkflowError(f"Not a PEx-managed run directory: {run}")
    metadata = _read_json(manifest_path)
    case = inspect_case(run)
    blockers: list[str] = []
    warnings: list[str] = []
    if metadata.get("execution_mode") != "native_existing_openfoam_case":
        blockers.append("Run is not marked as an existing native OpenFOAM case.")
    for rel in ("system/controlDict", "system/fvSchemes", "system/fvSolution", "constant/physicalProperties", "0/U", "0/T", "0/p_rgh"):
        if not (run / rel).is_file():
            blockers.append(f"Required native solver input is missing: {rel}")
    if not case.get("mesh_complete"):
        blockers.append("The complete OpenFOAM polyMesh is not present.")
    mesh_audit_path = run / "mesh-audit.json"
    if not mesh_audit_path.is_file():
        blockers.append("Mesh audit has not been run.")
    else:
        mesh_audit_data = _read_json(mesh_audit_path)
        if mesh_audit_data.get("status") != "pass":
            blockers.append("Mesh audit did not pass; resolve mesh findings before execution.")
    mapping = _native_mapping_report(run, case, metadata)
    blockers.extend(mapping["errors"])
    warnings.extend(mapping["warnings"])
    solver_version = None
    foam_version = shutil.which("foamVersion")
    if foam_version:
        try:
            version = subprocess.run([foam_version], cwd=run, capture_output=True, text=True, timeout=15, check=False)
            if version.returncode == 0:
                solver_version = (version.stdout or version.stderr).strip()[:300]
        except (OSError, subprocess.SubprocessError):
            pass
    if not solver_version:
        warnings.append("OpenFOAM distribution/version could not be independently queried with foamVersion; executable path and source-case mapping are still recorded.")
    result = {
        "schema_version": "1.1",
        "created_utc": _utc_now(),
        "run_id": metadata.get("run_id"),
        "status": "pass" if not blockers else "blocked",
        "execution_mode": "native existing-case execution",
        "solver_input_generated_from_pex_model": False,
        "solver": metadata.get("application"),
        "solver_module": metadata.get("solver_module"),
        "solver_contract": mapping["solver_contract"],
        "solver_executable": case.get("solver_executable"),
        "solver_version": solver_version,
        "case_controls": {key: case.get(key) for key in ("start_from", "start_time", "end_time", "delta_t", "write_control", "write_interval")},
        "native_mapping": mapping,
        "blockers": blockers,
        "warnings": warnings,
        "execution_class": "engineering_candidate" if not metadata.get("allow_unmodelled_rack_physics") else "diagnostic_baseline",
    }
    (run / "solver-preflight.json").write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    run_manifest = _read_json(manifest_path)
    run_manifest["solver_preflight"] = result
    (run / "run.json").write_text(json.dumps(run_manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    _write_status(run, "solver_ready" if not blockers else "blocked_solver_preflight", "Solver preflight complete.", details={"preflight": result["status"]})
    return result

def _write_status(run_dir: Path, state: str, message: str, *, details: dict[str, Any] | None = None) -> None:
    payload = {
        "run_id": run_dir.name,
        "state": state,
        "message": message,
        "updated_utc": _utc_now(),
        "details": details or {},
    }
    (run_dir / "status.json").write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def get_run_status(run_dir: str | Path) -> dict[str, Any]:
    run = Path(run_dir).expanduser().resolve()
    manifest_path = run / "run.json"
    if not manifest_path.is_file():
        raise DataCentreWorkflowError(f"Not a PEx-managed run directory: {run}")
    metadata = _read_json(manifest_path)
    status_path = run / "status.json"
    status = _read_json(status_path) if status_path.is_file() else {"state": metadata.get("state", "unknown")}
    log_path = run / "logs" / "foamRun.log"
    latest_time = None
    if log_path.is_file():
        text = log_path.read_text(encoding="utf-8", errors="replace")[-200_000:]
        matches = re.findall(r"(?m)^\s*Time\s*=\s*([-+0-9.eE]+)", text)
        if matches:
            latest_time = float(matches[-1])
    return {
        "run_id": metadata.get("run_id"),
        "run_dir": str(run),
        "state": status.get("state") or metadata.get("state"),
        "manifest_state": metadata.get("state"),
        "status": status,
        "latest_logged_time": latest_time,
        "target_end_time": metadata.get("target_end_time"),
        "pid": metadata.get("pid"),
    }


def cancel_run(run_dir: str | Path) -> dict[str, Any]:
    """Request graceful cancellation of an active run process."""
    import signal
    run = Path(run_dir).expanduser().resolve()
    metadata = _read_json(run / "run.json")
    if metadata.get("state") != "running":
        raise DataCentreWorkflowError(f"Run is not active (state={metadata.get('state')}).")
    pid = metadata.get("pid")
    if not isinstance(pid, int) or pid <= 1:
        raise DataCentreWorkflowError("Run manifest has no valid process ID.")
    cancel_marker = run / ".cancel-requested"
    cancel_marker.write_text(json.dumps({"requested_utc": _utc_now(), "pid": pid}, indent=2) + "\n", encoding="utf-8")
    try:
        if os.name == "posix":
            os.killpg(pid, signal.SIGINT)
        else:
            os.kill(pid, signal.SIGINT)
    except ProcessLookupError:
        cancel_marker.unlink(missing_ok=True)
        raise DataCentreWorkflowError("Solver process is no longer running.")
    except OSError as exc:
        cancel_marker.unlink(missing_ok=True)
        raise DataCentreWorkflowError(f"Cannot send cancellation signal: {exc}") from exc
    _write_status(run, "cancelling", "Graceful interruption requested.", details={"pid": pid})
    return {"run_id": metadata.get("run_id"), "pid": pid, "state": "cancelling"}


def _svg_rack_chart(metrics: list[dict[str, Any]], target: Path) -> None:
    """Create a standalone rack temperature comparison chart (SVG, no plotting dependency)."""
    if not metrics:
        return
    width, height = 1000, 520
    left, right, top, bottom = 90, 930, 75, 420
    values = [float(item["volume_average_temperature_C"]) for item in metrics]
    low, high = min(values), max(values)
    if math.isclose(low, high):
        low -= 0.5
        high += 0.5
    pad = (high - low) * 0.12
    low -= pad
    high += pad
    chart = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
        '<rect width="100%" height="100%" fill="#ffffff"/>',
        '<text x="500" y="35" text-anchor="middle" font-family="Arial" font-size="24" font-weight="bold">Rack volume-average temperature</text>',
        f'<line x1="{left}" y1="{top}" x2="{left}" y2="{bottom}" stroke="#283747" stroke-width="2"/>',
        f'<line x1="{left}" y1="{bottom}" x2="{right}" y2="{bottom}" stroke="#283747" stroke-width="2"/>',
        f'<text x="28" y="250" transform="rotate(-90 28 250)" text-anchor="middle" font-family="Arial" font-size="15">Temperature (°C)</text>',
    ]
    for tick in range(5):
        value = low + (high - low) * tick / 4
        y = bottom - (value - low) / (high - low) * (bottom - top)
        chart.append(f'<line x1="{left}" y1="{y:.1f}" x2="{right}" y2="{y:.1f}" stroke="#e1e6eb"/>')
        chart.append(f'<text x="{left - 12}" y="{y + 5:.1f}" text-anchor="end" font-family="Arial" font-size="13">{value:.2f}</text>')
    slot = (right - left) / len(metrics)
    for index, item in enumerate(metrics):
        value = float(item["volume_average_temperature_C"])
        x = left + slot * (index + 0.5)
        y = bottom - (value - low) / (high - low) * (bottom - top)
        chart.append(f'<line x1="{x:.1f}" y1="{bottom}" x2="{x:.1f}" y2="{y:.1f}" stroke="#087ea4" stroke-width="16"/>')
        chart.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="7" fill="#102a43"/>')
        chart.append(f'<text x="{x:.1f}" y="{bottom + 25}" text-anchor="middle" font-family="Arial" font-size="14">{html.escape(str(item["rack"]))}</text>')
        chart.append(f'<text x="{x:.1f}" y="{y - 14:.1f}" text-anchor="middle" font-family="Arial" font-size="13">{value:.2f}</text>')
    chart.append('<text x="500" y="490" text-anchor="middle" font-family="Arial" font-size="13">Latest available volume-average values; not rack inlet temperatures.</text>')
    chart.append("</svg>")
    target.write_text("\n".join(chart), encoding="utf-8")


def generate_engineering_report(project_root: str | Path, run_dir: str | Path) -> dict[str, Any]:
    """Generate provenance-backed JSON, Markdown and HTML run reports."""
    root = Path(project_root).expanduser().resolve()
    run = Path(run_dir).expanduser().resolve()
    if not run.is_dir() or not (run / "run.json").is_file():
        raise DataCentreWorkflowError(f"Not a PEx-managed Data Centre run: {run}")
    if not run.is_relative_to((root / "runs" / "openfoam").resolve()):
        raise DataCentreWorkflowError("Run directory must be inside this project's runs/openfoam directory.")
    metadata = _read_json(run / "run.json")
    results = None
    results_error = None
    if (run / "logs" / "foamRun.log").is_file():
        try:
            results = inspect_results(run)["report"]
        except (OpenFOAMError, OSError, ValueError, json.JSONDecodeError) as exc:
            results_error = str(exc)
    else:
        results_error = "Solver log is not present; execution results have not been collected."

    engineering = None
    engineering_error = None
    try:
        engineering = inspect_engineering_results(run)["report"]
    except (EngineeringResultsError, OSError, ValueError, json.JSONDecodeError) as exc:
        engineering_error = str(exc)

    mesh_audit = _read_json(run / "mesh-audit.json") if (run / "mesh-audit.json").is_file() else None
    # The run lifecycle is authoritative for whether the mesh gate blocked
    # execution. Preserve the underlying audit result but reconcile contradictory
    # records so a report can never present a blocked mesh gate as PASS.
    if metadata.get("state") == "blocked_mesh":
        if mesh_audit is None:
            mesh_audit = {
                "status": "blocked",
                "blocking_findings": ["Run manifest state is blocked_mesh; no mesh-audit.json was recorded."],
                "status_reconciled_from_run_state": True,
            }
        elif mesh_audit.get("status") != "blocked":
            previous_status = mesh_audit.get("status")
            mesh_audit = dict(mesh_audit)
            findings = list(mesh_audit.get("blocking_findings") or [])
            findings.append(
                f"Run manifest state is blocked_mesh but the stored mesh audit says {previous_status!r}; treat this gate as blocked pending reconciliation."
            )
            mesh_audit["status"] = "blocked"
            mesh_audit["recorded_status_before_reconciliation"] = previous_status
            mesh_audit["blocking_findings"] = findings
            mesh_audit["status_reconciled_from_run_state"] = True
    solver_preflight_data = _read_json(run / "solver-preflight.json") if (run / "solver-preflight.json").is_file() else None
    rack_metrics = engineering.get("rack_metrics", []) if engineering else []
    report_dir = root / "reports" / "datacentre" / str(metadata.get("run_id") or run.name)
    report_dir.mkdir(parents=True, exist_ok=True)
    rack_chart = report_dir / "rack-temperature.svg"
    if rack_metrics:
        _svg_rack_chart(rack_metrics, rack_chart)

    summary = {
        "schema_version": "1.0",
        "product": "PEx",
        "project": root.name,
        "run_id": metadata.get("run_id"),
        "generated_utc": _utc_now(),
        "run_state": metadata.get("state"),
        "execution_mode": metadata.get("execution_mode"),
        "solver_input_generated_from_pex_model": metadata.get("solver_input_generated_from_pex_model"),
        "solver": metadata.get("application"),
        "solver_module": metadata.get("solver_module"),
        "target_end_time_s": metadata.get("target_end_time"),
        "mesh_audit": mesh_audit,
        "solver_preflight": solver_preflight_data,
        "solver_results": results,
        "engineering_results": engineering,
        "results_collection_error": results_error,
        "engineering_collection_error": engineering_error,
        "limitations": metadata.get("warnings", []),
        "source_case": metadata.get("source_case"),
        "source_case_read_only": metadata.get("source_case_read_only"),
        "source_case_hashes_sha256": metadata.get("source_case_config_hashes", {}),
        "gravity": metadata.get("gravity"),
        "allow_unmodelled_rack_physics": metadata.get("allow_unmodelled_rack_physics", False),
        "visualisation": metadata.get("visualisation"),
        "artifacts": {},
    }
    for candidate in (
        run / "results.json", run / "engineering_results.json", run / "residuals.svg",
        run / "residuals.csv", run / "rack_metrics.csv", run / "thermal_boundary.csv",
        run / "rack_mass_balance.csv", run / "mesh-audit.json", run / "solver-preflight.json",
        run / "solver-mapping.json",
    ):
        if candidate.is_file():
            summary["artifacts"][candidate.name] = os.path.relpath(candidate, report_dir)
    visualisation_files = []
    visualisation_dir = run / "visualisation"
    if visualisation_dir.is_dir():
        for candidate in sorted(visualisation_dir.glob("*.png")):
            rel = os.path.relpath(candidate, report_dir)
            summary["artifacts"][candidate.name] = rel
            visualisation_files.append({"name": candidate.name, "path": rel})
        for candidate in (visualisation_dir / "datacentre_v6_results.pvsm", visualisation_dir / "render_datacentre_views.py", visualisation_dir / "pvpython-render.log"):
            if candidate.is_file():
                summary["artifacts"][candidate.name] = os.path.relpath(candidate, report_dir)
    summary["visualisation_artifacts"] = visualisation_files
    if rack_chart.is_file():
        summary["artifacts"][rack_chart.name] = rack_chart.name

    json_path = report_dir / "report.json"
    json_path.write_text(json.dumps(summary, indent=2, ensure_ascii=False, allow_nan=False) + "\n", encoding="utf-8")

    lines = [
        f"# PEx Data Centre v6 — Engineering run report", "",
        f"- Run: `{metadata.get('run_id')}`",
        f"- State: **{metadata.get('state')}**",
        f"- Generated (UTC): {summary['generated_utc']}",
        f"- Solver: `{metadata.get('application')}` / `{metadata.get('solver_module')}`",
        f"- Execution mode: `{metadata.get('execution_mode')}`",
        f"- Solver deck generated from PEx model: **No** (existing native OpenFOAM case)",
        f"- Target end time: {metadata.get('target_end_time')} s", "",
        "## Mesh and solver readiness", "",
        f"- Mesh audit: **{mesh_audit.get('status') if mesh_audit else 'NOT RUN'}**",
        f"- Solver preflight: **{solver_preflight_data.get('status') if solver_preflight_data else 'NOT RUN'}**", "",
    ]
    if mesh_audit:
        lines += ["### Cell zones", "", "| Zone | Cells | Index audit |", "|---|---:|---|"]
        for name, item in mesh_audit.get("cell_zones", {}).items():
            lines.append(f"| {name} | {item.get('cell_count')} | {item.get('index_audit')} |")
        lines += ["", "### Boundary patches", "", "| Patch | Type | Faces |", "|---|---|---:|"]
        for name, item in mesh_audit.get("patches", {}).items():
            lines.append(f"| {name} | {item.get('type')} | {item.get('n_faces')} |")
        lines.append("")
        quality = mesh_audit.get("mesh_quality_metrics", {})
        if quality:
            lines += ["### checkMesh quality metrics", "", "| Metric | Value |", "|---|---:|"]
            for key, value in quality.items():
                lines.append(f"| {key} | {value} |")
            lines.append("")
    if solver_preflight_data:
        mapping = solver_preflight_data.get("native_mapping", {})
        lines += ["## Native solver mapping", "", f"- Mapping status: **{mapping.get('status', 'NOT AVAILABLE')}**", f"- Solver contract: `{solver_preflight_data.get('solver_contract')}`", f"- Independently queried version: `{solver_preflight_data.get('solver_version')}`", f"- Gravity record: `{metadata.get('gravity')}`", f"- Baseline without calibrated rack physics explicitly authorised: **{metadata.get('allow_unmodelled_rack_physics', False)}**", ""]
        for item in mapping.get("errors", []): lines.append(f"- BLOCKER: {item}")
        for item in mapping.get("warnings", []): lines.append(f"- WARNING: {item}")
        lines.append("")
    if results:
        lines += ["## Solver execution and convergence", "",
            f"- Validated completion: **{results.get('validated_completion')}**",
            f"- Return code: {results.get('returncode')}",
            f"- Latest written time: {results.get('latest_written_time')} s",
            f"- Normal OpenFOAM termination (`End`): {results.get('log_ended_normally')}",
            f"- Logged time steps: {results.get('logged_time_steps')}", "",
            "### Residual summary", "", "| Field | Samples | Last initial | Last final |", "|---|---:|---:|---:|"]
        for field, values in results.get("residual_summary", {}).items():
            lines.append(f"| {field} | {values.get('samples')} | {values.get('last_initial_residual'):.4e} | {values.get('last_final_residual'):.4e} |")
        lines.append("")
        if results.get("continuity", {}).get("last"):
            lines.append(f"- Last cumulative continuity error: {results['continuity']['last'].get('cumulative')}")
        if results.get("courant", {}).get("maximum_observed") is not None:
            lines.append(f"- Maximum observed Courant number: {results['courant']['maximum_observed']}")
    elif results_error:
        lines += ["## Solver execution and convergence", "", f"Results not collected: {results_error}", ""]
    if engineering:
        lines += ["## Rack engineering metrics", "",
            "The following temperatures are volume averages over each rack cell zone; they are not rack inlet temperatures.", "",
            "| Rack | Time (s) | T volume-average (°C) | |U| volume-average (m/s) |", "|---|---:|---:|---:|"]
        for item in rack_metrics:
            lines.append(f"| {item['rack']} | {item['time']:.6g} | {item['volume_average_temperature_C']:.4f} | {item['velocity_magnitude']:.6g} |")
        lines += ["", f"![Rack volume-average temperature]({rack_chart.name})", ""]
        lines += ["### Engineering interpretation notes", "", *[f"- {note}" for note in engineering.get("interpretation_notes", [])], ""]
    elif engineering_error:
        lines += ["## Rack engineering metrics", "", f"Not available: {engineering_error}", "",
            "PEx does not synthesize missing field-function outputs. Configure/verify the required function objects and rerun/post-process to collect rack values.", ""]
    lines += ["## Visualisation", "", f"- Render status: **{(metadata.get('visualisation') or {}).get('status', 'NOT RUN')}**"]
    for item in visualisation_files:
        lines.append(f"- [{item['name']}]({item['path']})")
    if (metadata.get("visualisation") or {}).get("state"):
        lines.append(f"- ParaView state: `{(metadata.get('visualisation') or {}).get('state')}`")
    lines += ["", "## Limitations and engineering status", "", *[f"- {warning}" for warning in metadata.get("warnings", [])], "",
        "A successful solver exit is not mesh independence or physical validation. This report separates execution evidence, mesh checks and engineering measurements. Review source model assumptions, porous resistance, fan data, gravity, boundary conditions and uncertainty before using results for design decisions.", "",
        "## Provenance and artifacts", "",
        f"- Registered source case: `{metadata.get('source_case')}`",
        f"- Source case read-only: {metadata.get('source_case_read_only')}",
        f"- Run directory: `{run}`", ""]
    md_path = report_dir / "report.md"
    md_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    # Self-contained local HTML report, with relative links to run evidence.
    def link(name: str) -> str:
        rel = summary["artifacts"].get(name)
        return f'<a href="{html.escape(rel)}">{html.escape(name)}</a>' if rel else "—"
    rack_rows = "".join(
        f"<tr><td>{html.escape(str(item['rack']))}</td><td>{item['time']:.5g}</td><td>{item['volume_average_temperature_C']:.4f}</td><td>{item['velocity_magnitude']:.6g}</td></tr>"
        for item in rack_metrics
    ) or '<tr><td colspan="4">Rack-specific function-object results not available.</td></tr>'
    residual_rows = "".join(
        f"<tr><td>{html.escape(field)}</td><td>{values['samples']}</td><td>{values['last_initial_residual']:.4e}</td><td>{values['last_final_residual']:.4e}</td></tr>"
        for field, values in (results or {}).get("residual_summary", {}).items()
    ) or '<tr><td colspan="4">Residual data not collected.</td></tr>'
    visualisation_gallery = "".join(
        f'<figure><img src="{html.escape(item["path"])}" alt="{html.escape(item["name"])}" style="width:100%;height:auto"><figcaption>{html.escape(item["name"])}</figcaption></figure>'
        for item in visualisation_files
    ) or "<p>No rendered screenshots are attached. Open the run's .foam marker in ParaView for interactive review.</p>"
    mesh_quality_rows = "".join(
        f"<tr><td>{html.escape(key)}</td><td>{html.escape(str(value))}</td></tr>"
        for key, value in (mesh_audit or {}).get("mesh_quality_metrics", {}).items()
    ) or '<tr><td colspan="2">No parsed checkMesh quality metrics.</td></tr>'
    native_mapping = (solver_preflight_data or {}).get("native_mapping", {})
    mapping_rows = "".join(
        f"<tr><td>{html.escape(field)}</td><td>{html.escape(', '.join(f'{name}: {kind}' for name, kind in details.get('patch_types', {}).items()))}</td><td>{html.escape(', '.join(details.get('missing_required_patches', [])) or 'None')}</td></tr>"
        for field, details in native_mapping.get("field_patch_mapping", {}).items()
    ) or '<tr><td colspan="3">Native field mapping not assessed.</td></tr>'
    mapping_findings = (native_mapping.get("errors", []) or []) + (native_mapping.get("warnings", []) or [])
    mapping_findings_html = "".join(f"<li>{html.escape(str(item))}</li>" for item in mapping_findings) or "<li>No native mapping findings recorded.</li>"
    diagnostic_banner = (
        '<div class="note"><b>DIAGNOSTIC BASELINE — NOT A CALIBRATED DESIGN CASE.</b> '
        'This run was explicitly authorised without active rack porous-resistance and/or rack heat-source models. '
        'The manifest heat loads are metadata only unless an active solver source term is configured. Do not use this run as a validated rack performance prediction.</div>'
        if metadata.get("allow_unmodelled_rack_physics") else ""
    )
    html_doc = f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>PEx Data Centre v6 Report</title><style>
    body{{font-family:Inter,Segoe UI,Arial,sans-serif;background:#f3f6fa;color:#172334;margin:0;padding:28px}}main{{max-width:1180px;margin:auto}}header{{background:#10253d;color:#fff;border-radius:14px;padding:26px 30px}}h1{{margin:0 0 8px}}h2{{margin-top:30px;color:#0a667f}}.grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(190px,1fr));gap:12px;margin:18px 0}}.card{{background:white;border:1px solid #dce4ec;border-radius:10px;padding:15px}}.label{{font-size:12px;color:#65758a;text-transform:uppercase;letter-spacing:.06em}}.value{{font-size:22px;font-weight:700;margin-top:8px}}table{{border-collapse:collapse;width:100%;background:#fff}}th,td{{border:1px solid #dce4ec;padding:9px 11px;text-align:left}}th{{background:#e8eef5}}.note{{background:#fff8e6;border-left:4px solid #d79a2b;padding:13px 16px;margin:16px 0}}a{{color:#087da4}}footer{{color:#63748a;margin-top:34px;font-size:12px}}.gallery{{display:grid;grid-template-columns:repeat(auto-fit,minmax(320px,1fr));gap:16px}}figure{{margin:0;background:#fff;border:1px solid #dce4ec;border-radius:10px;padding:8px}}figcaption{{font-size:12px;color:#516174;padding:8px}}
    </style></head><body><main><header><div>PEx | ENGINEERING REPORT</div><h1>Data Centre v6 — Airflow and thermal study</h1><div>Run {html.escape(str(metadata.get('run_id')))} · Generated {html.escape(summary['generated_utc'])}</div></header>
    <section class="grid"><div class="card"><div class="label">Run state</div><div class="value">{html.escape(str(metadata.get('state')))}</div></div><div class="card"><div class="label">Mesh audit</div><div class="value">{html.escape(str(mesh_audit.get('status') if mesh_audit else 'NOT RUN'))}</div></div><div class="card"><div class="label">Solver preflight</div><div class="value">{html.escape(str(solver_preflight_data.get('status') if solver_preflight_data else 'NOT RUN'))}</div></div><div class="card"><div class="label">Validated completion</div><div class="value">{html.escape(str(results.get('validated_completion') if results else 'NOT AVAILABLE'))}</div></div></section>
    <div class="note"><b>Execution boundary:</b> this run uses the existing OpenFOAM case. PEx did not generate a new solver deck from the canonical engineering model. Solver completion is not physical validation.</div>{diagnostic_banner}
    <h2>Native field and boundary mapping</h2><table><thead><tr><th>Field</th><th>Configured boundary conditions</th><th>Missing required patches</th></tr></thead><tbody>{mapping_rows}</tbody></table><ul>{mapping_findings_html}</ul>
    <h2>Solver residuals</h2><table><thead><tr><th>Field</th><th>Samples</th><th>Last initial</th><th>Last final</th></tr></thead><tbody>{residual_rows}</tbody></table>
    <h2>Rack metrics</h2><p>Temperatures are volume averages of rack cell zones, not rack inlet temperatures. Velocity values are volume averages within each porous-zone cell set, not rack through-flow or inlet velocity.</p><table><thead><tr><th>Rack</th><th>Time (s)</th><th>Average T (°C)</th><th>Average |U| (m/s)</th></tr></thead><tbody>{rack_rows}</tbody></table>
    {f'<p><img src="{html.escape(rack_chart.name)}" alt="Rack temperature chart" style="max-width:100%;background:white"></p>' if rack_metrics else ''}
    <h2>Mesh quality evidence</h2><table><thead><tr><th>Metric</th><th>Value</th></tr></thead><tbody>{mesh_quality_rows}</tbody></table>
    <h2>3D visualisation</h2><div class="gallery">{visualisation_gallery}</div>
    <h2>Evidence files</h2><ul><li>{link('results.json')}</li><li>{link('engineering_results.json')}</li><li>{link('residuals.svg')}</li><li>{link('residuals.csv')}</li><li>{link('rack_metrics.csv')}</li><li>{link('thermal_boundary.csv')}</li></ul>
    <h2>Limitations and engineering cautions</h2><ul>{''.join(f'<li>{html.escape(str(item))}</li>' for item in metadata.get('warnings', []))}</ul>
    <p>Review source assumptions, porous resistance, fan data, gravity, boundary conditions, mesh sensitivity, conservation and validation evidence before design decisions.</p>
    <footer>Generated by PEx · Source case: {html.escape(str(metadata.get('source_case')))} · Original source case retained read-only.</footer></main></body></html>"""
    html_path = report_dir / "index.html"
    html_path.write_text(html_doc, encoding="utf-8")
    summary["report_markdown"] = str(md_path)
    summary["report_html"] = str(html_path)
    summary["report_json"] = str(json_path)
    json_path.write_text(json.dumps(summary, indent=2, ensure_ascii=False, allow_nan=False) + "\n", encoding="utf-8")
    return {"report_dir": str(report_dir), "html": str(html_path), "markdown": str(md_path), "json": str(json_path), "rack_metrics_available": bool(rack_metrics), "visualisation_images": len(visualisation_files)}



def create_visualisation_script(run_dir: str | Path) -> Path:
    """Copy the versioned ParaView rendering helper into the managed run."""
    run = Path(run_dir).expanduser().resolve()
    if not (run / "run.json").is_file():
        raise DataCentreWorkflowError(f"Not a PEx-managed run directory: {run}")
    marker = run / "PEx_DataCentre_v6.foam"
    if not marker.exists():
        marker.write_text("", encoding="utf-8")
    output = run / "visualisation"
    output.mkdir(parents=True, exist_ok=True)
    source_script = Path(__file__).with_name("pv_render_datacentre.py")
    if not source_script.is_file():
        raise DataCentreWorkflowError(f"PEx ParaView render script is missing: {source_script}")
    target = output / "render_datacentre_views.py"
    shutil.copy2(source_script, target)
    return target


def render_visualisation_snapshots(
    run_dir: str | Path,
    *,
    executable: str | None = None,
    timeout: int = 1800,
) -> dict[str, Any]:
    """Render ParaView screenshots and a .pvsm state using pvpython, when available."""
    run = Path(run_dir).expanduser().resolve()
    script = create_visualisation_script(run)
    pvpython = executable or shutil.which("pvpython")
    if not pvpython:
        result = {"status": "unavailable", "message": "pvpython was not detected; open the .foam marker in ParaView for interactive results.", "script": str(script)}
        (run / "visualisation" / "render-status.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
        return result
    log = run / "visualisation" / "pvpython-render.log"
    try:
        completed = subprocess.run([pvpython, str(script), "--run-dir", str(run)], cwd=run, capture_output=True, text=True, timeout=timeout, check=False)
        output = (completed.stdout or "") + "\n" + (completed.stderr or "")
        log.write_text(output, encoding="utf-8")
        manifest_path = run / "visualisation" / "visualisation-manifest.json"
        manifest = _read_json(manifest_path) if manifest_path.is_file() else {}
        expected = [Path(item) for item in manifest.get("screenshots", [])]
        state = Path(manifest["state"]) if manifest.get("state") else None
        missing = [str(path) for path in expected if not path.is_file()]
        if not manifest_path.is_file():
            missing.append(str(manifest_path))
        if not expected:
            missing.append("No screenshots were listed in visualisation-manifest.json.")
        if state is None:
            missing.append("No ParaView state was listed in visualisation-manifest.json.")
        elif not state.is_file():
            missing.append(str(state))
        status = "pass" if completed.returncode == 0 and not missing else "failed"
        result = {
            "status": status, "returncode": completed.returncode, "executable": pvpython,
            "script": str(script), "log": str(log),
            "screenshots": [str(path) for path in expected if path.is_file()],
            "state": str(state) if state and state.is_file() else None,
            "missing_outputs": missing,
            "message": "ParaView screenshots and state generated." if status == "pass" else "ParaView rendering did not generate all expected outputs; inspect pvpython-render.log.",
        }
    except subprocess.TimeoutExpired as exc:
        stdout = exc.stdout.decode(errors="replace") if isinstance(exc.stdout, bytes) else (exc.stdout or "")
        stderr = exc.stderr.decode(errors="replace") if isinstance(exc.stderr, bytes) else (exc.stderr or "")
        log.write_text(stdout + "\n" + stderr + "\nPEx: pvpython render timed out.\n", encoding="utf-8")
        result = {"status": "timed_out", "script": str(script), "log": str(log), "message": f"ParaView rendering exceeded {timeout} seconds."}
    except OSError as exc:
        result = {"status": "failed", "script": str(script), "log": str(log), "message": f"Could not start pvpython: {exc}"}
    (run / "visualisation" / "render-status.json").write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return result

def launch_visualisation(run_dir: str | Path, *, executable: str | None = None) -> dict[str, Any]:
    """Open a PEx-managed OpenFOAM run in ParaView using its OpenFOAM reader."""
    run = Path(run_dir).expanduser().resolve()
    if not (run / "run.json").is_file():
        raise DataCentreWorkflowError(f"Not a PEx-managed run directory: {run}")
    marker = run / "PEx_DataCentre_v6.foam"
    if not marker.exists():
        marker.write_text("", encoding="utf-8")
    paraview = executable or shutil.which("paraview")
    if not paraview:
        return {"launched": False, "marker": str(marker), "message": "ParaView GUI executable was not detected. pvpython can render images, but it is not a GUI viewer. Open the marker file manually after installing/locating ParaView."}
    state = run / "visualisation" / "datacentre_v6_results.pvsm"
    command = [paraview, f"--state={state}"] if state.is_file() else [paraview, str(marker)]
    try:
        process = subprocess.Popen(command, cwd=run, start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError as exc:
        raise DataCentreWorkflowError(f"Could not launch ParaView: {exc}") from exc
    return {"launched": True, "pid": process.pid, "executable": paraview, "command": command, "marker": str(marker), "state": str(state) if state.is_file() else None}


def run_pipeline(
    project_root: str | Path,
    *,
    end_time: float | None = None,
    timeout: int = 7200,
    reserve_gib: float = 4.0,
    open_visualisation: bool = False,
    render_visualisation: bool = True,
    gravity_vector: str | tuple[float, float, float] | list[float] | None = None,
    allow_unmodelled_rack_physics: bool = False,
) -> dict[str, Any]:
    """Prepare → audit → preflight → run → collect → visualise → report."""
    prepared = prepare_initial_run(
        project_root, end_time=end_time, reserve_gib=reserve_gib,
        gravity_vector=gravity_vector,
        allow_unmodelled_rack_physics=allow_unmodelled_rack_physics,
    )
    run = Path(prepared["run_dir"])
    mesh = audit_mesh(run, execute_check_mesh=True)
    if mesh.get("status") != "pass":
        manifest = _read_json(run / "run.json")
        manifest["state"] = "blocked_mesh"
        manifest["solver_execution_state"] = "not_started"
        (run / "run.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        _write_status(run, "blocked_mesh", "Solver not started because mesh audit did not pass.")
        report = generate_engineering_report(project_root, run)
        return {"state": "blocked_mesh", "prepared": prepared, "mesh_audit": mesh, "report": report}

    preflight = solver_preflight(run)
    if preflight.get("status") != "pass":
        manifest = _read_json(run / "run.json")
        manifest["state"] = "blocked_solver_preflight"
        manifest["solver_execution_state"] = "not_started"
        manifest["solver_preflight"] = preflight
        (run / "run.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        _write_status(run, "blocked_solver_preflight", "Solver not started because native mapping/physics preflight did not pass.")
        report = generate_engineering_report(project_root, run)
        return {"state": "blocked_solver_preflight", "prepared": prepared, "mesh_audit": mesh, "solver_preflight": preflight, "report": report}

    execution = execute_run(run, timeout=timeout)
    result_data = None
    result_error = None
    try:
        result_data = inspect_results(run)
    except (OpenFOAMError, OSError, ValueError) as exc:
        result_error = str(exc)
    engineering_data = None
    engineering_error = None
    try:
        engineering_data = inspect_engineering_results(run)
    except (EngineeringResultsError, OSError, ValueError) as exc:
        engineering_error = str(exc)

    if render_visualisation and execution.get("state") == "completed":
        visualisation_render = render_visualisation_snapshots(run)
    else:
        try:
            script = create_visualisation_script(run)
            visualisation_render = {"status": "not_rendered", "script": str(script), "message": "Rendering was not requested or the solver did not complete; open the .foam marker in ParaView."}
        except (DataCentreWorkflowError, OSError) as exc:
            visualisation_render = {"status": "failed", "message": str(exc)}

    visualisation = launch_visualisation(run) if open_visualisation and execution.get("state") == "completed" else None

    solver_verified = bool(result_data and result_data.get("report", {}).get("validated_completion"))
    rack_count = len((engineering_data or {}).get("report", {}).get("rack_metrics", []))
    if execution.get("state") != "completed":
        state = execution.get("state", "failed")
    elif not solver_verified:
        state = "execution_finished_unverified"
    elif _read_json(run / "run.json").get("allow_unmodelled_rack_physics"):
        # An explicitly authorised baseline remains diagnostic even when some
        # rack metrics are unavailable; those evidence gaps are reported
        # separately in engineering_evidence and the generated report.
        state = "completed_diagnostic_baseline"
    elif rack_count < 6:
        state = "completed_with_engineering_evidence_gaps"
    elif render_visualisation and (not visualisation_render or visualisation_render.get("status") != "pass"):
        state = "completed_with_visualisation_gaps"
    else:
        state = "completed"
    run_manifest = _read_json(run / "run.json")
    run_manifest["solver_execution_state"] = execution.get("state")
    run_manifest["state"] = state
    run_manifest["visualisation"] = visualisation_render
    run_manifest["visualisation_launched"] = visualisation
    run_manifest["engineering_evidence"] = {
        "solver_validated_completion": solver_verified,
        "rack_metrics_count": rack_count,
        "rack_metrics_required": 6,
        "execution_class": "diagnostic_baseline" if run_manifest.get("allow_unmodelled_rack_physics") else "engineering_candidate",
    }
    (run / "run.json").write_text(json.dumps(run_manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    report = generate_engineering_report(project_root, run)
    _write_status(run, state, "End-to-end PEx Data Centre workflow finished; inspect report and evidence gates.", details={
        "solver_verified": solver_verified,
        "rack_metrics_count": rack_count,
        "visualisation_status": (visualisation_render or {}).get("status"),
        "report_html": report.get("html"),
    })
    return {
        "state": state, "prepared": prepared, "mesh_audit": mesh,
        "solver_preflight": preflight, "execution": execution,
        "results": result_data, "results_error": result_error,
        "engineering_results": engineering_data, "engineering_results_error": engineering_error,
        "visualisation_render": visualisation_render, "visualisation": visualisation,
        "report": report,
    }

