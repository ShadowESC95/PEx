"""Canonical, solver-neutral PEx engineering model schema.

The schema is a project definition, not a CAD kernel or solver input deck.
All dimensional values are SI and are named with unit suffixes.
"""
from __future__ import annotations

from enum import Enum
from typing import Annotated, Literal, Union
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, model_validator


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", validate_assignment=True, use_enum_values=True, allow_inf_nan=False)


def new_id() -> str:
    return str(uuid4())


class Point3D(StrictModel):
    x_m: float = 0.0
    y_m: float = 0.0
    z_m: float = 0.0


class Vector3D(StrictModel):
    """Cartesian vector; dimensions/units are defined by the containing field."""
    x: float = 0.0
    y: float = 0.0
    z: float = 0.0


class Rotation3D(StrictModel):
    x_deg: float = 0.0
    y_deg: float = 0.0
    z_deg: float = 0.0


class GeometryBase(StrictModel):
    id: str = Field(default_factory=new_id)
    name: str = Field(min_length=1, max_length=120)
    position: Point3D = Field(default_factory=Point3D)
    rotation_deg: Rotation3D = Field(default_factory=Rotation3D)
    tags: list[str] = Field(default_factory=list)
    visible: bool = True


class BoxGeometry(GeometryBase):
    shape: Literal["box"] = "box"
    length_m: float = Field(gt=0)
    width_m: float = Field(gt=0)
    height_m: float = Field(gt=0)


class CylinderGeometry(GeometryBase):
    shape: Literal["cylinder"] = "cylinder"
    radius_m: float = Field(gt=0)
    height_m: float = Field(gt=0)
    axis: Literal["x", "y", "z"] = "z"


GeometryObject = Annotated[Union[BoxGeometry, CylinderGeometry], Field(discriminator="shape")]


class EquipmentKind(str, Enum):
    FAN = "fan"
    AHU = "air_handling_unit"
    SERVER_RACK = "server_rack"
    DIFFUSER = "diffuser"
    RETURN_GRILLE = "return_grille"
    DUCT = "duct"
    HEAT_EXCHANGER = "heat_exchanger"
    HEAT_SOURCE = "heat_source"
    PUMP = "pump"
    VALVE = "valve"
    POROUS_INSERT = "porous_insert"
    OTHER = "other"


class CurvePoint(StrictModel):
    flow_rate_m3_s: float = Field(ge=0)
    pressure_rise_pa: float = Field(ge=0)


class Equipment(StrictModel):
    id: str = Field(default_factory=new_id)
    name: str = Field(min_length=1, max_length=120)
    kind: EquipmentKind = EquipmentKind.OTHER
    geometry_id: str | None = None
    quantity: int = Field(default=1, ge=1)
    power_w: float = Field(default=0.0, ge=0)
    thermal_power_w: float = Field(default=0.0, ge=0)
    airflow_m3_s: float = Field(default=0.0, ge=0)
    pressure_rise_pa: float = Field(default=0.0, ge=0)
    rotational_speed_rpm: float = Field(default=0.0, ge=0)
    efficiency: float | None = Field(default=None, gt=0, le=1)
    fan_curve: list[CurvePoint] = Field(default_factory=list)
    notes: str = ""


class MaterialCategory(str, Enum):
    FLUID = "fluid"
    SOLID = "solid"
    POROUS = "porous"
    USER = "user_defined"


class Material(StrictModel):
    id: str = Field(default_factory=new_id)
    name: str = Field(min_length=1, max_length=120)
    category: MaterialCategory = MaterialCategory.USER
    density_kg_m3: float | None = Field(default=None, gt=0)
    dynamic_viscosity_pa_s: float | None = Field(default=None, gt=0)
    specific_heat_j_kg_k: float | None = Field(default=None, gt=0)
    thermal_conductivity_w_m_k: float | None = Field(default=None, gt=0)
    reference_temperature_K: float | None = Field(default=None, gt=0)
    source: str = "User supplied"
    notes: str = ""


class RegionRole(str, Enum):
    FLUID = "fluid"
    SOLID = "solid"
    POROUS = "porous"


