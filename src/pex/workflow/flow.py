"""Shared PEx engineering workflow used by terminal and desktop interfaces.

This module contains presentation-neutral stage definitions. It deliberately
contains no GUI or solver imports, so both interfaces can consume the same
workflow contract.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class WorkflowStage:
    key: str
    title: str
    icon: str
    description: str
    purpose: str
    basic_guidance: str
    advanced_topics: tuple[str, ...]
    expert_topics: tuple[str, ...]
    gui_page_indices: tuple[int, ...]


WORKFLOW_STAGES: tuple[WorkflowStage, ...] = (
    WorkflowStage(
        key="define",
        title="Define",
        icon="01",
        description="Brief, objectives, operating envelope and source data",
        purpose="Establish what is being engineered, why it is being modelled and how success will be judged.",
        basic_guidance="Describe the system, the engineering question, operating conditions and measurable outputs.",
        advanced_topics=("acceptance criteria", "uncertainty", "design envelope", "data provenance"),
        expert_topics=("verification plan", "validation evidence", "uncertainty budget", "model-form assumptions"),
        gui_page_indices=(0, 1),
    ),
    WorkflowStage(
        key="model",
        title="Model",
        icon="02",
        description="Geometry, equipment, physical regions and boundary conditions",
        purpose="Describe the physical system and partition it into domains, interfaces and boundaries.",
        basic_guidance="Enter dimensions, add important equipment, identify fluid/solid/porous regions, then define inlets, outlets and walls.",
        advanced_topics=("coordinate systems", "equipment performance curves", "porous zones", "interfaces", "named selections"),
        expert_topics=("CAD healing", "topology checks", "non-conformal interfaces", "fan curves", "spatially varying boundary data"),
        gui_page_indices=(2, 3),
    ),
    WorkflowStage(
        key="physics",
        title="Physics",
        icon="03",
        description="Governing equations, materials, closures and coupled phenomena",
        purpose="Select the conservation laws and constitutive models required by the engineering question.",
        basic_guidance="Choose the physics that matter. PEx should explain the physical meaning and required inputs for each selection.",
        advanced_topics=("material properties", "turbulence", "buoyancy", "radiation", "porous resistance", "species transport"),
        expert_topics=("governing equation forms", "constitutive laws", "closure models", "source terms", "coupling terms", "initial conditions"),
        gui_page_indices=(5,),
    ),
    WorkflowStage(
        key="mesh",
        title="Mesh",
        icon="04",
        description="Discretisation, local refinement, boundary layers and quality",
        purpose="Create a spatial discretisation capable of resolving the relevant physics.",
        basic_guidance="Choose a meshing engine and sensible global size, then refine gaps, equipment, interfaces and boundary layers.",
        advanced_topics=("local sizing", "inflation layers", "curvature refinement", "region controls", "mesh metrics"),
        expert_topics=("y-plus strategy", "anisotropic refinement", "adaptivity", "grid convergence", "mesh topology", "solver conversion"),
        gui_page_indices=(4,),
    ),
    WorkflowStage(
        key="solve",
        title="Solve",
        icon="05",
        description="Solver, numerics, execution resources and run monitoring",
        purpose="Map the model onto a supported solver, configure numerical controls and execute reproducibly.",
        basic_guidance="Choose a compatible solver and steady or transient mode. PEx must check adapter support before enabling execution.",
        advanced_topics=("linear solvers", "preconditioners", "time stepping", "under-relaxation", "parallel decomposition"),
        expert_topics=("discretisation schemes", "coupling algorithms", "nonlinear controls", "HPC scheduling", "restart/checkpoint policy"),
        gui_page_indices=(6, 10),
    ),
    WorkflowStage(
        key="verify",
        title="Verify",
        icon="06",
        description="Mesh quality, convergence, conservation and validation evidence",
        purpose="Assess numerical quality and compare predictions with independent evidence.",
        basic_guidance="Review mesh quality, solver convergence, conservation and engineering acceptance criteria before trusting results.",
        advanced_topics=("mass/energy balance", "residual histories", "sensitivity", "benchmark comparison"),
        expert_topics=("verification and validation (V&V)", "GCI/grid convergence", "uncertainty quantification", "conservation audits", "model calibration"),
        gui_page_indices=(7,),
    ),
    WorkflowStage(
        key="explore",
        title="Explore",
        icon="07",
        description="3D fields, slices, vectors, streamlines, plots and derived metrics",
        purpose="Interpret the solution and derive engineering quantities from fields and monitors.",
        basic_guidance="Open result fields, inspect contours and plots, and record the quantities that answer the original question.",
        advanced_topics=("derived fields", "probes", "time histories", "integrals", "comparisons"),
        expert_topics=("custom field expressions", "sampling operators", "modal/spectral analysis", "uncertainty visualisation"),
        gui_page_indices=(8,),
    ),
    WorkflowStage(
        key="deliver",
        title="Deliver",
        icon="08",
        description="Reproducible reports, model provenance and handover packages",
        purpose="Communicate assumptions, methods, evidence, limitations and engineering conclusions.",
        basic_guidance="Generate a report that states what was modelled, what was checked, what the results show and what remains uncertain.",
        advanced_topics=("automated figures", "variant comparisons", "input hashes", "solver provenance"),
        expert_topics=("machine-readable evidence packs", "audit trails", "reproducibility manifests", "review and sign-off workflow"),
        gui_page_indices=(9,),
    ),
)

PROFILES: tuple[str, ...] = ("Basic", "Advanced", "Expert")


def stage_by_key(key: str) -> WorkflowStage:
    """Return one workflow stage by its stable key."""
    for stage in WORKFLOW_STAGES:
        if stage.key == key:
            return stage
    raise KeyError(f"Unknown PEx workflow stage: {key}")


def page_groups() -> tuple[tuple[int, ...], ...]:
    """GUI source-page groups, ordered exactly like the shared workflow."""
    return tuple(stage.gui_page_indices for stage in WORKFLOW_STAGES)
