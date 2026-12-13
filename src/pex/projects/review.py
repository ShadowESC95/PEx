"""Project-neutral, stage-gated engineering design review.

The review engine validates PEx project records without modifying source
assets or launching a solver. Discipline- and adapter-specific checks are
provided through the ``pex.review_providers`` entry-point group so the core
workflow remains independent of any single example project.
"""
from __future__ import annotations

import hashlib
import importlib.metadata
import json
import os
import shutil
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from pydantic import ValidationError

from pex.workflow.flow import WORKFLOW_STAGES

REVIEW_PROVIDER_GROUP = "pex.review_providers"
STATUS_ORDER = {"blocked": 0, "warning": 1, "pass": 2, "not_run": 3}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _finding(code: str, title: str, status: str, message: str, action: str = "", evidence: Any = None) -> dict[str, Any]:
    return {
        "code": code,
        "title": title,
        "status": status,
        "message": message,
        "action": action,
        "evidence": evidence,
    }


def _stage_status(checks: list[dict[str, Any]]) -> str:
    statuses = {str(item.get("status", "not_run")) for item in checks}
    if "blocked" in statuses:
        return "blocked"
    if "warning" in statuses:
        return "warning"
    if "pass" in statuses:
        return "pass"
    return "not_run"


def _atomic_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_name: str | None = None
    try:
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, prefix=f".{path.name}.", suffix=".tmp", delete=False) as handle:
            temp_name = handle.name
            json.dump(payload, handle, indent=2, ensure_ascii=False, allow_nan=False)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_name, path)
    except OSError:
        if temp_name:
            Path(temp_name).unlink(missing_ok=True)
        raise


def _asset_path(value: str, root: Path) -> Path:
    candidate = Path(value).expanduser()
    return candidate.resolve() if candidate.is_absolute() else (root / candidate).resolve()


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _load_provider_entry_points() -> list[tuple[str, Callable[..., Any]]]:
    """Load optional domain validators without coupling the PEx core to them."""
    try:
        points = importlib.metadata.entry_points()
        selected = points.select(group=REVIEW_PROVIDER_GROUP) if hasattr(points, "select") else points.get(REVIEW_PROVIDER_GROUP, [])
    except Exception:
        return []
    loaded: list[tuple[str, Callable[..., Any]]] = []
    for point in selected:
        try:
            provider = point.load()
            if callable(provider):
                loaded.append((point.name, provider))
        except Exception as exc:  # provider failures are surfaced in the report below
            provider_label = point.name
            def failed_provider(*_args: Any, _error: Exception = exc, _label: str = provider_label, **_kwargs: Any) -> Any:
                raise RuntimeError(f"Could not load review provider {_label}: {_error}") from _error
            loaded.append((point.name, failed_provider))
    return loaded


def _map_workspace_stage(stage: str) -> str:
    key = stage.strip().lower()
    if "brief" in key or "project" in key or "data" in key:
        return "define"
    if "geometry" in key or "region" in key or "boundar" in key or "equipment" in key:
        return "model"
    if "physics" in key or "material" in key:
        return "physics"
    if "mesh" in key:
        return "mesh"
    if "solver" in key or "execution" in key or "resource" in key:
        return "solve"
    if "verification" in key or "verify" in key:
        return "verify"
    if "result" in key or "explore" in key:
        return "explore"
    if "report" in key or "deliver" in key:
        return "deliver"
    return "define"