class Region(StrictModel):
    id: str = Field(default_factory=new_id)
    name: str = Field(min_length=1, max_length=120)
    role: RegionRole
    material_id: str | None = None
    geometry_ids: list[str] = Field(default_factory=list)
    porous_model: Literal["none", "darcy", "darcy_forchheimer"] = "none"
    darcy_resistance_per_m2: Point3D | None = None
    forchheimer_resistance_per_m: Point3D | None = None
    notes: str = ""


class BoundaryKind(str, Enum):
    INLET = "inlet"
    OUTLET = "outlet"
    WALL = "wall"
    SYMMETRY = "symmetry"
    PERIODIC = "periodic"
    INTERFACE = "interface"
    FAN = "fan"
    POROUS_JUMP = "porous_jump"
    OPENING = "opening"


class BoundaryPhysics(str, Enum):
    FLUID = "fluid"
    THERMAL = "thermal"
    STRUCTURAL = "structural"
    ELECTROMAGNETIC = "electromagnetic"


class NamedSelection(StrictModel):
    """Stable semantic selection over geometry sub-entities.

    Labels are semantic (e.g. x_min, z_max, cap_min), not transient CAD kernel
    face numbers. A downstream CAD/meshing adapter must resolve these labels
    against the actual topology before creating solver patches.
    """
    id: str = Field(default_factory=new_id)
    name: str = Field(min_length=1, max_length=120)
    entity_dimension: Literal["point", "curve", "surface", "volume"] = "surface"
    geometry_ids: list[str] = Field(default_factory=list)
    subentities: list[str] = Field(default_factory=list)
    selection_method: Literal["whole_geometry", "semantic_labels"] = "semantic_labels"
    notes: str = ""

    @model_validator(mode="after")
    def validate_selection(self):
        if not self.geometry_ids:
            raise ValueError("A named selection must reference at least one geometry ID")
        if self.selection_method == "semantic_labels" and not self.subentities:
            raise ValueError("Semantic named selections require at least one subentity label")
        if self.selection_method == "whole_geometry" and self.subentities:
            raise ValueError("Whole-geometry selections must not define subentity labels")
        return self


class BoundaryCondition(StrictModel):
    id: str = Field(default_factory=new_id)
    name: str = Field(min_length=1, max_length=120)
    region_id: str
    geometry_ids: list[str] = Field(default_factory=list)
    named_selection_ids: list[str] = Field(default_factory=list)
    kind: BoundaryKind
    physics: BoundaryPhysics = BoundaryPhysics.FLUID
    condition: str = ""
    quantity: str = ""
    value: float | None = None
    vector_value: Vector3D | None = None
    units: str = ""
    profile: Literal["uniform", "component", "tabulated", "field"] = "uniform"
    source_path: str = ""
    notes: str = ""


class PhysicsModel(str, Enum):
    FLUID_FLOW = "fluid_flow"
    HEAT_TRANSFER = "heat_transfer"
    STRUCTURAL_MECHANICS = "structural_mechanics"
    ELECTROMAGNETICS = "electromagnetics"
    SPECIES_TRANSPORT = "species_transport"
    RADIATION = "radiation"
    POROUS_MEDIA = "porous_media"
    ACOUSTICS = "acoustics"


class PhysicsConfiguration(StrictModel):
    models: list[PhysicsModel] = Field(default_factory=lambda: [PhysicsModel.FLUID_FLOW])
    fluid_formulation: Literal["incompressible", "compressible", "low_mach"] = "incompressible"
    turbulence_model: str = "k-omega SST"
    energy_equation: bool = False
    buoyancy_model: str = "off"
    radiation_model: str = "off"
    species: list[str] = Field(default_factory=list)
    gravity_m_s2: Vector3D = Field(default_factory=lambda: Vector3D(z=-9.81))
    source_terms: list[dict] = Field(default_factory=list)
    coupling_pairs: list[dict] = Field(default_factory=list)
    expert_equation_notes: str = ""


class LocalMeshControl(StrictModel):
    id: str = Field(default_factory=new_id)
    name: str = Field(min_length=1, max_length=120)
    target_geometry_id: str | None = None
    target_region_id: str | None = None
    target_size_m: float = Field(gt=0)
    growth_rate: float = Field(default=1.2, ge=1.0, le=5.0)
    reason: str = ""


