"""Shared, solver-neutral guided preparation services for PEx.

This module is used by both the terminal assistant and desktop wizard. It
never generates solver input or starts a solver. Geometry parsing is a
read-only Gmsh syntax/preflight operation; meshing remains an explicit action.
"""
from __future__ import annotations

import json
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

from pex.model.schema import (
    BoundaryCondition,
    BoundaryKind,
    BoundaryPhysics,
    BoxGeometry,
    CylinderGeometry,
    RegionRole,
    Vector3D,
)
from pex.model.service import ModelStore, ModelStoreError, validate_model
from .flow import WORKFLOW_STAGES

REPORT_PATH = Path("reports/preparation-readiness.json")
GEOMETRY_CANDIDATES = (
    Path("geometry/ventilation_named_groups.geo"),
    Path("geometry/model.geo"),
    Path("geometry/parametric_model.geo"),
    Path("mesh/mesh-build.geo"),
)


def _enum(value: Any) -> str:
    return str(value.value if hasattr(value, "value") else value)


def _json(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return value if isinstance(value, dict) else None


def _geometry_bounds(obj: Any) -> tuple[tuple[float, float, float], tuple[float, float, float]] | None:
    """Axis-aligned bounding box, used only for conservative overlap warnings."""
    p = obj.position
    if isinstance(obj, BoxGeometry):
        return (
            (p.x_m, p.y_m, p.z_m),
            (p.x_m + obj.length_m, p.y_m + obj.width_m, p.z_m + obj.height_m),
        )
    if isinstance(obj, CylinderGeometry):
        r = obj.radius_m
        if obj.axis == "x":
            return ((p.x_m, p.y_m-r, p.z_m-r), (p.x_m+obj.height_m, p.y_m+r, p.z_m+r))
        if obj.axis == "y":
            return ((p.x_m-r, p.y_m, p.z_m-r), (p.x_m+r, p.y_m+obj.height_m, p.z_m+r))
        return ((p.x_m-r, p.y_m-r, p.z_m), (p.x_m+r, p.y_m+r, p.z_m+obj.height_m))
    return None


def _bbox_intersects(a, b, tol: float = 1e-9) -> bool:
    return all(a[0][i] <= b[1][i] + tol and b[0][i] <= a[1][i] + tol for i in range(3))


def _bbox_contains(outer, inner, tol: float = 1e-9) -> bool:
    return all(outer[0][i] <= inner[0][i] + tol and outer[1][i] >= inner[1][i] - tol for i in range(3))


def _project_geometry_findings(model) -> list[dict[str, str]]:
    findings: list[dict[str, str]] = []
    referenced = {geometry_id for region in model.regions for geometry_id in region.geometry_ids}
    unassigned = [g for g in model.geometry if g.id not in referenced]
    if unassigned:
        findings.append({
            "severity": "warning",
            "code": "GEOMETRY_UNASSIGNED",
            "message": "Some geometry is not assigned to a physical region: " + ", ".join(g.name for g in unassigned),
            "action": "Assign each solid a physical role or explicitly classify it as non-simulation/reference geometry.",
        })

    geometry_by_id = {g.id: g for g in model.geometry}
    for region in model.regions:
        if _enum(region.role) != "fluid":
            continue
        for volume_id in region.geometry_ids:
            outer_obj = geometry_by_id.get(volume_id)
            outer = _geometry_bounds(outer_obj) if outer_obj is not None else None
            if outer is None:
                continue
            for other in model.geometry:
                if other.id == volume_id:
                    continue
                inner = _geometry_bounds(other)
                if inner is None or not _bbox_intersects(outer, inner):
                    continue
                if _bbox_contains(outer, inner):
                    other_roles = [r for r in model.regions if other.id in r.geometry_ids]
                    if not other_roles:
                        findings.append({
                            "severity": "warning",
                            "code": "FLUID_ENVELOPE_CONTAINS_UNASSIGNED_BODY",
                            "message": f"Fluid region {region.name!r} references {outer_obj.name!r}, which contains separate geometry {other.name!r} not assigned to a physical region.",
                            "action": "Decide whether this body is a solid obstacle, porous region or actuator region. Build conformal Boolean fragments and verify fluid-volume ownership before meshing.",
                        })
                    else:
                        findings.append({
                            "severity": "info",
                            "code": "FLUID_REGION_CONTAINS_ASSIGNED_BODY",
                            "message": f"Geometry {other.name!r} lies inside the bounding box of fluid geometry {outer_obj.name!r}.",
                            "action": "Confirm that Boolean fragmentation creates the intended conformal fluid/solid or fluid/porous interface. Bounding-box containment is a screening hint, not a CAD intersection proof.",
                        })
    # Deduplicate repeated warnings when several fluid regions refer to the same parent volume.
    unique = {}
    for item in findings:
        key = (item["code"], item["message"])
        unique[key] = item
    return list(unique.values())


def find_geometry_script(project_root: Path, explicit: str | Path | None = None) -> Path | None:
    root = Path(project_root).expanduser().resolve()
    if explicit:
        candidate = Path(explicit).expanduser()
        candidate = candidate if candidate.is_absolute() else root / candidate
        return candidate.resolve()
    for candidate in GEOMETRY_CANDIDATES:
        path = root / candidate
        if path.is_file():
            return path
    geometry_dir = root / "geometry"
    if geometry_dir.is_dir():
        candidates = sorted(geometry_dir.glob("*.geo"), key=lambda p: p.stat().st_mtime, reverse=True)
        if candidates:
            return candidates[0].resolve()
    return None


def inspect_project(project_root: str | Path) -> dict[str, Any]:
    """Create a stage-by-stage readiness report without modifying project data."""
    root = Path(project_root).expanduser().resolve()
    if not root.is_dir():
        raise FileNotFoundError(f"PEx project directory not found: {root}")
    store = ModelStore(root)
    try:
        model = store.load()
    except ModelStoreError as exc:
        raise ValueError(f"Cannot load engineering model: {exc}") from exc

    workspace = _json(root / "pex-workspace.json")
    physics_doc = _json(root / "physics/physics-config.json")
    solver_doc = _json(root / "solver/adapter-selection.json")
    cad_doc = _json(root / "geometry/cad-manifest.json") or {"assets": [], "operations": []}
    mesh_profile = _json(root / "mesh/mesh-profile.json")
    mesh_report = _json(root / "mesh/mesh-report.json") or _json(root / "mesh/mesh-inspection.json")
    solver_readiness = _json(root / "reports/physics-solver-readiness.json")
    geometry_script = find_geometry_script(root)

    selections = {s.id: s for s in getattr(model, "named_selections", [])}
    regions = {r.id: r for r in model.regions}
    boundaries = list(model.boundaries)
    fluid_regions = [r for r in model.regions if _enum(r.role) == "fluid"]
    inlet_boundaries = [b for b in boundaries if _enum(b.kind) == "inlet"]
    outlet_boundaries = [b for b in boundaries if _enum(b.kind) == "outlet"]
    thermal_boundaries = [b for b in boundaries if _enum(b.physics) == "thermal"]
    invalid_boundary_refs = [
        b.name for b in boundaries
        if any(selection_id not in selections for selection_id in b.named_selection_ids)
    ]
    model_issues = validate_model(model)
    geometry_findings = _project_geometry_findings(model)

    try:
        from pex.physics.service import validate_physics_project
        physics_validation = validate_physics_project(root) if physics_doc else None
    except Exception as exc:  # retain diagnostic as a finding; do not make status unusable
        physics_validation = {"error": str(exc)}

    stages: list[dict[str, Any]] = []

    def add_stage(key: str, title: str, status: str, detail: str, actions: Iterable[str] = ()):
        stages.append({"key": key, "title": title, "status": status, "detail": detail, "actions": list(actions)})

    add_stage(
        "define", "Define",
        "ready" if workspace and model.name else "attention",
        f"{model.name}; workspace {'present' if workspace else 'missing'}; SI units",
        [] if workspace else ["Create or review the project brief and pex-workspace.json."],
    )

    model_actions = []
    model_status = "ready"
    if not model.geometry:
        model_status = "blocked"; model_actions.append("Create or import the model geometry.")
    if not fluid_regions:
        model_status = "blocked"; model_actions.append("Create at least one fluid region for this flow project.")
    if not selections:
        model_status = "attention" if model_status == "ready" else model_status
        model_actions.append("Create named surface selections for inlets, outlets, walls and interfaces.")
    if not inlet_boundaries:
        model_status = "attention" if model_status == "ready" else model_status
        model_actions.append("Assign an inlet boundary to a named surface selection.")
    if not outlet_boundaries:
        model_status = "attention" if model_status == "ready" else model_status
        model_actions.append("Assign an outlet boundary to a named surface selection.")
    if invalid_boundary_refs:
        model_status = "blocked"
        model_actions.append("Repair missing named-selection references: " + ", ".join(invalid_boundary_refs))
    unassigned_geometry = [g.name for g in model.geometry if g.id not in {gid for r in model.regions for gid in r.geometry_ids}]
    model_detail = (
        f"{len(model.geometry)} geometry entities; {len(model.regions)} physical regions; "
        f"{len(selections)} named selections; {len(boundaries)} boundaries; "
        f"{len(unassigned_geometry)} unassigned solids"
    )
    if unassigned_geometry:
        model_actions.append("Classify unassigned solids and resolve fluid/solid/porous volume ownership before meshing.")
        if model_status == "ready":
            model_status = "attention"
    add_stage("model", "Model", model_status, model_detail, model_actions)

    physics_count = len((physics_doc or {}).get("instances", []))
    physics_status = "ready" if physics_doc and physics_count else "not_started"
    physics_detail = f"{physics_count} configured physics instances" if physics_doc else "Physics configuration has not been initialised."
    physics_actions = [] if physics_status == "ready" else ["Run `pex physics init PROJECT`, then review formulations and region assignments."]
    if isinstance(physics_validation, dict) and physics_validation.get("error"):
        physics_status = "attention"
        physics_detail += "; validation could not be completed"
        physics_actions.append(str(physics_validation["error"]))
    elif isinstance(physics_validation, dict):
        findings = physics_validation.get("findings", [])
        errors = sum(1 for x in findings if x.get("severity") == "error")
        warnings = sum(1 for x in findings if x.get("severity") == "warning")
        physics_detail += f"; {errors} errors, {warnings} warnings"
        if errors:
            physics_status = "blocked"
            physics_actions.append("Resolve physics configuration errors before solver mapping.")
    if model.physics.energy_equation and not thermal_boundaries:
        physics_actions.append("Define thermal boundary conditions or document adiabatic assumptions.")
        if physics_status == "ready":
            physics_status = "attention"
    add_stage("physics", "Physics", physics_status, physics_detail, physics_actions)

    mesh_file = root / "mesh/model.msh"
    mesh_exists = mesh_file.is_file()
    mesh_status = "ready" if mesh_exists and mesh_report and mesh_report.get("consistency_check_passed") is True else "not_started"
    mesh_detail = (
        f"Mesh present ({mesh_file.stat().st_size} bytes); inspection report present"
        if mesh_status == "ready" else
        "Mesh profile present; no successfully inspected mesh yet" if mesh_profile else
        "Mesh profile has not been initialised; no mesh generated"
    )
    mesh_actions = []
    if not mesh_profile:
        mesh_actions.append("Run `pex mesh profile-init PROJECT` or use the preparation wizard to save a profile.")
    if not mesh_exists:
        mesh_actions.append("Resolve geometry/region topology, then build and inspect the mesh.")
    elif mesh_status != "ready":
        mesh_status = "attention"
        mesh_actions.append("Run `pex mesh inspect PROJECT MESH_FILE` and review the complete inspection report.")
    layer_count = (mesh_profile or {}).get("requested_boundary_layers", 0)
    if layer_count and (mesh_profile or {}).get("boundary_layer_status") == "intent_only_not_generated":
        mesh_actions.append("Requested wall layers are intent only; select and verify a 3D prism-layer-capable mesher before relying on y+ resolution.")
        if mesh_status == "ready":
            mesh_status = "attention"
    add_stage("mesh", "Mesh", mesh_status, mesh_detail, mesh_actions)

    mapping_missing = True
    if solver_readiness:
        missing = solver_readiness.get("missing_canonical_mappings")
        if isinstance(missing, list):
            mapping_missing = bool(missing)
        elif solver_readiness.get("solver_input_generated") is True:
            mapping_missing = False
    solver_status = "blocked" if mapping_missing else "ready"
    solver_detail = (
        f"Selected adapter: {(solver_doc or {}).get('adapter_id', model.solver.adapter)}; "
        "canonical mapping not validated; no solver input generated"
        if mapping_missing else "Solver mapping report indicates generated input readiness; review generated case."
    )
    solver_actions = ["Complete and verify the canonical model-to-solver mapping. Run `pex solver check PROJECT` after each material change."] if mapping_missing else []
    if mesh_status != "ready":
        solver_actions.insert(0, "A verified mesh is required before solver handoff.")
    add_stage("solve", "Solve", solver_status, solver_detail, solver_actions)

    verification_file = root / "verification/verification-report.json"
    verify_status = "ready" if verification_file.is_file() else "not_started"
    add_stage("verify", "Verify", verify_status,
              "Verification report present" if verify_status == "ready" else "No project verification report found.",
              [] if verify_status == "ready" else ["After solving, assess mesh quality, convergence, mass/energy conservation and benchmark or measurement evidence."])

    result_files = []
    for folder in (root / "results", root / "postProcessing"):
        if folder.is_dir():
            result_files.extend(x for x in folder.rglob("*") if x.is_file())
    explore_status = "ready" if result_files else "not_started"
    add_stage("explore", "Explore", explore_status,
              f"{len(result_files)} result files registered" if result_files else "No solution result files found.",
              [] if result_files else ["After a validated run, register result fields and open them in the results workbench or supported visualisation tool."])

    deliverable_files = []
    for folder in (root / "deliverables", root / "reports"):
        if folder.is_dir():
            deliverable_files.extend(
                x for x in folder.iterdir()
                if x.is_file() and x.suffix.lower() in {".pdf", ".docx", ".html", ".md"}
                and x.name not in {"preparation-readiness.json", "geometry-parse-report.json"}
            )
    deliver_status = "ready" if deliverable_files else "not_started"
    add_stage("deliver", "Deliver", deliver_status,
              f"{len(deliverable_files)} report/evidence documents present" if deliverable_files else "No engineering deliverable documents found.",
              [] if deliverable_files else ["Generate an engineering report after verification and results review."])

    all_findings = [
        {"severity": issue.severity, "code": issue.code, "message": issue.message, "action": issue.action}
        for issue in model_issues
    ] + geometry_findings
    if not inlet_boundaries:
        all_findings.append({"severity": "warning", "code": "FLOW_INLET_MISSING", "message": "No inlet boundary is registered.", "action": "Use `pex prepare wizard PROJECT` to assign a named inlet surface."})
    if not outlet_boundaries:
        all_findings.append({"severity": "warning", "code": "FLOW_OUTLET_MISSING", "message": "No outlet boundary is registered.", "action": "Use `pex prepare wizard PROJECT` to assign a named outlet surface."})

    profile_name = str((physics_doc or {}).get("profile", "basic")).lower()
    workflow_by_key = {stage.key: stage for stage in WORKFLOW_STAGES}
    for stage_record in stages:
        definition = workflow_by_key.get(stage_record["key"])
        if definition:
            stage_record["description"] = definition.description
            stage_record["purpose"] = definition.purpose
            stage_record["guidance"] = (
                definition.basic_guidance if profile_name == "basic"
                else "Focus: " + ", ".join(definition.advanced_topics)
                if profile_name == "advanced"
                else "Expert focus: " + ", ".join(definition.expert_topics)
            )
            stage_record["advanced_topics"] = list(definition.advanced_topics)
            stage_record["expert_topics"] = list(definition.expert_topics)

    return {
        "schema_version": 1,
        "project_root": str(root),
        "project_name": model.name,
        "model_id": model.model_id,
        "profile": profile_name,
        "generated_utc": datetime.now(timezone.utc).isoformat(),
        "stages": stages,
        "findings": all_findings,
        "counts": {
            "geometry": len(model.geometry), "equipment": len(model.equipment), "regions": len(model.regions),
            "named_selections": len(selections), "boundaries": len(boundaries),
            "physics_instances": physics_count, "cad_assets": len(cad_doc.get("assets", [])),
            "cad_operations": len(cad_doc.get("operations", [])), "mesh_profile": bool(mesh_profile),
            "mesh_present": mesh_exists, "result_files": len(result_files),
        },
        "geometry_script": str(geometry_script) if geometry_script else None,
        "geometry_parse": None,
        "solver_input_generated": False if mapping_missing else bool(solver_readiness and solver_readiness.get("solver_input_generated")),
        "next_actions": [action for stage in stages for action in stage["actions"]][:12],
        "important_limitations": [
            "A successful Gmsh parse is syntax/preflight evidence, not proof of valid CAD topology.",
            "Bounding-box overlap screening is not a Boolean or solid-intersection proof.",
            "A mesh consistency check is not solver-specific mesh-quality or grid-independence validation.",
            "Solver input generation remains disabled until a canonical adapter mapping has been verified.",
        ],
    }


def write_preparation_report(project_root: str | Path, report: dict[str, Any]) -> Path:
    root = Path(project_root).expanduser().resolve()
    path = root / REPORT_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".json.tmp")
    temp.write_text(json.dumps(report, indent=2, allow_nan=False), encoding="utf-8")
    temp.replace(path)
    return path


