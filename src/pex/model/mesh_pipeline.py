"""Gmsh mesh preparation, local sizing fields and consistency inspection.

The 3D Gmsh backend generates unstructured volume meshes and performs Gmsh
consistency checks. It does not claim solver-specific skewness/non-orthogonality
acceptance or true 3D prism boundary-layer generation.
"""
from __future__ import annotations


import json
import math
import re
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .cad import CADError, find_gmsh, get_cad_asset
from .geometry import export_gmsh_geo, geometry_facets
from .schema import BoxGeometry, CylinderGeometry, EngineeringModel


class MeshPipelineError(RuntimeError):
    pass


class RefinementBox(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(default_factory=lambda: str(uuid4()))
    name: str = Field(min_length=1, max_length=120)
    xmin_m: float
    ymin_m: float
    zmin_m: float
    xmax_m: float
    ymax_m: float
    zmax_m: float
    target_size_m: float = Field(gt=0)
    transition_thickness_m: float = Field(default=0.1, gt=0)
    reason: str = ""

    @model_validator(mode="after")
    def bounds_valid(self):
        if not (self.xmin_m < self.xmax_m and self.ymin_m < self.ymax_m and self.zmin_m < self.zmax_m):
            raise ValueError("Refinement box min bounds must be smaller than max bounds.")
        return self


class MeshProfile(BaseModel):
    model_config = ConfigDict(extra="forbid")
    schema_version: int = 1
    dimension: int = Field(default=3, ge=2, le=3)
    global_size_m: float = Field(default=0.25, gt=0)
    minimum_size_m: float = Field(default=0.025, gt=0)
    curvature_elements_per_circle: int = Field(default=24, ge=4, le=200)
    algorithm_2d: int = Field(default=6, ge=1, le=11)
    algorithm_3d: int = Field(default=1, ge=1, le=10)
    optimize: bool = True
    optimize_netgen: bool = False
    refinements: list[RefinementBox] = Field(default_factory=list)
    requested_boundary_layers: int = Field(default=0, ge=0, le=100)
    first_layer_height_m: float | None = Field(default=None, gt=0)
    layer_growth_rate: float = Field(default=1.2, ge=1.0, le=5.0)
    target_y_plus: float | None = Field(default=None, gt=0)
    boundary_layer_status: str = "intent_only_not_generated"
    quality_targets: dict[str, float] = Field(default_factory=dict)

    @model_validator(mode="after")
    def validate_sizes(self):
        if self.minimum_size_m > self.global_size_m:
            raise ValueError("minimum_size_m cannot exceed global_size_m")
        for box in self.refinements:
            if box.target_size_m < self.minimum_size_m:
                raise ValueError(f"Refinement {box.name!r} target size is below the global minimum size.")
        return self


PROFILE_PATH = Path("mesh/mesh-profile.json")


def profile_path(project_root: Path) -> Path:
    return Path(project_root).expanduser().resolve() / PROFILE_PATH


def load_mesh_profile(project_root: Path, model: EngineeringModel | None = None) -> MeshProfile:
    path = profile_path(project_root)
    if path.exists():
        try:
            return MeshProfile.model_validate_json(path.read_text(encoding="utf-8"))
        except Exception as exc:
            raise MeshPipelineError(f"Invalid mesh profile {path}: {exc}") from exc
    if model is not None:
        return MeshProfile(
            global_size_m=model.mesh.global_size_m,
            minimum_size_m=model.mesh.minimum_size_m,
            requested_boundary_layers=model.mesh.boundary_layers,
            first_layer_height_m=model.mesh.first_layer_height_m,
            target_y_plus=model.mesh.target_y_plus,
            quality_targets=dict(model.mesh.quality_targets),
        )
    return MeshProfile()


def save_mesh_profile(project_root: Path, profile: MeshProfile) -> Path:
    path = profile_path(project_root)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".json.tmp")
    temp.write_text(profile.model_dump_json(indent=2), encoding="utf-8")
    temp.replace(path)
    return path


def _bounds_for_geometry(obj) -> tuple[tuple[float, float, float], tuple[float, float, float]]:
    points = [p for facet in geometry_facets(obj, 24) for p in facet.vertices]
    return (
        tuple(min(p[i] for p in points) for i in range(3)),
        tuple(max(p[i] for p in points) for i in range(3)),
    )


