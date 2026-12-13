"""Persistence, migration helpers, validation and preview for engineering models."""
from __future__ import annotations

import json
import math
import os
import tempfile
from datetime import datetime, timezone
import xml.sax.saxutils as xml
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from .schema import (
    BoundaryCondition, BoundaryKind, BoundaryPhysics, BoxGeometry, CylinderGeometry,
    EngineeringModel, Equipment, EquipmentKind, Material, MaterialCategory, MeshConfiguration, NamedSelection,
    PhysicsConfiguration, PhysicsModel, Point3D, Region, RegionRole, SolverConfiguration, Vector3D, new_id,
)

MODEL_FILENAME = "engineering-model.json"
WORKSPACE_FILENAME = "pex-workspace.json"
LEGACY_WORKSPACE_FILENAME = "pie-workspace.json"


def ensure_desktop_workspace(root: Path, name: str, dimensions: tuple[float, float, float]) -> dict[str, Any]:
    """Create the companion desktop workspace document if it does not exist.

    This keeps the model CLI independent of Qt and of the GUI package while
    making projects created by `pex model init` directly openable in desktop.
    Existing workspace documents are read but never overwritten here.
    """
    root = Path(root).expanduser().resolve()
    root.mkdir(parents=True, exist_ok=True)
    path = root / WORKSPACE_FILENAME
    if not path.is_file() and (root / LEGACY_WORKSPACE_FILENAME).is_file():
        path = root / LEGACY_WORKSPACE_FILENAME
    if path.is_file():
        try:
            value = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ModelStoreError(f"Cannot read existing PEx workspace: {exc}") from exc
        if not isinstance(value, dict) or value.get("schema_version") != 1:
            raise ModelStoreError("Existing pex-workspace.json has an unsupported schema.")
        return value

    length, width, height = dimensions
    now = datetime.now(timezone.utc).isoformat()
    document = {
        "schema_version": 1,
        "id": new_id(),
        "created_utc": now,
        "updated_utc": now,
        "project": {"name": name, "description": "", "discipline": "Thermal / fluids", "application": "General engineering model", "study_type": "Steady-state CFD", "units": "SI", "owner": ""},
        "brief": {"problem_statement": "", "objectives": "", "deliverables": "", "acceptance_criteria": "", "operating_conditions": "", "assumptions": "", "data_sources": []},
        "geometry": {"source_type": "Parametric envelope", "source_path": "", "units": "m", "length_m": length, "width_m": width, "height_m": height, "equipment": []},
        "regions": [{"name": "Room air", "region_type": "Fluid", "material": "Air", "description": "Primary fluid volume; replace envelope approximation with CAD volume assignments."}],
        "boundaries": [],
        "mesh": {"engine": "Gmsh", "global_size_m": 0.25, "minimum_size_m": 0.025, "growth_rate": 1.2, "boundary_layers": 3, "first_layer_height_m": 0.003, "curvature_refinement": True, "quality_target": "Balanced", "strategy_checks": []},
        "physics": {"models": ["Fluid flow", "Heat transfer"], "turbulence_model": "k-omega SST", "buoyancy_model": "Off", "radiation_model": "Off", "porous_media_model": "Darcy-Forchheimer", "gravity_m_s2": 9.81, "reference_temperature_K": 293.15},
        "solver": {"engine": "OpenFOAM", "solver": "foamRun / fluid", "run_mode": "Steady-state", "start_time_s": 0.0, "end_time_s": 100.0, "time_step_s": 0.01, "write_interval_s": 1.0, "maximum_iterations": 1000, "absolute_tolerance": 1e-8, "relative_tolerance": 1e-4, "parallel": False, "cores": 1},
        "verification": {"mass_balance_tolerance_percent": 1.0, "energy_balance_tolerance_percent": 2.0, "required_checks": ["Geometry and region assignment reviewed", "Boundary conditions reviewed", "Mesh quality reviewed", "Solver convergence reviewed", "Mass conservation reviewed", "Energy conservation reviewed", "Grid independence assessed"]},
        "results": {"files": []},
        "integration": {"solver_handoff_state": "Not generated", "notes": "Solver-neutral engineering model. Adapter mapping and capability validation are required before execution."},
    }
    tmp = None
    try:
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=root, prefix=".pie-workspace.", suffix=".tmp", delete=False) as handle:
            tmp = handle.name
            handle.write(json.dumps(document, indent=2, ensure_ascii=False))
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
    except OSError as exc:
        if tmp:
            Path(tmp).unlink(missing_ok=True)
        raise ModelStoreError(f"Cannot create desktop workspace document: {exc}") from exc
    return document


