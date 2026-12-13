"""Persistence, validation and export for the PEx physics workbench."""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from pex.model.service import ModelStore, ModelStoreError
from pex.solver.registry import ADAPTERS, compatibility_summary, get_adapter

from .catalog import PHYSICS_CATALOG, choose_compatible_formulation, get_spec, required_roles_for_formulation
from .schema import PhysicsInstance, PhysicsProjectConfig, SolverSelection

PHYSICS_CONFIG = Path("physics/physics-config.json")
SOLVER_SELECTION = Path("solver/adapter-selection.json")


class PhysicsServiceError(RuntimeError):
    pass


@dataclass(frozen=True)
class Finding:
    severity: str
    code: str
    path: str
    message: str
    action: str


def physics_config_path(root: Path) -> Path:
    return Path(root).expanduser().resolve() / PHYSICS_CONFIG


def solver_selection_path(root: Path) -> Path:
    return Path(root).expanduser().resolve() / SOLVER_SELECTION


def load_config(root: Path) -> PhysicsProjectConfig:
    path = physics_config_path(root)
    if not path.is_file():
        raise PhysicsServiceError(f"Physics configuration not found: {path}. Run `pex physics init PROJECT` first.")
    try:
        return PhysicsProjectConfig.model_validate_json(path.read_text(encoding="utf-8"))
    except (OSError, ValidationError, ValueError) as exc:
        raise PhysicsServiceError(f"Invalid physics configuration {path}: {exc}") from exc


def save_config(root: Path, config: PhysicsProjectConfig) -> Path:
    path = physics_config_path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".json.tmp")
    temp.write_text(config.model_dump_json(indent=2), encoding="utf-8")
    temp.replace(path)
    return path


def initialise_config(root: Path, profile: str = "basic") -> PhysicsProjectConfig:
    try:
        model = ModelStore(root).load()
    except ModelStoreError as exc:
        raise PhysicsServiceError(str(exc)) from exc
    path = physics_config_path(root)
    if path.exists():
        raise PhysicsServiceError(f"Physics configuration already exists: {path}")
    instances = []
    active = [str(x.value if hasattr(x, "value") else x) for x in model.physics.models]
    available_roles = {_enum_value(r.role) for r in model.regions}
    for model_key in active:
        spec = get_spec(model_key)
        formulation = choose_compatible_formulation(model_key, available_roles)
        required_roles = set(required_roles_for_formulation(model_key, formulation))
        if spec.required_region_roles_by_formulation and formulation in spec.required_region_roles_by_formulation:
            region_ids = [r.id for r in model.regions if _enum_value(r.role) in required_roles]
        else:
            region_ids = [r.id for r in model.regions if _enum_value(r.role) in set(spec.required_region_roles)]
        instances.append(PhysicsInstance(
            model_key=model_key,
            name=spec.title,
            formulation=formulation,
            region_ids=region_ids,
            assumptions=list(spec.assumptions[:1]),
        ))
    config = PhysicsProjectConfig(project_model_id=model.model_id, profile=profile, instances=instances)
    save_config(root, config)
    selection_path = solver_selection_path(root)
    if selection_path.is_file():
        # Preserve a deliberate adapter selection already recorded by the user.
        selection = load_solver_selection(root)
    else:
        selection = SolverSelection(
            adapter_id=model.solver.adapter if model.solver.adapter in ADAPTERS else "openfoam-foundation14",
            selected_utc=datetime.now(timezone.utc).isoformat(),
        )
    save_solver_selection(root, selection)
    return config


def load_solver_selection(root: Path) -> SolverSelection:
    path = solver_selection_path(root)
    if not path.is_file():
        return SolverSelection()
    try:
        return SolverSelection.model_validate_json(path.read_text(encoding="utf-8"))
    except (OSError, ValidationError, ValueError) as exc:
        raise PhysicsServiceError(f"Invalid solver selection {path}: {exc}") from exc


def save_solver_selection(root: Path, selection: SolverSelection) -> Path:
    path = solver_selection_path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".json.tmp")
    temp.write_text(selection.model_dump_json(indent=2), encoding="utf-8")
    temp.replace(path)
    return path


def _enum_value(value: Any) -> str:
    return str(value.value if hasattr(value, "value") else value)


