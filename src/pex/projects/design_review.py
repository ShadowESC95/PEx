"""Stage-gated engineering design review for imported OpenFOAM projects.

This module turns the most useful regression-test invariants into project-time
checks.  It intentionally does not launch a solver or rewrite engineering data.
The report is an evidence ledger: PASS means the stated check was observed,
WARN means an engineer should review an assumption, and BLOCKED means the next
stage must not proceed automatically.
"""
from __future__ import annotations

import gzip
import json
import math
import re
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _without_comments(text: str) -> str:
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.DOTALL)
    return re.sub(r"//.*?$", "", text, flags=re.MULTILINE)


def _named_block(text: str, name: str) -> str | None:
    clean = _without_comments(text)
    match = re.search(rf"(?m)^\s*{re.escape(name)}\s*\{{", clean)
    if not match:
        return None
    opening = clean.find("{", match.start())
    depth = 1
    index = opening + 1
    while index < len(clean) and depth:
        if clean[index] == "{":
            depth += 1
        elif clean[index] == "}":
            depth -= 1
        index += 1
    return clean[opening + 1:index - 1] if depth == 0 else None


def _scalar(text: str, key: str) -> float | None:
    match = re.search(rf"(?m)^\s*{re.escape(key)}\s+([-+0-9.eE]+)\s*;", _without_comments(text))
    if not match:
        return None
    try:
        value = float(match.group(1))
    except ValueError:
        return None
    return value if math.isfinite(value) else None


def _vector(text: str, key: str) -> tuple[float, float, float] | None:
    match = re.search(
        rf"(?m)^\s*{re.escape(key)}\s*\(\s*([-+0-9.eE]+)\s+([-+0-9.eE]+)\s+([-+0-9.eE]+)\s*\)\s*;",
        _without_comments(text),
    )
    if not match:
        return None
    try:
        result = tuple(float(match.group(i)) for i in (1, 2, 3))
    except ValueError:
        return None
    return result if all(math.isfinite(x) for x in result) else None  # type: ignore[return-value]


def _check(code: str, title: str, status: str, message: str, evidence: Any = None) -> dict[str, Any]:
    return {"code": code, "title": title, "status": status, "message": message, "evidence": evidence}


def _foam_scalar_field_layout(path: Path) -> dict[str, Any] | None:
    """Read an OpenFOAM scalar field's internalField declaration.

    Only the textual header is interpreted. Binary payloads are deliberately
    not decoded: the nonuniform list length is present in the ASCII header.
    At most 256 KiB are read (decompressed for gzip files), avoiding full-field
    reads for large CFD datasets.
    """
    if not path.is_file():
        compressed = Path(str(path) + ".gz")
        if not compressed.is_file():
            return None
        path = compressed

    try:
        with (gzip.open(path, "rb") if path.suffix == ".gz" else path.open("rb")) as stream:
            data = stream.read(256 * 1024)
    except OSError:
        return {"status": "unreadable", "path": str(path)}

    format_match = re.search(rb"\bformat\s+(ascii|binary)\s*;", data[:4096])
    format_name = format_match.group(1).decode("ascii") if format_match else "unknown"
    uniform = re.search(
        rb"\binternalField\s+uniform\s+([-+0-9.eE]+)\s*;",
        data,
    )
    if uniform:
        return {
            "status": "ok", "path": str(path), "format": format_name,
            "form": "uniform", "value": float(uniform.group(1)), "count": None,
        }

    nonuniform = re.search(
        rb"\binternalField\s+nonuniform\s+List<scalar>\s+(\d+)\s*\(",
        data,
    )
    if nonuniform:
        return {
            "status": "ok", "path": str(path), "format": format_name,
            "form": "nonuniform", "value": None, "count": int(nonuniform.group(1)),
        }
    return {
        "status": "unrecognised", "path": str(path), "format": format_name,
        "form": "unknown", "value": None, "count": None,
    }


def _existing_mesh_files_check(case: Path) -> dict[str, Any]:
    """Check availability of the core polyMesh files without claiming quality."""
    mesh_dir = case / "constant" / "polyMesh"
    required = ("points", "faces", "owner", "neighbour", "boundary")
    files = {name: (mesh_dir / name).is_file() for name in required}
    missing = [name for name, present in files.items() if not present]
    if missing:
        return _check(
            "existing-mesh-files", "Existing mesh files present", "blocked",
            "Core constant/polyMesh files are missing: " + ", ".join(missing) + ".",
            {"files": files, "mesh_directory": str(mesh_dir)},
        )
    return _check(
        "existing-mesh-files", "Existing mesh files present", "pass",
        "Core constant/polyMesh files are present. This confirms mesh-file availability only; mesh quality requires a checkMesh audit.",
        {"files": files, "mesh_directory": str(mesh_dir)},
    )