@dataclass(frozen=True)
class ModelIssue:
    severity: str
    code: str
    location: str
    message: str
    action: str


class ModelStoreError(RuntimeError):
    pass


def default_model(name: str = "Untitled engineering model", dimensions: tuple[float, float, float] = (10.0, 8.0, 3.0)) -> EngineeringModel:
    length, width, height = dimensions
    envelope = BoxGeometry(name="Computational envelope", length_m=length, width_m=width, height_m=height, tags=["envelope"])
    air = Material(
        name="Air", category=MaterialCategory.FLUID, density_kg_m3=1.204,
        dynamic_viscosity_pa_s=1.81e-5, specific_heat_j_kg_k=1006.0,
        thermal_conductivity_w_m_k=0.0257, reference_temperature_K=293.15,
        source="Illustrative reference properties; confirm operating temperature and pressure.",
    )
    room = Region(name="Room air", role=RegionRole.FLUID, material_id=air.id, geometry_ids=[envelope.id], notes="Default envelope domain. Replace with true fluid-volume geometry before meshing.")
    return EngineeringModel(name=name, geometry=[envelope], materials=[air], regions=[room], physics=PhysicsConfiguration(models=[PhysicsModel.FLUID_FLOW, PhysicsModel.HEAT_TRANSFER], energy_equation=True))