class MeshConfiguration(StrictModel):
    engine: Literal["gmsh", "salome", "snappyhexmesh", "cfmesh", "imported", "solver_native"] = "gmsh"
    global_size_m: float = Field(default=0.25, gt=0)
    minimum_size_m: float = Field(default=0.025, gt=0)
    growth_rate: float = Field(default=1.2, ge=1.0, le=5.0)
    boundary_layers: int = Field(default=3, ge=0, le=100)
    first_layer_height_m: float | None = Field(default=0.003, gt=0)
    target_y_plus: float | None = Field(default=None, gt=0)
    local_controls: list[LocalMeshControl] = Field(default_factory=list)
    quality_targets: dict[str, float] = Field(default_factory=lambda: {"maximum_non_orthogonality_deg": 65.0, "maximum_skewness": 4.0})

    @model_validator(mode="after")
    def min_not_larger_than_global(self):
        if self.minimum_size_m > self.global_size_m:
            raise ValueError("minimum_size_m cannot exceed global_size_m")
        return self


class SolverConfiguration(StrictModel):
    adapter: str = "openfoam"
    formulation: str = "foamRun / fluid"
    run_mode: Literal["steady", "transient"] = "steady"
    start_time_s: float = 0.0
    end_time_s: float = Field(default=100.0, gt=0)
    time_step_s: float | None = Field(default=None, gt=0)
    maximum_iterations: int = Field(default=1000, ge=1)
    absolute_tolerance: float = Field(default=1e-8, gt=0)
    relative_tolerance: float = Field(default=1e-4, gt=0)
    pressure_linear_solver: str = "GAMG"
    momentum_linear_solver: str = "smoothSolver"
    pressure_relaxation: float = Field(default=0.3, gt=0, le=1)
    momentum_relaxation: float = Field(default=0.7, gt=0, le=1)
    discretisation: dict[str, str] = Field(default_factory=dict)
    parallel: bool = False
    cores: int = Field(default=1, ge=1)
    decomposition: str = "scotch"
    restart_policy: str = "write checkpoints at defined intervals"
    expert_options: dict = Field(default_factory=dict)

    @model_validator(mode="after")
    def validate_time(self):
        if self.end_time_s <= self.start_time_s:
            raise ValueError("end_time_s must be greater than start_time_s")
        if self.run_mode == "transient" and self.time_step_s is None:
            raise ValueError("Transient runs require time_step_s")
        return self


class VerificationConfiguration(StrictModel):
    mass_balance_tolerance_percent: float = Field(default=1.0, gt=0)
    energy_balance_tolerance_percent: float = Field(default=2.0, gt=0)
    mesh_independence_required: bool = True
    benchmark_required: bool = False
    measurement_comparison_required: bool = False
    acceptance_notes: str = ""


class EngineeringModel(StrictModel):
    # Schema v1 models remain loadable; all newly-created models use v2.
    schema_version: Literal[1, 2] = 2
    model_id: str = Field(default_factory=new_id)
    name: str = "Untitled engineering model"
    units: Literal["SI"] = "SI"
    coordinate_system: Literal["cartesian_right_handed"] = "cartesian_right_handed"
    geometry: list[GeometryObject] = Field(default_factory=list)
    named_selections: list[NamedSelection] = Field(default_factory=list)
    equipment: list[Equipment] = Field(default_factory=list)
    materials: list[Material] = Field(default_factory=list)
    regions: list[Region] = Field(default_factory=list)
    boundaries: list[BoundaryCondition] = Field(default_factory=list)
    physics: PhysicsConfiguration = Field(default_factory=PhysicsConfiguration)
    mesh: MeshConfiguration = Field(default_factory=MeshConfiguration)
    solver: SolverConfiguration = Field(default_factory=SolverConfiguration)
    verification: VerificationConfiguration = Field(default_factory=VerificationConfiguration)
    assumptions: list[str] = Field(default_factory=list)
    provenance: dict = Field(default_factory=dict)

    @model_validator(mode="after")
    def ensure_unique_ids(self):
        groups = [self.geometry, self.named_selections, self.equipment, self.materials, self.regions, self.boundaries]
        all_ids = [item.id for group in groups for item in group]
        if len(all_ids) != len(set(all_ids)):
            raise ValueError("All geometry, equipment, material, region and boundary IDs must be unique")
        return self
