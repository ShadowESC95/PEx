"""PEx physical-domain ownership and conformal topology workflow.

This module creates an explicit, reviewable Gmsh OpenCASCADE BooleanFragments
recipe from the canonical engineering model. It deliberately separates:
- engineering-model classification (fluid / porous / actuator / solid / reference)
- CAD topology construction and physical-volume grouping
- mesh generation and mesh consistency inspection

A generated Gmsh mesh is not, by itself, solver-ready or physically validated.
"""
from __future__ import annotations

import json
import math
import re
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from .schema import (
    BoundaryKind,
    BoxGeometry,
    CylinderGeometry,
    EngineeringModel,
    Equipment,
    EquipmentKind,
    Material,
    MaterialCategory,
    PhysicsModel,
    Point3D,
    Region,
    RegionRole,
)
from .service import ModelStore, ModelStoreError, validate_model
from .geometry import export_gmsh_geo, geometry_facets
from .mesh_pipeline import (
    MeshProfile,
    _model_local_refinements,
    _parse_msh_counts,
    load_mesh_profile,
    run_mesh_check,
)


TOPOLOGY_PLAN = Path("geometry/domain-topology.json")
TOPOLOGY_GEO = Path("geometry/domain-topology.geo")
TOPOLOGY_REPORT = Path("reports/domain-topology-report.json")
TOPOLOGY_MESH = Path("mesh/domain-topology.msh")
TOPOLOGY_MESH_REPORT = Path("mesh/domain-topology-report.json")


class TopologyError(RuntimeError):
    """Raised when a physical-domain or topology operation is unsafe."""


class DomainAssignment(BaseModel):
    model_config = ConfigDict(extra="forbid")
    geometry_id: str
    role: Literal["porous", "actuator", "solid", "reference"]
    region_id: str | None = None
    equipment_id: str | None = None
    material_id: str | None = None
    notes: str = ""


class DomainTopologyPlan(BaseModel):
    model_config = ConfigDict(extra="forbid")
    schema_version: Literal[1] = 1
    plan_id: str = Field(default_factory=lambda: str(uuid4()))
    project_model_id: str
    container_geometry_id: str
    container_region_id: str
    operation: Literal["boolean_fragments"] = "boolean_fragments"
    assignments: list[DomainAssignment] = Field(default_factory=list)
    created_utc: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    updated_utc: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    assumptions: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def unique_geometry_assignments(self):
        ids = [item.geometry_id for item in self.assignments]
        if len(ids) != len(set(ids)):
            raise ValueError("A geometry entity can have only one domain-topology assignment.")
        if self.container_geometry_id in ids:
            raise ValueError("The container geometry cannot also be assigned as a child subregion.")
        return self


class TopologyFinding(BaseModel):
    severity: Literal["error", "warning", "info"]
    code: str
    location: str
    message: str
    action: str


def topology_plan_path(project_root: Path) -> Path:
    return Path(project_root).expanduser().resolve() / TOPOLOGY_PLAN


