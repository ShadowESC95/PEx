"""Non-destructive importer for the documented Data Centre v6 CFD source.

The importer reconstructs *derived engineering boxes* from the authoritative
OpenFOAM geometry manifest and cell-zone definitions.  It does not claim these
boxes are original CAD/B-rep solids, does not copy or edit the source case, and
does not invent missing fan curves or porous resistance coefficients.
"""
from __future__ import annotations

import csv
import hashlib
import json
import math
import re
from pathlib import Path
from typing import Any
from uuid import NAMESPACE_URL, uuid5

from pex.gui.workspace import ProjectWorkspace
from pex.model.schema import (
    BoundaryCondition, BoundaryKind, BoundaryPhysics, BoxGeometry,
    EngineeringModel, Equipment, EquipmentKind, Material, MaterialCategory,
    MeshConfiguration, PhysicsConfiguration, PhysicsModel, Point3D, Region,
    RegionRole, SolverConfiguration, Vector3D,
)
from pex.model.service import ModelStore
from pex.model.topology import (
    DomainAssignment, DomainTopologyPlan, save_topology_plan,
    validate_topology,
)


class DataCentreImportError(RuntimeError):
    pass


def _stable_id(project_key: str, kind: str, name: str) -> str:
    return str(uuid5(NAMESPACE_URL, f"pex:{project_key}:{kind}:{name}"))


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _strip_comments(text: str) -> str:
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.DOTALL)
    return re.sub(r"//.*?$", "", text, flags=re.MULTILINE)


def _foam_entry(text: str, key: str, default: str | None = None) -> str | None:
    # Allow both normal multiline OpenFOAM dictionaries and compact test/user
    # snippets where an entry follows an opening brace on the same line.
    cleaned = _strip_comments(text)
    match = re.search(rf"(?<![A-Za-z0-9_]){re.escape(key)}\s+([^;]+);", cleaned)
    return match.group(1).strip() if match else default


def _foam_number(text: str, key: str, default: float | None = None) -> float | None:
    value = _foam_entry(text, key)
    if value is None:
        return default
    match = re.search(r"[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?", value)
    return float(match.group(0)) if match else default


def _parse_physical_properties(path: Path) -> dict[str, float | str | None]:
    text = _strip_comments(path.read_text(encoding="utf-8", errors="replace"))
    values: dict[str, float | str | None] = {
        "equation_of_state": None,
        "rho0_kg_m3": _foam_number(text, "rho0"),
        "reference_temperature_K": _foam_number(text, "T0"),
        "beta_per_K": _foam_number(text, "beta"),
        "cp_j_kg_k": _foam_number(text, "Cp"),
        "dynamic_viscosity_pa_s": _foam_number(text, "mu"),
        "prandtl": _foam_number(text, "Pr"),
    }
    match = re.search(r"(?m)^\s*equationOfState\s+(\w+)\s*;", text)
    if match:
        values["equation_of_state"] = match.group(1)
    mu = values["dynamic_viscosity_pa_s"]
    cp = values["cp_j_kg_k"]
    pr = values["prandtl"]
    values["thermal_conductivity_w_m_k"] = (mu * cp / pr) if mu and cp and pr else None
    return values


def _parse_openfoam_patch_names(path: Path) -> list[tuple[str, str]]:
    text = _strip_comments(path.read_text(encoding="utf-8", errors="replace"))
    result: list[tuple[str, str]] = []
    # polyBoundaryMesh dictionary blocks: patchName { type wall; ... }
    for match in re.finditer(r"(?m)^\s*([A-Za-z_][A-Za-z0-9_]*)\s*\{([^{}]*)\}", text):
        body = match.group(2)
        patch_type = _foam_entry(body, "type")
        if patch_type:
            result.append((match.group(1), patch_type))
    return result


def _parse_vector(text: str, entry: str) -> tuple[float, float, float] | None:
    value = _foam_entry(text, entry)
    if not value:
        return None
    match = re.search(r"\(\s*([-+\d.eE]+)\s+([-+\d.eE]+)\s+([-+\d.eE]+)\s*\)", value)
    if not match:
        return None
    return tuple(float(match.group(i)) for i in (1, 2, 3))