def run_geometry_parse(
    project_root: str | Path,
    script: str | Path | None = None,
    gmsh_executable: str | None = None,
    timeout_s: int = 120,
) -> dict[str, Any]:
    """Run Gmsh's read-only parser (`-parse_and_exit`) on a .geo script."""
    root = Path(project_root).expanduser().resolve()
    geo = find_geometry_script(root, script)
    if geo is None:
        raise FileNotFoundError("No .geo file found. Export geometry first, or pass --script PATH.")
    if not geo.is_file() or geo.suffix.lower() != ".geo":
        raise ValueError(f"Geometry script must be an existing .geo file: {geo}")
    executable = gmsh_executable or shutil.which("gmsh")
    if not executable:
        raise FileNotFoundError("Gmsh was not found on PATH. Install Gmsh or pass --gmsh /path/to/gmsh.")
    try:
        result = subprocess.run(
            [str(executable), str(geo), "-parse_and_exit"],
            cwd=root, capture_output=True, text=True, timeout=timeout_s, check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise TimeoutError(f"Gmsh geometry parse timed out after {timeout_s}s.") from exc
    except OSError as exc:
        raise RuntimeError(f"Could not start Gmsh: {exc}") from exc
    output = (result.stdout or "") + "\n" + (result.stderr or "")
    passed = result.returncode == 0 and "Done reading" in output
    report = {
        "script": str(geo), "gmsh_executable": str(executable), "return_code": result.returncode,
        "passed": passed, "command": [str(executable), str(geo), "-parse_and_exit"],
        "stdout_tail": (result.stdout or "")[-6000:], "stderr_tail": (result.stderr or "")[-6000:],
        "generated_utc": datetime.now(timezone.utc).isoformat(),
        "scope": "Gmsh parser and geometry-script preflight only; not a CAD topology, boolean, mesh or solver validation.",
    }
    root_report = root / "reports/geometry-parse-report.json"
    root_report.parent.mkdir(parents=True, exist_ok=True)
    temp = root_report.with_suffix(".json.tmp")
    temp.write_text(json.dumps(report, indent=2), encoding="utf-8")
    temp.replace(root_report)
    return report


def resolve_region(model, reference: str):
    matches = [r for r in model.regions if r.id == reference or r.name.casefold() == reference.casefold()]
    if len(matches) != 1:
        raise ValueError(f"Physical region {reference!r} was not found uniquely.")
    if _enum(matches[0].role) != "fluid":
        raise ValueError(f"Region {matches[0].name!r} is not a fluid region; choose a fluid region for fluid inlet/outlet conditions.")
    return matches[0]


def resolve_surface_selection(model, reference: str):
    matches = [
        s for s in getattr(model, "named_selections", [])
        if (s.id == reference or s.name.casefold() == reference.casefold()) and s.entity_dimension == "surface"
    ]
    if len(matches) != 1:
        raise ValueError(f"Surface named selection {reference!r} was not found uniquely.")
    return matches[0]


def _upsert_guided_boundary(model, boundary: BoundaryCondition) -> str:
    matches = [i for i, current in enumerate(model.boundaries) if current.name == boundary.name]
    if len(matches) > 1:
        raise ValueError(f"Multiple boundaries use generated name {boundary.name!r}; resolve duplicates manually.")
    if matches:
        index = matches[0]
        old = model.boundaries[index]
        boundary.id = old.id
        model.boundaries[index] = boundary
        return "updated"
    model.boundaries.append(boundary)
    return "created"


def apply_guided_boundary_setup(
    project_root: str | Path,
    *,
    fluid_region: str,
    inlet_selection: str,
    outlet_selection: str,
    inlet_speed_m_s: float = 0.5,
    direction: str = "+Y",
    outlet_pressure_pa: float = 0.0,
    wall_selections: Iterable[str] = (),
    thermal_wall_selection: str | None = None,
    wall_temperature_K: float = 293.15,
) -> dict[str, Any]:
    """Create/update explicit boundary records linked to persistent named selections."""
    if inlet_speed_m_s <= 0:
        raise ValueError("Inlet speed must be greater than zero.")
    direction_vectors = {
        "+X": (1.0, 0.0, 0.0), "-X": (-1.0, 0.0, 0.0),
        "+Y": (0.0, 1.0, 0.0), "-Y": (0.0, -1.0, 0.0),
        "+Z": (0.0, 0.0, 1.0), "-Z": (0.0, 0.0, -1.0),
    }
    direction = direction.upper().replace(" ", "")
    if direction not in direction_vectors:
        raise ValueError("Direction must be one of +X, -X, +Y, -Y, +Z or -Z.")
    if wall_temperature_K <= 0:
        raise ValueError("Wall temperature must be greater than zero kelvin.")

    root = Path(project_root).expanduser().resolve()
    store = ModelStore(root)
    model = store.load()
    region = resolve_region(model, fluid_region)
    inlet = resolve_surface_selection(model, inlet_selection)
    outlet = resolve_surface_selection(model, outlet_selection)
    if inlet.id == outlet.id:
        raise ValueError("Inlet and outlet must use different named surface selections.")

    for label, selection in (("inlet", inlet), ("outlet", outlet)):
        if not set(selection.geometry_ids).intersection(region.geometry_ids):
            raise ValueError(
                f"The {label} selection {selection.name!r} does not share geometry with fluid region {region.name!r}. "
                "Check region/geometry assignments before linking this boundary."
            )

    ux, uy, uz = direction_vectors[direction]
    generated: list[str] = []
    inlet_boundary = BoundaryCondition(
        name="PEx Guided — Supply inlet",
        region_id=region.id,
        named_selection_ids=[inlet.id],
        kind=BoundaryKind.INLET,
        physics=BoundaryPhysics.FLUID,
        condition="fixedVelocity",
        quantity="velocity",
        vector_value=Vector3D(x=ux * inlet_speed_m_s, y=uy * inlet_speed_m_s, z=uz * inlet_speed_m_s),
        units="m/s",
        profile="uniform",
        notes="Generated by PEx guided preparation. Review the physical direction and solver mapping.",
    )
    generated.append(_upsert_guided_boundary(model, inlet_boundary))

    outlet_boundary = BoundaryCondition(
        name="PEx Guided — Exhaust outlet",
        region_id=region.id,
        named_selection_ids=[outlet.id],
        kind=BoundaryKind.OUTLET,
        physics=BoundaryPhysics.FLUID,
        condition="fixedStaticPressure",
        quantity="pressure",
        value=float(outlet_pressure_pa),
        units="Pa",
        profile="uniform",
        notes="Gauge/reference pressure convention must be reviewed for the chosen solver and case.",
    )
    generated.append(_upsert_guided_boundary(model, outlet_boundary))

    wall_ids = list(dict.fromkeys(wall_selections))
    if inlet.id in wall_ids or outlet.id in wall_ids:
        raise ValueError("The inlet or outlet selection cannot also be assigned as a no-slip wall in this wizard.")
    for reference in wall_ids:
        selection = resolve_surface_selection(model, reference)
        if not set(selection.geometry_ids).intersection(region.geometry_ids):
            raise ValueError(f"Wall selection {selection.name!r} is not associated with the selected fluid region geometry.")
        generated.append(_upsert_guided_boundary(model, BoundaryCondition(
            name=f"PEx Guided — Wall — {selection.name}",
            region_id=region.id,
            named_selection_ids=[selection.id],
            kind=BoundaryKind.WALL,
            physics=BoundaryPhysics.FLUID,
            condition="noSlip",
            quantity="velocity",
            value=0.0,
            units="m/s",
            notes="No-slip wall assumption created by PEx guided preparation; review wall motion/roughness as applicable.",
        )))

    if thermal_wall_selection:
        thermal_selection = resolve_surface_selection(model, thermal_wall_selection)
        if not set(thermal_selection.geometry_ids).intersection(region.geometry_ids):
            raise ValueError(f"Thermal wall selection {thermal_selection.name!r} is not associated with the selected region geometry.")
        generated.append(_upsert_guided_boundary(model, BoundaryCondition(
            name=f"PEx Guided — Wall temperature — {thermal_selection.name}",
            region_id=region.id,
            named_selection_ids=[thermal_selection.id],
            kind=BoundaryKind.WALL,
            physics=BoundaryPhysics.THERMAL,
            condition="fixedTemperature",
            quantity="temperature",
            value=float(wall_temperature_K),
            units="K",
            notes="User-specified uniform wall temperature created by PEx guided preparation; confirm physical applicability.",
        )))

    store.save(model)
    return {
        "project_root": str(root),
        "region": {"name": region.name, "id": region.id},
        "inlet": {"name": inlet.name, "id": inlet.id, "speed_m_s": inlet_speed_m_s, "direction": direction},
        "outlet": {"name": outlet.name, "id": outlet.id, "pressure_pa": outlet_pressure_pa},
        "wall_selections": wall_ids,
        "thermal_wall_selection": thermal_wall_selection,
        "boundary_actions": generated,
        "boundary_count": len(model.boundaries),
        "engineering_model": str(store.path),
    }


def set_guidance_profile(project_root: str | Path, profile: str) -> Path | None:
    """Persist Basic/Advanced/Expert profile into an existing physics sidecar."""
    profile = profile.lower()
    if profile not in {"basic", "advanced", "expert"}:
        raise ValueError("Profile must be basic, advanced or expert.")
    path = Path(project_root).expanduser().resolve() / "physics/physics-config.json"
    if not path.is_file():
        return None
    from pex.physics.service import load_config, save_config
    config = load_config(Path(project_root))
    config.profile = profile
    return save_config(Path(project_root), config)


def update_mesh_profile(
    project_root: str | Path,
    *,
    global_size_m: float,
    minimum_size_m: float,
    layers: int,
    first_layer_height_m: float | None = None,
    layer_growth_rate: float | None = None,
    target_y_plus: float | None = None,
) -> Path:
    """Update user-approved mesh settings without generating a mesh."""
    from pex.model.mesh_pipeline import load_mesh_profile, save_mesh_profile
    root = Path(project_root).expanduser().resolve()
    model = ModelStore(root).load()
    if global_size_m <= 0 or minimum_size_m <= 0 or minimum_size_m > global_size_m:
        raise ValueError("Mesh sizes must be positive and minimum size must not exceed global size.")
    if not 0 <= layers <= 100:
        raise ValueError("Boundary layer count must be between 0 and 100.")
    profile = load_mesh_profile(root, model)
    profile.global_size_m = global_size_m
    profile.minimum_size_m = minimum_size_m
    profile.requested_boundary_layers = layers
    profile.boundary_layer_status = "intent_only_not_generated" if layers else "not_requested"
    if first_layer_height_m is not None:
        if first_layer_height_m <= 0:
            raise ValueError("First layer height must be greater than zero.")
        profile.first_layer_height_m = first_layer_height_m
    if layer_growth_rate is not None:
        if not 1.0 <= layer_growth_rate <= 5.0:
            raise ValueError("Layer growth rate must be between 1.0 and 5.0.")
        profile.layer_growth_rate = layer_growth_rate
    if target_y_plus is not None:
        profile.target_y_plus = target_y_plus if target_y_plus > 0 else None
    return save_mesh_profile(root, profile)
