"""Solver-neutral equation and physics catalogue for PEx.

Catalogue entries describe model intent. They are not solver input decks and
must not be treated as proof that a particular solver adapter is integrated.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class PhysicsSpec:
    key: str
    title: str
    discipline: str
    summary: str
    formulations: tuple[str, ...]
    default_formulation: str
    required_region_roles: tuple[str, ...]
    required_material_properties: tuple[str, ...]
    equations: tuple[tuple[str, str], ...]
    boundary_guidance: tuple[str, ...]
    assumptions: tuple[str, ...]
    benchmark_suggestions: tuple[str, ...]
    maturity: str = "catalogue_definition"
    required_material_laws_by_formulation: dict[str, tuple[str, ...]] | None = None
    required_region_roles_by_formulation: dict[str, tuple[str, ...]] | None = None


PHYSICS_CATALOG: dict[str, PhysicsSpec] = {
    "fluid_flow": PhysicsSpec(
        key="fluid_flow",
        title="Fluid flow",
        discipline="fluid",
        summary="Conservation of mass and momentum for liquid or gas flow.",
        formulations=("incompressible", "low_mach", "compressible"),
        default_formulation="incompressible",
        required_region_roles=("fluid",),
        required_material_properties=("density_kg_m3", "dynamic_viscosity_pa_s"),
        equations=(
            ("Continuity (incompressible)", "∇ · u = 0"),
            ("Momentum (conservative form)", "∂(ρu)/∂t + ∇ · (ρ u ⊗ u) = −∇p + ∇ · τ + ρg + Sₘ"),
            ("Newtonian viscous stress", "τ = μ[∇u + (∇u)ᵀ] − ⅔ μ(∇ · u)I"),
        ),
        boundary_guidance=("Velocity or mass-flow inlet", "Pressure or mass-flow outlet", "No-slip/slip wall", "Symmetry/periodic/interface as applicable"),
        assumptions=("State whether density is constant or variable.", "Document the turbulence closure and wall treatment.", "Specify reference pressure and gravity convention."),
        benchmark_suggestions=("Laminar pipe flow", "Lid-driven cavity", "Backward-facing step", "Turbulent channel or duct flow"),
    ),
    "heat_transfer": PhysicsSpec(
        key="heat_transfer",
        title="Heat transfer",
        discipline="thermal",
        summary="Conduction in solids and energy transport in fluids, including conjugate interfaces.",
        formulations=("solid_conduction", "fluid_energy", "conjugate_heat_transfer"),
        default_formulation="conjugate_heat_transfer",
        required_region_roles=("fluid", "solid"),
        required_material_properties=("density_kg_m3", "specific_heat_j_kg_k", "thermal_conductivity_w_m_k"),
        equations=(
            ("Fluid energy (illustrative enthalpy form)", "∂(ρh)/∂t + ∇ · (ρuh) = ∇ · (k∇T) + Sₑ"),
            ("Solid conduction", "ρcₚ ∂T/∂t − ∇ · (k∇T) = Q̇"),
            ("Thermal interface", "Tfluid = Tsolid ; qₙ,fluid + qₙ,solid = 0 (ideal perfect contact)"),
        ),
        boundary_guidance=("Fixed temperature", "Specified heat flux", "Convection coefficient / ambient temperature", "Thermal contact or conjugate interface"),
        assumptions=("State constant or temperature-dependent properties.", "Specify whether radiation and contact resistance are included.", "Define initial temperature for transient analyses."),
        benchmark_suggestions=("1D slab conduction", "Cylinder/sphere conduction", "Differentially heated cavity", "Conjugate heated channel"),
        required_region_roles_by_formulation={
            "solid_conduction": ("solid",),
            "fluid_energy": ("fluid",),
            "conjugate_heat_transfer": ("fluid", "solid"),
        },
    ),
    "porous_media": PhysicsSpec(
        key="porous_media",
        title="Porous media",
        discipline="fluid",
        summary="Volume-averaged momentum resistance for porous zones or porous jumps.",
        formulations=("darcy", "darcy_forchheimer"),
        default_formulation="darcy_forchheimer",
        required_region_roles=("porous",),
        required_material_properties=("density_kg_m3", "dynamic_viscosity_pa_s"),
        equations=(
            ("Darcy resistance (linear)", "Sᵤ = −μ K⁻¹ u"),
            ("Forchheimer resistance (quadratic)", "Sᵤ = −μ K⁻¹ u − ½ ρ C₂ |u|u"),
        ),
        boundary_guidance=("Porous-zone interfaces must be connected to the fluid domain.", "Record coefficient tensor orientation and units."),
        assumptions=("State whether coefficients are intrinsic or superficial-velocity based.", "Document anisotropy and the velocity convention."),
        benchmark_suggestions=("Flow through a porous block", "Pressure-drop curve against measured data"),
    ),
    "species_transport": PhysicsSpec(
        key="species_transport",
        title="Species transport",
        discipline="chemical / environmental",
        summary="Advection-diffusion transport of species or passive scalars.",
        formulations=("passive_scalar", "multi_species", "reacting_species"),
        default_formulation="passive_scalar",
        required_region_roles=("fluid",),
        required_material_properties=("density_kg_m3",),
        equations=(("Species conservation", "∂(ρYᵢ)/∂t + ∇ · (ρuYᵢ) = −∇ · Jᵢ + ωᵢ"),),
        boundary_guidance=("Specify inlet mass/mole fractions.", "Specify outlet convective/diffusive treatment.", "Define wall flux or impermeability."),
        assumptions=("State mass- or molar-fraction convention.", "Specify diffusivity and any reaction mechanism."),
        benchmark_suggestions=("1D diffusion", "Scalar transport in a channel", "Well-mixed enclosure decay"),
        required_material_laws_by_formulation={
            "passive_scalar": ("mass_diffusivity_m2_s",),
            "multi_species": ("mass_diffusivity_m2_s",),
            "reacting_species": ("mass_diffusivity_m2_s",),
        },
    ),
    "structural_mechanics": PhysicsSpec(
        key="structural_mechanics",
        title="Structural mechanics",
        discipline="solid mechanics",
        summary="Displacement, strain and stress in deformable solids.",
        formulations=("linear_static", "linear_transient", "modal"),
        default_formulation="linear_static",
        required_region_roles=("solid",),
        required_material_properties=(),
        equations=(
            ("Small-strain kinematics", "ε = ½[∇u + (∇u)ᵀ]"),
            ("Linear momentum balance", "∇ · σ + b = ρ ü"),
            ("Linear elastic constitutive law", "σ = C : ε"),
        ),
        boundary_guidance=("Displacement constraints", "Traction / pressure loads", "Symmetry constraints", "Contact interfaces require a dedicated contact formulation."),
        assumptions=("State small- or finite-strain assumptions.", "Record elastic constants, anisotropy and temperature dependence.", "Rigid-body modes must be constrained where required."),
        benchmark_suggestions=("Cantilever beam", "Plate with a hole", "Uniaxial tension"),
        required_material_laws_by_formulation={
            "linear_static": ("young_modulus_pa", "poisson_ratio"),
            "linear_transient": ("young_modulus_pa", "poisson_ratio"),
            "modal": ("young_modulus_pa", "poisson_ratio"),
        },
    ),
    "electromagnetics": PhysicsSpec(
        key="electromagnetics",
        title="Electromagnetics",
        discipline="electromagnetic",
        summary="Electrostatic, magnetostatic or selected frequency-domain field models.",
        formulations=("electrostatic", "magnetostatic", "harmonic"),
        default_formulation="electrostatic",
        required_region_roles=("solid",),
        required_material_properties=(),
        equations=(
            ("Electrostatic Gauss law", "∇ · (ε∇V) = −ρₑ"),
            ("Magnetostatic Ampère law", "∇ × H = J"),
            ("Constitutive relation", "D = εE ; B = μH"),
        ),
        boundary_guidance=("Electric potential or charge", "Insulation / symmetry", "Magnetic potential, current or flux conditions as formulation requires."),
        assumptions=("Specify SI material units and reference frame.", "Distinguish electrostatic, magnetostatic and harmonic assumptions."),
        benchmark_suggestions=("Parallel-plate capacitor", "Coaxial cable", "Magnetostatic field around a conductor"),
        required_material_laws_by_formulation={
            "electrostatic": ("relative_permittivity",),
            "magnetostatic": ("relative_permeability",),
            "harmonic": ("relative_permittivity", "relative_permeability", "electrical_conductivity_s_m"),
        },
    ),
    "radiation": PhysicsSpec(
        key="radiation",
        title="Thermal radiation",
        discipline="thermal",
        summary="Radiative heat exchange using a solver-supported radiation approximation.",
        formulations=("surface_to_surface", "p1", "discrete_ordinates"),
        default_formulation="surface_to_surface",
        required_region_roles=("fluid", "solid"),
        required_material_properties=(),
        equations=(("Stefan–Boltzmann surface emission", "q̇ = εσ(T⁴ − Tₛᵤᵣᵣ⁴)"),),
        boundary_guidance=("Assign emissivity to participating surfaces, not indiscriminately to bulk fluid regions.", "Check enclosure view-factor closure or participating-medium absorption/scattering properties as required."),
        assumptions=("State gray/diffuse or spectral assumptions.", "State whether the medium participates in radiation."),
        benchmark_suggestions=("Two-surface radiation exchange", "Radiating enclosure"),
    ),
    "acoustics": PhysicsSpec(
        key="acoustics",
        title="Acoustics",
        discipline="acoustics",
        summary="Linear acoustic pressure or frequency-domain wave propagation.",
        formulations=("helmholtz_frequency_domain", "linearised_frequency_domain"),
        default_formulation="helmholtz_frequency_domain",
        required_region_roles=("fluid",),
        required_material_properties=("density_kg_m3",),
        equations=(("Frequency-domain Helmholtz equation", "∇²p + k²p = s"),),
        boundary_guidance=("Rigid wall", "Impedance boundary", "Radiation / non-reflecting boundary"),
        assumptions=("State linearisation and harmonic convention.", "Record frequency range, damping and acoustic material properties."),
        benchmark_suggestions=("Plane wave in a duct", "Cavity eigenfrequency"),
        required_material_laws_by_formulation={
            "helmholtz_frequency_domain": ("speed_of_sound_m_s",),
            "linearised_frequency_domain": ("speed_of_sound_m_s",),
        },
    ),
}


def get_spec(key: str) -> PhysicsSpec:
    try:
        return PHYSICS_CATALOG[key]
    except KeyError as exc:
        raise KeyError(f"Unknown PEx physics model {key!r}. Available: {', '.join(PHYSICS_CATALOG)}") from exc


def required_roles_for_formulation(key: str, formulation: str) -> tuple[str, ...]:
    """Return all region roles needed by a selected formulation, if specified."""
    spec = get_spec(key)
    mapping = spec.required_region_roles_by_formulation or {}
    return mapping.get(formulation, spec.required_region_roles)


def choose_compatible_formulation(key: str, available_roles: set[str]) -> str:
    """Choose the preferred compatible formulation for the available domains.

    The catalogue default wins when its complete domain requirements are met.
    Otherwise choose the first compatible single/multi-domain alternative.
    """
    spec = get_spec(key)
    mapping = spec.required_region_roles_by_formulation or {}
    default_required = mapping.get(spec.default_formulation)
    if default_required is None:
        return spec.default_formulation
    if set(default_required).issubset(available_roles):
        return spec.default_formulation
    candidates = [
        formulation for formulation in spec.formulations
        if formulation != spec.default_formulation
        and mapping.get(formulation)
        and set(mapping[formulation]).issubset(available_roles)
    ]
    return candidates[0] if candidates else spec.default_formulation
