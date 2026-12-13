"""Typed project-side physics, coupling and temperature-dependent material data."""
from __future__ import annotations

from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, model_validator


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", validate_assignment=True, allow_inf_nan=False)


def new_id() -> str:
    return str(uuid4())


class PhysicsInstance(StrictModel):
    id: str = Field(default_factory=new_id)
    model_key: str = Field(min_length=1, max_length=80)
    name: str = Field(min_length=1, max_length=120)
    enabled: bool = True
    formulation: str = Field(min_length=1, max_length=100)
    region_ids: list[str] = Field(default_factory=list)
    options: dict[str, str | float | int | bool | list | dict | None] = Field(default_factory=dict)
    assumptions: list[str] = Field(default_factory=list)
    notes: str = ""


class CouplingData(StrictModel):
    name: str = Field(min_length=1, max_length=120)
    source_field: str = Field(min_length=1, max_length=120)
    target_field: str = Field(min_length=1, max_length=120)
    units: str = Field(min_length=1, max_length=40)
    conservative: bool = False


class PhysicsCoupling(StrictModel):
    id: str = Field(default_factory=new_id)
    name: str = Field(min_length=1, max_length=120)
    backend: Literal["internal", "precice"] = "precice"
    source_instance_id: str
    target_instance_id: str
    source_region_id: str
    target_region_id: str
    interface_selection_id: str | None = None
    scheme: Literal["serial_explicit", "parallel_explicit", "serial_implicit", "parallel_implicit"] = "serial_implicit"
    mapping_method: Literal["nearest_neighbor", "nearest_projection", "rbf"] = "nearest_projection"
    mapping_constraint: Literal["consistent", "conservative"] = "conservative"
    time_window_s: float | None = Field(default=None, gt=0)
    maximum_iterations: int = Field(default=50, ge=1, le=100000)
    relative_convergence_tolerance: float = Field(default=1e-6, gt=0)
    data: list[CouplingData] = Field(default_factory=list)
    notes: str = ""

    @model_validator(mode="after")
    def bidirectional_implicit_has_data(self):
        if self.source_instance_id == self.target_instance_id:
            raise ValueError("A coupling source and target must be different physics instances.")
        if self.scheme.endswith("implicit") and not self.data:
            raise ValueError("An implicit coupling requires at least one declared data exchange.")
        data_pairs = [(item.source_field, item.target_field) for item in self.data]
        if len(data_pairs) != len(set(data_pairs)):
            raise ValueError("A coupling cannot declare the same source/target field pair more than once.")
        return self


class MaterialTablePoint(StrictModel):
    temperature_K: float = Field(gt=0)
    value: float