class ModelStore:
    def __init__(self, root: Path):
        self.root = Path(root).expanduser().resolve()
        self.path = self.root / MODEL_FILENAME

    @classmethod
    def open_or_create(cls, root: Path, workspace_document: dict[str, Any] | None = None) -> "ModelStore":
        store = cls(root)
        if store.path.is_file():
            store.load()
        else:
            store.root.mkdir(parents=True, exist_ok=True)
            name = "Untitled engineering model"
            dims = (10.0, 8.0, 3.0)
            if workspace_document:
                project = workspace_document.get("project", {})
                geometry = workspace_document.get("geometry", {})
                name = str(project.get("name") or name)
                dims = tuple(float(geometry.get(key, default)) for key, default in zip(("length_m", "width_m", "height_m"), dims))
            model = default_model(name, dims)
            if workspace_document:
                store._import_legacy_lists(model, workspace_document)
            store.save(model)
        return store

    @staticmethod
    def _import_legacy_lists(model: EngineeringModel, workspace: dict[str, Any]) -> None:
        """Best-effort one-time import from the original PEx workspace schema."""
        g = workspace.get("geometry", {})
        geometry_ids = model.geometry[0].id if model.geometry else None
        model.provenance = {
            "imported_from": WORKSPACE_FILENAME,
            "import_method": "best_effort_v1_workspace_migration",
        }
        model.assumptions.append(
            "Legacy workspace region-to-geometry assignments are provisional and must be reviewed in Model Studio."
        )
        for row in g.get("equipment", []):
            if not isinstance(row, dict) or not str(row.get("name", "")).strip():
                continue
            kind_map = {
                "fan": EquipmentKind.FAN, "server rack": EquipmentKind.SERVER_RACK,
                "air handling unit": EquipmentKind.AHU, "diffuser": EquipmentKind.DIFFUSER,
                "return grille": EquipmentKind.RETURN_GRILLE, "duct": EquipmentKind.DUCT,
                "heat exchanger": EquipmentKind.HEAT_EXCHANGER, "heat source": EquipmentKind.HEAT_SOURCE,
                "pump": EquipmentKind.PUMP, "valve": EquipmentKind.VALVE,
                "porous equipment": EquipmentKind.POROUS_INSERT,
            }
            raw_kind = str(row.get("equipment_type", "other")).strip().lower()
            kind = kind_map.get(raw_kind, EquipmentKind.OTHER)
            geom = BoxGeometry(
                name=f"{row['name']} geometry",
                length_m=max(float(row.get("length_m", 0.5) or 0.5), 1e-6),
                width_m=max(float(row.get("width_m", 0.5) or 0.5), 1e-6),
                height_m=max(float(row.get("height_m", 0.5) or 0.5), 1e-6),
                position=Point3D(x_m=float(row.get("x_m", 0)), y_m=float(row.get("y_m", 0)), z_m=float(row.get("z_m", 0))),
                tags=["equipment", kind.value],
            )
            model.geometry.append(geom)
            model.equipment.append(Equipment(
                name=str(row["name"]), kind=kind, geometry_id=geom.id,
                quantity=max(1, int(row.get("quantity", 1) or 1)),
                power_w=max(0.0, float(row.get("power_w", 0) or 0)),
                thermal_power_w=max(0.0, float(row.get("thermal_power_w", row.get("power_w", 0)) or 0)),
                airflow_m3_s=max(0.0, float(row.get("airflow_m3_s", 0) or 0)),
                pressure_rise_pa=max(0.0, float(row.get("pressure_rise_pa", 0) or 0)),
                rotational_speed_rpm=max(0.0, float(row.get("rotational_speed_rpm", 0) or 0)),
            ))
        # Replace the template domain with the legacy region inventory when it exists;
        # otherwise keep the default envelope-fluid region.
        legacy_region_rows = [row for row in workspace.get("regions", []) if isinstance(row, dict) and str(row.get("name", "")).strip()]
        if legacy_region_rows:
            model.regions = []
        # Legacy regions are recreated against the envelope until explicit geometry assignment is made.
        for row in legacy_region_rows:
            if not isinstance(row, dict) or not str(row.get("name", "")).strip():
                continue
            role_text = str(row.get("region_type", "fluid")).lower()
            role = RegionRole.POROUS if "porous" in role_text else RegionRole.SOLID if "solid" in role_text else RegionRole.FLUID
            material_name = str(row.get("material", "Air"))
            material = next((m for m in model.materials if m.name.lower() == material_name.lower()), None)
            if material is None:
                category = MaterialCategory.FLUID if role == RegionRole.FLUID else MaterialCategory.SOLID if role == RegionRole.SOLID else MaterialCategory.POROUS
                material = Material(name=material_name, category=category)
                model.materials.append(material)
            existing = next((r for r in model.regions if r.name == row["name"]), None)
            if existing:
                existing.role = role
                existing.material_id = material.id
            else:
                model.regions.append(Region(name=str(row["name"]), role=role, material_id=material.id, geometry_ids=[geometry_ids] if geometry_ids else []))

        # Convert legacy boundary rows after the region records exist.
        for row in workspace.get("boundaries", []):
            if not isinstance(row, dict) or not str(row.get("name", "")).strip():
                continue
            region_name = str(row.get("region", ""))
            region = next((r for r in model.regions if r.name == region_name), model.regions[0] if model.regions else None)
            if region is None:
                continue
            raw_kind = str(row.get("boundary_type", row.get("type", "wall"))).strip().lower().replace(" ", "_")
            try:
                kind = BoundaryKind(raw_kind)
            except ValueError:
                kind = BoundaryKind.WALL
            raw_value = row.get("value")
            try:
                value = float(raw_value) if raw_value not in (None, "") else None
            except (TypeError, ValueError):
                value = None
            model.boundaries.append(BoundaryCondition(
                name=str(row["name"]), region_id=region.id, kind=kind,
                physics=BoundaryPhysics.FLUID, condition=str(row.get("condition", "")),
                quantity=str(row.get("quantity", "")), value=value,
                units=str(row.get("units", "")),
            ))

        # Carry over common configuration values without claiming solver compatibility.
        old_mesh = workspace.get("mesh", {})
        engine_map = {"gmsh": "gmsh", "salome": "salome", "openfoam snappyhexmesh": "snappyhexmesh", "cfmesh": "cfmesh", "imported mesh": "imported", "solver-native": "solver_native"}
        if old_mesh:
            engine_text = str(old_mesh.get("engine", "Gmsh")).strip().lower()
            global_size = max(float(old_mesh.get("global_size_m", model.mesh.global_size_m)), 1e-8)
            minimum_size = min(max(float(old_mesh.get("minimum_size_m", model.mesh.minimum_size_m)), 1e-8), global_size)
            first_height = old_mesh.get("first_layer_height_m", model.mesh.first_layer_height_m)
            model.mesh = MeshConfiguration(
                engine=engine_map.get(engine_text, "gmsh"),
                global_size_m=global_size, minimum_size_m=minimum_size,
                growth_rate=min(max(float(old_mesh.get("growth_rate", model.mesh.growth_rate)), 1.0), 5.0),
                boundary_layers=min(max(int(old_mesh.get("boundary_layers", model.mesh.boundary_layers)), 0), 100),
                first_layer_height_m=float(first_height) if first_height else None,
            )
        old_physics = workspace.get("physics", {})
        if old_physics:
            physics_map = {
                "fluid flow": PhysicsModel.FLUID_FLOW, "heat transfer": PhysicsModel.HEAT_TRANSFER,
                "structural mechanics": PhysicsModel.STRUCTURAL_MECHANICS, "electromagnetics": PhysicsModel.ELECTROMAGNETICS,
                "species transport": PhysicsModel.SPECIES_TRANSPORT, "radiation": PhysicsModel.RADIATION,
                "porous media": PhysicsModel.POROUS_MEDIA, "acoustics": PhysicsModel.ACOUSTICS,
            }
            selected = [physics_map[str(x).strip().lower()] for x in old_physics.get("models", []) if str(x).strip().lower() in physics_map]
            if selected:
                model.physics.models = selected
            model.physics.turbulence_model = str(old_physics.get("turbulence_model", model.physics.turbulence_model))
            model.physics.buoyancy_model = str(old_physics.get("buoyancy_model", model.physics.buoyancy_model)).lower()
            model.physics.radiation_model = str(old_physics.get("radiation_model", model.physics.radiation_model)).lower()
            model.physics.energy_equation = PhysicsModel.HEAT_TRANSFER in model.physics.models
            gravity = float(old_physics.get("gravity_m_s2", 9.81))
            model.physics.gravity_m_s2 = Vector3D(z=-abs(gravity))
        old_solver = workspace.get("solver", {})
        if old_solver:
            run_mode_text = str(old_solver.get("run_mode", "Steady-state")).lower()
            run_mode = "transient" if run_mode_text.startswith("trans") else "steady"
            start_time = float(old_solver.get("start_time_s", model.solver.start_time_s))
            end_time = max(float(old_solver.get("end_time_s", model.solver.end_time_s)), start_time + 1e-9)
            time_step = old_solver.get("time_step_s")
            model.solver = SolverConfiguration(
                adapter=str(old_solver.get("engine", model.solver.adapter)).lower(),
                formulation=str(old_solver.get("solver", model.solver.formulation)),
                run_mode=run_mode, start_time_s=start_time, end_time_s=end_time,
                time_step_s=(float(time_step) if time_step else 0.01) if run_mode == "transient" else None,
                maximum_iterations=max(1, int(old_solver.get("maximum_iterations", model.solver.maximum_iterations))),
                absolute_tolerance=max(float(old_solver.get("absolute_tolerance", model.solver.absolute_tolerance)), 1e-16),
                relative_tolerance=max(float(old_solver.get("relative_tolerance", model.solver.relative_tolerance)), 1e-16),
                parallel=bool(old_solver.get("parallel", model.solver.parallel)),
                cores=max(1, int(old_solver.get("cores", model.solver.cores))),
            )

    def load(self) -> EngineeringModel:
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            model = EngineeringModel.model_validate(raw)
            if model.schema_version == 1:
                # Additive Phase 4 schema migration: named selections default to
                # an empty list and boundary selection references default empty.
                model.schema_version = 2
            return model
        except FileNotFoundError as exc:
            raise ModelStoreError(f"Engineering model not found: {self.path}") from exc
        except (OSError, json.JSONDecodeError, ValidationError) as exc:
            raise ModelStoreError(f"Cannot load engineering model: {exc}") from exc

    def save(self, model: EngineeringModel) -> Path:
        self.root.mkdir(parents=True, exist_ok=True)
        model.schema_version = 2
        payload = json.dumps(model.model_dump(mode="json"), indent=2, ensure_ascii=False, allow_nan=False)
        tmp = None
        try:
            with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=self.root, prefix=".engineering-model.", suffix=".tmp", delete=False) as handle:
                tmp = handle.name
                handle.write(payload)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(tmp, self.path)
        except OSError as exc:
            if tmp:
                Path(tmp).unlink(missing_ok=True)
            raise ModelStoreError(f"Cannot save engineering model: {exc}") from exc
        return self.path


