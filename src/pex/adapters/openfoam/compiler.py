"""Conservative PEx engineering-model compiler for OpenFOAM Foundation 14.

This first compiler deliberately supports only a bounded, single-region,
laminar, incompressible-flow subset. It requires a pre-existing mesh and an
explicit PEx-boundary-to-mesh-patch map. It never meshes geometry or executes a
solver. Unsupported physics and boundary conditions are rejected explicitly.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import shutil
import tempfile
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from pex.model.schema import EngineeringModel


ADAPTER_ID = "openfoam-foundation14"
GENERATION_MANIFEST = "pex-openfoam-generation.json"
_REQUIRED_MESH_FILES = ("points", "faces", "owner", "neighbour", "boundary")
_PATCH_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_.-]*$")


class OpenFOAMMappingError(ValueError):
    """The canonical PEx model cannot be mapped safely to this adapter scope."""


@dataclass(frozen=True)
class MeshPatch:
    name: str
    patch_type: str
    n_faces: int | None = None


def _enum_value(value: Any) -> str:
    return str(getattr(value, "value", value))


def _strip_comments(text: str) -> str:
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.DOTALL)
    return re.sub(r"//.*?$", "", text, flags=re.MULTILINE)


def _read_entry(text: str, key: str) -> str | None:
    match = re.search(rf"(?m)^\s*{re.escape(key)}\s+([^;]+);", text)
    return match.group(1).strip() if match else None


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _sha256_tree(root: Path, relative_paths: list[str] | None = None) -> dict[str, str]:
    paths = relative_paths or [
        p.relative_to(root).as_posix()
        for p in root.rglob("*")
        if p.is_file()
    ]
    result: dict[str, str] = {}
    for relative in sorted(paths):
        path = root / relative
        if not path.is_file():
            raise OpenFOAMMappingError(f"Required mesh file disappeared: {relative}")
        result[relative] = _sha256_file(path)
    return result


def _parse_patch_list(boundary_file: Path) -> list[MeshPatch]:
    if not boundary_file.is_file():
        raise OpenFOAMMappingError(f"Mesh boundary file is missing: {boundary_file}")
    text = _strip_comments(boundary_file.read_text(encoding="utf-8", errors="replace"))
    start = re.search(r"\b(\d+)\s*\(", text)
    if not start:
        raise OpenFOAMMappingError("Could not parse OpenFOAM boundary patch list.")
    declared = int(start.group(1))
    pos = start.end()
    patches: list[MeshPatch] = []
    length = len(text)

    while pos < length:
        while pos < length and text[pos].isspace():
            pos += 1
        if pos >= length or text[pos] == ")":
            break
        name_match = re.match(r"([A-Za-z_][A-Za-z0-9_.-]*)\s*\{", text[pos:])
        if not name_match:
            raise OpenFOAMMappingError(
                f"Could not parse a mesh patch declaration near: {text[pos:pos+50]!r}"
            )
        name = name_match.group(1)
        brace_open = pos + name_match.end() - 1
        depth = 1
        cursor = brace_open + 1
        while cursor < length and depth:
            if text[cursor] == "{":
                depth += 1
            elif text[cursor] == "}":
                depth -= 1
            cursor += 1
        if depth:
            raise OpenFOAMMappingError(f"Unterminated dictionary for mesh patch {name!r}.")
        block = text[brace_open + 1:cursor - 1]
        patch_type = _read_entry(block, "type")
        faces = _read_entry(block, "nFaces")
        if not patch_type:
            raise OpenFOAMMappingError(f"Mesh patch {name!r} has no type entry.")
        try:
            n_faces = int(faces) if faces is not None else None
        except ValueError:
            n_faces = None
        patches.append(MeshPatch(name=name, patch_type=patch_type.split()[0], n_faces=n_faces))
        pos = cursor

    if len(patches) != declared:
        raise OpenFOAMMappingError(
            f"Boundary file declares {declared} patches but {len(patches)} were parsed."
        )
    if not patches:
        raise OpenFOAMMappingError("The mesh contains no boundary patches.")
    names = [item.name for item in patches]
    if len(names) != len(set(names)):
        raise OpenFOAMMappingError("The mesh boundary file contains duplicate patch names.")
    return patches


def load_model(project_or_file: str | Path) -> EngineeringModel:
    """Load a canonical engineering model from a project directory or JSON file."""
    path = Path(project_or_file).expanduser().resolve()
    if path.is_dir():
        path = path / "engineering-model.json"
    if not path.is_file():
        raise OpenFOAMMappingError(f"engineering-model.json not found: {path}")
    try:
        return EngineeringModel.model_validate_json(path.read_text(encoding="utf-8"))
    except Exception as exc:
        raise OpenFOAMMappingError(f"Cannot load canonical PEx model: {exc}") from exc


def load_patch_map(path: str | Path) -> dict[str, Any]:
    map_path = Path(path).expanduser().resolve()
    if not map_path.is_file():
        raise OpenFOAMMappingError(f"Patch map not found: {map_path}")
    try:
        payload = json.loads(map_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise OpenFOAMMappingError(f"Cannot read patch map: {exc}") from exc
    if not isinstance(payload, dict) or payload.get("schema_version") != 1:
        raise OpenFOAMMappingError("Patch map must be a JSON object with schema_version=1.")
    if payload.get("adapter_id") not in (None, ADAPTER_ID):
        raise OpenFOAMMappingError(f"Patch map adapter_id must be {ADAPTER_ID!r}.")
    bindings = payload.get("boundary_bindings")
    if not isinstance(bindings, dict):
        raise OpenFOAMMappingError("Patch map requires a boundary_bindings object.")
    return payload


def build_patch_map_template(
    model: EngineeringModel,
    base_case: str | Path,
) -> dict[str, Any]:
    """Build an editable mapping skeleton using exact-name matches where possible."""
    base = Path(base_case).expanduser().resolve()
    patches = _parse_patch_list(base / "constant" / "polyMesh" / "boundary")
    patch_names = {item.name for item in patches}
    bindings: dict[str, str] = {}
    for boundary in model.boundaries:
        candidate = boundary.name if boundary.name in patch_names else ""
        bindings[boundary.id] = candidate
    return {
        "schema_version": 1,
        "adapter_id": ADAPTER_ID,
        "description": "Explicit mapping from PEx boundary IDs to existing OpenFOAM mesh patch names.",
        "boundary_bindings": bindings,
        "available_mesh_patches": [
            {"name": item.name, "type": item.patch_type, "n_faces": item.n_faces}
            for item in patches
        ],
        "review_required": True,
    }


def write_patch_map_template(
    model: EngineeringModel,
    base_case: str | Path,
    output: str | Path,
) -> Path:
    destination = Path(output).expanduser().resolve()
    if destination.exists():
        raise OpenFOAMMappingError(f"Refusing to overwrite existing patch map: {destination}")
    payload = build_patch_map_template(model, base_case)
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_name(destination.name + ".tmp")
    temporary.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    os.replace(temporary, destination)
    return destination


def _check_model_scope(model: EngineeringModel) -> tuple[Any, Any, float]:
    physics = {_enum_value(item) for item in model.physics.models}
    supported = {"fluid_flow"}
    unsupported = sorted(physics - supported)
    if unsupported:
        raise OpenFOAMMappingError(
            "OpenFOAM Foundation 14 compiler 0.6.4 does not yet map these physics models: "
            + ", ".join(unsupported)
            + ". Supported: fluid_flow only. No case was generated."
        )
    if physics != {"fluid_flow"}:
        raise OpenFOAMMappingError("Select fluid_flow to use this compiler.")
    if _enum_value(model.physics.fluid_formulation) != "incompressible":
        raise OpenFOAMMappingError("Only incompressible fluid formulation is supported in 0.6.4.")
    if model.physics.energy_equation:
        raise OpenFOAMMappingError("Energy equation mapping is not included in 0.6.4.")
    if str(model.physics.buoyancy_model).lower() not in {"off", "none", "false", "0"}:
        raise OpenFOAMMappingError("Buoyancy mapping is not included in 0.6.4.")
    if str(model.physics.radiation_model).lower() not in {"off", "none", "false", "0"}:
        raise OpenFOAMMappingError("Radiation mapping is not included in 0.6.4.")
    if model.physics.species:
        raise OpenFOAMMappingError("Species transport mapping is not included in 0.6.4.")
    turbulence = str(model.physics.turbulence_model).strip().lower().replace("_", "-")
    if turbulence not in {"laminar", "none", "off"}:
        raise OpenFOAMMappingError(
            f"Turbulence model {model.physics.turbulence_model!r} is not mapped in 0.6.4; use 'laminar'."
        )
    if model.solver.parallel or model.solver.cores > 1:
        raise OpenFOAMMappingError("Parallel/decomposition generation is not included in 0.6.4.")
    if model.solver.adapter.lower() not in {"openfoam", "openfoam-foundation14"}:
        raise OpenFOAMMappingError("The canonical model solver adapter is not OpenFOAM.")
    formulation = re.sub(r"\s+", " ", str(model.solver.formulation)).strip().lower()
    if formulation not in {"incompressiblefluid", "foamrun / incompressiblefluid"}:
        raise OpenFOAMMappingError(
            "Solver formulation must explicitly select foamRun / incompressibleFluid; "
            f"got {model.solver.formulation!r}."
        )
    if model.solver.discretisation:
        raise OpenFOAMMappingError("Custom discretisation entries are not mapped in 0.6.4.")
    if model.solver.expert_options:
        raise OpenFOAMMappingError("Solver expert_options are not mapped in 0.6.4.")
    if model.physics.source_terms or model.physics.coupling_pairs:
        raise OpenFOAMMappingError("Physics source_terms and coupling_pairs are not mapped in 0.6.4.")
    if model.physics.expert_equation_notes.strip():
        raise OpenFOAMMappingError("expert_equation_notes cannot be translated to OpenFOAM dictionaries in 0.6.4.")
    gravity = model.physics.gravity_m_s2
    gravity_components = (gravity.x, gravity.y, gravity.z)
    if not all(math.isfinite(value) for value in gravity_components):
        raise OpenFOAMMappingError("Gravity vector components must be finite.")
    if any(not math.isclose(value, 0.0, abs_tol=1e-12) for value in gravity_components):
        raise OpenFOAMMappingError(
            "Non-zero gravity/body-force mapping is not supported in 0.6.4. "
            "Set gravity_m_s2 to (0, 0, 0) only when the intended model excludes body forces."
        )
    numeric_controls = {
        "absolute_tolerance": model.solver.absolute_tolerance,
        "relative_tolerance": model.solver.relative_tolerance,
        "pressure_relaxation": model.solver.pressure_relaxation,
        "momentum_relaxation": model.solver.momentum_relaxation,
        "end_time_s": model.solver.end_time_s,
        "start_time_s": model.solver.start_time_s,
    }
    if model.solver.time_step_s is not None:
        numeric_controls["time_step_s"] = model.solver.time_step_s
    invalid_controls = [name for name, value in numeric_controls.items() if not math.isfinite(float(value))]
    if invalid_controls:
        raise OpenFOAMMappingError(
            "Solver controls must be finite: " + ", ".join(invalid_controls)
        )
    for name, value in (
        ("pressure_relaxation", model.solver.pressure_relaxation),
        ("momentum_relaxation", model.solver.momentum_relaxation),
    ):
        if not math.isfinite(float(value)) or not 0 < float(value) <= 1:
            raise OpenFOAMMappingError(
                f"{name} must be finite and in the interval (0, 1]."
            )
    if model.solver.pressure_linear_solver not in {"GAMG", "PCG"}:
        raise OpenFOAMMappingError(
            f"Pressure linear solver {model.solver.pressure_linear_solver!r} is not supported; choose GAMG or PCG."
        )
    if model.solver.momentum_linear_solver not in {"smoothSolver", "PBiCGStab"}:
        raise OpenFOAMMappingError(
            f"Momentum linear solver {model.solver.momentum_linear_solver!r} is not supported; "
            "choose smoothSolver or PBiCGStab."
        )
    if model.equipment:
        active_equipment = [
            item.name for item in model.equipment
            if item.power_w or item.thermal_power_w or item.airflow_m3_s
            or item.pressure_rise_pa or item.rotational_speed_rpm or item.fan_curve
        ]
        if active_equipment:
            raise OpenFOAMMappingError(
                "Active equipment models are not mapped in 0.6.4: " + ", ".join(active_equipment)
            )

    fluid_regions = [r for r in model.regions if _enum_value(r.role) == "fluid"]
    if len(fluid_regions) != 1 or len(model.regions) != 1:
        raise OpenFOAMMappingError(
            "0.6.4 supports exactly one fluid region and no solid or porous regions."
        )
    region = fluid_regions[0]
    material = next((m for m in model.materials if m.id == region.material_id), None)
    if material is None:
        raise OpenFOAMMappingError(f"Fluid region {region.name!r} has no resolvable material.")
    if _enum_value(material.category) != "fluid":
        raise OpenFOAMMappingError(f"Material {material.name!r} must have category='fluid'.")
    if material.density_kg_m3 is None or material.dynamic_viscosity_pa_s is None:
        raise OpenFOAMMappingError(
            f"Material {material.name!r} requires density_kg_m3 and dynamic_viscosity_pa_s."
        )
    if (
        not math.isfinite(material.density_kg_m3)
        or not math.isfinite(material.dynamic_viscosity_pa_s)
        or material.density_kg_m3 <= 0
        or material.dynamic_viscosity_pa_s <= 0
    ):
        raise OpenFOAMMappingError("Density and dynamic viscosity must be finite and positive.")
    if region.porous_model != "none" or region.darcy_resistance_per_m2 is not None or region.forchheimer_resistance_per_m is not None:
        raise OpenFOAMMappingError("Porous region properties are not mapped in 0.6.4.")
    nu = material.dynamic_viscosity_pa_s / material.density_kg_m3
    if not math.isfinite(nu) or nu <= 0:
        raise OpenFOAMMappingError("Calculated kinematic viscosity is invalid.")
    return region, material, nu


def _validate_mesh(base_case: Path) -> list[MeshPatch]:
    mesh_dir = base_case / "constant" / "polyMesh"
    if mesh_dir.is_symlink():
        raise OpenFOAMMappingError("The base constant/polyMesh directory must not be a symlink.")
    missing = [name for name in _REQUIRED_MESH_FILES if not (mesh_dir / name).is_file()]
    if missing:
        raise OpenFOAMMappingError(
            "Base case must contain an existing complete constant/polyMesh; missing: "
            + ", ".join(missing)
        )
    if any(p.is_symlink() for p in mesh_dir.rglob("*")):
        raise OpenFOAMMappingError("Symlinks inside the base mesh are not accepted by the safe copier.")
    return _parse_patch_list(mesh_dir / "boundary")


def build_mapping_plan(
    model: EngineeringModel,
    base_case: str | Path,
    patch_map: dict[str, Any],
) -> dict[str, Any]:
    """Validate the model and explicit patch map without writing any files."""
    base = Path(base_case).expanduser().resolve()
    if not base.is_dir():
        raise OpenFOAMMappingError(f"Base mesh case does not exist: {base}")
    region, material, nu = _check_model_scope(model)
    patches = _validate_mesh(base)
    by_name = {patch.name: patch for patch in patches}
    bindings = patch_map.get("boundary_bindings")
    if not isinstance(bindings, dict):
        raise OpenFOAMMappingError("Patch map requires boundary_bindings.")

    boundary_ids = {b.id for b in model.boundaries}
    provided_ids = set(bindings)
    missing_ids = sorted(boundary_ids - provided_ids)
    extra_ids = sorted(provided_ids - boundary_ids)
    if missing_ids or extra_ids:
        details = []
        if missing_ids:
            details.append("missing boundary IDs: " + ", ".join(missing_ids))
        if extra_ids:
            details.append("unknown boundary IDs: " + ", ".join(extra_ids))
        raise OpenFOAMMappingError("Patch map mismatch: " + "; ".join(details))

    mapped: list[dict[str, Any]] = []
    used_patches: set[str] = set()
    inlets = 0
    outlets = 0
    for boundary in model.boundaries:
        if boundary.region_id != region.id:
            raise OpenFOAMMappingError(
                f"Boundary {boundary.name!r} does not belong to the supported fluid region."
            )
        if _enum_value(boundary.physics) != "fluid":
            raise OpenFOAMMappingError(f"Boundary {boundary.name!r} is not assigned to fluid physics.")
        if boundary.profile != "uniform" or boundary.source_path:
            raise OpenFOAMMappingError(
                f"Boundary {boundary.name!r}: only uniform, inline conditions are supported."
            )
        patch_name = str(bindings[boundary.id]).strip()
        if not patch_name or not _PATCH_NAME.fullmatch(patch_name):
            raise OpenFOAMMappingError(f"Boundary {boundary.name!r} has no valid mesh patch binding.")
        if patch_name not in by_name:
            raise OpenFOAMMappingError(
                f"Boundary {boundary.name!r} maps to unknown mesh patch {patch_name!r}."
            )
        if patch_name in used_patches:
            raise OpenFOAMMappingError(f"Mesh patch {patch_name!r} is bound more than once.")
        used_patches.add(patch_name)
        kind = _enum_value(boundary.kind)
        patch_type = by_name[patch_name].patch_type

        if kind == "inlet":
            inlets += 1
            if patch_type != "patch":
                raise OpenFOAMMappingError(
                    f"Inlet {boundary.name!r} must bind to a mesh patch of type 'patch', not {patch_type!r}."
                )
            quantity = boundary.quantity.strip().lower().replace("_", " ")
            if quantity not in {"velocity", "velocity vector"} or boundary.units.strip().lower() not in {"m/s", "m s-1", "m s^-1"}:
                raise OpenFOAMMappingError(
                    f"Inlet {boundary.name!r} requires a velocity vector with units m/s."
                )
            if boundary.vector_value is None:
                raise OpenFOAMMappingError(
                    f"Inlet {boundary.name!r} requires vector_value; a scalar speed has no declared direction."
                )
            vector = boundary.vector_value
            if not all(math.isfinite(v) for v in (vector.x, vector.y, vector.z)):
                raise OpenFOAMMappingError(f"Inlet {boundary.name!r} velocity vector is not finite.")
            mapped.append({"boundary_id": boundary.id, "name": boundary.name, "patch": patch_name, "kind": kind, "U": {"type": "fixedValue", "value": (vector.x, vector.y, vector.z)}, "p": {"type": "zeroGradient"}})
        elif kind == "outlet":
            outlets += 1
            if patch_type != "patch":
                raise OpenFOAMMappingError(
                    f"Outlet {boundary.name!r} must bind to a mesh patch of type 'patch', not {patch_type!r}."
                )
            quantity = boundary.quantity.strip().lower().replace("_", " ")
            if quantity not in {"gauge pressure", "gauge static pressure"}:
                raise OpenFOAMMappingError(
                    f"Outlet {boundary.name!r} must specify gauge pressure; absolute/static pressure semantics are not inferred."
                )
            if boundary.value is None or boundary.units.strip().lower() != "pa":
                raise OpenFOAMMappingError(f"Outlet {boundary.name!r} requires a pressure value in Pa.")
            if not math.isfinite(boundary.value):
                raise OpenFOAMMappingError(f"Outlet {boundary.name!r} pressure is not finite.")
            kinematic_pressure = boundary.value / material.density_kg_m3
            mapped.append({"boundary_id": boundary.id, "name": boundary.name, "patch": patch_name, "kind": kind, "U": {"type": "zeroGradient"}, "p": {"type": "fixedValue", "value": kinematic_pressure}})
        elif kind == "wall":
            if patch_type != "wall":
                raise OpenFOAMMappingError(
                    f"Wall {boundary.name!r} must bind to a mesh patch of type 'wall', not {patch_type!r}."
                )
            condition = boundary.condition.strip().lower().replace("_", "-").replace(" ", "-")
            if condition not in {"no-slip", "noslip", "no-slip-wall"}:
                raise OpenFOAMMappingError(
                    f"Wall {boundary.name!r} supports no-slip only; got {boundary.condition!r}."
                )
            mapped.append({"boundary_id": boundary.id, "name": boundary.name, "patch": patch_name, "kind": kind, "U": {"type": "noSlip"}, "p": {"type": "zeroGradient"}})
        elif kind == "symmetry":
            if patch_type not in {"symmetryPlane", "symmetry"}:
                raise OpenFOAMMappingError(
                    f"Symmetry boundary {boundary.name!r} must bind to symmetryPlane/symmetry mesh patch."
                )
            mapped.append({"boundary_id": boundary.id, "name": boundary.name, "patch": patch_name, "kind": kind, "U": {"type": "symmetry"}, "p": {"type": "symmetry"}})
        else:
            raise OpenFOAMMappingError(
                f"Boundary kind {kind!r} for {boundary.name!r} is not supported in 0.6.4."
            )

    if inlets < 1 or outlets < 1:
        raise OpenFOAMMappingError("At least one mapped inlet and one mapped outlet are required.")
    unmapped = sorted(set(by_name) - used_patches)
    if unmapped:
        raise OpenFOAMMappingError(
            "Every mesh patch must have an explicit PEx boundary binding; unmapped: "
            + ", ".join(unmapped)
        )

    if model.solver.run_mode not in {"steady", "transient"}:
        raise OpenFOAMMappingError(f"Unsupported run mode: {model.solver.run_mode!r}.")
    if model.solver.run_mode == "transient" and not model.solver.time_step_s:
        raise OpenFOAMMappingError("Transient model requires a positive time_step_s.")
    if model.solver.run_mode == "transient" and not math.isclose(model.solver.start_time_s, 0.0, abs_tol=1e-12):
        raise OpenFOAMMappingError(
            "0.6.4 generates initial fields at time 0 only; nonzero transient restart times require a separate restart mapping."
        )
    if model.solver.run_mode == "steady" and model.solver.time_step_s is not None:
        # A supplied pseudo-time step is not used in steadyState mode; fail rather
        # than silently imply it has a physical time meaning.
        raise OpenFOAMMappingError("Steady mapping does not use time_step_s; clear it or select transient.")

    return {
        "adapter_id": ADAPTER_ID,
        "adapter_version": "0.6.4",
        "solver_module": "incompressibleFluid",
        "executable": "foamRun",
        "model_id": model.model_id,
        "model_name": model.name,
        "run_mode": model.solver.run_mode,
        "requested_formulation": model.solver.formulation,
        "numerics": {
            "maximum_iterations": model.solver.maximum_iterations,
            "absolute_tolerance": model.solver.absolute_tolerance,
            "relative_tolerance": model.solver.relative_tolerance,
            "pressure_relaxation": model.solver.pressure_relaxation,
            "momentum_relaxation": model.solver.momentum_relaxation,
            "pressure_linear_solver": model.solver.pressure_linear_solver,
            "momentum_linear_solver": model.solver.momentum_linear_solver,
            "steady_end_time_policy": "maximum_iterations maps to OpenFOAM endTime in steadyState mode; end_time_s is not used as physical seconds",
        },
        "gravity": {
            "declared_m_s2": {
                "x": model.physics.gravity_m_s2.x,
                "y": model.physics.gravity_m_s2.y,
                "z": model.physics.gravity_m_s2.z,
            },
            "applied": False,
            "reason": "buoyancy is off; gravity/body-force source mapping is outside the 0.6.4 compiler scope",
        },
        "region": {"id": region.id, "name": region.name, "role": "fluid", "material_id": material.id},
        "material": {
            "id": material.id,
            "name": material.name,
            "density_kg_m3": material.density_kg_m3,
            "dynamic_viscosity_pa_s": material.dynamic_viscosity_pa_s,
            "kinematic_viscosity_m2_s": nu,
            "pressure_conversion": "p_kinematic = p_gauge / density",
        },
        "mesh": {
            "base_case": str(base),
            "mesh_directory": "constant/polyMesh",
            "patches": [{"name": p.name, "type": p.patch_type, "n_faces": p.n_faces} for p in patches],
            "copied_mesh_files": list(_REQUIRED_MESH_FILES),
        },
        "boundary_mappings": mapped,
        "supported_scope": ["single-region", "incompressible", "laminar", "fluid-flow", "steady-and-transient", "uniform-inlet-velocity", "gauge-pressure-outlet", "no-slip-wall", "symmetry"],
        "explicitly_not_supported": ["heat_transfer", "porous_media", "turbulence", "radiation", "species_transport", "multiregion", "fan-curves", "nonuniform-boundaries", "parallel-decomposition", "CAD-to-mesh-generation", "nonzero transient restart time"],
        "not_applied": ["canonical geometry and mesh controls (a pre-existing mesh is supplied)", "gravity vector (buoyancy/body-force mapping is not in this release)"],
        "solver_input_generated": False,
        "solver_executed": False,
    }


def _foam_header(location: str, object_name: str, class_name: str = "dictionary") -> str:
    return (
        "/*--------------------------------*- C++ -*----------------------------------*\\\n"
        "  =========                 |\n"
        "  \\\\      /  F ield         | OpenFOAM: The Open Source CFD Toolbox\n"
        "   \\\\    /   O peration     | Version: 14\n"
        "    \\\\  /    A nd          |\n"
        "     \\\\/     M anipulation  |\n"
        "\\*---------------------------------------------------------------------------*/\n"
        "FoamFile\n{\n"
        "    version     2.0;\n"
        "    format      ascii;\n"
        f"    class       {class_name};\n"
        f"    location    \"{location}\";\n"
        f"    object      {object_name};\n"
        "}\n\n"
    )


def _fmt(value: float) -> str:
    if not math.isfinite(value):
        raise OpenFOAMMappingError("Cannot write a non-finite numeric value to an OpenFOAM dictionary.")
    return f"{value:.12g}"


def _write_control_dict(plan: dict[str, Any], model: EngineeringModel) -> str:
    if model.solver.run_mode == "steady":
        start_time = 0.0
        end_time = float(model.solver.maximum_iterations)
        delta_t = 1.0
        write_interval = max(1, int(model.solver.maximum_iterations / 10))
    else:
        start_time = float(model.solver.start_time_s)
        end_time = float(model.solver.end_time_s)
        delta_t = float(model.solver.time_step_s or 0.0)
        write_interval = max(1, int(math.ceil((end_time - start_time) / delta_t / 10)))
    return _foam_header("system", "controlDict") + (
        f"solver          {plan['solver_module']};\n\n"
        "startFrom       startTime;\n"
        f"startTime       {_fmt(start_time)};\n"
        "stopAt          endTime;\n"
        f"endTime         {_fmt(end_time)};\n"
        f"deltaT          {_fmt(delta_t)};\n"
        "writeControl    timeStep;\n"
        f"writeInterval   {write_interval};\n"
        "purgeWrite      0;\n"
        "writeFormat     ascii;\n"
        "writePrecision  8;\n"
        "writeCompression off;\n"
        "timeFormat      general;\n"
        "timePrecision   8;\n"
        "runTimeModifiable true;\n"
    )


def _write_physical_properties(nu: float) -> str:
    return _foam_header("constant", "physicalProperties") + (
        "viscosityModel  constant;\n\n"
        f"nu              {_fmt(nu)};\n"
    )


def _write_momentum_transport() -> str:
    return _foam_header("constant", "momentumTransport") + "simulationType laminar;\n"


def _write_fv_schemes(run_mode: str) -> str:
    ddt = "steadyState" if run_mode == "steady" else "Euler"
    return _foam_header("system", "fvSchemes") + (
        "ddtSchemes\n{\n"
        f"    default         {ddt};\n"
        "}\n\n"
        "gradSchemes\n{\n"
        "    default         Gauss linear;\n"
        "}\n\n"
        "divSchemes\n{\n"
        "    default         none;\n"
        "    div(phi,U)      bounded Gauss linearUpwind grad(U);\n"
        "    div((nuEff*dev2(T(grad(U))))) Gauss linear;\n"
        "}\n\n"
        "laplacianSchemes\n{\n"
        "    default         Gauss linear corrected;\n"
        "}\n\n"
        "interpolationSchemes\n{\n"
        "    default         linear;\n"
        "}\n\n"
        "snGradSchemes\n{\n"
        "    default         corrected;\n"
        "}\n"
    )


def _write_fv_solution(run_mode: str, absolute_tolerance: float, relative_tolerance: float,
                       pressure_solver: str, momentum_solver: str,
                       pressure_relaxation: float, momentum_relaxation: float) -> str:
    allowed_pressure = {"GAMG", "PCG"}
    allowed_momentum = {"smoothSolver", "PBiCGStab"}
    if pressure_solver not in allowed_pressure:
        raise OpenFOAMMappingError(
            f"Pressure linear solver {pressure_solver!r} is not supported; choose {sorted(allowed_pressure)}."
        )
    if momentum_solver not in allowed_momentum:
        raise OpenFOAMMappingError(
            f"Momentum linear solver {momentum_solver!r} is not supported; choose {sorted(allowed_momentum)}."
        )
    pressure_preconditioner = (
        "        smoother        GaussSeidel;\n"
        if pressure_solver == "GAMG" else "        preconditioner  DIC;\n"
    )
    momentum_preconditioner = (
        "        smoother        symGaussSeidel;\n"
        if momentum_solver == "smoothSolver" else "        preconditioner  DILU;\n"
    )
    common = (
        _foam_header("system", "fvSolution")
        + "solvers\n{\n"
        "    p\n    {\n"
        f"        solver          {pressure_solver};\n"
        f"        tolerance       {_fmt(absolute_tolerance)};\n"
        f"        relTol          {_fmt(relative_tolerance)};\n"
        + pressure_preconditioner
        + "    }\n\n"
        "    pcorr\n    {\n"
        f"        solver          {pressure_solver};\n"
        f"        tolerance       {_fmt(absolute_tolerance)};\n"
        "        relTol          0;\n"
        + pressure_preconditioner
        + "    }\n\n"
        "    U\n    {\n"
        f"        solver          {momentum_solver};\n"
        f"        tolerance       {_fmt(absolute_tolerance)};\n"
        f"        relTol          {_fmt(relative_tolerance)};\n"
        + momentum_preconditioner
        + "    }\n"
        "}\n\n"
    )
    if run_mode == "steady":
        return common + (
            "SIMPLE\n{\n"
            "    nNonOrthogonalCorrectors 0;\n"
            "    residualControl\n    {\n"
            f"        p               {_fmt(absolute_tolerance)};\n"
            f"        U               {_fmt(absolute_tolerance)};\n"
            "    }\n"
            "}\n\n"
            "relaxationFactors\n{\n"
            "    fields\n    {\n"
            f"        p               {_fmt(pressure_relaxation)};\n"
            "    }\n\n"
            "    equations\n    {\n"
            f"        U               {_fmt(momentum_relaxation)};\n"
            "    }\n"
            "}\n"
        )
    return common + (
        "PIMPLE\n{\n"
        "    momentumPredictor yes;\n"
        "    nOuterCorrectors 1;\n"
        "    nCorrectors 2;\n"
        "    nNonOrthogonalCorrectors 0;\n"
        "}\n\n"
        "relaxationFactors\n{\n"
        "    equations\n    {\n"
        '        ".*" 1;\n'
        "    }\n"
        "}\n"
    )


def _write_U(plan: dict[str, Any]) -> str:
    lines = [_foam_header("0", "U", "volVectorField"), "dimensions      [velocity];\n", "internalField   uniform (0 0 0);\n", "boundaryField\n{\n"]
    for item in plan["boundary_mappings"]:
        name = item["patch"]
        condition = item["U"]
        lines.append(f"    {name}\n    {{\n        type            {condition['type']};\n")
        if "value" in condition:
            x, y, z = condition["value"]
            lines.append(f"        value           uniform ({_fmt(x)} {_fmt(y)} {_fmt(z)});\n")
        lines.append("    }\n\n")
    lines.append("}\n")
    return "".join(lines)


def _write_p(plan: dict[str, Any]) -> str:
    lines = [_foam_header("0", "p", "volScalarField"), "dimensions      [kinematicPressure];\n", "internalField   uniform 0;\n", "boundaryField\n{\n"]
    for item in plan["boundary_mappings"]:
        name = item["patch"]
        condition = item["p"]
        lines.append(f"    {name}\n    {{\n        type            {condition['type']};\n")
        if "value" in condition:
            lines.append(f"        value           uniform {_fmt(condition['value'])};\n")
        lines.append("    }\n\n")
    lines.append("}\n")
    return "".join(lines)


def _generated_files(plan: dict[str, Any], model: EngineeringModel) -> dict[str, str]:
    return {
        "system/controlDict": _write_control_dict(plan, model),
        "system/fvSchemes": _write_fv_schemes(model.solver.run_mode),
        "system/fvSolution": _write_fv_solution(
            model.solver.run_mode,
            float(model.solver.absolute_tolerance),
            float(model.solver.relative_tolerance),
            str(model.solver.pressure_linear_solver),
            str(model.solver.momentum_linear_solver),
            float(model.solver.pressure_relaxation),
            float(model.solver.momentum_relaxation),
        ),
        "constant/physicalProperties": _write_physical_properties(plan["material"]["kinematic_viscosity_m2_s"]),
        "constant/momentumTransport": _write_momentum_transport(),
        "0/U": _write_U(plan),
        "0/p": _write_p(plan),
    }


def generate_case(
    model: EngineeringModel,
    base_case: str | Path,
    patch_map: dict[str, Any],
    output_case: str | Path,
) -> dict[str, Any]:
    """Generate an isolated OpenFOAM case from an existing mesh; never overwrite."""
    base = Path(base_case).expanduser().resolve()
    output = Path(output_case).expanduser().resolve()
    plan = build_mapping_plan(model, base, patch_map)
    if output.exists():
        raise OpenFOAMMappingError(f"Refusing to overwrite existing output case: {output}")
    if output == base or base in output.parents:
        raise OpenFOAMMappingError("Generated output must not be inside the read-only base mesh case.")
    if not output.parent.is_dir():
        raise OpenFOAMMappingError(f"Output parent directory does not exist: {output.parent}")

    mesh_dir = base / "constant" / "polyMesh"
    mesh_hashes = _sha256_tree(mesh_dir)
    generated = _generated_files(plan, model)
    staging = Path(tempfile.mkdtemp(prefix=f".{output.name}.pex-tmp-", dir=output.parent))
    try:
        target_mesh = staging / "constant" / "polyMesh"
        target_mesh.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(mesh_dir, target_mesh, symlinks=False)
        generated_hashes: dict[str, str] = {}
        for relative, content in generated.items():
            destination = staging / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_text(content, encoding="utf-8")
            generated_hashes[relative] = _sha256_file(destination)

        copied_mesh_hashes = _sha256_tree(target_mesh)
        if copied_mesh_hashes != mesh_hashes:
            raise OpenFOAMMappingError("Copied mesh hash verification failed; generated case was not published.")
        manifest = {
            "manifest_schema_version": 1,
            "generation_status": "generated_not_executed",
            "generated_utc": datetime.now(timezone.utc).isoformat(),
            "adapter_id": ADAPTER_ID,
            "adapter_version": "0.6.4",
            "solver_module": plan["solver_module"],
            "solver_executable": plan["executable"],
            "solver_executed": False,
            "model_id": model.model_id,
            "model_name": model.name,
            "base_case": str(base),
            "base_mesh_sha256": mesh_hashes,
            "copied_mesh_sha256": copied_mesh_hashes,
            "generated_file_sha256": generated_hashes,
            "mapping_plan": plan,
            "assumptions": [
                "A pre-existing mesh was supplied; PEx did not generate or modify geometry or mesh.",
                "Initial velocity and kinematic pressure are set to zero uniform values.",
                "Only the explicitly supported single-region laminar incompressible subset was generated.",
                "No solver was executed and no convergence or physical validation is claimed.",
            ],
        }
        (staging / GENERATION_MANIFEST).write_text(
            json.dumps(manifest, indent=2, ensure_ascii=False, allow_nan=False) + "\n",
            encoding="utf-8",
        )
        # Publish atomically only after all mesh and generated file checks pass.
        os.replace(staging, output)
    except Exception:
        shutil.rmtree(staging, ignore_errors=True)
        raise

    return {
        "output_case": str(output),
        "manifest": str(output / GENERATION_MANIFEST),
        "generated_files": sorted(generated_hashes),
        "mesh_files_verified": len(mesh_hashes),
        "solver_executed": False,
        "generation_status": "generated_not_executed",
    }


def validate_generated_case(case_path: str | Path) -> dict[str, Any]:
    """Verify generated file hashes and required OpenFOAM case structure."""
    case = Path(case_path).expanduser().resolve()
    manifest_path = case / GENERATION_MANIFEST
    if not manifest_path.is_file():
        raise OpenFOAMMappingError(f"PEx OpenFOAM generation manifest not found: {manifest_path}")
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise OpenFOAMMappingError(f"Cannot read generation manifest: {exc}") from exc
    if manifest.get("adapter_id") != ADAPTER_ID or manifest.get("manifest_schema_version") != 1:
        raise OpenFOAMMappingError("Generation manifest adapter/schema does not match this validator.")

    errors: list[str] = []
    mesh_root = case / "constant" / "polyMesh"
    mesh_hashes = manifest.get("copied_mesh_sha256", {})
    generated_hashes = manifest.get("generated_file_sha256", {})
    required_generated = {
        "system/controlDict", "system/fvSchemes", "system/fvSolution",
        "constant/physicalProperties", "constant/momentumTransport", "0/U", "0/p",
    }
    if set(generated_hashes) != required_generated:
        errors.append("manifest generated-file list does not exactly match the supported dictionary set")
    for relative, expected in mesh_hashes.items():
        rel_path = Path(relative)
        if rel_path.is_absolute() or ".." in rel_path.parts:
            errors.append(f"unsafe mesh path in manifest: {relative}")
            continue
        path = mesh_root / rel_path
        if path.is_symlink():
            errors.append(f"mesh file is a symlink: {relative}")
        elif not path.is_file():
            errors.append(f"missing mesh file: {relative}")
        elif _sha256_file(path) != expected:
            errors.append(f"mesh hash mismatch: {relative}")
    if mesh_root.is_dir():
        actual_mesh_files = {
            item.relative_to(mesh_root).as_posix()
            for item in mesh_root.rglob("*") if item.is_file() and not item.is_symlink()
        }
        if actual_mesh_files != set(mesh_hashes):
            errors.append("copied mesh file inventory differs from the generation manifest")
        if any(item.is_symlink() for item in mesh_root.rglob("*")):
            errors.append("generated mesh contains symlinks")
    for relative, expected in generated_hashes.items():
        rel_path = Path(relative)
        if rel_path.is_absolute() or ".." in rel_path.parts:
            errors.append(f"unsafe generated-file path in manifest: {relative}")
            continue
        path = case / rel_path
        if path.is_symlink():
            errors.append(f"generated file is a symlink: {relative}")
        elif not path.is_file():
            errors.append(f"missing generated file: {relative}")
        elif _sha256_file(path) != expected:
            errors.append(f"generated file hash mismatch: {relative}")
    if manifest.get("solver_executed") is not False:
        errors.append("manifest unexpectedly claims solver execution")
    for relative in sorted(required_generated):
        if not (case / relative).is_file():
            errors.append(f"required file missing: {relative}")
    if errors:
        raise OpenFOAMMappingError("Generated case validation failed: " + "; ".join(errors))
    return {
        "valid": True,
        "adapter_id": ADAPTER_ID,
        "generation_status": manifest.get("generation_status"),
        "generated_files_checked": len(manifest.get("generated_file_sha256", {})),
        "mesh_files_checked": len(manifest.get("copied_mesh_sha256", {})),
        "solver_executed": False,
        "solver_execution_validated": False,
    }