def _initial_field_mesh_compatibility(case: Path) -> dict[str, Any]:
    """Check initial scalar field list lengths against blockMeshDict's cell count.

    This is a topology check, not a thermodynamic-equivalence calculation.
    Uniform fields are mesh-size agnostic. Nonuniform scalar lists must have
    one value per declared cell to be compatible with that mesh definition.
    """
    from pex.projects.datacentre_workflow import _block_mesh_cell_count

    expected_cells = _block_mesh_cell_count(case / "system" / "blockMeshDict")
    fields: dict[str, Any] = {}
    mismatches: list[str] = []
    missing: list[str] = []
    unrecognised: list[str] = []

    for field in ("T", "h"):
        layout = _foam_scalar_field_layout(case / "0" / field)
        if layout is None:
            missing.append(field)
            fields[field] = {"status": "missing"}
            continue
        fields[field] = layout
        if layout.get("status") != "ok":
            unrecognised.append(field)
        elif layout.get("form") == "nonuniform" and expected_cells is not None:
            actual = layout.get("count")
            if actual != expected_cells:
                mismatches.append(f"0/{field}: {actual} values for {expected_cells} declared cells")

    # The imported project contains a pre-rack-heat backup; expose its shape
    # as provenance only. It is not treated as an active solver field.
    backup = _foam_scalar_field_layout(case / "0" / "T.preRackHeat")

    restart_selection: dict[str, Any] = {}
    control_path = case / "system" / "controlDict"
    if control_path.is_file():
        control_text = _without_comments(control_path.read_text(encoding="utf-8", errors="replace"))
        start_from_match = re.search(r"(?m)^\s*startFrom\s+(\w+)\s*;", control_text)
        start_time_match = re.search(r"(?m)^\s*startTime\s+([-+0-9.eE]+)\s*;", control_text)
        start_from = start_from_match.group(1) if start_from_match else None
        selected_time = start_time_match.group(1) if start_time_match else "0"
        if start_from == "latestTime":
            candidates = []
            for item in case.iterdir():
                if item.is_dir():
                    try:
                        candidates.append((float(item.name), item.name))
                    except ValueError:
                        pass
            if candidates:
                selected_time = max(candidates)[1]
        restart_selection = {"start_from": start_from, "selected_time": selected_time}

    evidence = {
        "mesh_cell_count": expected_cells,
        "mesh_cell_count_source": "system/blockMeshDict",
        "fields": fields,
        "non_current_backup_field": backup,
        "restart_selection": restart_selection,
        "thermodynamic_equivalence_evaluated": False,
    }

    if expected_cells is None:
        return _check(
            "thermal-initial-consistency", "Initial field / mesh compatibility", "not_run",
            "The declared mesh cell count could not be read from system/blockMeshDict; initial field topology was not assessed.",
            evidence,
        )
    if mismatches:
        restart_note = ""
        if evidence.get("restart_selection", {}).get("start_from") == "latestTime":
            selected_time = evidence["restart_selection"].get("selected_time")
            if selected_time and selected_time != "0":
                restart_note = f" controlDict currently selects latestTime ({selected_time}); this finding describes the time-zero field and does not assert that it is selected for this restart."
        return _check(
            "thermal-initial-consistency", "Initial field / mesh compatibility", "warning",
            "Initial nonuniform field size does not match the declared mesh: " + "; ".join(mismatches) + ". Treat the mismatched field as legacy/incompatible unless it is explicitly remapped. Uniform fields are not affected. This check does not assess thermodynamic equivalence." + restart_note,
            evidence,
        )
    if unrecognised:
        return _check(
            "thermal-initial-consistency", "Initial field / mesh compatibility", "not_run",
            "Could not interpret the internalField declaration for: " + ", ".join(unrecognised) + ". No thermodynamic conclusion was drawn.",
            evidence,
        )
    if missing:
        return _check(
            "thermal-initial-consistency", "Initial field / mesh compatibility", "not_run",
            "Initial scalar field(s) not present: " + ", ".join(missing) + ". Field absence is not treated as a thermodynamic failure; solver-specific field I/O requirements must be assessed separately.",
            evidence,
        )
    return _check(
        "thermal-initial-consistency", "Initial field / mesh compatibility", "pass",
        "Uniform initial fields or nonuniform scalar lists are compatible with the declared mesh cell count. Thermodynamic equivalence is not certified by this topology check.",
        evidence,
    )