class MaterialPropertyLaw(StrictModel):
    """Explicit material property curve; expressions are never evaluated as Python."""
    id: str = Field(default_factory=new_id)
    material_id: str
    property_key: str = Field(min_length=1, max_length=80)
    units: str = Field(min_length=1, max_length=40)
    law_type: Literal["constant", "linear", "polynomial", "tabulated"] = "constant"
    reference_temperature_K: float = Field(default=293.15, gt=0)
    coefficients: list[float] = Field(default_factory=list)
    table: list[MaterialTablePoint] = Field(default_factory=list)
    valid_temperature_min_K: float | None = Field(default=None, gt=0)
    valid_temperature_max_K: float | None = Field(default=None, gt=0)
    uncertainty_percent: float | None = Field(default=None, ge=0)
    source: str = "User supplied"
    revision: str = "1"

    @model_validator(mode="after")
    def validate_law(self):
        if self.valid_temperature_min_K and self.valid_temperature_max_K:
            if self.valid_temperature_min_K >= self.valid_temperature_max_K:
                raise ValueError("Material valid temperature minimum must be below maximum.")
        if self.law_type != "tabulated":
            if self.valid_temperature_min_K is not None and self.reference_temperature_K < self.valid_temperature_min_K:
                raise ValueError("Reference temperature is below the declared material validity interval.")
            if self.valid_temperature_max_K is not None and self.reference_temperature_K > self.valid_temperature_max_K:
                raise ValueError("Reference temperature is above the declared material validity interval.")
        # For coefficient laws, validate the value at Tref (a0), not every
        # polynomial coefficient: a temperature slope can legitimately be negative.
        sampled_values = (
            [point.value for point in self.table]
            if self.law_type == "tabulated"
            else self.coefficients[:1]
        )
        if self.property_key == "poisson_ratio" and any(
            not (0.0 < value < 0.5) for value in sampled_values
        ):
            raise ValueError("Isotropic Poisson ratio values at tabulated points / reference temperature must lie strictly between 0 and 0.5.")
        positive_properties = {
            "young_modulus_pa", "mass_diffusivity_m2_s", "speed_of_sound_m_s",
            "electrical_conductivity_s_m", "absorption_coefficient_m_inv",
            "relative_permittivity", "relative_permeability",
        }
        if self.property_key in positive_properties and any(value <= 0 for value in sampled_values):
            raise ValueError(f"{self.property_key} values at tabulated points / reference temperature must be strictly positive.")
        if self.property_key == "surface_emissivity" and any(
            not (0 <= value <= 1) for value in sampled_values
        ):
            raise ValueError("Surface emissivity at tabulated points / reference temperature must be between 0 and 1 inclusive.")
        if self.law_type == "constant" and len(self.coefficients) != 1:
            raise ValueError("A constant material law requires exactly one coefficient.")
        if self.law_type == "linear" and len(self.coefficients) != 2:
            raise ValueError("A linear law requires [a0, a1] for a0 + a1*(T-Tref).")
        if self.law_type == "polynomial" and len(self.coefficients) < 2:
            raise ValueError("A polynomial law requires at least two coefficients.")
        if self.law_type == "tabulated":
            if len(self.table) < 2:
                raise ValueError("A tabulated law requires at least two temperature/value points.")
            temperatures = [point.temperature_K for point in self.table]
            if temperatures != sorted(temperatures) or len(temperatures) != len(set(temperatures)):
                raise ValueError("Tabulated material temperatures must be strictly increasing.")
            if self.valid_temperature_min_K is not None and temperatures[0] < self.valid_temperature_min_K:
                raise ValueError("Tabulated material data extends below the declared validity interval.")
            if self.valid_temperature_max_K is not None and temperatures[-1] > self.valid_temperature_max_K:
                raise ValueError("Tabulated material data extends above the declared validity interval.")
        elif self.table:
            raise ValueError("Only tabulated laws may contain table points.")
        return self


class PhysicsSourceTerm(StrictModel):
    """Solver-neutral source-term declaration; expression is never executed by PEx."""
    id: str = Field(default_factory=new_id)
    physics_instance_id: str
    region_id: str
    target_variable: str = Field(min_length=1, max_length=120)
    expression: str = Field(min_length=1, max_length=2000)
    units: str = Field(min_length=1, max_length=40)
    sign_convention: Literal[
        "positive_adds_to_equation",
        "positive_removes_from_equation",
        "solver_specific",
    ] = "solver_specific"
    reference: str = "User supplied"
    notes: str = ""


class PhysicsProjectConfig(StrictModel):
    schema_version: Literal[1] = 1
    project_model_id: str
    profile: Literal["basic", "advanced", "expert"] = "basic"
    instances: list[PhysicsInstance] = Field(default_factory=list)
    couplings: list[PhysicsCoupling] = Field(default_factory=list)
    material_laws: list[MaterialPropertyLaw] = Field(default_factory=list)
    source_terms: list[PhysicsSourceTerm] = Field(default_factory=list)
    expert_notes: str = ""

    @model_validator(mode="after")
    def unique_ids(self):
        values = [
            x.id for group in (self.instances, self.couplings, self.material_laws, self.source_terms)
            for x in group
        ]
        if len(values) != len(set(values)):
            raise ValueError("Physics instances, couplings, material laws and source terms require unique IDs.")
        law_keys = [(x.material_id, x.property_key) for x in self.material_laws]
        if len(law_keys) != len(set(law_keys)):
            raise ValueError("A material may have only one active law per property key; revise the existing law instead of duplicating it.")
        return self


class SolverSelection(StrictModel):
    schema_version: Literal[1] = 1
    adapter_id: str = "openfoam-foundation14"
    executable_override: str = ""
    version_override: str = ""
    selected_utc: str = ""
    notes: str = ""
