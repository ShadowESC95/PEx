"""Solver and coupling capability catalogue plus safe executable discovery.

The catalogue separates upstream solver functionality from PEx's own
canonical-model mapping status. A native solver feature is not automatically
an implemented PEx adapter feature.
"""
from __future__ import annotations

import os
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class AdapterProfile(BaseModel):
    model_config = ConfigDict(extra="forbid")
    adapter_id: str
    display_name: str
    version_family: str
    executable_candidates: list[str]
    environment_hint: str = ""
    native_physics: list[str] = Field(default_factory=list)
    native_feature_notes: list[str] = Field(default_factory=list)
    integration_status: str
    pie_verified_canonical_mappings: list[str] = Field(default_factory=list)
    existing_pie_workflows: list[str] = Field(default_factory=list)
    mesh_notes: str = ""
    parallel_notes: str = ""
    evidence: list[str] = Field(default_factory=list)
    important_limits: list[str] = Field(default_factory=list)


COUPLING_BACKENDS: dict[str, dict[str, Any]] = {
    "internal": {
        "display_name": "PEx internal coupling",
        "integration_status": "schema_only_not_implemented",
        "schemes": [],
        "mapping_methods": [],
        "limits": ["No monolithic equation assembly or internal coupled solver is implemented."],
    },
    "precice": {
        "display_name": "preCICE partitioned coupling",
        "integration_status": "configuration_metadata_only",
        "schemes": ["serial_explicit", "parallel_explicit", "serial_implicit", "parallel_implicit"],
        "mapping_methods": ["nearest_neighbor", "nearest_projection", "rbf"],
        "limits": [
            "PEx stores coupling participants, data, time window, scheme and mapping intent only.",
            "No preCICE XML, participant adapter configuration or coupled launch is generated in this release.",
            "Actual field support and mesh mapping must be verified for each participant adapter and installed preCICE version.",
        ],
        "official_documentation": [
            "https://precice.org/configuration-coupling",
            "https://precice.org/configuration-mapping",
        ],
    },
}


ADAPTERS: dict[str, AdapterProfile] = {
    "openfoam-foundation14": AdapterProfile(
        adapter_id="openfoam-foundation14",
        display_name="OpenFOAM Foundation",
        version_family="14 (verify installed runtime)",
        executable_candidates=["foamRun", "foamVersion"],
        environment_hint="WM_PROJECT_VERSION / WM_PROJECT_DIR",
        native_physics=["fluid_flow", "heat_transfer", "porous_media", "species_transport", "radiation"],
        native_feature_notes=["Finite-volume CFD solver framework; actual module/solver availability is version and build dependent."],
        integration_status="existing_case_adapter_limited",
        pie_verified_canonical_mappings=[],
        existing_pie_workflows=["Existing OpenFOAM case inspection, validation, restart, run and selected engineering result extraction."],
        mesh_notes="Mesh format and boundary patch compatibility must be validated by the selected OpenFOAM workflow.",
        parallel_notes="MPI execution is supported by OpenFOAM builds; PEx must validate the exact executable/MPI environment.",
        evidence=["PEx existing OpenFOAM case workflow has been exercised against Foundation 14 in the development project."],
        important_limits=["The existing case adapter is not yet a general mapping from the canonical engineering model to arbitrary OpenFOAM cases.", "A physics catalogue selection does not generate OpenFOAM dictionaries."],
    ),
    "elmer-fem": AdapterProfile(
        adapter_id="elmer-fem",
        display_name="Elmer FEM",
        version_family="26.x family (probe installed build)",
        executable_candidates=["ElmerSolver", "ElmerGrid"],
        native_physics=["fluid_flow", "heat_transfer", "structural_mechanics", "electromagnetics", "species_transport", "acoustics", "radiation"],
        native_feature_notes=["Elmer is a multiphysics FEM suite with multiple equation systems; exact models and solver modules must be confirmed for the installed build."],
        integration_status="probe_only_not_canonical_mapping",
        pie_verified_canonical_mappings=[],
        mesh_notes="ElmerGrid conversion and supported element types require explicit mesh/backend checks.",
        parallel_notes="Parallel execution depends on the installed Elmer build and MPI stack.",
        evidence=["Official Elmer FEM project describes a broad multiphysics PDE solver suite."],
        important_limits=["No PEx canonical model-to-SIF generation is included in this release."],
    ),
    "code-saturne": AdapterProfile(
        adapter_id="code-saturne",
        display_name="Code_Saturne",
        version_family="9.x family (probe installed build)",
        executable_candidates=["code_saturne"],
        native_physics=["fluid_flow", "heat_transfer", "species_transport", "radiation"],
        native_feature_notes=["Documented finite-volume CFD capabilities include incompressible/expandable flow, heat transfer and turbulence, with additional specialised modules."],
        integration_status="probe_only_not_canonical_mapping",
        pie_verified_canonical_mappings=[],
        mesh_notes="Mesh support includes hybrid types; exact format and preprocessing must be confirmed per backend.",
        parallel_notes="MPI support and configuration must be checked against the installed Code_Saturne build.",
        evidence=["Official Code_Saturne documentation describes its CFD and thermal capability set."],
        important_limits=["No PEx canonical model-to-case generation is included in this release."],
    ),
}