def validate_physics_project(root: Path, config: PhysicsProjectConfig | None = None) -> dict[str, Any]:
    root = Path(root).expanduser().resolve()
    try:
        model = ModelStore(root).load()
        config = config or load_config(root)
    except (ModelStoreError, PhysicsServiceError) as exc:
        raise PhysicsServiceError(str(exc)) from exc

    findings: list[Finding] = []
    regions = {r.id: r for r in model.regions}
    materials = {m.id: m for m in model.materials}
    selections = {s.id: s for s in getattr(model, "named_selections", [])}
    instances = {x.id: x for x in config.instances}
    enabled = [x for x in config.instances if x.enabled]

    if config.project_model_id != model.model_id:
        findings.append(Finding("error", "MODEL_ID_MISMATCH", "project_model_id", "Physics configuration belongs to a different engineering model.", "Recreate or explicitly migrate the physics configuration."))
    if not enabled:
        findings.append(Finding("error", "NO_ACTIVE_PHYSICS", "instances", "No physics model is enabled.", "Enable at least one physics system."))

    for instance in config.instances:
        path = f"physics/{instance.name}"
        try:
            spec = get_spec(instance.model_key)
        except KeyError as exc:
            findings.append(Finding("error", "UNKNOWN_PHYSICS_MODEL", path, str(exc), "Choose a physics model from the PEx catalogue."))
            continue
        if instance.formulation not in spec.formulations:
            findings.append(Finding("error", "FORMULATION_UNSUPPORTED", path, f"Formulation {instance.formulation!r} is not listed for {instance.model_key}.", f"Choose one of: {', '.join(spec.formulations)}."))
        if not instance.enabled:
            continue
        if not instance.region_ids:
            findings.append(Finding("error", "PHYSICS_REGION_MISSING", path, "Enabled physics has no assigned region.", "Assign one or more physical regions."))
            continue
        assigned = []
        for region_id in instance.region_ids:
            region = regions.get(region_id)
            if region is None:
                findings.append(Finding("error", "PHYSICS_REGION_REFERENCE", path, f"Region ID {region_id} does not exist.", "Relink the physics instance to a current region."))
            else:
                assigned.append(region)
        roles = {_enum_value(r.role) for r in assigned}
        formulation_roles = (spec.required_region_roles_by_formulation or {}).get(instance.formulation)
        if formulation_roles:
            missing_roles = set(formulation_roles) - roles
            if missing_roles:
                findings.append(Finding("error", "PHYSICS_REGION_ROLE", path, f"Formulation {instance.formulation!r} requires region roles {sorted(formulation_roles)}; missing {sorted(missing_roles)}.", "Assign each required physical domain or choose a formulation compatible with the project's available regions."))
        else:
            allowed_roles = set(spec.required_region_roles)
            if assigned and not roles.intersection(allowed_roles):
                findings.append(Finding("error", "PHYSICS_REGION_ROLE", path, f"Assigned region roles {sorted(roles)} do not meet required roles {sorted(allowed_roles)}.", "Assign regions with the required physical role."))
        if instance.model_key == "porous_media":
            porous_regions = [r for r in assigned if _enum_value(r.role) == "porous"]
            if porous_regions and any(_enum_value(r.porous_model) == "none" for r in porous_regions):
                findings.append(Finding("error", "POROUS_MODEL_UNDEFINED", path, "A porous region has no Darcy or Darcy–Forchheimer model.", "Set the porous constitutive model and directional resistance coefficients."))
        required_props = set(spec.required_material_properties)
        required_laws = set((spec.required_material_laws_by_formulation or {}).get(instance.formulation, ()))
        for region in assigned:
            if region.material_id is None or region.material_id not in materials:
                if required_props:
                    findings.append(Finding("error", "REGION_MATERIAL_MISSING", path, f"Region {region.name!r} has no valid material assignment.", "Assign a material with the required properties."))
                continue
            material = materials[region.material_id]
            for prop in sorted(required_props):
                if getattr(material, prop, None) is None:
                    findings.append(Finding("error", "MATERIAL_PROPERTY_MISSING", path, f"Material {material.name!r} is missing {prop}.", "Provide the property, source, units and valid operating range."))
            law_keys = {law.property_key for law in config.material_laws if law.material_id == material.id}
            for prop in sorted(required_laws - law_keys):
                findings.append(Finding("error", "MATERIAL_LAW_MISSING", path, f"Material {material.name!r} is missing the required formulation law {prop}.", "Add a constant, linear, polynomial or tabulated material-property law with units, temperature range and source."))
        if instance.model_key == "fluid_flow":
            if not any(_enum_value(b.kind) == "inlet" for b in model.boundaries):
                findings.append(Finding("warning", "FLOW_INLET_MISSING", path, "No inlet boundary exists in the engineering model.", "Define the intended velocity, mass-flow or pressure inlet."))
            if not any(_enum_value(b.kind) == "outlet" for b in model.boundaries):
                findings.append(Finding("warning", "FLOW_OUTLET_MISSING", path, "No outlet boundary exists in the engineering model.", "Define the intended pressure, flow or other physically appropriate outlet."))
        if instance.model_key == "heat_transfer" and not any(_enum_value(b.physics) == "thermal" for b in model.boundaries):
            findings.append(Finding("warning", "THERMAL_BOUNDARY_MISSING", path, "No thermal boundary condition is registered.", "Define thermal loads, wall temperatures, heat fluxes or interfaces as appropriate."))

    law_keys_seen: set[tuple[str, str]] = set()
    for law in config.material_laws:
        law_path = f"material_laws/{law.id}"
        if law.material_id not in materials:
            findings.append(Finding("error", "MATERIAL_LAW_REFERENCE", law_path, "Material property law references a missing material.", "Relink it to an existing material."))
        key = (law.material_id, law.property_key)
        if key in law_keys_seen:
            findings.append(Finding("error", "MATERIAL_LAW_DUPLICATE", law_path, f"Multiple active laws exist for {law.property_key} on one material.", "Keep one active law per material property."))
        law_keys_seen.add(key)

    for source_term in config.source_terms:
        source_path = f"source_terms/{source_term.id}"
        instance = instances.get(source_term.physics_instance_id)
        region = regions.get(source_term.region_id)
        if instance is None:
            findings.append(Finding("error", "SOURCE_PHYSICS_REFERENCE", source_path, "Source term references a missing physics instance.", "Assign the source to an existing physics instance."))
        elif not instance.enabled:
            findings.append(Finding("error", "SOURCE_PHYSICS_DISABLED", source_path, "Source term references a disabled physics instance.", "Enable the physics instance or remove the source term."))
        elif source_term.region_id not in instance.region_ids:
            findings.append(Finding("error", "SOURCE_REGION_NOT_ASSIGNED", source_path, "Source region is not assigned to its physics instance.", "Assign the region to the physics instance before attaching a source term."))
        if region is None:
            findings.append(Finding("error", "SOURCE_REGION_REFERENCE", source_path, "Source term references a missing physical region.", "Select an existing physical region."))

    for coupling in config.couplings:
        path = f"couplings/{coupling.name}"
        source = instances.get(coupling.source_instance_id)
        target = instances.get(coupling.target_instance_id)
        if source is None or target is None:
            findings.append(Finding("error", "COUPLING_INSTANCE_REFERENCE", path, "Coupling references a missing physics instance.", "Select existing source and target physics instances."))
            continue
        if not source.enabled or not target.enabled:
            findings.append(Finding("error", "COUPLING_INSTANCE_DISABLED", path, "Both coupled physics instances must be enabled.", "Enable both participants or remove the coupling."))
        source_region = regions.get(coupling.source_region_id)
        target_region = regions.get(coupling.target_region_id)
        if source_region is None or target_region is None:
            findings.append(Finding("error", "COUPLING_REGION_REFERENCE", path, "Coupling references a missing region.", "Select valid source and target regions."))
        if source is not None and coupling.source_region_id not in source.region_ids:
            findings.append(Finding("error", "COUPLING_SOURCE_REGION_NOT_ASSIGNED", path, "Source region is not assigned to the source physics instance.", "Assign that region to the source physics instance."))
        if target is not None and coupling.target_region_id not in target.region_ids:
            findings.append(Finding("error", "COUPLING_TARGET_REGION_NOT_ASSIGNED", path, "Target region is not assigned to the target physics instance.", "Assign that region to the target physics instance."))
        if coupling.interface_selection_id:
            selection = selections.get(coupling.interface_selection_id)
            if selection is None:
                findings.append(Finding("error", "COUPLING_INTERFACE_REFERENCE", path, "Coupling interface named selection does not exist.", "Create or select a persistent surface named selection."))
            elif selection.entity_dimension != "surface":
                findings.append(Finding("error", "COUPLING_INTERFACE_DIMENSION", path, "Coupling interface must be a surface selection.", "Choose a surface named selection."))
        else:
            findings.append(Finding("warning", "COUPLING_INTERFACE_UNSET", path, "No interface named selection is assigned.", "Select and verify the physical coupling interface."))
        if coupling.backend == "precice" and coupling.time_window_s is None:
            findings.append(Finding("error", "COUPLING_TIME_WINDOW_MISSING", path, "preCICE coupling requires a time window in this project schema.", "Specify the coupling time-window size and check solver time-step compatibility."))

    selection = load_solver_selection(root)
    try:
        adapter = get_adapter(selection.adapter_id)
        enabled_keys = sorted({x.model_key for x in enabled})
        compatibility = compatibility_summary(selection.adapter_id, enabled_keys)
        if compatibility["not_declared_natively"]:
            findings.append(Finding("warning", "SOLVER_NATIVE_CAPABILITY_GAP", "solver/adapter", "Selected solver catalogue does not declare all selected physics: " + ", ".join(compatibility["not_declared_natively"]), "Select an adapter with suitable native capabilities or revise the physics definition."))
        if compatibility["canonical_physics_not_mapped_by_pie"]:
            findings.append(Finding("info", "CANONICAL_MAPPING_NOT_IMPLEMENTED", "solver/adapter", "PEx does not yet have canonical model-to-solver mappings for: " + ", ".join(compatibility["canonical_physics_not_mapped_by_pie"]), "Review the adapter capability mapping before attempting solver handoff. No solver input is generated."))
    except KeyError as exc:
        adapter = None
        compatibility = {"adapter_id": selection.adapter_id, "solver_input_generation_ready": False, "warning": str(exc)}
        findings.append(Finding("error", "UNKNOWN_SOLVER_ADAPTER", "solver/adapter", str(exc), "Select an adapter from `pex solver catalog`."))

    blocking = sum(item.severity == "error" for item in findings)
    warnings = sum(item.severity == "warning" for item in findings)
    infos = sum(item.severity == "info" for item in findings)
    report = {
        "schema_version": 1,
        "project_model_id": model.model_id,
        "project_name": model.name,
        "generated_utc": datetime.now(timezone.utc).isoformat(),
        "physics_config": str(physics_config_path(root)),
        "solver_adapter_id": selection.adapter_id,
        "solver_adapter_display_name": adapter.display_name if adapter else None,
        "summary": {"active_physics_instances": len(enabled), "couplings": len(config.couplings), "material_laws": len(config.material_laws), "blocking_errors": blocking, "warnings": warnings, "information": infos},
        "compatibility": compatibility,
        "solver_input_generated": False,
        "solver_handoff_status": "blocked_by_errors" if blocking else "mapping_review_required",
        "findings": [asdict(x) for x in findings],
        "notice": "Physics and solver validation checks project definitions and catalogue-level capability declarations only. It does not derive executable solver input, prove numerical solvability or establish physical validity.",
    }
    out = root / "reports" / "physics-solver-readiness.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2, allow_nan=False), encoding="utf-8")
    return report


def export_physics_project(root: Path) -> Path:
    config = load_config(root)
    report = validate_physics_project(root, config)
    root = Path(root).expanduser().resolve()
    out = root / "exports" / "physics-solver-spec.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "format": "PEx physics and solver-neutral specification",
        "schema_version": 1,
        "solver_input_generated": False,
        "physics": config.model_dump(mode="json"),
        "solver_selection": load_solver_selection(root).model_dump(mode="json"),
        "readiness": report,
    }
    out.write_text(json.dumps(payload, indent=2, allow_nan=False), encoding="utf-8")
    return out