def _model_local_refinements(model: EngineeringModel, profile: MeshProfile) -> list[RefinementBox]:
    items = list(profile.refinements)
    geometry_by_id = {obj.id: obj for obj in model.geometry}
    for control in model.mesh.local_controls:
        targets = []
        if control.target_geometry_id and control.target_geometry_id in geometry_by_id:
            targets = [geometry_by_id[control.target_geometry_id]]
        elif control.target_region_id:
            region = next((x for x in model.regions if x.id == control.target_region_id), None)
            if region:
                targets = [geometry_by_id[x] for x in region.geometry_ids if x in geometry_by_id]
        if not targets:
            continue
        bounds = [_bounds_for_geometry(obj) for obj in targets]
        lo = tuple(min(b[0][i] for b in bounds) for i in range(3))
        hi = tuple(max(b[1][i] for b in bounds) for i in range(3))
        pad = max(float(control.target_size_m) * 2.0, 1e-4)
        items.append(RefinementBox(
            name=control.name,
            xmin_m=lo[0]-pad, ymin_m=lo[1]-pad, zmin_m=lo[2]-pad,
            xmax_m=hi[0]+pad, ymax_m=hi[1]+pad, zmax_m=hi[2]+pad,
            target_size_m=control.target_size_m,
            transition_thickness_m=max(pad, control.target_size_m),
            reason=control.reason,
        ))
    return items


def build_mesh_geo(
    project_root: Path,
    model: EngineeringModel,
    profile: MeshProfile,
    *,
    source: str = "parametric",
    cad_asset: str | None = None,
    output_geo: Path | None = None,
) -> Path:
    """Create a deterministic Gmsh .geo script from PEx model/profile data."""
    root = Path(project_root).expanduser().resolve()
    out = Path(output_geo).expanduser().resolve() if output_geo else root / "mesh" / "mesh-build.geo"
    out.parent.mkdir(parents=True, exist_ok=True)

    if source == "parametric":
        base = root / "mesh" / "_pex_parametric_geometry.geo"
        export_gmsh_geo(model, base)
        lines = base.read_text(encoding="utf-8").splitlines()
    elif source == "cad":
        if not cad_asset:
            raise MeshPipelineError("--cad-asset is required when source='cad'.")
        try:
            item = get_cad_asset(root, cad_asset)
        except CADError as exc:
            raise MeshPipelineError(str(exc)) from exc
        brep = root / item["brep_project_path"]
        if not brep.is_file():
            raise MeshPipelineError(f"Imported CAD BREP not found: {brep}")
        lines = [
            "// PEx imported CAD meshing recipe.",
            'SetFactory("OpenCASCADE");',
            "Geometry.OCCMakeSolids = 1;",
            f'Merge "{brep.as_posix()}";',
            "HealShapes;",
            "Coherence;",
            "",
        ]
    else:
        raise MeshPipelineError("Mesh source must be 'parametric' or 'cad'.")

    fields: list[str] = []
    fields.append(f"Mesh.MeshSizeMin = {profile.minimum_size_m:.12g};")
    fields.append(f"Mesh.MeshSizeMax = {profile.global_size_m:.12g};")
    fields.append(f"Mesh.MeshSizeFromCurvature = {profile.curvature_elements_per_circle};")
    fields.append("Mesh.MeshSizeFromPoints = 0;")
    fields.append("Mesh.MeshSizeExtendFromBoundary = 0;")
    fields.append(f"Mesh.Algorithm = {profile.algorithm_2d};")
    fields.append(f"Mesh.Algorithm3D = {profile.algorithm_3d};")
    fields.append(f"Mesh.Optimize = {1 if profile.optimize else 0};")
    fields.append(f"Mesh.OptimizeNetgen = {1 if profile.optimize_netgen else 0};")
    fields.append("Mesh.MshFileVersion = 4.1;")
    fields.append("Mesh.Binary = 0;")

    refinements = _model_local_refinements(model, profile)
    field_ids: list[int] = []
    next_id = 1
    for box in refinements:
        idx = next_id
        next_id += 1
        field_ids.append(idx)
        fields.extend([
            f"Field[{idx}] = Box;",
            f"Field[{idx}].VIn = {box.target_size_m:.12g};",
            f"Field[{idx}].VOut = {profile.global_size_m:.12g};",
            f"Field[{idx}].XMin = {box.xmin_m:.12g};",
            f"Field[{idx}].XMax = {box.xmax_m:.12g};",
            f"Field[{idx}].YMin = {box.ymin_m:.12g};",
            f"Field[{idx}].YMax = {box.ymax_m:.12g};",
            f"Field[{idx}].ZMin = {box.zmin_m:.12g};",
            f"Field[{idx}].ZMax = {box.zmax_m:.12g};",
            f"Field[{idx}].Thickness = {box.transition_thickness_m:.12g};",
        ])
    if field_ids:
        fields.extend([
            f"Field[{next_id}] = Min;",
            f"Field[{next_id}].FieldsList = {{{', '.join(map(str, field_ids))}}};",
            f"Background Field = {next_id};",
        ])

    # Gmsh's BoundaryLayer size field is documented for 2D meshes. PEx does
    # not turn a 3D requested layer count into a false prism-layer claim.
    layer_notice = (
        "// PEx NOTE: boundary-layer intent is recorded but not generated by this 3D Gmsh tetrahedral workflow.\n"
        if profile.dimension == 3 and profile.requested_boundary_layers > 0
        else ""
    )
    final_lines = [
        *lines,
        "",
        "// PEx Phase 5 meshing controls",
        layer_notice.rstrip(),
        *fields,
        "",
        "// Inspect mesh consistency with: gmsh -check <mesh-file>",
        "// Solver-specific quality metrics and boundary-layer acceptance remain separate gates.",
        "",
    ]
    out.write_text("\n".join(x for x in final_lines if x is not None), encoding="utf-8")
    return out