@dataclass(frozen=True)
class ExecutableProbe:
    command: str
    path: str | None
    available: bool


def get_adapter(adapter_id: str) -> AdapterProfile:
    try:
        return ADAPTERS[adapter_id]
    except KeyError as exc:
        raise KeyError(f"Unknown solver adapter {adapter_id!r}. Available: {', '.join(ADAPTERS)}") from exc


def probe_adapter(adapter_id: str, *, extra_paths: list[str] | None = None) -> dict[str, Any]:
    profile = get_adapter(adapter_id)
    discovered_paths = list(extra_paths or [])
    environment_roots = {
        "openfoam-foundation14": ("WM_PROJECT_DIR",),
        "elmer-fem": ("ELMER_HOME", "ELMER_DIR", "ELMERFEM_ROOT"),
        "code-saturne": ("CS_ROOT", "CODE_SATURNE_ROOT"),
    }.get(adapter_id, ())
    for variable in environment_roots:
        value = os.environ.get(variable)
        if value:
            root = Path(value).expanduser()
            discovered_paths.extend([str(root / "bin"), str(root / "platforms" / "linux64GccDPInt32Opt" / "bin")])
    search_path = os.pathsep.join([*discovered_paths, os.environ.get("PATH", "")])
    found = []
    for command in profile.executable_candidates:
        path = shutil.which(command, path=search_path)
        found.append(ExecutableProbe(command, str(Path(path).resolve()) if path else None, bool(path)).__dict__)
    version = None
    if adapter_id == "openfoam-foundation14":
        version = os.environ.get("WM_PROJECT_VERSION")
    return {
        "adapter_id": adapter_id,
        "display_name": profile.display_name,
        "version_family": profile.version_family,
        "detected_version": version,
        "environment_hint": profile.environment_hint,
        "executables": found,
        "any_executable_available": any(item["available"] for item in found),
        "integration_status": profile.integration_status,
        "probe_scope": "Executable discovery only; does not execute a solver or verify model compatibility.",
    }


def compatibility_summary(adapter_id: str, selected_physics: list[str]) -> dict[str, Any]:
    profile = get_adapter(adapter_id)
    declared = set(profile.native_physics)
    unsupported = sorted(set(selected_physics) - declared)
    not_mapped = sorted(set(selected_physics) - set(profile.pie_verified_canonical_mappings))
    return {
        "adapter_id": adapter_id,
        "display_name": profile.display_name,
        "native_capability_candidates": sorted(set(selected_physics) & declared),
        "not_declared_natively": unsupported,
        "canonical_physics_not_mapped_by_pie": not_mapped,
        "integration_status": profile.integration_status,
        "solver_input_generation_ready": bool(selected_physics) and not unsupported and not not_mapped,
        "warning": "This is a catalogue-level screening result, not a validated solver mapping. No solver input is generated by this report.",
        "important_limits": profile.important_limits,
    }