def _stage(stage_id: str, title: str, checks: list[dict[str, Any]], *, pending: str | None = None) -> dict[str, Any]:
    states = {item["status"] for item in checks}
    if "blocked" in states:
        status = "blocked"
    elif "warning" in states:
        status = "warning"
    elif checks and states == {"pass"}:
        status = "pass"
    else:
        status = "not_run"
    return {"id": stage_id, "title": title, "status": status, "checks": checks, "pending": pending}


def _read_json(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"Expected a JSON object in {path}.")
    return value


def _physics_review(case: Path) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Validate the six-rack native physics declarations and thermophysical basis."""
    # Keep one parser implementation shared with source-case import and
    # solver preflight. Import it here rather than relying on a local import
    # in the caller (which is not visible in this module scope).
    from pex.projects.datacentre_workflow import _field_boundary_types

    checks: list[dict[str, Any]] = []
    model_path = case / "constant" / "fvModels"
    if not model_path.is_file():
        return [
            _check("rack-models", "Rack source models", "blocked", "constant/fvModels is missing; active rack heat and porous resistance cannot be confirmed.")
        ], {"status": "missing", "heat_sources": [], "porous_sources": []}

    text = _without_comments(model_path.read_text(encoding="utf-8", errors="replace"))
    heat_sources: list[dict[str, Any]] = []
    porous_sources: list[dict[str, Any]] = []
    issues: list[str] = []
    for number in range(1, 7):
        rack = f"rack{number}"
        heat_name = f"{rack}Heat"
        heat_block = _named_block(text, heat_name)
        heat_item: dict[str, Any] = {"name": heat_name, "cell_zone": rack, "present": heat_block is not None}
        if heat_block is None:
            issues.append(f"{heat_name} is missing")
        else:
            type_ok = bool(re.search(r"(?m)^\s*type\s+heatSource\s*;", heat_block))
            zone_ok = bool(re.search(rf"(?m)^\s*cellZone\s+{rack}\s*;", heat_block))
            q = _scalar(heat_block, "Q")
            heat_item.update({"type_ok": type_ok, "zone_ok": zone_ok, "power_W": q})
            if not type_ok or not zone_ok or q is None or q <= 0:
                issues.append(f"{heat_name} must be a positive heatSource mapped to {rack}")
        heat_sources.append(heat_item)

        porous_name = f"porosity{rack.title()}"
        porous_block = _named_block(text, porous_name)
        porous_item: dict[str, Any] = {"name": porous_name, "cell_zone": rack, "present": porous_block is not None}
        if porous_block is None:
            issues.append(f"{porous_name} is missing")
        else:
            nested = _named_block(porous_block, "porosityForce") or ""
            model_ok = bool(re.search(r"(?m)^\s*type\s+porosityForce\s*;", porous_block))
            darcy_ok = bool(re.search(r"(?m)^\s*type\s+DarcyForchheimer\s*;", nested))
            zone_ok = bool(re.search(rf"(?m)^\s*cellZone\s+{rack}\s*;", nested))
            d = _vector(nested, "d")
            f = _vector(nested, "f")
            axes = re.search(r"(?m)^\s*coordinateSystem\s+([A-Za-z0-9_]+)\s*;", nested)
            valid_coefficients = bool(d and f and all(x >= 0 for x in d) and all(x >= 0 for x in f) and any(x > 0 for x in d + f))
            porous_item.update({
                "type_ok": model_ok, "darcy_forchheimer_ok": darcy_ok, "zone_ok": zone_ok,
                "darcy_coefficients_m2": list(d) if d else None,
                "forchheimer_coefficients_m": list(f) if f else None,
                "coordinate_system": axes.group(1) if axes else None,
                "coefficients_valid": valid_coefficients,
            })
            if not (model_ok and darcy_ok and zone_ok and valid_coefficients and axes):
                issues.append(f"{porous_name} has an incomplete or invalid DarcyForchheimer mapping")
        porous_sources.append(porous_item)

    q_values = [item.get("power_W") for item in heat_sources if item.get("power_W") is not None]
    total_heat = sum(q_values) if len(q_values) == 6 else None
    if issues:
        checks.append(_check("rack-models", "Six rack heat and resistance models", "blocked", "; ".join(issues), {
            "heat_sources": heat_sources, "porous_sources": porous_sources,
        }))
    else:
        checks.append(_check("rack-models", "Six rack heat and resistance models", "pass",
            "All six rack heat sources and DarcyForchheimer resistance models are present and mapped to their corresponding cell zones.",
            {"heat_sources": heat_sources, "porous_sources": porous_sources, "total_heat_W": total_heat}))

    coordinate_path = case / "constant" / "coordinateSystems"
    axes_block = _named_block(coordinate_path.read_text(encoding="utf-8", errors="replace"), "rackAxes") if coordinate_path.is_file() else None
    e1 = _vector(axes_block or "", "e1")
    e2 = _vector(axes_block or "", "e2")
    axes_valid = bool(axes_block and e1 and e2 and re.search(r"(?m)^\s*type\s+cartesian\s*;", axes_block))
    if axes_valid:
        n1 = math.sqrt(sum(x * x for x in e1))
        n2 = math.sqrt(sum(x * x for x in e2))
        dot = sum(a * b for a, b in zip(e1, e2))
        axes_valid = n1 > 0 and n2 > 0 and abs(dot / (n1 * n2)) < 1e-6
    if axes_valid:
        checks.append(_check("rack-axes", "Rack coordinate system", "pass", "rackAxes is a Cartesian frame with non-zero orthogonal e1/e2 basis vectors.", {"e1": e1, "e2": e2}))
    else:
        checks.append(_check("rack-axes", "Rack coordinate system", "blocked", "rackAxes is missing or its Cartesian basis is invalid; porous resistance directions cannot be trusted."))

    physical_path = case / "constant" / "physicalProperties"
    thermo = _without_comments(physical_path.read_text(encoding="utf-8", errors="replace")) if physical_path.is_file() else ""
    boussinesq = bool(re.search(r"\bequationOfState\s+Boussinesq\s*;", thermo))
    enthalpy = bool(re.search(r"\benergy\s+sensibleEnthalpy\s*;", thermo))
    cp = _scalar(thermo, "Cp")
    mu = _scalar(thermo, "mu")
    pr = _scalar(thermo, "Pr")
    rho = _scalar(thermo, "rho0")
    beta = _scalar(thermo, "beta")
    thermo_ok = bool(physical_path.is_file() and boussinesq and enthalpy and cp and cp > 0 and mu and mu > 0 and pr and pr > 0 and rho and rho > 0 and beta and beta >= 0)
    if thermo_ok:
        checks.append(_check("thermo", "Thermophysical properties", "pass", "Boussinesq sensible-enthalpy setup and positive Cp, density, viscosity and Prandtl values were found.", {
            "equation_of_state": "Boussinesq", "energy": "sensibleEnthalpy", "Cp_J_kgK": cp,
            "rho0_kg_m3": rho, "mu_Pa_s": mu, "Pr": pr, "beta_1_K": beta,
        }))
    else:
        checks.append(_check("thermo", "Thermophysical properties", "blocked", "physicalProperties is missing or its Boussinesq/sensibleEnthalpy properties are incomplete or non-positive."))

    gravity_path = case / "constant" / "g"
    gravity_text = gravity_path.read_text(encoding="utf-8", errors="replace") if gravity_path.is_file() else ""
    gravity = _vector(gravity_text, "value")
    if gravity and math.sqrt(sum(x * x for x in gravity)) > 0:
        checks.append(_check("gravity", "Gravity vector", "pass", "A finite, non-zero gravity vector is defined in the case.", {"vector_m_s2": list(gravity)}))
    else:
        checks.append(_check("gravity", "Gravity vector", "blocked", "Boussinesq/p_rgh requires a valid non-zero constant/g vector."))

    required_patches = ("coldAisleSupply", "hotReturnA", "hotReturnB")
    boundary_review: dict[str, Any] = {}
    for field in ("U", "T", "p_rgh"):
        path = case / "0" / field
        if not path.is_file():
            checks.append(_check(f"initial-{field}", f"Initial field {field}", "blocked", f"Required initial field 0/{field} is missing."))
            continue
        checks.append(_check(f"initial-{field}", f"Initial field {field}", "pass", f"0/{field} exists.", {"bytes": path.stat().st_size}))
        patch_types = _field_boundary_types(path)
        missing = [patch for patch in required_patches if patch not in patch_types]
        boundary_review[field] = patch_types
        if missing:
            checks.append(_check(f"boundary-{field}", f"{field} boundary-condition mapping", "blocked", f"0/{field} is missing required patch definitions: {', '.join(missing)}.", patch_types))
        else:
            checks.append(_check(f"boundary-{field}", f"{field} boundary-condition mapping", "pass", f"All three Data Centre supply/return patches are mapped in 0/{field}.", patch_types))
    # The inlet conditions are particularly important for the energy and
    # momentum models. Confirm both are prescribed rather than silently absent.
    for field, expected_type in (("U", "fixedValue"), ("T", "fixedValue")):
        actual = boundary_review.get(field, {}).get("coldAisleSupply")
        if actual == expected_type:
            checks.append(_check(f"supply-{field}", f"Supply {field} condition", "pass", f"coldAisleSupply uses {expected_type} for {field}.", {"type": actual}))
        else:
            checks.append(_check(f"supply-{field}", f"Supply {field} condition", "blocked", f"coldAisleSupply must use {expected_type} for {field}; found {actual!r}."))

    # Compare initial nonuniform field lengths with the declared mesh topology.
    # Uniform T is valid on any mesh; a T/h uniformity difference alone does
    # not establish thermodynamic inconsistency.
    checks.append(_initial_field_mesh_compatibility(case))

    result = {
        "status": "blocked" if any(item["status"] == "blocked" for item in checks) else "warning" if any(item["status"] == "warning" for item in checks) else "pass",
        "heat_sources": heat_sources,
        "porous_sources": porous_sources,
        "total_heat_W": total_heat,
        "coordinate_system": "rackAxes",
    }
    return checks, result


def review_design_project(
    project_root: str | Path,
    *,
    run_dir: str | Path | None = None,
    reserve_gib: float = 4.0,
    allow_unmodelled_rack_physics: bool = False,
    write_report: bool = True,
) -> dict[str, Any]:
    """Run staged, non-destructive design checks and write a compact evidence report."""
    # Import the workflow's established, regression-tested parsers lazily to
    # avoid circular imports and keep a single source of truth.
    from pex.projects.datacentre_workflow import (
        DataCentreWorkflowError,
        _block_mesh_cell_count,
        _field_boundary_types,
        _parse_cell_zone_labels,
        _patch_metadata,
        _snappy_geometry_inputs,
        resolve_imported_source_case,
        verify_imported_source_hashes,
        solver_preflight,
    )
    from pex.adapters.openfoam.adapter import inspect_case

    root = Path(project_root).expanduser().resolve()
    run = Path(run_dir).expanduser().resolve() if run_dir is not None else None
    stages: list[dict[str, Any]] = []
    project_checks: list[dict[str, Any]] = []
    resource_checks: list[dict[str, Any]] = []
    source: Path | None = None
    manifest_path = root / "import" / "import-manifest.json"
    try:
        if not manifest_path.is_file():
            raise DataCentreWorkflowError(f"Missing import manifest: {manifest_path}")
        manifest = _read_json(manifest_path)
        source = resolve_imported_source_case(root)
        project_checks.append(_check("import-manifest", "Imported project registration", "pass", "PEx import manifest is present and the registered source case resolves.", {"source_case": str(source)}))
        source_hashes = verify_imported_source_hashes(root, source)
        if source_hashes["status"] == "pass":
            project_checks.append(_check("source-integrity", "Source integrity", "pass", f"All {source_hashes['checked']} registered source hashes match.", source_hashes))
        elif source_hashes["status"] == "not_recorded":
            project_checks.append(_check("source-integrity", "Source integrity", "warning", "No source hashes were recorded at import; immutability cannot be independently established.", source_hashes))
        else:
            project_checks.append(_check("source-integrity", "Source integrity", "blocked", "Registered source files have changed or are missing since import.", source_hashes))
        model_path = root / "engineering-model.json"
        if model_path.is_file():
            model = _read_json(model_path)
            project_checks.append(_check("engineering-model", "Canonical engineering model", "pass", "engineering-model.json is valid JSON and available for review.", {"bytes": model_path.stat().st_size, "top_level_keys": sorted(model)[:20]}))
        else:
            project_checks.append(_check("engineering-model", "Canonical engineering model", "warning", "No engineering-model.json was found in the imported project."))
    except (OSError, ValueError, json.JSONDecodeError, DataCentreWorkflowError) as exc:
        project_checks.append(_check("project-registration", "Imported project registration", "blocked", str(exc)))

    geometry_checks: list[dict[str, Any]] = []
    physics_checks: list[dict[str, Any]] = []
    solver_checks: list[dict[str, Any]] = []
    mesh_checks: list[dict[str, Any]] = []
    runtime_checks: list[dict[str, Any]] = []
    results_checks: list[dict[str, Any]] = []
    if source and source.is_dir():
        cell_count = _block_mesh_cell_count(source / "system" / "blockMeshDict")
        zones, zone_errors = _parse_cell_zone_labels(source / "constant" / "polyMesh" / "cellZones", cell_count)
        expected = [f"rack{i}" for i in range(1, 7)]
        missing_zones = [name for name in expected if name not in zones]
        if missing_zones or zone_errors:
            geometry_checks.append(_check("rack-zones", "Six non-overlapping rack cell zones", "blocked", "; ".join(zone_errors + (["Missing zones: " + ", ".join(missing_zones)] if missing_zones else [])), {"zones": zones}))
        elif any(item.get("index_audit") != "labels_decoded" for item in zones.values() if item):
            geometry_checks.append(_check("rack-zones", "Six non-overlapping rack cell zones", "warning", "All six rack zone names were found, but not every cell label was decoded; disjointness and index bounds are not fully verified.", {"zones": zones}))
        else:
            geometry_checks.append(_check("rack-zones", "Six non-overlapping rack cell zones", "pass", "All six rack zones were decoded and passed duplicate/overlap and cell-index checks.", {"zones": zones, "expected_mesh_cells": cell_count}))

        patches = _patch_metadata(source / "constant" / "polyMesh" / "boundary")
        required_patches = ("coldAisleSupply", "hotReturnA", "hotReturnB")
        missing_patches = [name for name in required_patches if name not in patches or (patches[name].get("n_faces") or 0) <= 0]
        if missing_patches:
            geometry_checks.append(_check("boundary-patches", "Supply and return boundary patches", "blocked", "Missing or empty required patches: " + ", ".join(missing_patches), patches))
        else:
            geometry_checks.append(_check("boundary-patches", "Supply and return boundary patches", "pass", "Supply and both return patches are present and have faces.", {name: patches[name] for name in required_patches}))
        existing_mesh_check = _existing_mesh_files_check(source)
        mesh_checks.append(existing_mesh_check)
        existing_mesh_complete = existing_mesh_check["status"] == "pass"

        snappy = _snappy_geometry_inputs(source)
        snappy_evidence = {**snappy, "existing_poly_mesh_files_complete": existing_mesh_complete}
        if snappy.get("missing"):
            geometry_checks.append(_check(
                "mesh-rebuild-surfaces", "Mesh regeneration inputs", "warning",
                "Missing snappyHexMesh surface inputs prevent regeneration from the declared geometry. Existing polyMesh availability is assessed separately; historical STL geometry will not be substituted.",
                snappy_evidence,
            ))
        else:
            geometry_checks.append(_check(
                "mesh-rebuild-surfaces", "Mesh regeneration inputs", "pass",
                "All referenced snappyHexMesh surfaces are present.", snappy_evidence,
            ))

        physics_checks, physics_summary = _physics_review(source)
        case_info = inspect_case(source)
        if case_info.get("application") == "foamRun" and case_info.get("solver_module") == "fluid" and case_info.get("solver_executable"):
            solver_checks.append(_check("solver-contract", "Solver contract and executable", "pass", "The source case declares foamRun / fluid and the executable is available.", {"application": case_info.get("application"), "module": case_info.get("solver_module"), "executable": case_info.get("solver_executable")}))
        else:
            solver_checks.append(_check("solver-contract", "Solver contract and executable", "blocked", "The expected foamRun / fluid contract or solver executable is unavailable.", {"application": case_info.get("application"), "module": case_info.get("solver_module"), "executable": case_info.get("solver_executable")}))
        from pex.core.platform_info import detect_openfoam_installation
        openfoam_info = detect_openfoam_installation()
        if openfoam_info.get("version_verified"):
            solver_checks.append(_check(
                "solver-version", "OpenFOAM distribution identification", "pass",
                f"OpenFOAM Foundation environment identified as version {openfoam_info.get('version')}.",
                openfoam_info,
            ))
        else:
            solver_checks.append(_check(
                "solver-version", "OpenFOAM distribution identification", "warning",
                "An OpenFOAM solver executable may be available, but its distribution/version could not be independently identified from the environment or foamVersion probe.",
                openfoam_info,
            ))
        missing_dicts = [name for name in ("system/controlDict", "system/fvSchemes", "system/fvSolution", "constant/physicalProperties", "0/U", "0/T", "0/p_rgh") if not (source / name).is_file()]
        if missing_dicts:
            solver_checks.append(_check("solver-inputs", "Solver input dictionaries", "blocked", "Required case files missing: " + ", ".join(missing_dicts)))
        else:
            solver_checks.append(_check("solver-inputs", "Solver input dictionaries", "pass", "Required control, discretisation, solution, thermo and initial-field files are present."))

        stat = shutil.disk_usage(root)
        copy_bytes = sum(item.stat().st_size for name in ("system", "constant", "0") for item in (source / name).rglob("*") if item.is_file())
        reserve_bytes = int(max(0.0, reserve_gib) * 1024**3)
        required_bytes = int(copy_bytes * 1.15) + reserve_bytes
        resources_status = "pass" if stat.free >= required_bytes else "blocked"
        resource_checks.append(_check("disk-reserve", "Run-copy disk reserve", resources_status,
            f"Free space {stat.free / 1024**3:.2f} GiB; estimated clean working copy {copy_bytes / 1024**3:.2f} GiB; reserve {reserve_gib:.1f} GiB.",
            {"free_bytes": stat.free, "estimated_copy_bytes": copy_bytes, "reserve_bytes": reserve_bytes, "required_bytes": required_bytes}))

        # When a baseline is explicitly selected, missing rack models are
        # downgraded to a disclosed warning; malformed definitions remain blocked.
        if allow_unmodelled_rack_physics and physics_summary["status"] == "blocked":
            has_any_models = bool(physics_summary.get("heat_sources") or physics_summary.get("porous_sources"))
            if not has_any_models:
                physics_checks = [_check("rack-models", "Six rack heat and resistance models", "warning", "Diagnostic baseline explicitly authorised; rack heat and porous resistance are not both modelled.") if item["code"] == "rack-models" else item for item in physics_checks]

    stages.append(_stage("project", "Project & source integrity", project_checks))
    stages.append(_stage("resources", "Storage & compute resources", resource_checks, pending="Check available disk space and run-copy requirements." if not resource_checks else None))
    stages.append(_stage("geometry", "Geometry, zones & boundaries", geometry_checks, pending="Source geometry and named mesh entities." if not geometry_checks else None))
    stages.append(_stage("physics", "Physics & thermophysical model", physics_checks, pending="Rack sources, coordinate frame, thermophysical properties and initial fields." if not physics_checks else None))
    stages.append(_stage("mesh", "Mesh quality & topology", mesh_checks, pending="Run a managed-copy checkMesh audit before solver execution."))
    stages.append(_stage("solver", "Solver & numerical readiness", solver_checks, pending="Solver contract and native case inputs." if not solver_checks else None))

    if run is not None:
        try:
            if not (run / "run.json").is_file():
                runtime_checks.append(_check("run-manifest", "Managed run provenance", "blocked", f"No PEx run manifest found in {run}."))
            else:
                run_manifest = _read_json(run / "run.json")
                runtime_checks.append(_check("run-manifest", "Managed run provenance", "pass", "PEx run manifest exists.", {"run_id": run_manifest.get("run_id"), "state": run_manifest.get("state"), "source_case_read_only": run_manifest.get("source_case_read_only")}))
                audit_path = run / "mesh-audit.json"
                if audit_path.is_file():
                    audit = _read_json(audit_path)
                    mesh_checks.append(_check("mesh-audit", "Managed-copy mesh audit", "pass" if audit.get("status") == "pass" else "blocked", f"Stored mesh audit status: {audit.get('status') }.", {"check_mesh": audit.get("check_mesh"), "quality": audit.get("mesh_quality_metrics")}))
                else:
                    mesh_checks.append(_check("mesh-audit", "Managed-copy mesh audit", "not_run", "Mesh audit has not yet been run."))
                preflight_path = run / "solver-preflight.json"
                if preflight_path.is_file():
                    preflight = _read_json(preflight_path)
                    solver_checks.append(_check("solver-preflight", "Solver preflight", "pass" if preflight.get("status") == "pass" else "blocked", f"Stored solver preflight status: {preflight.get('status')}.", {"blockers": preflight.get("blockers", []), "warnings": preflight.get("warnings", [])}))
                else:
                    solver_checks.append(_check("solver-preflight", "Solver preflight", "not_run", "Solver preflight has not yet been run."))
                state = str(run_manifest.get("state", "unknown"))
                if state in {"failed", "cancelled", "blocked", "blocked_mesh", "blocked_solver_preflight", "blocked_project_review"}:
                    runtime_checks.append(_check("execution-state", "Solver execution state", "blocked", f"Run state is {state}; inspect status.json and logs."))
                elif state in {"completed", "completed_diagnostic_baseline", "completed_with_engineering_evidence_gaps", "completed_with_visualisation_gaps", "execution_finished_unverified"}:
                    runtime_checks.append(_check("execution-state", "Solver execution state", "pass" if state == "completed" else "warning", f"Run state is {state}.", {"state": state}))
                else:
                    runtime_checks.append(_check("execution-state", "Solver execution state", "not_run", f"Execution state is {state}.", {"state": state}))
                results_path = run / "results.json"
                engineering_path = run / "engineering_results.json"
                if results_path.is_file():
                    results_data = _read_json(results_path)
                    verified = bool(results_data.get("report", {}).get("validated_completion"))
                    results_checks.append(_check("solver-results", "Solver result validation", "pass" if verified else "blocked", "Solver completion evidence recorded." if verified else "Results file exists but validated completion was not established."))
                else:
                    results_checks.append(_check("solver-results", "Solver result validation", "not_run", "Solver results have not been collected."))
                if engineering_path.is_file():
                    engineering = _read_json(engineering_path)
                    rack_metrics = engineering.get("report", {}).get("rack_metrics", [])
                    results_checks.append(_check("rack-results", "Six-rack engineering evidence", "pass" if len(rack_metrics) == 6 else "warning", f"Rack metrics available: {len(rack_metrics)} / 6."))
                else:
                    results_checks.append(_check("rack-results", "Six-rack engineering evidence", "not_run", "Engineering rack metrics have not been collected."))
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            runtime_checks.append(_check("run-inspection", "Managed run inspection", "blocked", str(exc)))
    else:
        runtime_checks.append(_check("execution-state", "Solver execution state", "not_run", "No managed run selected; solver execution has not been started."))
        results_checks.append(_check("solver-results", "Solver result validation", "not_run", "Results are checked after a managed run completes."))

    # Run-specific check lists are populated after source-only stage creation;
    # refresh their summaries so the stage card reflects the final evidence.
    for stage in stages:
        if stage["id"] == "mesh":
            stage["status"] = _stage("mesh", stage["title"], mesh_checks)["status"]
        elif stage["id"] == "solver":
            stage["status"] = _stage("solver", stage["title"], solver_checks)["status"]
    stages.append(_stage("execution", "Execution & monitoring", runtime_checks))
    stages.append(_stage("results", "Results & engineering verification", results_checks))
    report_candidates = list((root / "reports" / "datacentre").glob("*/report.json")) if (root / "reports" / "datacentre").is_dir() else []
    report_exists = bool(run and any(run.name in str(path.parent) for path in report_candidates))
    report_checks = [_check("report-generation", "Engineering report", "pass" if report_exists else "not_run", "Engineering report exists." if report_exists else "Report generation follows result collection.")]
    stages.append(_stage("delivery", "Visualisation & reporting", report_checks))

    all_checks = [check for stage in stages for check in stage["checks"]]
    blocked = [item for item in all_checks if item["status"] == "blocked"]
    warnings = [item for item in all_checks if item["status"] == "warning"]
    overall = "blocked" if blocked else "warning" if warnings else "pass"
    report: dict[str, Any] = {
        "schema_version": "1.0",
        "created_utc": _now(),
        "project_root": str(root),
        "source_case": str(source) if source else None,
        "run_dir": str(run) if run else None,
        "overall_status": overall,
        "ready_for_solver": overall != "blocked" and run is not None and any(stage["id"] == "mesh" and stage["status"] == "pass" for stage in stages) and any(stage["id"] == "solver" and stage["status"] == "pass" for stage in stages),
        "summary": {"checks": len(all_checks), "passed": sum(x["status"] == "pass" for x in all_checks), "warnings": len(warnings), "blocked": len(blocked), "not_run": sum(x["status"] == "not_run" for x in all_checks)},
        "stages": stages,
        "blocking_findings": blocked,
        "warnings": warnings,
    }
    if write_report:
        report_dir = root / "reports" / "design-review"
        report_dir.mkdir(parents=True, exist_ok=True)
        report_path = report_dir / "latest.json"
        report_path.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        report["report_path"] = str(report_path)
    return report