def _parse_msh_counts(path: Path) -> dict[str, int | str | None]:
    """Read counts from ASCII Gmsh MSH2/MSH4 headers, streaming by line."""
    result: dict[str, int | str | None] = {
        "format_version": None,
        "file_type": None,
        "node_count": None,
        "element_count": None,
        "count_status": "unavailable",
    }

    if not path.is_file() or path.stat().st_size == 0:
        return result

    version = None
    binary_flag = None

    with path.open("r", encoding="ascii", errors="replace") as handle:
        for raw_line in handle:
            section = raw_line.strip()

            if section == "$MeshFormat":
                tokens = next(handle, "").split()
                if len(tokens) < 3:
                    result["count_status"] = "missing_or_invalid_mesh_format"
                    return result

                try:
                    version = tokens[0]
                    binary_flag = int(tokens[1])
                except ValueError:
                    result["count_status"] = "invalid_mesh_format_header"
                    return result

                result["format_version"] = version
                result["file_type"] = "binary" if binary_flag else "ASCII"

                if binary_flag:
                    result["count_status"] = "binary_count_parsing_not_supported"
                    return result

                if version.startswith("4."):
                    count_index = 1
                elif version.startswith("2."):
                    count_index = 0
                else:
                    result["count_status"] = "unsupported_msh_version"
                    return result

            elif section in ("$Nodes", "$Elements"):
                if version is None or binary_flag != 0:
                    continue

                tokens = next(handle, "").split()
                key = "node_count" if section == "$Nodes" else "element_count"

                try:
                    result[key] = int(tokens[count_index])
                except (IndexError, ValueError):
                    result[key] = None

                if (
                    result["node_count"] is not None
                    and result["element_count"] is not None
                ):
                    result["count_status"] = "parsed"
                    return result

    if version is None:
        result["count_status"] = "missing_or_invalid_mesh_format"
    elif result["count_status"] == "unavailable":
        result["count_status"] = "incomplete_or_invalid_section_headers"
    elif (
        result["node_count"] is None
        or result["element_count"] is None
    ):
        result["count_status"] = "incomplete_or_invalid_section_headers"

    return result