def validate_model(model: EngineeringModel) -> list[ModelIssue]:
    issues: list[ModelIssue] = []

    def add(severity: str, code: str, location: str, message: str, action: str) -> None:
        issues.append(ModelIssue(severity, code, location, message, action))

    geometry = {item.id: item for item in model.geometry}
    equipment_ids = {item.id for item in model.equipment}
    material_by_id = {item.id: item for item in model.materials}
    regions = {item.id: item for item in model.regions}
    region_names = [item.name.casefold() for item in model.regions]
    geometry_names = [item.name.casefold() for item in model.geometry]
    equipment_names = [item.name.casefold() for item in model.equipment]
    selection_names = [item.name.casefold() for item in model.named_selections]
    selections = {item.id: item for item in model.named_selections}

    for label, names in (("geometry", geometry_names), ("equipment", equipment_names), ("regions", region_names), ("named selections", selection_names)):
        if len(names) != len(set(names)):
            add("error", "DUPLICATE_NAME", label, f"Duplicate {label} names are present.", "Give each item a unique name so selections and reports remain unambiguous.")

    if not model.geometry:
        add("error", "GEOMETRY_EMPTY", "geometry", "No geometric entities are defined.", "Add or import geometry before attempting mesh generation.")
    if not model.regions:
        add("error", "REGIONS_EMPTY", "regions", "No physical regions are defined.", "Create fluid, solid or porous regions and assign geometry.")

    for selection in model.named_selections:
        for geometry_id in selection.geometry_ids:
            if geometry_id not in geometry:
                add("error", "NAMED_SELECTION_GEOMETRY_REF", f"named_selections/{selection.name}", f"Named selection references missing geometry '{geometry_id}'.", "Relink the selection to an existing geometry entity.")
        if selection.entity_dimension == "surface" and selection.selection_method == "semantic_labels":
            for geometry_id in selection.geometry_ids:
                obj = geometry.get(geometry_id)
                if obj is None:
                    continue
                if isinstance(obj, BoxGeometry):
                    allowed = {"x_min", "x_max", "y_min", "y_max", "z_min", "z_max"}
                elif isinstance(obj, CylinderGeometry):
                    allowed = {"lateral", "cap_min", "cap_max"}
                else:
                    allowed = set()
                unknown = set(selection.subentities) - allowed
                if unknown:
                    add("error", "NAMED_SELECTION_SUBENTITY", f"named_selections/{selection.name}", f"Unsupported subentity labels for {obj.name}: {', '.join(sorted(unknown))}.", "Use the semantic face labels exposed for the selected geometry type.")

    for item in model.equipment:
        if item.geometry_id and item.geometry_id not in geometry:
            add("error", "EQUIPMENT_GEOMETRY_REF", f"equipment/{item.name}", "Equipment references a geometry ID that does not exist.", "Relink the equipment to a geometry entity or clear the reference.")
        if item.kind == EquipmentKind.FAN and not item.fan_curve and item.airflow_m3_s <= 0 and item.pressure_rise_pa <= 0:
            add("warning", "FAN_DUTY_MISSING", f"equipment/{item.name}", "Fan has no duty point or pressure-flow curve.", "Add a measured or manufacturer fan curve before using it as a predictive fan model.")
        if item.kind == EquipmentKind.SERVER_RACK and item.thermal_power_w <= 0:
            add("warning", "RACK_HEAT_MISSING", f"equipment/{item.name}", "Server rack has no thermal load.", "Enter IT heat dissipation or explicitly mark the rack as unpowered.")

    for region in model.regions:
        if not region.material_id:
            add("warning", "REGION_MATERIAL_MISSING", f"regions/{region.name}", "Region has no material assigned.", "Assign a material with properties appropriate to the active physics.")
        if region.material_id and region.material_id not in material_by_id:
            add("error", "REGION_MATERIAL_REF", f"regions/{region.name}", "Region references a missing material.", "Assign an existing material or create a new material record.")
        elif region.material_id in material_by_id:
            assigned_material = material_by_id[region.material_id]
            if region.role == RegionRole.FLUID and assigned_material.category not in (MaterialCategory.FLUID, MaterialCategory.USER):
                add("error", "REGION_MATERIAL_ROLE", f"regions/{region.name}", "Fluid region is assigned a non-fluid material category.", "Assign a fluid material or deliberately change the region role.")
            if region.role == RegionRole.SOLID and assigned_material.category == MaterialCategory.FLUID:
                add("error", "REGION_MATERIAL_ROLE", f"regions/{region.name}", "Solid region is assigned a fluid material.", "Assign a solid material.")
            if region.role == RegionRole.FLUID and PhysicsModel.FLUID_FLOW in model.physics.models and (assigned_material.density_kg_m3 is None or assigned_material.dynamic_viscosity_pa_s is None):
                add("warning", "FLUID_PROPERTIES_INCOMPLETE", f"materials/{assigned_material.name}", "Fluid material lacks density or dynamic viscosity.", "Provide properties for the operating state and document their source.")
        if not region.geometry_ids:
            add("warning", "REGION_GEOMETRY_EMPTY", f"regions/{region.name}", "Region has no geometry selection.", "Assign one or more geometric volumes to this physical region.")
        for entity_id in region.geometry_ids:
            if entity_id not in geometry:
                add("error", "REGION_GEOMETRY_REF", f"regions/{region.name}", f"Geometry reference '{entity_id}' does not exist.", "Remove the stale reference or select an existing geometry entity.")
        if region.role == RegionRole.POROUS and region.porous_model == "none":
            add("warning", "POROUS_MODEL_MISSING", f"regions/{region.name}", "Porous region has no resistance model.", "Select Darcy or Darcy–Forchheimer and provide coefficients in SI units.")

    active_models = set(model.physics.models)
    if PhysicsModel.FLUID_FLOW in active_models and not any(r.role == RegionRole.FLUID for r in model.regions):
        add("error", "FLUID_REGION_REQUIRED", "physics", "Fluid flow is selected but no fluid region exists.", "Create at least one fluid region and assign a fluid material.")
    if PhysicsModel.POROUS_MEDIA in active_models and not any(r.role == RegionRole.POROUS for r in model.regions):
        add("warning", "POROUS_REGION_REQUIRED", "physics", "Porous media physics is enabled without a porous region.", "Add a porous domain or disable porous media physics.")
    if PhysicsModel.HEAT_TRANSFER in active_models and PhysicsModel.FLUID_FLOW in active_models and not model.physics.energy_equation:
        add("warning", "ENERGY_EQUATION_DISABLED", "physics", "Heat transfer is selected but the fluid energy equation is disabled.", "Enable the energy equation or confirm that heat transfer is represented by another model.")
    if PhysicsModel.HEAT_TRANSFER in active_models:
        missing_thermal = [m.name for m in model.materials if m.category in (MaterialCategory.FLUID, MaterialCategory.SOLID) and (m.specific_heat_j_kg_k is None or m.thermal_conductivity_w_m_k is None)]
        if missing_thermal:
            add("warning", "THERMAL_PROPERTIES_INCOMPLETE", "materials", "Some fluid/solid materials lack heat capacity or thermal conductivity: " + ", ".join(missing_thermal), "Provide temperature-appropriate thermal properties before trusting energy results.")

    for boundary in model.boundaries:
        if boundary.region_id not in regions:
            add("error", "BOUNDARY_REGION_REF", f"boundaries/{boundary.name}", "Boundary references a missing physical region.", "Assign the boundary to an existing physical region.")
        if not boundary.geometry_ids and not boundary.named_selection_ids:
            add("warning", "BOUNDARY_SELECTION_EMPTY", f"boundaries/{boundary.name}", "Boundary has no geometric selection.", "Select one or more faces or a named surface selection that represents this boundary.")
        for entity_id in boundary.geometry_ids:
            if entity_id not in geometry:
                add("error", "BOUNDARY_GEOMETRY_REF", f"boundaries/{boundary.name}", f"Geometry reference '{entity_id}' does not exist.", "Select existing geometry or remove the stale reference.")
        for selection_id in boundary.named_selection_ids:
            selection = selections.get(selection_id)
            if selection is None:
                add("error", "BOUNDARY_SELECTION_REF", f"boundaries/{boundary.name}", f"Named selection reference '{selection_id}' does not exist.", "Select an existing named selection or remove the stale reference.")
            elif selection.entity_dimension != "surface":
                add("error", "BOUNDARY_SELECTION_DIMENSION", f"boundaries/{boundary.name}", "A boundary condition must reference a surface named selection.", "Use a named selection with entity_dimension='surface'.")
        if boundary.kind in (BoundaryKind.INLET, BoundaryKind.OUTLET, BoundaryKind.FAN) and PhysicsModel.FLUID_FLOW not in active_models:
            add("error", "BOUNDARY_PHYSICS_MISMATCH", f"boundaries/{boundary.name}", "Fluid boundary is present but fluid flow physics is not selected.", "Enable fluid flow or revise the boundary physics assignment.")
        if boundary.kind in (BoundaryKind.INLET, BoundaryKind.FAN) and not boundary.condition.strip():
            add("error", "BOUNDARY_CONDITION_MISSING", f"boundaries/{boundary.name}", "Inlet/fan boundary has no condition definition.", "Specify velocity, mass flow, total pressure, fan curve or another explicit condition.")
        if boundary.kind in (BoundaryKind.INLET, BoundaryKind.OUTLET, BoundaryKind.FAN) and boundary.value is None and boundary.vector_value is None and not boundary.source_path:
            add("error", "BOUNDARY_VALUE_MISSING", f"boundaries/{boundary.name}", "Flow boundary has no prescribed value, vector or tabulated source.", "Provide the boundary magnitude/vector or a supported tabulated/field source.")
        if boundary.kind in (BoundaryKind.INLET, BoundaryKind.OUTLET, BoundaryKind.FAN) and not boundary.units.strip():
            add("error", "BOUNDARY_UNITS_MISSING", f"boundaries/{boundary.name}", "Flow boundary has no units.", "Provide explicit SI units for the specified quantity.")
        if boundary.physics == BoundaryPhysics.THERMAL and PhysicsModel.HEAT_TRANSFER not in active_models:
            add("warning", "THERMAL_BOUNDARY_WITHOUT_ENERGY", f"boundaries/{boundary.name}", "Thermal boundary is defined while heat transfer is not selected.", "Enable heat transfer or remove the unused thermal condition.")

    if not any(b.kind == BoundaryKind.INLET for b in model.boundaries) and PhysicsModel.FLUID_FLOW in active_models:
        add("warning", "INLET_NOT_DEFINED", "boundaries", "No fluid inlet boundary has been defined.", "Define inlets, outlets and walls appropriate to the physical problem.")
    if not any(b.kind == BoundaryKind.OUTLET for b in model.boundaries) and PhysicsModel.FLUID_FLOW in active_models:
        add("warning", "OUTLET_NOT_DEFINED", "boundaries", "No fluid outlet boundary has been defined.", "Define a pressure, mass-flow or other physically appropriate outlet.")

    mesh = model.mesh
    if mesh.minimum_size_m > mesh.global_size_m:
        add("error", "MESH_SIZE_ORDER", "mesh", "Minimum mesh size exceeds global size.", "Set minimum_size_m less than or equal to global_size_m.")
    for control in mesh.local_controls:
        if control.target_geometry_id and control.target_geometry_id not in geometry:
            add("error", "MESH_GEOMETRY_REF", f"mesh/{control.name}", "Local refinement references missing geometry.", "Relink to an existing geometry entity.")
        if control.target_region_id and control.target_region_id not in regions:
            add("error", "MESH_REGION_REF", f"mesh/{control.name}", "Local refinement references missing region.", "Relink to an existing region.")

    solver = model.solver
    if solver.parallel and solver.cores < 2:
        add("warning", "PARALLEL_CORE_COUNT", "solver", "Parallel execution is enabled with fewer than two cores.", "Select at least two cores or disable parallel execution.")
    if solver.adapter.lower() == "openfoam" and PhysicsModel.ELECTROMAGNETICS in active_models:
        add("warning", "ADAPTER_PHYSICS_UNSUPPORTED", "solver", "The selected OpenFOAM adapter has not been declared compatible with the selected electromagnetics model.", "Choose an adapter with verified support; no solver input will be generated by this check.")

    add("info", "SOLVER_HANDOFF_GATED", "solver", "This model is a solver-neutral engineering definition.", "Generate solver input only through an adapter capability check and explicit mapping review.")
    return issues