def review_project(
    project_root: str | Path,
    *,
    run_dir: str | Path | None = None,
    reserve_gib: float = 4.0,
    hash_assets: bool = False,
    write_report: bool = True,
    report_dir: str | Path | None = None,
    include_extensions: bool = True,
) -> dict[str, Any]:
    """Run the shared eight-stage design review for a PEx engineering project.

    ``hash_assets`` is opt-in because a registered mesh or solver case may be
    many GiB. Normal reviews inspect metadata and asset presence only.
    """
    root = Path(project_root).expanduser().resolve()
    selected_run = Path(run_dir).expanduser().resolve() if run_dir is not None else None
    if not root.is_dir():
        raise ValueError(f"Project directory does not exist: {root}")
    if reserve_gib < 0:
        raise ValueError("reserve_gib must be non-negative")

    checks_by_stage: dict[str, list[dict[str, Any]]] = {stage.key: [] for stage in WORKFLOW_STAGES}
    workspace = None
    workspace_doc: dict[str, Any] | None = None
    engineering_model: dict[str, Any] | None = None
    project_manifest = None
    project_format: list[str] = []
    asset_records: list[dict[str, Any]] = []
    solver_mapping_ready = False
    solver_executable_ready = False

    # Identify and parse all available project records. PEx can progressively
    # enrich a workspace, so an absent optional record is a warning rather
    # than a false declaration that the project is invalid.
    workspace_file = next((root / name for name in ("pex-workspace.json", "pie-workspace.json") if (root / name).is_file()), None)
    if workspace_file:
        project_format.append(workspace_file.name)
        try:
            from pex.gui.workspace import ProjectWorkspace
            workspace = ProjectWorkspace.open(root)
            workspace_doc = workspace.document
            checks_by_stage["define"].append(_finding(
                "workspace-manifest", "PEx workspace manifest", "pass",
                f"Loaded {workspace_file.name} (schema {workspace_doc.get('schema_version')}).",
                evidence={"path": str(workspace_file), "schema_version": workspace_doc.get("schema_version")},
            ))
        except Exception as exc:
            checks_by_stage["define"].append(_finding(
                "workspace-manifest", "PEx workspace manifest", "blocked", str(exc),
                "Repair or migrate the PEx workspace manifest before continuing.",
            ))

    model_file = root / "engineering-model.json"
    if model_file.is_file():
        project_format.append(model_file.name)
        try:
            raw_model = json.loads(model_file.read_text(encoding="utf-8"))
            if not isinstance(raw_model, dict):
                raise ValueError("Engineering model must be a JSON object.")
            from pex.model.schema import EngineeringModel
            model = EngineeringModel.model_validate(raw_model)
            engineering_model = model.model_dump(mode="json")
            checks_by_stage["model"].append(_finding(
                "canonical-model", "Canonical engineering model", "pass",
                "engineering-model.json passed Pydantic schema and cross-record validation.",
                evidence={
                    "path": str(model_file),
                    "geometry_count": len(model.geometry),
                    "equipment_count": len(model.equipment),
                    "region_count": len(model.regions),
                    "boundary_count": len(model.boundaries),
                },
            ))
            _validate_model_references(model, checks_by_stage)
            if not model.geometry:
                checks_by_stage["model"].append(_finding("geometry-empty", "Geometry definition", "warning", "No geometry objects are defined in the canonical model.", "Import CAD or define the engineering geometry."))
            if not model.regions:
                checks_by_stage["model"].append(_finding("regions-empty", "Physical regions", "warning", "No physical regions are defined.", "Partition the model into the required fluid, solid, porous or other physical domains."))
            if not model.boundaries:
                checks_by_stage["model"].append(_finding("boundaries-empty", "Boundary conditions", "warning", "No boundary conditions are defined.", "Define model boundaries and their physical conditions before solver handoff."))
        except (OSError, json.JSONDecodeError, ValueError, ValidationError) as exc:
            checks_by_stage["model"].append(_finding(
                "canonical-model", "Canonical engineering model", "blocked", str(exc),
                "Correct engineering-model.json using the reported validation path and rerun the review.",
            ))

    elif workspace_file:
        checks_by_stage["model"].append(_finding(
            "canonical-model-missing", "Canonical engineering model", "warning",
            "The workspace manifest is present, but engineering-model.json has not yet been created.",
            "Use Engineering Model Studio to create or synchronise the canonical geometry, region, material, physics and solver records.",
        ))

    project_yaml = root / "project.yaml"
    if project_yaml.is_file():
        project_format.append("project.yaml")
        try:
            from pex.core.project_registry import load_project, inspect_assets
            project_manifest, project_dir = load_project(project_yaml)
            asset_records = inspect_assets(project_manifest, project_dir, hash_assets=hash_assets)
            checks_by_stage["define"].append(_finding(
                "project-yaml", "Solver-neutral project manifest", "pass",
                f"project.yaml is valid; {len(project_manifest.assets)} assets and {len(project_manifest.studies)} studies are registered.",
                evidence={"name": project_manifest.name, "assets": len(project_manifest.assets), "studies": len(project_manifest.studies)},
            ))
        except Exception as exc:
            checks_by_stage["define"].append(_finding(
                "project-yaml", "Solver-neutral project manifest", "blocked", str(exc),
                "Correct project.yaml and rerun the project review.",
            ))

    if not project_format:
        checks_by_stage["define"].append(_finding(
            "project-format", "Recognised PEx project records", "blocked",
            "No pex-workspace.json, engineering-model.json or project.yaml was found.",
            "Open or import an engineering project, or create a new PEx workspace.",
        ))

    if workspace is not None:
        if workspace_doc:
            p = workspace_doc.get("project", {})
            project_name = str(p.get("name", "")).strip()
            checks_by_stage["define"].append(_finding(
                "project-identity", "Project identity", "pass" if project_name else "blocked",
                f"Project name: {project_name}" if project_name else "Project name is empty.",
                "Enter a project name before issuing an engineering deliverable." if not project_name else "",
            ))
            brief = workspace_doc.get("brief", {})
            brief_present = bool(str(brief.get("problem_statement", "")).strip())
            objectives_present = bool(str(brief.get("objectives", "")).strip())
            checks_by_stage["define"].append(_finding(
                "engineering-brief", "Engineering brief", "pass" if brief_present and objectives_present else "warning",
                "Problem statement and objectives are documented." if brief_present and objectives_present else "Problem statement and/or measurable objectives are incomplete.",
                "Define the engineering question, objectives and acceptance criteria." if not (brief_present and objectives_present) else "",
            ))
            # Once a canonical engineering model exists, it is the authority for
            # geometry, physics, mesh and solver configuration. The workspace
            # record remains useful for project identity, brief, data links,
            # verification intent and deliverable registration, but its blank
            # template fields must not create false blockers or duplicate checks.
            if engineering_model is None:
                geometry = workspace_doc.get("geometry", {})
                dims = [geometry.get(key) for key in ("length_m", "width_m", "height_m")]
                valid_dims = all(isinstance(value, (int, float)) and value > 0 for value in dims)
                checks_by_stage["model"].append(_finding(
                    "workspace-geometry", "Geometry definition", "pass" if valid_dims else "blocked",
                    "Workspace geometry dimensions are positive." if valid_dims else "Workspace geometry dimensions are missing or non-positive.",
                    "Correct the geometry dimensions or attach the imported CAD / solver geometry." if not valid_dims else "",
                    evidence={"length_m": dims[0] if len(dims) > 0 else None, "width_m": dims[1] if len(dims) > 1 else None, "height_m": dims[2] if len(dims) > 2 else None},
                ))
                physics = workspace_doc.get("physics", {})
                selected_models = physics.get("models", [])
                checks_by_stage["physics"].append(_finding(
                    "workspace-physics", "Physics configuration", "pass" if selected_models else "blocked",
                    f"{len(selected_models)} physics model(s) selected." if selected_models else "No physics models are selected.",
                    "Select physics models required to answer the engineering question." if not selected_models else "",
                    evidence={"models": selected_models},
                ))
                mesh = workspace_doc.get("mesh", {})
                global_size, min_size = mesh.get("global_size_m"), mesh.get("minimum_size_m")
                mesh_valid = isinstance(global_size, (int, float)) and global_size > 0 and isinstance(min_size, (int, float)) and 0 < min_size <= global_size
                checks_by_stage["mesh"].append(_finding(
                    "workspace-mesh", "Mesh controls", "pass" if mesh_valid else "blocked",
                    "Mesh engine and ordered characteristic sizes are configured." if mesh_valid else "Mesh engine or characteristic sizes are incomplete.",
                    "Set a mesh engine and 0 < minimum element size ≤ global element size." if not mesh_valid else "",
                    evidence={"engine": mesh.get("engine"), "global_size_m": global_size, "minimum_size_m": min_size},
                ))
                solver = workspace_doc.get("solver", {})
                solver_valid = bool(str(solver.get("engine", "")).strip() and str(solver.get("solver", "")).strip()) and isinstance(solver.get("end_time_s"), (int, float)) and solver.get("end_time_s", 0) > 0
                checks_by_stage["solve"].append(_finding(
                    "workspace-solver", "Solver configuration", "pass" if solver_valid else "blocked",
                    "Solver engine, formulation and positive end time are configured." if solver_valid else "Solver engine, formulation or time controls are incomplete.",
                    "Select a supported solver/formulation and define valid run controls." if not solver_valid else "",
                ))
            required_checks = workspace_doc.get("verification", {}).get("required_checks", [])
            checks_by_stage["verify"].append(_finding(
                "workspace-verification", "Verification plan", "pass" if required_checks else "warning",
                f"{len(required_checks)} verification check(s) are configured." if required_checks else "No verification checklist has been configured.",
                "Select mesh, convergence, conservation and validation checks appropriate to this analysis." if not required_checks else "",
            ))
            result_files = workspace_doc.get("results", {}).get("files", [])
            if not result_files:
                checks_by_stage["explore"].append(_finding("workspace-results", "Result catalogue", "not_run", "No results are attached yet; this is expected before the first simulation.", "After execution, register the result fields, monitors and engineering metrics."))
            for result_item in result_files:
                result_path = str(result_item.get("path", "")).strip() if isinstance(result_item, dict) else ""
                if result_path:
                    resolved_result = _asset_path(result_path, root)
                    checks_by_stage["explore"].append(_finding("workspace-result-file", "Registered result file", "pass" if resolved_result.exists() else "warning", f"Result file {'exists' if resolved_result.exists() else 'is missing'}: {resolved_result}", "Relink or remove the missing result attachment." if not resolved_result.exists() else ""))
            writable = os.access(root, os.W_OK)
            checks_by_stage["deliver"].append(_finding("report-output", "Report output location", "pass" if writable else "blocked", "Project directory is writable for report output." if writable else "Project directory is not writable.", "Choose a writable project/report location." if not writable else ""))
        for item in workspace.validate():
            stage_key = _map_workspace_stage(item.stage)
            # A canonical model supersedes provisional/blank workspace fields
            # for these stages. Keep brief, source-register, verification and
            # result findings from the workspace, but avoid contradictory
            # blockers from an older parallel record.
            if engineering_model is not None and stage_key in {"model", "physics", "mesh", "solve"}:
                continue
            status = "blocked" if item.severity == "error" else "warning" if item.severity == "warning" else "not_run"
            checks_by_stage[stage_key].append(_finding(
                f"workspace-{item.code.lower()}", item.code.replace("_", " ").title(), status,
                item.message, item.action,
                evidence={"workspace_stage": item.stage},
            ))
        if workspace_doc:
            geometry = workspace_doc.get("geometry", {})
            source_path = str(geometry.get("source_path", "")).strip()
            if source_path:
                source = _asset_path(source_path, root)
                checks_by_stage["model"].append(_finding(
                    "geometry-source", "Geometry / source reference", "pass" if source.exists() else "warning",
                    f"Source reference {'exists' if source.exists() else 'is missing'}: {source}.",
                    "Relink the source file or folder." if not source.exists() else "",
                    evidence={"path": str(source)},
                ))
            for dataset in workspace_doc.get("brief", {}).get("data_sources", []):
                path_value = str(dataset.get("path", "")).strip() if isinstance(dataset, dict) else ""
                if path_value:
                    source = _asset_path(path_value, root)
                    checks_by_stage["define"].append(_finding(
                        "registered-data-source", "Registered input data", "pass" if source.exists() else "warning",
                        f"Input data {'exists' if source.exists() else 'is missing'}: {source}.",
                        "Relink the input or update the project data register." if not source.exists() else "",
                        evidence={"path": str(source)},
                    ))

    # Project-manifest assets are checked individually. Large binary/directory
    # hashes are only calculated when explicitly requested by the operator.
    for asset in asset_records:
        stage_key = "mesh" if asset.get("kind") == "mesh" else "model" if asset.get("kind") in {"geometry", "ifc"} else "explore" if asset.get("kind") == "result" else "define"
        exists = bool(asset.get("exists"))
        status = "pass" if exists else "blocked" if asset.get("kind") in {"geometry", "mesh", "solver_case", "ifc"} else "warning"
        message = f"{asset.get('kind')} asset {'exists' if exists else 'is missing'}: {asset.get('path')}"
        checks_by_stage[stage_key].append(_finding(
            f"asset-{asset.get('id')}", f"Asset: {asset.get('id')}", status, message,
            "Relink or restore the asset before dependent stages can proceed." if not exists else "",
            evidence=asset,
        ))

    # Generic model-specific completeness and solver adapter screening.
    if engineering_model:
        physics = engineering_model.get("physics", {})
        models = physics.get("models", [])
        checks_by_stage["physics"].append(_finding(
            "physics-model-selection", "Governing physics selection", "pass" if models else "blocked",
            f"{len(models)} governing physics model(s) selected." if models else "No governing physics models are selected.",
            "Select the governing equations needed to answer the engineering question." if not models else "",
            evidence={"models": models},
        ))
        mesh = engineering_model.get("mesh", {})
        mesh_ok = bool(mesh.get("engine")) and isinstance(mesh.get("global_size_m"), (int, float)) and mesh.get("global_size_m", 0) > 0 and isinstance(mesh.get("minimum_size_m"), (int, float)) and 0 < mesh.get("minimum_size_m", 0) <= mesh.get("global_size_m", 0)
        checks_by_stage["mesh"].append(_finding(
            "mesh-configuration", "Mesh configuration", "pass" if mesh_ok else "blocked",
            "Mesh engine and positive, ordered global/minimum element sizes are configured." if mesh_ok else "Mesh engine or characteristic sizes are incomplete or inconsistent.",
            "Choose a mesh engine and ensure 0 < minimum size ≤ global size." if not mesh_ok else "",
            evidence={"engine": mesh.get("engine"), "global_size_m": mesh.get("global_size_m"), "minimum_size_m": mesh.get("minimum_size_m")},
        ))
        solver = engineering_model.get("solver", {})
        adapter_id = str(solver.get("adapter", "")).strip().lower()
        adapter_aliases = {"openfoam": "openfoam-foundation14", "elmer": "elmer-fem", "code_saturne": "code-saturne", "code-saturne": "code-saturne"}
        resolved_adapter = adapter_aliases.get(adapter_id, adapter_id)
        try:
            from pex.solver.registry import compatibility_summary, get_adapter, probe_adapter
            profile = get_adapter(resolved_adapter)
            probe = probe_adapter(resolved_adapter)
            selected_physics = [str(x) for x in models]
            compatibility = compatibility_summary(resolved_adapter, selected_physics)
            primary_command = profile.executable_candidates[0] if profile.executable_candidates else None
            primary_probe = next(
                (item for item in probe.get("executables", []) if item.get("command") == primary_command),
                None,
            )
            executable_ok = bool(primary_probe and primary_probe.get("available"))
            solver_executable_ready = executable_ok
            solver_mapping_ready = bool(compatibility.get("solver_input_generation_ready"))
            checks_by_stage["solve"].append(_finding(
                "solver-adapter", "Solver adapter and executable", "pass" if executable_ok else "warning",
                f"{profile.display_name}: primary executable {primary_command or 'not declared'} {'is available' if executable_ok else 'is not available'}.",
                "Configure the primary solver executable and its runtime environment." if not executable_ok else "",
                evidence={"adapter_id": resolved_adapter, "primary_executable": primary_probe, "probe": probe},
            ))
            if not compatibility.get("solver_input_generation_ready"):
                checks_by_stage["solve"].append(_finding(
                    "solver-mapping", "Canonical model-to-solver mapping", "warning",
                    "The solver may natively support selected physics, but PEx has not verified complete canonical-model mappings for this adapter. Solver input generation is not implied by executable availability.",
                    "Use a validated native-case workflow or complete and test the adapter mapping before enabling automated solver handoff.",
                    evidence=compatibility,
                ))
        except KeyError as exc:
            checks_by_stage["solve"].append(_finding(
                "solver-adapter", "Solver adapter registry", "blocked", str(exc),
                "Select a registered PEx adapter or add a capability-verified adapter profile.",
            ))
        except Exception as exc:
            checks_by_stage["solve"].append(_finding(
                "solver-adapter", "Solver adapter probe", "warning", f"Adapter probe could not be completed: {exc}",
                "Inspect the adapter profile and runtime environment.",
            ))
        verification = engineering_model.get("verification", {})
        checks_by_stage["verify"].append(_finding(
            "verification-plan", "Verification plan", "pass" if verification else "warning",
            "Verification tolerances and requirements are configured." if verification else "No verification requirements are configured.",
            "Define residual, conservation, sensitivity and validation criteria." if not verification else "",
            evidence=verification,
        ))

    # Resource gate is intentionally conservative and project-neutral. It is a
    # minimum free-space reserve, not a prediction of solver scratch/output.
    usage = shutil.disk_usage(root)
    reserve_bytes = int(reserve_gib * 1024**3)
    resource_status = "pass" if usage.free >= reserve_bytes else "blocked"
    checks_by_stage["solve"].append(_finding(
        "disk-reserve", "Available storage reserve", resource_status,
        f"{usage.free / 1024**3:.2f} GiB free; configured reserve is {reserve_gib:.2f} GiB.",
        "Free or allocate additional storage before preparing meshes or runs." if resource_status == "blocked" else "",
        evidence={"free_bytes": usage.free, "total_bytes": usage.total, "reserve_bytes": reserve_bytes},
    ))

    if selected_run is not None:
        run_manifest = selected_run / "run.json"
        if not selected_run.is_dir():
            checks_by_stage["solve"].append(_finding("run-directory", "Selected run directory", "blocked", f"Run directory does not exist: {selected_run}"))
        elif run_manifest.is_file():
            try:
                run_info = json.loads(run_manifest.read_text(encoding="utf-8"))
                state = str(run_info.get("state", "unknown"))
                run_status = "pass" if state in {"prepared", "running", "completed"} else "warning" if state.startswith("completed_") else "blocked" if state in {"failed", "cancelled", "blocked", "blocked_mesh", "blocked_solver_preflight"} else "not_run"
                checks_by_stage["solve"].append(_finding(
                    "managed-run-state", "Managed run state", run_status,
                    f"Run {run_info.get('run_id', selected_run.name)} is in state '{state}'.",
                    "Inspect the run manifest, status and solver log before restarting." if run_status == "blocked" else "",
                    evidence={"run_id": run_info.get("run_id"), "state": state, "path": str(selected_run)},
                ))
            except (OSError, json.JSONDecodeError) as exc:
                checks_by_stage["solve"].append(_finding("managed-run-state", "Managed run manifest", "blocked", str(exc)))
        else:
            checks_by_stage["solve"].append(_finding("managed-run-manifest", "Managed run manifest", "warning", "Selected directory does not contain a PEx run.json manifest.", "Use a PEx-managed run directory or add a run adapter that supplies equivalent provenance."))

    # Invoke optional discipline-specific providers (e.g. the Data Centre
    # ventilation reference) and merge their evidence into the same shared
    # stages. A provider cannot make a blocked base check disappear.
    provider_errors: list[dict[str, Any]] = []
    if include_extensions:
        for provider_name, provider in _load_provider_entry_points():
            try:
                extension = provider(project_root=root, run_dir=selected_run, reserve_gib=reserve_gib)
                if not extension:
                    continue
                for ext_stage in extension.get("stages", []):
                    target = str(ext_stage.get("target_stage") or ext_stage.get("id") or "define")
                    if target not in checks_by_stage:
                        target = "define"
                    for item in ext_stage.get("checks", []):
                        enriched = dict(item)
                        enriched["provider"] = provider_name
                        checks_by_stage[target].append(enriched)
            except Exception as exc:
                error = _finding(
                    f"provider-{provider_name}", f"Review extension: {provider_name}", "blocked",
                    f"Domain review provider failed: {exc}",
                    "Inspect the provider error and rerun the review after correcting it.",
                )
                checks_by_stage["define"].append(error)
                provider_errors.append(error)

    stages: list[dict[str, Any]] = []
    for definition in WORKFLOW_STAGES:
        checks = checks_by_stage[definition.key]
        if not checks:
            checks = [_finding(
                f"{definition.key}-not-reviewed", f"{definition.title} checks", "not_run",
                "No project-specific evidence has been registered for this stage yet.",
                definition.basic_guidance,
            )]
        stages.append({
            "id": definition.key,
            "title": definition.title,
            "status": _stage_status(checks),
            "checks": checks,
            "description": definition.description,
        })

    all_checks = [item for stage in stages for item in stage["checks"]]
    blocked = [item for item in all_checks if item.get("status") == "blocked"]
    warnings = [item for item in all_checks if item.get("status") == "warning"]
    passed = [item for item in all_checks if item.get("status") == "pass"]
    not_run = [item for item in all_checks if item.get("status") == "not_run"]
    overall = "blocked" if blocked else "warning" if warnings else "pass"
    report: dict[str, Any] = {
        "schema_version": "1.0",
        "created_utc": _now(),
        "project_root": str(root),
        "project_formats": project_format,
        "run_dir": str(selected_run) if selected_run else None,
        "overall_status": overall,
        "ready_for_solver_handoff": (
            bool(engineering_model)
            and solver_mapping_ready
            and solver_executable_ready
            and not any(item.get("status") == "blocked" for stage in stages if stage["id"] in {"define", "model", "physics", "mesh", "solve"} for item in stage["checks"])
        ),
        "solver_handoff_status": (
            "ready" if solver_mapping_ready and solver_executable_ready
            else "blocked_or_unverified"
        ),
        "summary": {
            "stages": len(stages), "checks": len(all_checks),
            "passed": len(passed), "warnings": len(warnings),
            "blocked": len(blocked), "not_run": len(not_run),
        },
        "stages": stages,
        "blocking_findings": blocked,
        "warnings": warnings,
        "provider_errors": provider_errors,
        "asset_hashing": "enabled" if hash_assets else "metadata_only",
        "limitations": [
            "A passing project review validates declared structure and available evidence; it does not certify physical correctness.",
            "A solver executable being installed does not prove PEx can map this model. Solver handoff requires verified canonical-model mappings for the selected adapter.",
            "Even a mapping-ready adapter must pass a run-specific input audit before solver execution.",
            "Mesh quality, convergence, conservation and experimental validation require study-specific evidence and may remain not_run until the corresponding stage is executed.",
        ],
    }

    if write_report:
        if report_dir is None:
            output_dir = root / "reports" / "design-review"
        else:
            output_dir = Path(report_dir).expanduser().resolve()
            if output_dir == root or root in output_dir.parents:
                raise ValueError(
                    "An explicit report directory must be outside the project root; "
                    "use write_report=False to run without writing evidence."
                )
        json_path = output_dir / "latest.json"
        markdown_path = output_dir / "latest.md"
        report["report_path"] = str(json_path)
        report["markdown_path"] = str(markdown_path)
        _atomic_json(json_path, report)
        _write_markdown(markdown_path, report)
    elif report_dir is not None:
        raise ValueError("report_dir cannot be supplied when write_report=False.")
    return report