def run_mesh_check(mesh_file: Path, *, gmsh_executable: str | None = None, timeout_s: int = 600) -> dict[str, Any]:
    mesh = Path(mesh_file).expanduser().resolve()
    if not mesh.is_file() or mesh.stat().st_size == 0:
        raise MeshPipelineError(f"Mesh file is missing or empty: {mesh}")
    gmsh = find_gmsh(gmsh_executable)
    command = [gmsh, "-check", str(mesh)]
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=timeout_s, check=False)
    except subprocess.TimeoutExpired as exc:
        raise MeshPipelineError(f"Gmsh mesh check timed out after {timeout_s}s.") from exc
    except OSError as exc:
        raise MeshPipelineError(f"Could not run Gmsh mesh check: {exc}") from exc
    counts = _parse_msh_counts(mesh)
    combined = (result.stdout or "") + "\n" + (result.stderr or "")
    return {
        "mesh_file": str(mesh),
        "size_bytes": mesh.stat().st_size,
        **counts,
        "gmsh_executable": gmsh,
        "check_command": command,
        "check_return_code": result.returncode,
        "consistency_check_passed": result.returncode == 0,
        "check_log_tail": combined[-10000:],
        "solver_specific_quality": {
            "status": "not_evaluated",
            "metrics": ["OpenFOAM non-orthogonality", "OpenFOAM skewness", "minimum scaled Jacobian", "aspect ratio distribution"],
            "note": "Gmsh -check is a mesh consistency check; it is not a substitute for solver-specific mesh-quality acceptance.",
        },
    }


def build_mesh(
    project_root: Path,
    model: EngineeringModel,
    profile: MeshProfile,
    *,
    source: str = "parametric",
    cad_asset: str | None = None,
    output: Path | None = None,
    gmsh_executable: str | None = None,
    timeout_s: int = 1800,
) -> dict[str, Any]:
    root = Path(project_root).expanduser().resolve()
    gmsh = find_gmsh(gmsh_executable)
    geo = build_mesh_geo(root, model, profile, source=source, cad_asset=cad_asset)
    mesh = Path(output).expanduser().resolve() if output else root / "mesh" / "model.msh"
    mesh.parent.mkdir(parents=True, exist_ok=True)
    command = [gmsh, "-3", str(geo), "-format", "msh4", "-o", str(mesh)]
    try:
        result = subprocess.run(command, cwd=root, capture_output=True, text=True, timeout=timeout_s, check=False)
    except subprocess.TimeoutExpired as exc:
        raise MeshPipelineError(f"Gmsh mesh generation timed out after {timeout_s}s.") from exc
    except OSError as exc:
        raise MeshPipelineError(f"Could not execute Gmsh: {exc}") from exc
    if result.returncode != 0:
        raise MeshPipelineError(
            f"Gmsh mesh generation failed with exit code {result.returncode}.\n"
            f"STDOUT:\n{result.stdout[-5000:]}\nSTDERR:\n{result.stderr[-5000:]}"
        )
    report = run_mesh_check(mesh, gmsh_executable=gmsh, timeout_s=min(timeout_s, 600))
    report.update({
        "generated_utc": datetime.now(timezone.utc).isoformat(),
        "source": source,
        "cad_asset": cad_asset,
        "geometry_script": str(geo),
        "generation_command": command,
        "generation_log_tail": ((result.stdout or "") + "\n" + (result.stderr or ""))[-10000:],
        "global_size_m": profile.global_size_m,
        "minimum_size_m": profile.minimum_size_m,
        "refinement_regions": [x.model_dump() for x in _model_local_refinements(model, profile)],
        "requested_boundary_layers": profile.requested_boundary_layers,
        "boundary_layer_status": (
            "not_generated_gmsh_3d_boundary_layer_field_is_2d_only"
            if profile.dimension == 3 and profile.requested_boundary_layers > 0
            else "not_requested"
        ),
        "quality_targets": profile.quality_targets,
        "solver_handoff_ready": False,
        "solver_handoff_reason": "Physical patch/region mapping and solver-specific quality verification have not been completed.",
    })
    report_path = root / "mesh" / "mesh-report.json"
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(report, indent=2, allow_nan=False), encoding="utf-8")
    if not report["consistency_check_passed"]:
        raise MeshPipelineError(f"Gmsh created a mesh but its consistency check failed. See {report_path}")
    return report