def _atomic_json(path: Path, payload: dict[str, Any]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(json.dumps(payload, indent=2, ensure_ascii=False, allow_nan=False), encoding="utf-8")
    temp.replace(path)
    return path


def load_topology_plan(project_root: Path) -> DomainTopologyPlan:
    path = topology_plan_path(project_root)
    if not path.is_file():
        raise TopologyError(f"Topology plan not found: {path}. Run `pex topology init PROJECT` first.")
    try:
        return DomainTopologyPlan.model_validate_json(path.read_text(encoding="utf-8"))
    except (OSError, ValidationError, ValueError) as exc:
        raise TopologyError(f"Invalid topology plan {path}: {exc}") from exc


def save_topology_plan(project_root: Path, plan: DomainTopologyPlan) -> Path:
    plan.updated_utc = datetime.now(timezone.utc).isoformat()
    return _atomic_json(topology_plan_path(project_root), plan.model_dump(mode="json"))


def _resolve(items: list[Any], reference: str, label: str) -> Any:
    matches = [item for item in items if item.id == reference or item.name.casefold() == reference.casefold()]
    if len(matches) != 1:
        if not matches:
            raise TopologyError(f"{label} not found: {reference}")
        raise TopologyError(f"{label} reference is ambiguous: {reference}")
    return matches[0]


def initialize_topology_plan(
    project_root: Path,
    *,
    container_geometry: str = "Computational envelope",
    container_region: str = "Room air",
    overwrite: bool = False,
) -> DomainTopologyPlan:
    root = Path(project_root).expanduser().resolve()
    model = ModelStore(root).load()
    existing = topology_plan_path(root)
    if existing.is_file() and not overwrite:
        return load_topology_plan(root)
    container = _resolve(model.geometry, container_geometry, "Container geometry")
    region = _resolve(model.regions, container_region, "Container fluid region")
    if str(region.role) not in {"fluid", "RegionRole.FLUID"}:
        raise TopologyError(f"Container region {region.name!r} must have role 'fluid'.")
    if container.id not in region.geometry_ids:
        raise TopologyError(
            f"Container region {region.name!r} does not reference geometry {container.name!r}. "
            "Assign the enclosing geometry to the background fluid region first."
        )
    plan = DomainTopologyPlan(
        project_model_id=model.model_id,
        container_geometry_id=container.id,
        container_region_id=region.id,
        assumptions=[
            "The container geometry is a computational envelope, not automatically a solver-ready fluid volume.",
            "Child volumes are conformally fragmented into the container using OpenCASCADE BooleanFragments.",
            "Named surfaces are resolved from semantic geometry bounds after fragmentation; imported CAD topology needs separate persistent topology mapping.",
        ],
    )
    save_topology_plan(root, plan)
    return plan


def _find_equipment(model: EngineeringModel, geometry_id: str) -> Equipment | None:
    return next((item for item in model.equipment if item.geometry_id == geometry_id), None)


def _find_region_for_geometry(model: EngineeringModel, geometry_id: str) -> Region | None:
    return next((item for item in model.regions if geometry_id in item.geometry_ids), None)


def classify_geometry(
    project_root: Path,
    *,
    geometry: str,
    role: Literal["porous", "actuator", "solid", "reference"],
    region_name: str | None = None,
    material: str = "Air",
    porous_model: Literal["none", "darcy", "darcy_forchheimer"] = "none",
    darcy_resistance_per_m2: tuple[float, float, float] | None = None,
    forchheimer_resistance_per_m: tuple[float, float, float] | None = None,
    equipment_kind: str | None = None,
    thermal_power_w: float = 0.0,
    airflow_m3_s: float = 0.0,
    pressure_rise_pa: float = 0.0,
    power_w: float = 0.0,
    rotational_speed_rpm: float = 0.0,
    notes: str = "",
) -> DomainAssignment:
    """Assign a child solid a physical representation and persist model links."""
    root = Path(project_root).expanduser().resolve()
    model_store = ModelStore(root)
    model = model_store.load()
    plan = load_topology_plan(root)
    obj = _resolve(model.geometry, geometry, "Geometry")
    if obj.id == plan.container_geometry_id:
        raise TopologyError("The container geometry cannot be classified as a child subregion.")
    if any(item.geometry_id == obj.id for item in plan.assignments):
        raise TopologyError(f"Geometry {obj.name!r} is already classified. Use `pex topology unassign` first if you need to revise the topology disposition.")

    if role == "reference":
        existing_region = _find_region_for_geometry(model, obj.id)
        existing_equipment = _find_equipment(model, obj.id)
        if existing_region or existing_equipment:
            raise TopologyError(
                f"Geometry {obj.name!r} already has physical region/equipment metadata. "
                "Remove or reassign those records in Model Studio before marking it reference-only."
            )

    region: Region | None = None
    material_obj = next((item for item in model.materials if item.name.casefold() == material.casefold()), None)
    if role in {"porous", "actuator", "solid"}:
        if material_obj is None:
            raise TopologyError(
                f"Material {material!r} does not exist. Create and review its SI properties in Model Studio before assigning this region."
            )
        if role == "solid" and str(material_obj.category) not in {"solid", "MaterialCategory.SOLID"}:
            raise TopologyError(f"Solid obstruction requires a solid material; {material_obj.name!r} is {material_obj.category}.")
        if role in {"porous", "actuator"} and str(material_obj.category) not in {"fluid", "porous", "user_defined", "MaterialCategory.FLUID", "MaterialCategory.POROUS", "MaterialCategory.USER"}:
            raise TopologyError(f"{role} region requires a fluid-compatible material, not {material_obj.category}.")

        existing_region = _find_region_for_geometry(model, obj.id)
        if existing_region and existing_region.id == plan.container_region_id:
            raise TopologyError(f"Geometry {obj.name!r} is already the background container region.")

        role_enum = {
            "porous": RegionRole.POROUS,
            "actuator": RegionRole.FLUID,
            "solid": RegionRole.SOLID,
        }[role]
        if existing_region and str(existing_region.role) != role_enum.value:
            raise TopologyError(
                f"Geometry {obj.name!r} is already linked to region {existing_region.name!r} with role {existing_region.role!r}. "
                "Change its region role in Model Studio before reclassifying the topology."
            )
        if role == "porous":
            darcy = Point3D(x_m=darcy_resistance_per_m2[0], y_m=darcy_resistance_per_m2[1], z_m=darcy_resistance_per_m2[2]) if darcy_resistance_per_m2 else None
            forch = Point3D(x_m=forchheimer_resistance_per_m[0], y_m=forchheimer_resistance_per_m[1], z_m=forchheimer_resistance_per_m[2]) if forchheimer_resistance_per_m else None
            region = existing_region or Region(
                name=region_name or f"{obj.name} porous region",
                role=role_enum,
                material_id=material_obj.id,
                geometry_ids=[obj.id],
            )
            region.name = region_name or region.name
            region.material_id = material_obj.id
            region.porous_model = porous_model
            region.darcy_resistance_per_m2 = darcy
            region.forchheimer_resistance_per_m = forch
            region.notes = notes or "Porous subregion created by PEx topology assignment. Supply measured/calibrated resistance coefficients before solver handoff."
            if PhysicsModel.POROUS_MEDIA not in model.physics.models:
                model.physics.models.append(PhysicsModel.POROUS_MEDIA)
        else:
            region = existing_region or Region(
                name=region_name or (f"{obj.name} actuator fluid zone" if role == "actuator" else f"{obj.name} solid region"),
                role=role_enum,
                material_id=material_obj.id,
                geometry_ids=[obj.id],
            )
            region.name = region_name or region.name
            region.material_id = material_obj.id
            region.notes = notes or ("Fan/actuator subregion. A solver-specific momentum source or fan model is still required." if role == "actuator" else "Solid obstruction; thermal coupling and wall treatment require review.")
        if not existing_region:
            model.regions.append(region)

    selected_kind = equipment_kind
    if selected_kind is None:
        if role == "porous":
            selected_kind = "server_rack"
        elif role == "actuator":
            selected_kind = "fan"
    equipment = _find_equipment(model, obj.id)
    if selected_kind:
        try:
            kind_enum = EquipmentKind(selected_kind)
        except ValueError as exc:
            raise TopologyError(f"Unknown equipment kind {selected_kind!r}.") from exc
        if equipment is None:
            equipment = Equipment(name=obj.name, kind=kind_enum, geometry_id=obj.id)
            model.equipment.append(equipment)
        equipment.name = obj.name
        equipment.kind = kind_enum
        equipment.thermal_power_w = thermal_power_w
        equipment.airflow_m3_s = airflow_m3_s
        equipment.pressure_rise_pa = pressure_rise_pa
        equipment.power_w = power_w
        equipment.rotational_speed_rpm = rotational_speed_rpm
    elif equipment is not None and role == "reference":
        raise TopologyError(f"Geometry {obj.name!r} has equipment metadata. Classify it physically or remove/reassign its equipment record in Model Studio before marking it reference-only.")

    model_store.save(model)
    assignment = DomainAssignment(
        geometry_id=obj.id,
        role=role,
        region_id=region.id if region else None,
        equipment_id=equipment.id if equipment else None,
        material_id=material_obj.id if material_obj else None,
        notes=notes,
    )
    plan.assignments.append(assignment)
    save_topology_plan(root, plan)

    # Keep the separate Physics Workbench project config aligned with the new
    # fluid/porous subregion. These are declarations only, not solver mappings.
    if role in {"porous", "actuator", "solid"} and region is not None:
        physics_config_path = root / "physics" / "physics-config.json"
        if physics_config_path.is_file():
            try:
                from pex.physics.schema import PhysicsInstance
                from pex.physics.service import load_config, save_config
                config = load_config(root)
                if role == "porous":
                    porous_instance = next((item for item in config.instances if item.model_key == "porous_media" and region.id in item.region_ids), None)
                    if porous_model in {"darcy", "darcy_forchheimer"}:
                        if porous_instance is None:
                            config.instances.append(PhysicsInstance(
                                model_key="porous_media",
                                name=f"Porous media — {region.name}",
                                formulation=porous_model,
                                region_ids=[region.id],
                                assumptions=["Resistance coefficients must be supplied and reviewed before solver input generation."],
                            ))
                        else:
                            porous_instance.formulation = porous_model
                    elif porous_instance is not None:
                        porous_instance.region_ids = [rid for rid in porous_instance.region_ids if rid != region.id]
                        if not porous_instance.region_ids:
                            config.instances.remove(porous_instance)
                elif role == "actuator":
                    flow_instances = [item for item in config.instances if item.model_key == "fluid_flow" and item.enabled]
                    if flow_instances:
                        for item in flow_instances:
                            if region.id not in item.region_ids:
                                item.region_ids.append(region.id)
                    elif not any(item.model_key == "fluid_flow" and region.id in item.region_ids for item in config.instances):
                        config.instances.append(PhysicsInstance(
                            model_key="fluid_flow",
                            name="Fluid flow",
                            formulation="incompressible",
                            region_ids=[plan.container_region_id, region.id],
                            assumptions=["Fan actuator subregion requires an explicitly mapped momentum source/fan model."],
                        ))
                elif role == "solid":
                    thermal_instances = [item for item in config.instances if item.model_key == "heat_transfer" and item.enabled]
                    if thermal_instances:
                        target = thermal_instances[0]
                        target.formulation = "conjugate_heat_transfer"
                        for region_id in (plan.container_region_id, region.id):
                            if region_id not in target.region_ids:
                                target.region_ids.append(region_id)
                        target.assumptions.append(
                            "Solid region added by PEx topology assignment; verify solid-fluid interface contact and thermal boundary mapping."
                        )
                    elif any(str(x.value if hasattr(x, "value") else x) == "heat_transfer" for x in model.physics.models):
                        config.instances.append(PhysicsInstance(
                            model_key="heat_transfer",
                            name="Conjugate heat transfer",
                            formulation="conjugate_heat_transfer",
                            region_ids=[plan.container_region_id, region.id],
                            assumptions=["Solid region added by PEx topology assignment; verify solid-fluid interface contact and thermal boundary mapping."],
                        ))
                save_config(root, config)
            except Exception as exc:
                # Preserve the canonical region even if an optional physics
                # sidecar from an older package cannot be migrated.
                raise TopologyError(
                    f"The physical region was saved, but physics-config.json could not be updated: {exc}. "
                    "Review the two sidecars before continuing."
                ) from exc
    return assignment


def unassign_geometry(project_root: Path, geometry: str) -> None:
    root = Path(project_root).expanduser().resolve()
    model = ModelStore(root).load()
    plan = load_topology_plan(root)
    obj = _resolve(model.geometry, geometry, "Geometry")
    assignment = next((item for item in plan.assignments if item.geometry_id == obj.id), None)
    if assignment is None:
        raise TopologyError(f"Geometry {obj.name!r} has no topology assignment.")
    # Do not silently delete physical regions/equipment; unassign only the plan
    # relationship. The engineering model records remain for deliberate editing.
    plan.assignments = [item for item in plan.assignments if item.geometry_id != obj.id]
    save_topology_plan(root, plan)


def _bounds(obj) -> tuple[tuple[float, float, float], tuple[float, float, float]]:
    facets = geometry_facets(obj, 48)
    points = [point for facet in facets for point in facet.vertices]
    if not points:
        raise TopologyError(f"Cannot determine geometry bounds for {obj.name!r}.")
    lo = tuple(min(p[i] for p in points) for i in range(3))
    hi = tuple(max(p[i] for p in points) for i in range(3))
    return lo, hi


def _aabb_overlap(a, b, tol: float = 1e-8) -> bool:
    return all(min(a[1][i], b[1][i]) - max(a[0][i], b[0][i]) > tol for i in range(3))


def validate_topology(project_root: Path) -> tuple[list[TopologyFinding], dict[str, Any]]:
    root = Path(project_root).expanduser().resolve()
    model = ModelStore(root).load()
    plan = load_topology_plan(root)
    findings: list[TopologyFinding] = []
    geometry_by_id = {item.id: item for item in model.geometry}
    region_by_id = {item.id: item for item in model.regions}
    equipment_by_id = {item.id: item for item in model.equipment}

    def add(severity, code, location, message, action):
        findings.append(TopologyFinding(severity=severity, code=code, location=location, message=message, action=action))

    if plan.project_model_id != model.model_id:
        add("error", "MODEL_ID_MISMATCH", "topology", "Topology plan belongs to a different engineering model.", "Recreate the topology plan from the current engineering model.")
    container = geometry_by_id.get(plan.container_geometry_id)
    container_region = region_by_id.get(plan.container_region_id)
    if container is None:
        add("error", "CONTAINER_GEOMETRY_MISSING", "topology/container", "Container geometry no longer exists.", "Relink the topology plan to the enclosing geometry.")
    elif any(abs(a) > 1e-12 for a in (container.rotation_deg.x_deg, container.rotation_deg.y_deg, container.rotation_deg.z_deg)):
        add("error", "CONTAINER_ROTATED_UNSUPPORTED", f"geometry/{container.name}", "The current parametric topology exporter requires an axis-aligned container for reliable named boundary resolution.", "Use an unrotated enclosing envelope or import the CAD and establish topology-aware named faces.")
    if container_region is None:
        add("error", "CONTAINER_REGION_MISSING", "topology/container", "Background fluid region no longer exists.", "Relink the topology plan to the background fluid region.")
    elif str(container_region.role) not in {"fluid", "RegionRole.FLUID"}:
        add("error", "CONTAINER_REGION_ROLE", f"regions/{container_region.name}", "Container region must be fluid.", "Select a background fluid region for the computational envelope.")

    assignments_by_id = {item.geometry_id: item for item in plan.assignments}
    for assignment in plan.assignments:
        if assignment.geometry_id not in geometry_by_id:
            add("error", "ASSIGNED_GEOMETRY_REFERENCE_MISSING", f"topology/assignments/{assignment.geometry_id}", "Topology assignment references a geometry body that no longer exists.", "Remove the stale topology assignment or restore/relink the geometry body.")
    for obj in model.geometry:
        if obj.id == plan.container_geometry_id:
            continue
        assignment = assignments_by_id.get(obj.id)
        if assignment is None:
            add("error", "GEOMETRY_ROLE_UNASSIGNED", f"geometry/{obj.name}", "Geometry has no physical-domain disposition.", "Assign it as porous, actuator, solid or reference-only before building conformal topology.")
            continue
        if assignment.role in {"porous", "actuator", "solid"} and not assignment.region_id:
            add("error", "REGION_REFERENCE_EMPTY", f"geometry/{obj.name}", "Physical-domain assignment has no region reference.", "Recreate the assignment and attach a compatible physical region.")
        if assignment.region_id and assignment.region_id not in region_by_id:
            add("error", "REGION_REFERENCE_MISSING", f"geometry/{obj.name}", "Topology assignment references a missing region.", "Repair the assignment in Model Studio or reclassify the geometry.")
        if assignment.equipment_id and assignment.equipment_id not in equipment_by_id:
            add("error", "EQUIPMENT_REFERENCE_MISSING", f"geometry/{obj.name}", "Topology assignment references missing equipment metadata.", "Repair the equipment link in Model Studio.")
        if assignment.role == "porous":
            region = region_by_id.get(assignment.region_id or "")
            if region:
                if str(region.role) not in {"porous", "RegionRole.POROUS"}:
                    add("error", "POROUS_REGION_ROLE", f"regions/{region.name}", "Porous assignment is not linked to a porous physical region.", "Create or relink a porous region for this geometry.")
                if str(region.porous_model) in {"none", "None"}:
                    add("warning", "POROUS_MODEL_UNDEFINED", f"regions/{region.name}", "No Darcy/Forchheimer formulation is selected.", "Choose Darcy or Darcy–Forchheimer and enter calibrated directional coefficients.")
                else:
                    if region.darcy_resistance_per_m2 is None:
                        add("warning", "DARCY_COEFFICIENTS_MISSING", f"regions/{region.name}", "Darcy resistance tensor is not populated.", "Enter positive directional resistance coefficients in 1/m² from measured or documented porous-media data.")
                    else:
                        dvals = [region.darcy_resistance_per_m2.x_m, region.darcy_resistance_per_m2.y_m, region.darcy_resistance_per_m2.z_m]
                        if not all(math.isfinite(v) and v >= 0 for v in dvals) or not any(v > 0 for v in dvals):
                            add("error", "DARCY_COEFFICIENTS_INVALID", f"regions/{region.name}", "Darcy resistance values must be finite, non-negative and at least one direction must be positive.", "Correct the tensor using calibrated SI values in 1/m².")
                    if str(region.porous_model) == "darcy_forchheimer" and region.forchheimer_resistance_per_m is None:
                        add("warning", "FORCHHEIMER_COEFFICIENTS_MISSING", f"regions/{region.name}", "Forchheimer resistance tensor is not populated.", "Enter non-negative directional inertial resistance coefficients in 1/m; zeros are valid where no inertial term is justified.")
                    elif region.forchheimer_resistance_per_m is not None:
                        fvals = [region.forchheimer_resistance_per_m.x_m, region.forchheimer_resistance_per_m.y_m, region.forchheimer_resistance_per_m.z_m]
                        if not all(math.isfinite(v) and v >= 0 for v in fvals):
                            add("error", "FORCHHEIMER_COEFFICIENTS_INVALID", f"regions/{region.name}", "Forchheimer resistance values must be finite and non-negative.", "Correct the tensor using calibrated SI values in 1/m.")
            equip = equipment_by_id.get(assignment.equipment_id or "")
            if equip and equip.thermal_power_w <= 0:
                add("warning", "RACK_HEAT_LOAD_MISSING", f"equipment/{equip.name}", "No rack heat load is assigned.", "Enter measured/design IT heat dissipation or explicitly record an unpowered rack.")
        elif assignment.role == "actuator":
            region = region_by_id.get(assignment.region_id or "")
            if region and str(region.role) not in {"fluid", "RegionRole.FLUID"}:
                add("error", "ACTUATOR_REGION_ROLE", f"regions/{region.name}", "An actuator zone must be a fluid region in this topology model.", "Assign a fluid subregion for the fan actuator volume.")
            equip = equipment_by_id.get(assignment.equipment_id or "")
            if equip and not equip.fan_curve and equip.airflow_m3_s <= 0 and equip.pressure_rise_pa <= 0:
                add("warning", "FAN_DUTY_MISSING", f"equipment/{equip.name}", "Fan actuator has no airflow, pressure rise or fan curve.", "Enter a manufacturer/test fan curve or documented operating point before solver handoff.")
        elif assignment.role == "solid":
            region = region_by_id.get(assignment.region_id or "")
            if region and str(region.role) not in {"solid", "RegionRole.SOLID"}:
                add("error", "SOLID_REGION_ROLE", f"regions/{region.name}", "Solid obstruction is not linked to a solid region.", "Assign a solid material and solid physical region.")

    # Parent/child containment and child/child non-overlap checks are based on
    # exact analytic/tessellated bounds. They are preflight checks, not a CAD
    # kernel proof; Gmsh OpenCASCADE still performs the Boolean operation.
    active_children = [geometry_by_id[g] for g, a in assignments_by_id.items() if g in geometry_by_id and a.role != "reference"]
    if container is not None:
        container_bounds = _bounds(container)
        for child in active_children:
            child_bounds = _bounds(child)
            outside = any(child_bounds[0][i] < container_bounds[0][i] - 1e-7 or child_bounds[1][i] > container_bounds[1][i] + 1e-7 for i in range(3))
            if outside:
                add("error", "CHILD_OUTSIDE_CONTAINER", f"geometry/{child.name}", "Child geometry extends outside the computational envelope.", "Move or resize the child body, or define a larger/more suitable container.")
        for i, first in enumerate(active_children):
            for second in active_children[i + 1:]:
                if _aabb_overlap(_bounds(first), _bounds(second)):
                    add("error", "CHILD_AABB_OVERLAP", f"geometry/{first.name}/{second.name}", "Child geometry bounding boxes overlap; the current automated region classifier cannot safely assign the fragments.", "Resolve the overlap explicitly in CAD, or use a topology-aware exact classification workflow. Do not mesh this plan.")

    # Existing model findings still apply, but geometry containment is handled
    # here with the explicit parent/child topology plan.
    for issue in validate_model(model):
        if issue.code in {"REGION_GEOMETRY_EMPTY", "BOUNDARY_SELECTION_EMPTY", "SOLVER_HANDOFF_GATED"}:
            continue
        if issue.code == "REGION_MATERIAL_ROLE" and any(a.role == "porous" and a.region_id for a in plan.assignments):
            # Porous regions intentionally use fluid material properties in a
            # volume-averaged flow resistance formulation.
            continue
        add(issue.severity, issue.code, issue.location, issue.message, issue.action)

    if not any(item.kind == BoundaryKind.INLET for item in model.boundaries):
        add("warning", "INLET_MISSING", "boundaries", "No flow inlet is registered.", "Create a velocity/mass-flow/pressure inlet on a named surface selection.")
    if not any(item.kind == BoundaryKind.OUTLET for item in model.boundaries):
        add("warning", "OUTLET_MISSING", "boundaries", "No flow outlet is registered.", "Create an appropriate outlet condition on a named surface selection.")
    if any(str(x.value if hasattr(x, "value") else x) == "heat_transfer" for x in model.physics.models):
        if not any(str(b.physics) in {"thermal", "BoundaryPhysics.THERMAL"} for b in model.boundaries):
            add("warning", "THERMAL_BC_MISSING", "boundaries", "No thermal boundary condition or documented adiabatic assumption is registered.", "Define wall temperature/heat flux, or explicitly record and review adiabatic walls.")

    selections_by_id = {item.id: item for item in model.named_selections}
    active_geometry_ids = {plan.container_geometry_id} | {
        item.geometry_id for item in plan.assignments if item.role != "reference"
    }
    for boundary in model.boundaries:
        if not boundary.named_selection_ids:
            add("warning", "BOUNDARY_WITHOUT_NAMED_SELECTION", f"boundaries/{boundary.name}", "Boundary condition is not linked to a named surface selection.", "Assign a persistent named selection before solver mapping.")
        for selection_id in boundary.named_selection_ids:
            selection = selections_by_id.get(selection_id)
            if selection is None:
                add("error", "BOUNDARY_SELECTION_REFERENCE_MISSING", f"boundaries/{boundary.name}", f"Boundary references missing named selection ID {selection_id}.", "Relink the boundary to an existing named selection.")
                continue
            if selection.entity_dimension != "surface":
                add("error", "BOUNDARY_SELECTION_NOT_SURFACE", f"boundaries/{boundary.name}", f"Selection {selection.name!r} is not a surface selection.", "Select a surface entity for this boundary condition.")
                continue
            if selection.selection_method != "semantic_labels" or not selection.subentities:
                add("error", "BOUNDARY_SELECTION_FACE_UNSUPPORTED", f"boundaries/{boundary.name}", f"Selection {selection.name!r} does not contain explicit semantic face labels.", "Select supported named faces; whole-geometry CAD face resolution is not implemented in this topology release.")
                continue
            boundary_region = region_by_id.get(boundary.region_id)
            if boundary_region is None:
                add("error", "BOUNDARY_REGION_REFERENCE_MISSING", f"boundaries/{boundary.name}", f"Boundary references missing region ID {boundary.region_id}.", "Relink the boundary to a valid physical region.")
            for geometry_id in selection.geometry_ids:
                geometry_obj = geometry_by_id.get(geometry_id)
                if geometry_obj is None:
                    add("error", "SELECTION_GEOMETRY_MISSING", f"selections/{selection.name}", f"Named selection references missing geometry ID {geometry_id}.", "Repair the named selection against a current geometry body.")
                    continue
                if geometry_id not in active_geometry_ids:
                    add("error", "BOUNDARY_SELECTION_GEOMETRY_INACTIVE", f"boundaries/{boundary.name}", f"Selection {selection.name!r} references geometry {geometry_obj.name!r}, which is excluded from active topology.", "Reassign the geometry to a physical role or attach the boundary to an active geometry surface.")
                    continue
                if boundary_region is not None and geometry_id not in boundary_region.geometry_ids:
                    add("error", "BOUNDARY_SELECTION_REGION_MISMATCH", f"boundaries/{boundary.name}", f"Selection {selection.name!r} belongs to geometry {geometry_obj.name!r}, which is not part of boundary region {boundary_region.name!r}.", "Assign the selection to a boundary whose physical region owns that geometry, or correct the region/geometry ownership.")
                if any(abs(a) > 1e-12 for a in (geometry_obj.rotation_deg.x_deg, geometry_obj.rotation_deg.y_deg, geometry_obj.rotation_deg.z_deg)):
                    add("error", "BOUNDARY_SELECTION_ROTATED_UNSUPPORTED", f"boundaries/{boundary.name}", f"Selection {selection.name!r} references rotated geometry not supported by the current semantic surface exporter.", "Use an axis-aligned parametric body or wait for persistent CAD topology mapping.")
                    continue
                supported_faces = (
                    {"x_min", "x_max", "y_min", "y_max", "z_min", "z_max"}
                    if isinstance(geometry_obj, BoxGeometry)
                    else {"cap_min", "cap_max"}
                    if isinstance(geometry_obj, CylinderGeometry)
                    else set()
                )
                unsupported = set(selection.subentities) - supported_faces
                if unsupported:
                    add("error", "BOUNDARY_SELECTION_FACE_UNSUPPORTED", f"boundaries/{boundary.name}", f"Selection {selection.name!r} contains unsupported semantic faces: {sorted(unsupported)}.", "Select supported axis-aligned box faces or cylinder caps; imported/curved CAD face mapping is a later release.")

    summary = {
        "project_model_id": model.model_id,
        "container_geometry": container.name if container else None,
        "container_region": container_region.name if container_region else None,
        "geometry_count": len(model.geometry),
        "classified_child_count": len(plan.assignments),
        "porous_regions": sum(1 for x in plan.assignments if x.role == "porous"),
        "actuator_regions": sum(1 for x in plan.assignments if x.role == "actuator"),
        "solid_regions": sum(1 for x in plan.assignments if x.role == "solid"),
        "reference_only": sum(1 for x in plan.assignments if x.role == "reference"),
        "named_selections": len(model.named_selections),
        "boundaries": len(model.boundaries),
        "errors": sum(x.severity == "error" for x in findings),
        "warnings": sum(x.severity == "warning" for x in findings),
        "geometry_ready": not any(x.severity == "error" for x in findings),
        "solver_ready": False,
        "solver_ready_reason": "Canonical model-to-solver mapping and adapter verification are a separate release gate.",
    }
    return findings, summary


def _q(value: str) -> str:
    return '"' + str(value).replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ") + '"'


def _fmt(value: float) -> str:
    return f"{float(value):.12g}"


def _child_bbox_geo(obj) -> tuple[float, float, float, float, float, float]:
    lo, hi = _bounds(obj)
    eps = max(max(hi[i] - lo[i] for i in range(3)) * 1e-7, 1e-8)
    return (lo[0]-eps, lo[1]-eps, lo[2]-eps, hi[0]+eps, hi[1]+eps, hi[2]+eps)


def _selection_surface_lines(model: EngineeringModel, active_ids: set[str], start_tag: int) -> tuple[list[str], int, list[str]]:
    """Resolve supported semantic selections against post-Boolean surfaces.

    This is exact only for axis-aligned analytic box faces and unrotated
    cylinder caps. Unsupported selections are recorded, never silently mapped.
    """
    by_id = {item.id: item for item in model.geometry}
    lines: list[str] = []
    notes: list[str] = []
    next_group = start_tag
    for selection in model.named_selections:
        if selection.entity_dimension != "surface":
            continue
        surface_vars: list[str] = []
        for geometry_id in selection.geometry_ids:
            obj = by_id.get(geometry_id)
            if obj is None or geometry_id not in active_ids:
                continue
            if isinstance(obj, CylinderGeometry) and "lateral" in selection.subentities:
                notes.append(f"// NOTE: {selection.name}: curved cylinder lateral selection requires exact CAD topology mapping and was not emitted.")
                continue
            if any(abs(a) > 1e-12 for a in (obj.rotation_deg.x_deg, obj.rotation_deg.y_deg, obj.rotation_deg.z_deg)):
                notes.append(f"// NOTE: {selection.name}: rotated geometry face selection is not emitted by this semantic bounding-box exporter.")
                continue
            facets = geometry_facets(obj, 48)
            for subentity in selection.subentities:
                points = [p for facet in facets if facet.subentity == subentity for p in facet.vertices]
                if not points:
                    continue
                lo = [min(p[i] for p in points) for i in range(3)]
                hi = [max(p[i] for p in points) for i in range(3)]
                span = max(hi[i] - lo[i] for i in range(3))
                eps = max(span * 1e-7, 1e-8)
                bb = [lo[0]-eps, lo[1]-eps, lo[2]-eps, hi[0]+eps, hi[1]+eps, hi[2]+eps]
                var = f"_pie_sel_{next_group}_{len(surface_vars)}"
                lines.append(f"{var}() = Surface In BoundingBox {{{', '.join(_fmt(x) for x in bb)}}};")
                surface_vars.append(f"{var}()")
        if surface_vars:
            lines.append(f"Physical Surface({_q(selection.name)}, {next_group}) = {{{', '.join(surface_vars)}}};")
            next_group += 1
        else:
            notes.append(f"// NOTE: Named selection {selection.name!r} was not emitted (unsupported geometry/selection type).")
    return lines, next_group, notes


def _solid_interface_surface_lines(
    obj,
    container_bounds: tuple[tuple[float, float, float], tuple[float, float, float]],
    label: str,
    physical_tag: int,
) -> tuple[list[str], list[str]]:
    """Create interface groups for supported solid faces, excluding exterior faces.

    Box faces and planar cylinder caps are supported. Curved lateral cylinder
    faces and rotated objects are deliberately not inferred from tessellations.
    """
    notes: list[str] = []
    lines: list[str] = []
    angles = (obj.rotation_deg.x_deg, obj.rotation_deg.y_deg, obj.rotation_deg.z_deg)
    if any(abs(a) > 1e-12 for a in angles):
        return [], [f"// NOTE: {label}: rotated solid interface faces require persistent CAD topology mapping; no interface group emitted."]
    if isinstance(obj, CylinderGeometry):
        facets = [x for x in geometry_facets(obj, 48) if x.subentity != "lateral"]
        notes.append(f"// NOTE: {label}: curved cylindrical lateral interface is not exported by the semantic-face interface path.")
    else:
        facets = geometry_facets(obj, 48)

    selected: list[str] = []
    parent_lo, parent_hi = container_bounds
    parent_span = max(parent_hi[i] - parent_lo[i] for i in range(3))
    tol = max(parent_span * 1e-8, 1e-8)
    for index, facet in enumerate(facets):
        pts = facet.vertices
        lo = [min(p[i] for p in pts) for i in range(3)]
        hi = [max(p[i] for p in pts) for i in range(3)]
        # If a planar face lies on an exterior container plane, it is an
        # external wall, not a fluid-solid interface (e.g. a rack sitting on floor).
        on_outer_plane = any(
            abs(hi[axis] - lo[axis]) <= tol
            and (
                abs(lo[axis] - parent_lo[axis]) <= tol
                or abs(hi[axis] - parent_hi[axis]) <= tol
            )
            for axis in range(3)
        )
        if on_outer_plane:
            continue
        if isinstance(obj, CylinderGeometry) and facet.subentity == "lateral":
            continue
        span = max(hi[i] - lo[i] for i in range(3))
        eps = max(span * 1e-7, 1e-8)
        bb = [lo[0]-eps, lo[1]-eps, lo[2]-eps, hi[0]+eps, hi[1]+eps, hi[2]+eps]
        var = f"_pie_solid_interface_{physical_tag}_{index}"
        lines.append(f"{var}() = Surface In BoundingBox {{{', '.join(_fmt(x) for x in bb)}}};")
        selected.append(f"{var}()")
    if selected:
        lines.append(f"Physical Surface({_q(label)}, {physical_tag}) = {{{', '.join(selected)}}};")
    else:
        notes.append(f"// NOTE: {label}: no supported internal interface faces were identified; inspect CAD topology manually.")
    return lines, notes


def _mesh_control_lines(project_root: Path, model: EngineeringModel) -> tuple[list[str], dict[str, Any]]:
    """Translate the existing PEx mesh profile (including local boxes) into GEO fields."""
    profile = load_mesh_profile(project_root, model)
    lines = [
        f"Mesh.MeshSizeMin = {_fmt(profile.minimum_size_m)};",
        f"Mesh.MeshSizeMax = {_fmt(profile.global_size_m)};",
        f"Mesh.MeshSizeFromCurvature = {int(profile.curvature_elements_per_circle)};",
        "Mesh.MeshSizeFromPoints = 0;",
        "Mesh.MeshSizeExtendFromBoundary = 0;",
        f"Mesh.Algorithm = {int(profile.algorithm_2d)};",
        f"Mesh.Algorithm3D = {int(profile.algorithm_3d)};",
        f"Mesh.Optimize = {1 if profile.optimize else 0};",
        f"Mesh.OptimizeNetgen = {1 if profile.optimize_netgen else 0};",
        "Mesh.MshFileVersion = 4.1;",
        "Mesh.Binary = 0;",
    ]
    refinements = _model_local_refinements(model, profile)
    field_ids: list[int] = []
    next_id = 1
    for box in refinements:
        idx = next_id
        next_id += 1
        field_ids.append(idx)
        lines.extend([
            f"Field[{idx}] = Box;",
            f"Field[{idx}].VIn = {_fmt(box.target_size_m)};",
            f"Field[{idx}].VOut = {_fmt(profile.global_size_m)};",
            f"Field[{idx}].XMin = {_fmt(box.xmin_m)};",
            f"Field[{idx}].XMax = {_fmt(box.xmax_m)};",
            f"Field[{idx}].YMin = {_fmt(box.ymin_m)};",
            f"Field[{idx}].YMax = {_fmt(box.ymax_m)};",
            f"Field[{idx}].ZMin = {_fmt(box.zmin_m)};",
            f"Field[{idx}].ZMax = {_fmt(box.zmax_m)};",
            f"Field[{idx}].Thickness = {_fmt(box.transition_thickness_m)};",
        ])
    if field_ids:
        minimum_id = next_id
        lines.extend([
            f"Field[{minimum_id}] = Min;",
            f"Field[{minimum_id}].FieldsList = {{{', '.join(map(str, field_ids))}}};",
            f"Background Field = {minimum_id};",
        ])
    layer_status = {
        "requested_boundary_layers": int(profile.requested_boundary_layers),
        "first_layer_height_m": profile.first_layer_height_m,
        "layer_growth_rate": profile.layer_growth_rate,
        "target_y_plus": profile.target_y_plus,
        "boundary_layer_status": "intent_only_not_generated_by_gmsh_3d_tetrahedral_route",
        "refinement_regions": [item.model_dump(mode="json") for item in refinements],
        "mesh_algorithm_2d": profile.algorithm_2d,
        "mesh_algorithm_3d": profile.algorithm_3d,
    }
    if profile.dimension == 3 and profile.requested_boundary_layers > 0:
        lines.append("// PEx NOTE: boundary-layer intent is recorded but not generated by this 3D Gmsh tetrahedral workflow.")
    return lines, layer_status

def export_topology_geo(project_root: Path, *, output: Path | None = None) -> Path:
    root = Path(project_root).expanduser().resolve()
    model = ModelStore(root).load()
    plan = load_topology_plan(root)
    findings, summary = validate_topology(root)
    errors = [item for item in findings if item.severity == "error"]
    if errors:
        message = "; ".join(f"{x.code}: {x.message}" for x in errors[:6])
        raise TopologyError(f"Topology export blocked by {len(errors)} error(s): {message}")

    geometry_by_id = {item.id: item for item in model.geometry}
    container = geometry_by_id[plan.container_geometry_id]
    child_assignments = [a for a in plan.assignments if a.role != "reference"]
    child_objects = [geometry_by_id[a.geometry_id] for a in child_assignments]
    active_objects = [container, *child_objects]
    active_ids = {item.id for item in active_objects}

    # Reuse the canonical primitive exporter for analytic OCC definitions, then
    # replace its unfragmented physical-group section with an explicit topology
    # build recipe. This preserves current primitive placement/rotation logic.
    export_model = model.model_copy(update={
        "geometry": active_objects,
        "regions": [],
        "named_selections": [],
    })
    base_geo = root / "geometry" / "_pie_topology_primitives.geo"
    export_gmsh_geo(export_model, base_geo)
    base_lines = base_geo.read_text(encoding="utf-8").splitlines()
    first_physical = next((i for i, line in enumerate(base_lines) if line.lstrip().startswith("Physical ")), len(base_lines))
    lines = [
        "// Child geometry is conformally fragmented by the PEx topology recipe below."
        if "Solids remain separate; this export does not Boolean-fragment" in line
        else line
        for line in base_lines[:first_physical]
    ]

    geometry_tags = {obj.id: index + 1 for index, obj in enumerate(active_objects)}
    container_tag = geometry_tags[container.id]
    child_tags = [geometry_tags[obj.id] for obj in child_objects]
    lines.extend([
        "// PEx conformal physical-domain topology recipe.",
        "// BooleanFragments creates conformal interfaces between the container and child subregions.",
        "// Physical volumes are assigned after fragmentation using child-volume bounding boxes.",
        "",
    ])
    if child_tags:
        lines.append(
            f"_pie_fragments[] = BooleanFragments{{ Volume{{{container_tag}}}; Delete; }}"
            f"{{ Volume{{{', '.join(map(str, child_tags))}}}; Delete; }};"
        )
    else:
        lines.append(f"_pie_fragments[] = {{Volume{{{container_tag}}}}};")

    all_children: list[tuple[DomainAssignment, Any]] = []
    role_arrays: dict[str, str] = {}
    next_physical = 2000
    for index, assignment in enumerate(child_assignments, start=1):
        obj = geometry_by_id[assignment.geometry_id]
        arr = f"_pie_domain_{index}"
        role_arrays[assignment.geometry_id] = arr
        bb = _child_bbox_geo(obj)
        lines.append(f"{arr}[] = Volume In BoundingBox {{{', '.join(_fmt(x) for x in bb)}}}; // {obj.name} [{assignment.role}]")
        all_children.append((assignment, obj))
    lines.append("_pie_background_fluid[] = Volume{:};")
    for assignment, obj in all_children:
        lines.append(f"_pie_background_fluid[] -= {{{role_arrays[assignment.geometry_id]}[]}};")
    lines.append("")

    container_region = next(item for item in model.regions if item.id == plan.container_region_id)
    lines.append(f"Physical Volume({_q(container_region.name + ' / free-fluid')}, {next_physical}) = {{_pie_background_fluid[]}};")
    next_physical += 1
    interface_notes: list[str] = []
    container_bounds = _bounds(container)
    for assignment, obj in all_children:
        if assignment.region_id:
            region = next((item for item in model.regions if item.id == assignment.region_id), None)
            if region is None:
                raise TopologyError(f"Region reference is missing for {obj.name!r}.")
            group_label = {
                "porous": f"PEx CellZone / Porous / {region.name}",
                "actuator": f"PEx CellZone / Actuator / {region.name}",
                "solid": region.name,
            }[assignment.role]
            lines.append(f"Physical Volume({_q(group_label)}, {next_physical}) = {{{role_arrays[assignment.geometry_id]}[]}};")
            next_physical += 1
            if assignment.role == "solid":
                interface_lines, interface_warnings = _solid_interface_surface_lines(
                    obj,
                    container_bounds,
                    f"CHT Interface / {region.name}",
                    next_physical,
                )
                lines.extend(interface_lines)
                interface_notes.extend(interface_warnings)
                if interface_lines:
                    next_physical += 1
            elif assignment.role in {"porous", "actuator"}:
                interface_notes.append(
                    f"// NOTE: {region.name}: internal fluid-zone transition; exported as a volume cell-zone group, not a boundary patch."
                )

    # Named surface selections on the enclosing geometry are resolved after
    # Boolean fragmentation, so their references target final OCC surfaces.
    lines.append("")
    selection_lines, next_physical, selection_notes = _selection_surface_lines(model, active_ids, 3000)
    lines.extend(selection_lines)
    lines.extend(selection_notes)
    lines.extend(interface_notes)
    surface_catchall_tag = max(next_physical, 4000)
    lines.extend([
        "",
        "// Catch-all physical surface group; includes external and internal topology surfaces.",
        f'Physical Surface("PEx / all topology surfaces", {surface_catchall_tag}) = {{Surface{{:}}}};',
        "",
    ])
    mesh_lines, _ = _mesh_control_lines(root, model)
    lines.extend(mesh_lines)
    lines.extend([
        "",
        "// Solver-specific patch/cellZone conversion and quality acceptance remain separate gates.",
        "",
    ])
    target = Path(output).expanduser().resolve() if output else root / TOPOLOGY_GEO
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("\n".join(lines), encoding="utf-8")
    return target


def _find_gmsh(executable: str | None = None) -> str:
    candidate = executable or shutil.which("gmsh")
    if not candidate:
        raise TopologyError("Gmsh was not found. Install Gmsh or pass an executable path.")
    resolved = shutil.which(candidate) or candidate
    if not Path(resolved).is_file():
        raise TopologyError(f"Gmsh executable does not exist: {resolved}")
    return str(resolved)


def check_topology_geo(project_root: Path, *, gmsh_executable: str | None = None, timeout_s: int = 300) -> dict[str, Any]:
    root = Path(project_root).expanduser().resolve()
    geo = root / TOPOLOGY_GEO
    if not geo.is_file():
        geo = export_topology_geo(root)
    gmsh = _find_gmsh(gmsh_executable)
    command = [gmsh, str(geo), "-parse_and_exit"]
    try:
        result = subprocess.run(command, cwd=root, capture_output=True, text=True, timeout=timeout_s, check=False)
    except subprocess.TimeoutExpired as exc:
        raise TopologyError(f"Gmsh parse check timed out after {timeout_s}s.") from exc
    except OSError as exc:
        raise TopologyError(f"Could not run Gmsh parse check: {exc}") from exc
    text = (result.stdout or "") + "\n" + (result.stderr or "")
    report = {
        "generated_utc": datetime.now(timezone.utc).isoformat(),
        "geometry_script": str(geo),
        "gmsh_executable": gmsh,
        "command": command,
        "return_code": result.returncode,
        "parse_passed": result.returncode == 0,
        "log_tail": text[-12000:],
        "mesh_generated": False,
        "solver_input_generated": False,
        "scope": "Gmsh script parse/geometry command check only; no mesh, solver dictionary or solver run is generated.",
    }
    _atomic_json(root / TOPOLOGY_REPORT, report)
    if not report["parse_passed"]:
        raise TopologyError(f"Gmsh topology parse failed. See {root / TOPOLOGY_REPORT}.\n{text[-3000:]}")
    return report


def _physical_names(mesh_file: Path) -> list[dict[str, Any]]:
    names: list[dict[str, Any]] = []
    with mesh_file.open("r", encoding="utf-8", errors="replace") as handle:
        text = handle.read(2_000_000)
    match = re.search(r"\$PhysicalNames\s+(\d+)\s+(.*?)\s+\$EndPhysicalNames", text, re.S)
    if not match:
        return names
    for line in match.group(2).splitlines():
        parts = line.strip().split(maxsplit=2)
        if len(parts) == 3:
            names.append({"dimension": int(parts[0]), "tag": int(parts[1]), "name": parts[2].strip().strip('"')})
    return names


def build_topology_mesh(
    project_root: Path,
    *,
    output: Path | None = None,
    gmsh_executable: str | None = None,
    timeout_s: int = 1800,
) -> dict[str, Any]:
    root = Path(project_root).expanduser().resolve()
    # Always regenerate from the current canonical model and topology plan.
    export_topology_geo(root)
    findings, summary = validate_topology(root)
    errors = [item for item in findings if item.severity == "error"]
    if errors:
        raise TopologyError(
            "Mesh build blocked by topology errors: "
            + "; ".join(f"{x.code}: {x.message}" for x in errors[:8])
        )
    parse_report = check_topology_geo(root, gmsh_executable=gmsh_executable, timeout_s=min(timeout_s, 300))
    if not parse_report["parse_passed"]:
        raise TopologyError("Gmsh topology script did not pass its parse check.")
    gmsh = _find_gmsh(gmsh_executable)
    geo = root / TOPOLOGY_GEO
    mesh = Path(output).expanduser().resolve() if output else root / TOPOLOGY_MESH
    mesh.parent.mkdir(parents=True, exist_ok=True)
    command = [gmsh, str(geo), "-3", "-format", "msh4", "-o", str(mesh)]
    try:
        result = subprocess.run(command, cwd=root, capture_output=True, text=True, timeout=timeout_s, check=False)
    except subprocess.TimeoutExpired as exc:
        raise TopologyError(f"Gmsh 3D mesh generation timed out after {timeout_s}s.") from exc
    except OSError as exc:
        raise TopologyError(f"Could not execute Gmsh mesh generation: {exc}") from exc
    output_text = (result.stdout or "") + "\n" + (result.stderr or "")
    if result.returncode != 0 or not mesh.is_file() or mesh.stat().st_size == 0:
        raise TopologyError(
            f"Gmsh mesh generation failed (return code {result.returncode}).\n"
            f"Output:\n{output_text[-6000:]}"
        )
    check = run_mesh_check(mesh, gmsh_executable=gmsh, timeout_s=min(timeout_s, 600))
    report = {
        "generated_utc": datetime.now(timezone.utc).isoformat(),
        "project_model_id": summary["project_model_id"],
        "geometry_script": str(geo),
        "mesh_file": str(mesh),
        "gmsh_executable": gmsh,
        "generation_command": command,
        "generation_return_code": result.returncode,
        "generation_log_tail": output_text[-12000:],
        "mesh_counts": _parse_msh_counts(mesh),
        "physical_groups": _physical_names(mesh),
        "mesh_check": check,
        "geometry_preflight": summary,
        "requested_boundary_layers": load_mesh_profile(root, ModelStore(root).load()).requested_boundary_layers,
        "boundary_layer_status": load_mesh_profile(root, ModelStore(root).load()).boundary_layer_status,
        "solver_handoff_ready": False,
        "solver_handoff_reason": "Canonical solver mapping, solver-specific quality checks and physical validation have not passed.",
    }
    _atomic_json(root / TOPOLOGY_MESH_REPORT, report)
    if not check.get("consistency_check_passed"):
        raise TopologyError(f"Gmsh generated a mesh but its consistency check failed. See {root / TOPOLOGY_MESH_REPORT}.")
    return report


def model_layer_count(project_root: Path) -> int:
    try:
        return int(ModelStore(project_root).load().mesh.boundary_layers)
    except Exception:
        return 0


def topology_status(project_root: Path) -> tuple[DomainTopologyPlan, dict[str, Any], list[TopologyFinding]]:
    plan = load_topology_plan(project_root)
    findings, summary = validate_topology(project_root)
    return plan, summary, findings