def _boundary_patch_block(text: str, patch: str) -> str:
    cleaned = _strip_comments(text)
    match = re.search(rf"(?m)^\s*{re.escape(patch)}\s*\{{", cleaned)
    if not match:
        return ""
    start = match.end()
    depth = 1
    for index in range(start, len(cleaned)):
        if cleaned[index] == "{":
            depth += 1
        elif cleaned[index] == "}":
            depth -= 1
            if depth == 0:
                return cleaned[start:index]
    return ""


def _resolve_source(source_root: str | Path) -> tuple[Path, Path, Path, Path]:
    source = Path(source_root).expanduser().resolve()
    if not source.is_dir():
        raise DataCentreImportError(f"Data Centre source directory does not exist: {source}")

    # Accept either DATA_CENTRE root or the exact v6 case directory.
    if (source / "system" / "controlDict").is_file() and (source / "system" / "blockMeshDict").is_file():
        case = source
        project_root = source.parents[1] if source.parent.name == "variants" else source.parent
    else:
        project_root = source
        case = source / "variants" / "ventilated_room_v6_porous_racks"

    control = case / "system" / "controlDict"
    manifest = project_root / "engineering" / "00_project_control" / "geometry_manifest.csv"
    register = project_root / "engineering" / "00_project_control" / "GEOMETRY_SOURCE_REGISTER.md"
    required = [control, case / "system" / "blockMeshDict", case / "system" / "createZonesDict", case / "system" / "createPatchDict", case / "constant" / "physicalProperties", manifest]
    missing = [str(path) for path in required if not path.is_file()]
    if missing:
        raise DataCentreImportError("The Data Centre v6 source is incomplete; missing:\n  " + "\n  ".join(missing))
    return project_root, case, manifest, register