def _validate_model_references(model: Any, checks_by_stage: dict[str, list[dict[str, Any]]]) -> None:
    geometry_ids = {item.id for item in model.geometry}
    material_ids = {item.id for item in model.materials}
    region_ids = {item.id for item in model.regions}
    selection_ids = {item.id for item in model.named_selections}
    issues: list[str] = []
    for region in model.regions:
        for geometry_id in region.geometry_ids:
            if geometry_id not in geometry_ids:
                issues.append(f"Region '{region.name}' references unknown geometry '{geometry_id}'.")
        if region.material_id and region.material_id not in material_ids:
            issues.append(f"Region '{region.name}' references unknown material '{region.material_id}'.")
    for boundary in model.boundaries:
        if boundary.region_id not in region_ids:
            issues.append(f"Boundary '{boundary.name}' references unknown region '{boundary.region_id}'.")
        for selection_id in boundary.named_selection_ids:
            if selection_id not in selection_ids:
                issues.append(f"Boundary '{boundary.name}' references unknown named selection '{selection_id}'.")
        for geometry_id in boundary.geometry_ids:
            if geometry_id not in geometry_ids:
                issues.append(f"Boundary '{boundary.name}' references unknown geometry '{geometry_id}'.")
    checks_by_stage["model"].append(_finding(
        "model-references", "Model reference integrity", "blocked" if issues else "pass",
        " ".join(issues) if issues else "Region, material, geometry, named-selection and boundary references resolve.",
        "Repair dangling IDs in the engineering model." if issues else "",
    ))