def write_plan_preview(model: EngineeringModel, output: Path) -> Path:
    """Write a lightweight top-view SVG plan. This is not CAD or a mesh."""
    output = Path(output).expanduser().resolve()
    extents: list[tuple[float, float, float, float]] = []
    for obj in model.geometry:
        if isinstance(obj, BoxGeometry):
            extents.append((obj.position.x_m, obj.position.y_m, obj.position.x_m + obj.length_m, obj.position.y_m + obj.width_m))
        elif isinstance(obj, CylinderGeometry):
            if obj.axis == "z":
                extents.append((obj.position.x_m - obj.radius_m, obj.position.y_m - obj.radius_m, obj.position.x_m + obj.radius_m, obj.position.y_m + obj.radius_m))
            elif obj.axis == "x":
                extents.append((obj.position.x_m, obj.position.y_m - obj.radius_m, obj.position.x_m + obj.height_m, obj.position.y_m + obj.radius_m))
            else:
                extents.append((obj.position.x_m - obj.radius_m, obj.position.y_m, obj.position.x_m + obj.radius_m, obj.position.y_m + obj.height_m))
    if extents:
        xmin = min(x[0] for x in extents); ymin = min(x[1] for x in extents)
        xmax = max(x[2] for x in extents); ymax = max(x[3] for x in extents)
    else:
        xmin = ymin = 0.0; xmax = ymax = 1.0
    span_x = max(xmax - xmin, 1e-6); span_y = max(ymax - ymin, 1e-6)
    width, height, margin = 1100, 760, 70
    scale = min((width - 2 * margin) / span_x, (height - 2 * margin) / span_y)
    draw_w, draw_h = span_x * scale, span_y * scale
    ox = (width - draw_w) / 2 - xmin * scale
    oy = (height - draw_h) / 2 + ymax * scale
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
             '<rect width="100%" height="100%" fill="#0c1421"/>',
             f'<text x="34" y="38" fill="#e5edf7" font-family="sans-serif" font-size="22">{xml.escape(model.name)} — plan preview</text>',
             '<text x="34" y="62" fill="#94a6bb" font-family="sans-serif" font-size="12">XY projection · SI units · schematic only, not CAD geometry or a mesh</text>']
    # metre grid, centred around the coordinate origin
    grid_step = 1.0
    gx0 = math.floor(xmin / grid_step) * grid_step
    gx1 = math.ceil(xmax / grid_step) * grid_step
    gy0 = math.floor(ymin / grid_step) * grid_step
    gy1 = math.ceil(ymax / grid_step) * grid_step
    for x in range(int(gx0), int(gx1) + 1):
        sx = ox + x * scale
        parts.append(f'<line x1="{sx:.2f}" y1="70" x2="{sx:.2f}" y2="{height-50}" stroke="#1c2a3c" stroke-width="1"/>')
    for y in range(int(gy0), int(gy1) + 1):
        sy = oy - y * scale
        parts.append(f'<line x1="50" y1="{sy:.2f}" x2="{width-50}" y2="{sy:.2f}" stroke="#1c2a3c" stroke-width="1"/>')
    equipment_geometry = {item.geometry_id for item in model.equipment if item.geometry_id}
    for obj in model.geometry:
        if not obj.visible: continue
        x = obj.position.x_m; y = obj.position.y_m
        color = "#2e86ab" if obj.id in equipment_geometry else "#5c8c72"
        if isinstance(obj, BoxGeometry):
            sx = ox + x * scale; sy = oy - (y + obj.width_m) * scale
            sw = obj.length_m * scale; sh = obj.width_m * scale
            parts.append(f'<rect x="{sx:.2f}" y="{sy:.2f}" width="{sw:.2f}" height="{sh:.2f}" fill="{color}" fill-opacity="0.24" stroke="{color}" stroke-width="2"/>')
            label_x, label_y = sx + 6, sy + 18
        else:
            if obj.axis == "z":
                cx = ox + x * scale; cy = oy - y * scale; rx = ry = obj.radius_m * scale
            elif obj.axis == "x":
                cx = ox + x * scale; cy = oy - y * scale; rx = obj.height_m * scale / 2; ry = obj.radius_m * scale
            else:
                cx = ox + x * scale; cy = oy - y * scale; rx = obj.radius_m * scale; ry = obj.height_m * scale / 2
            parts.append(f'<ellipse cx="{cx:.2f}" cy="{cy:.2f}" rx="{rx:.2f}" ry="{ry:.2f}" fill="{color}" fill-opacity="0.24" stroke="{color}" stroke-width="2"/>')
            label_x, label_y = cx + rx + 5, cy
        parts.append(f'<text x="{label_x:.2f}" y="{label_y:.2f}" fill="#e5edf7" font-family="sans-serif" font-size="12">{xml.escape(obj.name)}</text>')
    parts.append(f'<text x="{width-130}" y="{height-24}" fill="#94a6bb" font-family="sans-serif" font-size="12">Scale: {scale:.1f} px/m</text>')
    parts.append('</svg>')
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text("\n".join(parts), encoding="utf-8")
    return output


def export_solver_neutral(model: EngineeringModel, output: Path) -> Path:
    output = Path(output).expanduser().resolve()
    payload = {
        "format": "PEx engineering model specification",
        "schema_version": model.schema_version,
        "solver_input_generated": False,
        "notice": "Solver-neutral engineering model. A solver adapter must validate capabilities and map geometry, regions, boundaries, physics, mesh and numerics before generating executable input.",
        "model": model.model_dump(mode="json"),
        "validation": [asdict(item) for item in validate_model(model)],
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(payload, indent=2, ensure_ascii=False, allow_nan=False), encoding="utf-8")
    return output