def _read_manifest(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    if not rows:
        raise DataCentreImportError(f"Geometry manifest contains no rows: {path}")
    required = {"kind", "name", "x_min_m", "x_max_m", "y_min_m", "y_max_m", "z_min_m", "z_max_m"}
    missing = required - set(rows[0])
    if missing:
        raise DataCentreImportError(f"Geometry manifest is missing columns: {', '.join(sorted(missing))}")
    return rows


def _number(row: dict[str, str], key: str) -> float:
    try:
        value = float(row[key])
    except (KeyError, TypeError, ValueError) as exc:
        raise DataCentreImportError(f"Invalid numeric value for {key!r} in row {row.get('name', '<unnamed>')!r}.") from exc
    if not math.isfinite(value):
        raise DataCentreImportError(f"Non-finite value for {key!r} in row {row.get('name', '<unnamed>')!r}.")
    return value


def _source_bounds(row: dict[str, str], *, allow_zero_thickness: bool = False) -> tuple[float, float, float, float, float, float]:
    bounds = tuple(_number(row, key) for key in ("x_min_m", "x_max_m", "y_min_m", "y_max_m", "z_min_m", "z_max_m"))
    comparator = (lambda hi, lo: hi >= lo) if allow_zero_thickness else (lambda hi, lo: hi > lo)
    if not (comparator(bounds[1], bounds[0]) and comparator(bounds[3], bounds[2]) and comparator(bounds[5], bounds[4])):
        raise DataCentreImportError(f"Invalid/non-positive bounds for {row.get('name', '<unnamed>')}.")
    return bounds  # type: ignore[return-value]


def _source_to_pex_bounds(bounds: tuple[float, float, float, float, float, float], source_depth_max: float) -> tuple[float, float, float, float, float, float]:
    xmin, xmax, ymin, ymax, zmin, zmax = bounds
    # Right-handed Z-up PEx mapping from the source's Y-up frame:
    # PEx X = source X; PEx Y = source_depth_max - source Z; PEx Z = source Y.
    return xmin, xmax, source_depth_max - zmax, source_depth_max - zmin, ymin, ymax


def import_data_centre_v6(
    source_root: str | Path,
    destination: str | Path,
    *,
    project_name: str = "Data Centre v6 — airflow and thermal engineering",
) -> Path:
    """Create a PEx workspace/model from the v6 source, without modifying it.

    The source OpenFOAM case remains an external read-only reference.  The
    generated PEx geometry consists of analytic boxes reconstructed from the
    geometry manifest/cell-zone bounds, not imported native CAD solids.
    """
    project_source, case, manifest_path, register_path = _resolve_source(source_root)
    destination = Path(destination).expanduser().resolve()
    destination_was_present = destination.exists()
    if destination.exists() and any(destination.iterdir()):
        raise DataCentreImportError(f"Destination already exists and is not empty: {destination}")
    if destination.resolve() == project_source or destination.resolve().is_relative_to(project_source):
        raise DataCentreImportError("Destination must not be inside the read-only Data Centre source tree.")

    rows = _read_manifest(manifest_path)
    room_rows = [row for row in rows if row.get("kind", "").strip().lower() == "room"]
    rack_rows = [row for row in rows if row.get("kind", "").strip().lower() == "rack_zone"]
    boundary_rows = [row for row in rows if row.get("kind", "").strip().lower() == "boundary_patch"]
    if len(room_rows) != 1:
        raise DataCentreImportError(f"Expected exactly one room row in geometry manifest; found {len(room_rows)}.")
    if not rack_rows:
        raise DataCentreImportError("No rack_zone rows were found in the geometry manifest.")

    room = room_rows[0]
    room_bounds = _source_bounds(room)
    depth = room_bounds[5] - room_bounds[4]
    source_depth_max = room_bounds[5]
    pex_room_bounds = _source_to_pex_bounds(room_bounds, source_depth_max)
    length = pex_room_bounds[1] - pex_room_bounds[0]
    width = pex_room_bounds[3] - pex_room_bounds[2]
    height = pex_room_bounds[5] - pex_room_bounds[4]
    project_key = hashlib.sha256(manifest_path.read_bytes()).hexdigest()[:16]

    case_files = [
        manifest_path,
        case / "system" / "blockMeshDict",
        case / "system" / "createZonesDict",
        case / "system" / "createPatchDict",
        case / "system" / "controlDict",
        case / "system" / "fvSchemes",
        case / "system" / "fvSolution",
        case / "constant" / "physicalProperties",
        case / "constant" / "polyMesh" / "boundary",
        case / "constant" / "polyMesh" / "cellZones",
        case / "0" / "U",
        case / "0" / "T",
        case / "0" / "p_rgh",
    ]
    existing_hash_files = [p for p in case_files if p.is_file()]
    hashes = {str(p.relative_to(project_source)): _sha256(p) for p in existing_hash_files}

    physical = _parse_physical_properties(case / "constant" / "physicalProperties")
    control_text = (case / "system" / "controlDict").read_text(encoding="utf-8", errors="replace")
    control_clean = _strip_comments(control_text)
    end_time = _foam_number(control_clean, "endTime", 8.0) or 8.0
    start_time = _foam_number(control_clean, "startTime", 0.0) or 0.0
    delta_t = _foam_number(control_clean, "deltaT", 0.01) or 0.01
    write_interval = _foam_number(control_clean, "writeInterval", 0.02) or 0.02
    solver_name = _foam_entry(control_clean, "solver", "fluid") or "fluid"

    velocity_text = (case / "0" / "U").read_text(encoding="utf-8", errors="replace") if (case / "0" / "U").is_file() else ""
    temp_text = (case / "0" / "T").read_text(encoding="utf-8", errors="replace") if (case / "0" / "T").is_file() else ""
    pressure_text = (case / "0" / "p_rgh").read_text(encoding="utf-8", errors="replace") if (case / "0" / "p_rgh").is_file() else ""

    source_rel_text = str(Path(__import__("os").path.relpath(case, destination)))
    workspace = ProjectWorkspace.create(destination, project_name)
    try:
        workspace.document["project"].update({
            "description": "PEx integration of the existing Data Centre v6 OpenFOAM Foundation 14 reference case. The source case is registered read-only; the PEx model contains derived geometry and engineering associations.",
            "discipline": "Multiphysics / thermal-fluids",
            "application": "Data-centre airflow, porous rack resistance and thermal analysis",
            "study_type": "Transient buoyant CFD (existing source case)",
            "units": "SI",
        })
        workspace.document["brief"].update({
            "problem_statement": "Integrate and inspect the existing Data Centre v6 room-airflow and thermal CFD engineering model in PEx.",
            "objectives": "Preserve the source OpenFOAM case; reconstruct the 10 x 3 x 5 m room and six rack cell zones; maintain physical region and boundary provenance; prepare a reproducible PEx-managed analysis workflow.",
            "deliverables": "Engineering model, geometry/topology mapping, mesh and solver audits, result visualisation, rack metrics and a provenance-backed report.",
            "assumptions": "Imported boxes are analytic representations reconstructed from source cell-zone bounds, not native CAD B-reps. Porous coefficients and detailed fan performance are not fabricated.",
            "data_sources": [{"name": "Data Centre v6 OpenFOAM source case", "role": "read-only solver case", "path": source_rel_text, "status": "registered read-only"}, {"name": "Geometry source register", "role": "engineering geometry provenance", "path": str(Path(__import__("os").path.relpath(manifest_path, destination))), "status": "imported"}],
        })
        workspace.document["geometry"].update({
            "source_type": "Derived from OpenFOAM geometry manifest and cell-zone bounds",
            "source_path": source_rel_text,
            "units": "m",
            "length_m": length,
            "width_m": width,
            "height_m": height,
            "equipment": [],
        })
        workspace.document["solver"].update({
            "engine": "OpenFOAM Foundation 14",
            "solver": f"foamRun / {solver_name}",
            "run_mode": "Transient",
            "start_time_s": start_time,
            "end_time_s": end_time,
            "time_step_s": delta_t,
            "write_interval_s": write_interval,
            "integration_note": "Existing case registered read-only. Run from a PEx-managed working copy after solver preflight.",
        })

        envelope_id = _stable_id(project_key, "geometry", "Computational envelope")
        envelope = BoxGeometry(
            id=envelope_id,
            name="Computational envelope",
            position=Point3D(x_m=pex_room_bounds[0], y_m=pex_room_bounds[2], z_m=pex_room_bounds[4]),
            length_m=length,
            width_m=width,
            height_m=height,
            tags=["envelope", "derived_from_openfoam_manifest", "source_v6"],
        )
        air_id = _stable_id(project_key, "material", "Air")
        air = Material(
            id=air_id,
            name="Air (source-case Boussinesq reference)",
            category=MaterialCategory.FLUID,
            density_kg_m3=physical.get("rho0_kg_m3"),
            dynamic_viscosity_pa_s=physical.get("dynamic_viscosity_pa_s"),
            specific_heat_j_kg_k=physical.get("cp_j_kg_k"),
            thermal_conductivity_w_m_k=physical.get("thermal_conductivity_w_m_k"),
            reference_temperature_K=physical.get("reference_temperature_K"),
            source="CFD/DATA_CENTRE/.../constant/physicalProperties; thermal conductivity derived as mu*Cp/Pr",
            notes=f"Equation of state: {physical.get('equation_of_state')}; Boussinesq beta={physical.get('beta_per_K')} 1/K; Pr={physical.get('prandtl')}. Inspect source properties and solver thermophysical configuration before reuse.",
        )
        fluid_region_id = _stable_id(project_key, "region", "Room air")
        fluid_region = Region(
            id=fluid_region_id,
            name="Room air",
            role=RegionRole.FLUID,
            material_id=air_id,
            geometry_ids=[envelope_id],
            notes="Background fluid volume represented by the computational envelope minus the six child rack zones after conformal fragmentation.",
        )
        geometry = [envelope]
        regions = [fluid_region]
        equipment: list[Equipment] = []
        assignments: list[DomainAssignment] = []
        region_rows: list[dict[str, Any]] = [{"name": "Room air", "region_type": "Fluid", "material": air.name, "description": "Background fluid region within computational envelope."}]
        equipment_rows: list[dict[str, Any]] = []
        rack_imports: list[dict[str, Any]] = []

        for row in rack_rows:
            bounds = _source_bounds(row)
            mapped = _source_to_pex_bounds(bounds, source_depth_max)
            rack_name = f"Server rack {row['name'].strip()}"
            geometry_id = _stable_id(project_key, "geometry", rack_name)
            geom = BoxGeometry(
                id=geometry_id,
                name=rack_name,
                position=Point3D(x_m=mapped[0], y_m=mapped[2], z_m=mapped[4]),
                length_m=mapped[1] - mapped[0],
                width_m=mapped[3] - mapped[2],
                height_m=mapped[5] - mapped[4],
                tags=["rack_zone", "porous", "derived_from_openfoam_cellzone", row.get("OpenFOAM_group", "")],
            )
            geometry.append(geom)
            region_name = f"{row['name'].strip()} porous cell zone"
            region_id = _stable_id(project_key, "region", region_name)
            heat = _number(row, "heat_source_W") if row.get("heat_source_W", "").strip() else 0.0
            volume = geom.length_m * geom.width_m * geom.height_m
            if row.get("volume_m3", "").strip():
                declared_volume = _number(row, "volume_m3")
                if not math.isclose(volume, declared_volume, rel_tol=1e-8, abs_tol=1e-8):
                    raise DataCentreImportError(f"Derived volume for {row['name']} ({volume:g} m3) does not match manifest ({declared_volume:g} m3).")
            rack_region = Region(
                id=region_id,
                name=region_name,
                role=RegionRole.POROUS,
                material_id=air_id,
                geometry_ids=[geometry_id],
                porous_model="darcy_forchheimer",
                notes="Porous cell zone from OpenFOAM createZonesDict. Darcy and Forchheimer resistance tensors were not supplied in geometry_manifest.csv and remain unset pending calibrated source data.",
            )
            equipment_id = _stable_id(project_key, "equipment", rack_name)
            equip = Equipment(
                id=equipment_id,
                name=rack_name,
                kind=EquipmentKind.SERVER_RACK,
                geometry_id=geometry_id,
                thermal_power_w=heat,
                notes=f"OpenFOAM cellZone: {row.get('OpenFOAM_group', '')}; source heat_source_W={heat:g}; derived box volume={volume:g} m3.",
            )
            regions.append(rack_region)
            equipment.append(equip)
            assignments.append(DomainAssignment(
                geometry_id=geometry_id,
                role="porous",
                region_id=region_id,
                equipment_id=equipment_id,
                material_id=air_id,
                notes=f"Imported from source cellZone {row.get('OpenFOAM_group', '')}; resistance coefficients require review.",
            ))
            region_rows.append({"name": region_name, "region_type": "Porous", "material": air.name, "description": rack_region.notes})
            equipment_rows.append({
                "name": rack_name, "equipment_type": "Server rack", "quantity": 1,
                "length_m": geom.length_m, "width_m": geom.width_m, "height_m": geom.height_m,
                "power_w": 0.0, "airflow_m3_s": 0.0, "pressure_rise_pa": 0.0,
                "rotational_speed_rpm": 0.0, "x_m": geom.position.x_m,
                "y_m": geom.position.y_m, "z_m": geom.position.z_m,
            })
            rack_imports.append({
                "source_name": row["name"],
                "openfoam_cell_zone": row.get("OpenFOAM_group", ""),
                "geometry_id": geometry_id,
                "region_id": region_id,
                "equipment_id": equipment_id,
                "source_bounds_m_XYZ": list(bounds),
                "pex_bounds_m_XYZ": list(mapped),
                "derived_volume_m3": volume,
                "declared_volume_m3": _number(row, "volume_m3") if row.get("volume_m3", "").strip() else None,
                "heat_source_W": heat,
            })

        boundaries: list[BoundaryCondition] = []
        boundary_workspace_rows: list[dict[str, Any]] = []
        boundary_imports: list[dict[str, Any]] = []
        for row in boundary_rows:
            bounds = _source_bounds(row, allow_zero_thickness=True)
            mapped = _source_to_pex_bounds(bounds, source_depth_max)
            name = row["name"].strip()
            note = row.get("notes", "").strip()
            is_inlet = "supply" in name.casefold() or "inlet" in name.casefold()
            kind = BoundaryKind.INLET if is_inlet else BoundaryKind.OUTLET
            condition = ""
            vector = None
            quantity = ""
            units = ""
            value = None
            if name in {"coldAisleSupply", "coldaislesupply"} and velocity_text:
                block = _boundary_patch_block(velocity_text, name)
                vector_src = _parse_vector(block, "value")
                if vector_src:
                    # source (X,Y,Z) -> PEx (X,-Z,Y); transform vector without translation.
                    vector = Vector3D(x=vector_src[0], y=-vector_src[2], z=vector_src[1])
                    condition = "fixedValue velocity imported from 0/U"
                    quantity, units = "velocity", "m/s"
                    value = math.sqrt(sum(component * component for component in vector_src))
                else:
                    condition = "Supply boundary from geometry manifest; inspect 0/U for exact velocity profile."
                    quantity, units = "velocity", "m/s"
            else:
                p_block = _boundary_patch_block(pressure_text, name) if pressure_text else ""
                t_block = _boundary_patch_block(temp_text, name) if temp_text else ""
                p_type = _foam_entry(p_block, "type", "not found")
                t_type = _foam_entry(t_block, "type", "not found")
                parsed_pressure = _foam_number(p_block, "value") if p_block else None
                if parsed_pressure is not None:
                    value = parsed_pressure
                condition = f"Pressure field p_rgh: {p_type}; temperature field T: {t_type}. Review pressure reference and backflow thermal conditions."
                quantity, units = "pressure", "Pa"
            boundary_id = _stable_id(project_key, "boundary", name)
            boundaries.append(BoundaryCondition(
                id=boundary_id,
                name=name,
                region_id=fluid_region_id,
                geometry_ids=[envelope_id],
                kind=kind,
                physics=BoundaryPhysics.FLUID,
                condition=condition,
                quantity=quantity,
                value=value,
                vector_value=vector,
                units=units,
                notes=f"OpenFOAM patch; source coordinate frame X=length, Y=vertical, Z=depth. Source note: {note}. PEx patch bounds (m): X[{mapped[0]:g},{mapped[1]:g}], Y[{mapped[2]:g},{mapped[3]:g}], Z[{mapped[4]:g},{mapped[5]:g}]. Exact face selection is retained in import-manifest.json; envelope reference is not a persistent CAD face selection.",
            ))
            boundary_workspace_rows.append({"name": name, "region": "Room air", "boundary_type": kind.value.title(), "condition": condition, "value": "", "units": units})
            boundary_imports.append({
                "name": name,
                "source_patch": row.get("OpenFOAM_group", name),
                "source_bounds_m_XYZ": list(bounds),
                "pex_bounds_m_XYZ": list(mapped),
                "nominal_area_m2": _number(row, "nominal_area_m2") if row.get("nominal_area_m2", "").strip() else None,
                "source_notes": note,
                "boundary_id": boundary_id,
            })

        # Preserve wall patches from the built mesh where available.  Their
        # detailed thermal/wall-function settings remain linked to source files.
        poly_boundary = case / "constant" / "polyMesh" / "boundary"
        if poly_boundary.is_file():
            manifest_boundary_names = {x.name for x in boundaries}
            for patch_name, patch_type in _parse_openfoam_patch_names(poly_boundary):
                if patch_name in manifest_boundary_names or patch_type.casefold() != "wall":
                    continue
                boundary_id = _stable_id(project_key, "boundary", patch_name)
                condition = "No-slip wall from source 0/U; source thermal and wall-function details must be reviewed."
                boundaries.append(BoundaryCondition(
                    id=boundary_id, name=patch_name, region_id=fluid_region_id,
                    geometry_ids=[envelope_id], kind=BoundaryKind.WALL,
                    physics=BoundaryPhysics.FLUID, condition=condition,
                    notes=f"Imported OpenFOAM polyBoundaryMesh patch type={patch_type}; exact mesh patch association is retained in the source case.",
                ))
                boundary_workspace_rows.append({"name": patch_name, "region": "Room air", "boundary_type": "Wall", "condition": condition, "value": "", "units": ""})

        control_data = {
            "application": _foam_entry(control_clean, "application"),
            "solver_module": solver_name,
            "start_time_s": start_time,
            "end_time_s": end_time,
            "delta_t_s": delta_t,
            "write_interval_s": write_interval,
            "adjust_time_step": (_foam_entry(control_clean, "adjustTimeStep", "no") or "no").lower(),
            "max_courant": _foam_number(control_clean, "maxCo"),
            "max_delta_t_s": _foam_number(control_clean, "maxDeltaT"),
        }
        physics = PhysicsConfiguration(
            models=[PhysicsModel.FLUID_FLOW, PhysicsModel.HEAT_TRANSFER, PhysicsModel.POROUS_MEDIA],
            fluid_formulation="incompressible",
            turbulence_model="Source-case-defined; inspect turbulenceProperties and fvModels before remapping",
            energy_equation=True,
            buoyancy_model=str(physical.get("equation_of_state") or "source-case-defined"),
            gravity_m_s2=Vector3D(z=-9.81),
            expert_equation_notes="The case physicalProperties uses Boussinesq. Gravity is assumed in PEx +Z-down convention from source Y-up; verify the source gravity dictionary before generating any new solver case.",
        )
        solver = SolverConfiguration(
            adapter="openfoam-foundation14",
            formulation=f"foamRun / {solver_name}",
            run_mode="transient",
            start_time_s=start_time,
            end_time_s=max(end_time, start_time + 1e-6),
            time_step_s=max(delta_t, 1e-9),
            expert_options={"writeInterval_s": write_interval, "adjustTimeStep": control_data["adjust_time_step"], "maxCo": control_data["max_courant"], "maxDeltaT_s": control_data["max_delta_t_s"], "source_case_read_only": True},
        )
        model = EngineeringModel(
            model_id=_stable_id(project_key, "model", "Data Centre v6"),
            name=project_name,
            geometry=geometry,
            equipment=equipment,
            materials=[air],
            regions=regions,
            boundaries=boundaries,
            physics=physics,
            mesh=MeshConfiguration(
                engine="solver_native",
                global_size_m=0.1,
                minimum_size_m=0.05,
                growth_rate=1.2,
                boundary_layers=0,
                first_layer_height_m=None,
            ),
            solver=solver,
            assumptions=[
                "Geometry is reconstructed from the authoritative v6 geometry_manifest.csv and OpenFOAM createZonesDict bounds; it is not native CAD/B-rep geometry.",
                "Source coordinate frame X=length, Y=vertical, Z=depth is transformed into PEx right-handed Z-up coordinates: PEx X=source X; PEx Y=room depth-source Z; PEx Z=source Y.",
                "Porous Darcy and Forchheimer resistance tensors are not populated because calibrated coefficients were not present in the supplied geometry manifest. Do not generate a new solver case until they are reviewed.",
                "Rack heat_source_W values are imported from the geometry manifest; verify against the active source-case fvModels/source-term configuration.",
                "No fan/AHU/duct hardware geometry or fan curve was identified in the supplied v6 geometry manifest. Supply/return patches are boundaries, not physical fan equipment.",
                "Gravity is set to the conventional 9.81 m/s2 in PEx -Z; confirm against the source case gravity dictionary before any solver remapping.",
                "The original OpenFOAM source case is read-only. Any execution must use an isolated PEx-managed working copy.",
            ],
            provenance={
                "importer": "pex.projects.datacentre_v6.import_data_centre_v6",
                "imported_utc": __import__("datetime").datetime.now(__import__("datetime").timezone.utc).isoformat(),
                "source_project_root": str(project_source),
                "source_case_absolute": str(case),
                "source_case_relative": source_rel_text,
                "source_manifest": str(manifest_path),
                "source_register": str(register_path) if register_path.is_file() else None,
                "source_coordinate_frame": {"x": "length", "y": "vertical", "z": "depth", "handedness": "right"},
                "coordinate_transform": {"pex_x": "source_x", "pex_y": "room_depth - source_z", "pex_z": "source_y"},
                "physical_properties": physical,
                "control_dict": control_data,
                "source_file_hashes_sha256": hashes,
            },
        )

        ModelStore(destination).save(model)
        # Create a topology plan whose assignments preserve geometry/region/
        # equipment identities.  This is a semantic plan; meshing is not run.
        plan = DomainTopologyPlan(
            project_model_id=model.model_id,
            container_geometry_id=envelope_id,
            container_region_id=fluid_region_id,
            assignments=assignments,
            assumptions=[
                "Imported child boxes are derived from source OpenFOAM cell-zone bounds.",
                "PEx conformal topology generation has not yet been executed for this imported case.",
                "Porous coefficients remain unset; topology validation warnings are expected and solver handoff must remain gated.",
            ],
        )
        save_topology_plan(destination, plan)
        topology_findings, topology_summary = validate_topology(destination)

        workspace.document["regions"] = region_rows
        workspace.document["geometry"]["equipment"] = equipment_rows
        workspace.document["boundaries"] = boundary_workspace_rows
        workspace.document["import"] = {
            "source_kind": "openfoam_data_centre_v6",
            "status": "registered_read_only; pex_model_imported",
            "source_case": source_rel_text,
            "source_hashes": hashes,
        }
        workspace.document["integration"]["solver_handoff_state"] = "Blocked pending porous-resistance review, source gravity confirmation, mesh audit and version-specific solver preflight"
        workspace.document["integration"]["notes"] = "The original OpenFOAM case is registered read-only. PEx has reconstructed derived geometry and physical-domain links. Solver execution must use a separate PEx-managed working copy after the readiness gates pass."
        workspace.save()

        import_root = destination / "import"
        import_root.mkdir(parents=True, exist_ok=True)
        import_manifest = {
            "schema_version": 1,
            "importer": "PEx Data Centre v6 importer",
            "source_project": str(project_source),
            "source_case": source_rel_text,
            "source_case_is_read_only": True,
            "source_was_modified": False,
            "source_hashes_sha256": hashes,
            "source_coordinate_frame": {"axes": ["X=length", "Y=vertical", "Z=depth"], "handedness": "right"},
            "pex_coordinate_transform": {"X": "source X", "Y": f"{depth:g} m - source Z", "Z": "source Y"},
            "envelope": {"geometry_id": envelope_id, "source_bounds_m_XYZ": list(room_bounds), "pex_bounds_m_XYZ": list(pex_room_bounds)},
            "racks": rack_imports,
            "boundaries": boundary_imports,
            "physical_properties": physical,
            "control_dict": control_data,
            "topology": {"container_geometry_id": envelope_id, "container_region_id": fluid_region_id, "child_assignments": [item.model_dump(mode="json") for item in assignments], "summary": topology_summary, "findings": [item.model_dump(mode="json") for item in topology_findings]},
            "limitations": [
                "No native CAD solids were imported; geometry is derived from the source manifest and cell-zone boxes.",
                "No calibrated Darcy/Forchheimer coefficients were found in the manifest.",
                "No fan/AHU/duct equipment or fan curves were supplied by the manifest.",
                "Boundary selection extents are preserved as metadata; a CAD-kernel persistent face selection is not created by this import.",
                "Topology plan was created, but conformal Boolean fragmentation and meshing have not been executed.",
                "Solver handoff remains blocked until source physics and mesh mappings are reviewed.",
            ],
        }
        (import_root / "import-manifest.json").write_text(json.dumps(import_manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        (destination / "reports").mkdir(exist_ok=True)
        report_lines = [
            f"# {project_name}", "", "## Import summary", "",
            f"- Source case: `{source_rel_text}` (read-only reference)",
            f"- Envelope: {length:g} x {width:g} x {height:g} m (PEx X/Y/Z; Z up)",
            f"- Rack zones imported: {len(rack_imports)}",
            f"- Boundary patches imported: {len(boundaries)}",
            f"- Derived geometry boxes: {len(geometry)}",
            "- Native CAD imported: no; derived boxes were reconstructed from OpenFOAM dictionaries/manifest.",
            "", "## Imported racks", "", "| Rack | Cell zone | Volume (m³) | Heat (W) |", "|---|---|---:|---:|",
        ]
        for item in rack_imports:
            report_lines.append(f"| {item['source_name']} | {item['openfoam_cell_zone']} | {item['derived_volume_m3']:.3f} | {item['heat_source_W']:.0f} |")
        report_lines += ["", "## Required review before solver handoff", "", *[f"- {text}" for text in import_manifest["limitations"]], ""]
        (destination / "reports" / "data-centre-import-report.md").write_text("\n".join(report_lines), encoding="utf-8")
        return destination
    except Exception:
        # Only remove the newly-created destination; never alter the source.
        if not destination_was_present and destination.exists():
            import shutil
            shutil.rmtree(destination, ignore_errors=True)
        raise