def _write_markdown(path: Path, report: dict[str, Any]) -> None:
    summary = report["summary"]
    lines = [
        "# PEx Engineering Design Review", "",
        f"- Project: `{report['project_root']}`",
        f"- Overall status: **{report['overall_status'].upper()}**",
        f"- Generated: {report['created_utc']}",
        f"- Checks: {summary['passed']} passed · {summary['warnings']} warnings · {summary['blocked']} blocked · {summary['not_run']} not run",
        "", "## Stage summary", "", "| Stage | Status | Checks |", "|---|---|---:|",
    ]
    for stage in report["stages"]:
        lines.append(f"| {stage['title']} | {stage['status'].upper()} | {len(stage['checks'])} |")
    lines += ["", "## Findings", "", "| Stage | Status | Check | Finding | Recommended action |", "|---|---|---|---|---|"]
    for stage in report["stages"]:
        for item in stage["checks"]:
            message = str(item.get("message", "")).replace("|", "\\|").replace("\n", " ")
            action = str(item.get("action", "")).replace("|", "\\|").replace("\n", " ")
            lines.append(f"| {stage['title']} | {item.get('status', '').upper()} | {item.get('title', '')} | {message} | {action} |")
    lines += ["", "## Limitations", ""]
    lines.extend(f"- {item}" for item in report.get("limitations", []))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
