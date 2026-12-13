"""Parametric 3D geometry utilities and Gmsh OpenCASCADE handoff.

The viewport mesh is a lightweight tessellation for inspection only. The .geo
export creates analytic OpenCASCADE solids and physical groups; it is not itself
a verified solver mesh. Gmsh remains an optional external dependency.
"""
from __future__ import annotations

import math
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

from .schema import BoxGeometry, CylinderGeometry, EngineeringModel, GeometryObject


@dataclass(frozen=True)
class Facet3D:
    geometry_id: str
    subentity: str
    vertices: tuple[tuple[float, float, float], ...]
    normal: tuple[float, float, float]


def _rotate(point: tuple[float, float, float], center: tuple[float, float, float], angles_deg) -> tuple[float, float, float]:
    x, y, z = (point[i] - center[i] for i in range(3))
    ax, ay, az = (math.radians(float(v)) for v in angles_deg)
    # Intrinsic XYZ rotations, applied X then Y then Z.
    cy, sy = math.cos(ax), math.sin(ax)
    y, z = y * cy - z * sy, y * sy + z * cy
    cx, sx = math.cos(ay), math.sin(ay)
    x, z = x * cx + z * sx, -x * sx + z * cx
    cz, sz = math.cos(az), math.sin(az)
    x, y = x * cz - y * sz, x * sz + y * cz
    return (x + center[0], y + center[1], z + center[2])


def _normal(vertices: tuple[tuple[float, float, float], ...]) -> tuple[float, float, float]:
    a, b, c = vertices[:3]
    u = (b[0] - a[0], b[1] - a[1], b[2] - a[2])
    v = (c[0] - a[0], c[1] - a[1], c[2] - a[2])
    n = (u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0])
    length = math.sqrt(sum(x * x for x in n)) or 1.0
    return tuple(x / length for x in n)


def box_facets(obj: BoxGeometry) -> list[Facet3D]:
    x, y, z = obj.position.x_m, obj.position.y_m, obj.position.z_m
    l, w, h = obj.length_m, obj.width_m, obj.height_m
    c = (x + l / 2, y + w / 2, z + h / 2)
    raw = {
        "x_min": [(x, y, z), (x, y, z + h), (x, y + w, z + h), (x, y + w, z)],
        "x_max": [(x + l, y, z), (x + l, y + w, z), (x + l, y + w, z + h), (x + l, y, z + h)],
        "y_min": [(x, y, z), (x + l, y, z), (x + l, y, z + h), (x, y, z + h)],
        "y_max": [(x, y + w, z), (x, y + w, z + h), (x + l, y + w, z + h), (x + l, y + w, z)],
        "z_min": [(x, y, z), (x, y + w, z), (x + l, y + w, z), (x + l, y, z)],
        "z_max": [(x, y, z + h), (x + l, y, z + h), (x + l, y + w, z + h), (x, y + w, z + h)],
    }
    result = []
    for label, vertices in raw.items():
        transformed = tuple(_rotate(p, c, (obj.rotation_deg.x_deg, obj.rotation_deg.y_deg, obj.rotation_deg.z_deg)) for p in vertices)
        result.append(Facet3D(obj.id, label, transformed, _normal(transformed)))
    return result


def cylinder_facets(obj: CylinderGeometry, segments: int = 32) -> list[Facet3D]:
    # Local cylinder axis is Z; the requested axis is mapped into world coordinates.
    p = (obj.position.x_m, obj.position.y_m, obj.position.z_m)
    h, r = obj.height_m, obj.radius_m
    centerline_mid = {
        "x": (p[0] + h / 2, p[1], p[2]),
        "y": (p[0], p[1] + h / 2, p[2]),
        "z": (p[0], p[1], p[2] + h / 2),
    }[obj.axis]

    def to_world(lx: float, ly: float, lz: float):
        if obj.axis == "z":
            v = (lx, ly, lz)
        elif obj.axis == "x":
            v = (lz, lx, ly)
        else:  # cyclic, right-handed mapping: local Z -> world Y
            v = (lx, lz, -ly)
        raw = (centerline_mid[0] + v[0], centerline_mid[1] + v[1], centerline_mid[2] + v[2])
        return _rotate(raw, centerline_mid, (obj.rotation_deg.x_deg, obj.rotation_deg.y_deg, obj.rotation_deg.z_deg))

    bottom = []
    top = []
    for i in range(segments):
        angle = 2 * math.pi * i / segments
        bottom.append(to_world(r * math.cos(angle), r * math.sin(angle), -h / 2))
        top.append(to_world(r * math.cos(angle), r * math.sin(angle), h / 2))
    facets: list[Facet3D] = []
    for i in range(segments):
        j = (i + 1) % segments
        vertices = (bottom[i], bottom[j], top[j], top[i])
        facets.append(Facet3D(obj.id, "lateral", vertices, _normal(vertices)))
    cap_min = tuple(reversed(bottom))
    cap_max = tuple(top)
    facets.append(Facet3D(obj.id, "cap_min", cap_min, _normal(cap_min)))
    facets.append(Facet3D(obj.id, "cap_max", cap_max, _normal(cap_max)))
    return facets


def geometry_facets(obj: GeometryObject, cylinder_segments: int = 32) -> list[Facet3D]:
    if isinstance(obj, BoxGeometry):
        return box_facets(obj)
    if isinstance(obj, CylinderGeometry):
        return cylinder_facets(obj, cylinder_segments)
    raise TypeError(f"Unsupported parametric geometry type: {type(obj).__name__}")


def model_bounds(model: EngineeringModel) -> tuple[tuple[float, float, float], tuple[float, float, float]]:
    points = [p for obj in model.geometry for facet in geometry_facets(obj, 16) for p in facet.vertices]
    if not points:
        return (0.0, 0.0, 0.0), (1.0, 1.0, 1.0)
    return (
        tuple(min(p[i] for p in points) for i in range(3)),
        tuple(max(p[i] for p in points) for i in range(3)),
    )


def semantic_subentities(obj: GeometryObject) -> tuple[str, ...]:
    if isinstance(obj, BoxGeometry):
        return ("x_min", "x_max", "y_min", "y_max", "z_min", "z_max")
    if isinstance(obj, CylinderGeometry):
        return ("lateral", "cap_min", "cap_max")
    return ()


def _quote_geo(value: str) -> str:
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ") + '"'


def _fmt(value: float) -> str:
    return f"{float(value):.12g}"


def _rotation_commands(tag: int, obj: GeometryObject) -> list[str]:
    angles = (obj.rotation_deg.x_deg, obj.rotation_deg.y_deg, obj.rotation_deg.z_deg)
    if not any(abs(a) > 1e-12 for a in angles):
        return []
    if isinstance(obj, BoxGeometry):
        center = (obj.position.x_m + obj.length_m / 2, obj.position.y_m + obj.width_m / 2, obj.position.z_m + obj.height_m / 2)
    else:
        center = {
            "x": (obj.position.x_m + obj.height_m / 2, obj.position.y_m, obj.position.z_m),
            "y": (obj.position.x_m, obj.position.y_m + obj.height_m / 2, obj.position.z_m),
            "z": (obj.position.x_m, obj.position.y_m, obj.position.z_m + obj.height_m / 2),
        }[obj.axis]
    axes = ((1, 0, 0), (0, 1, 0), (0, 0, 1))
    result = []
    for angle, axis in zip(angles, axes):
        if abs(angle) <= 1e-12:
            continue
        result.append(
            "Rotate {" + "{" + ",".join(map(str, axis)) + "}, {" + ",".join(_fmt(x) for x in center) + "}, " + _fmt(math.radians(angle)) + "} { Volume{" + str(tag) + "}; }"
        )
    return result


def export_gmsh_geo(model: EngineeringModel, output: Path) -> Path:
    """Export analytic OpenCASCADE primitives and named physical groups to .geo."""
    output = Path(output).expanduser().resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    lines = [
        "// PEx parametric geometry export",
        "// OpenCASCADE solids from the solver-neutral engineering model.",
        "// Review geometry, Boolean interfaces and physical groups before meshing.",
        "// Solids remain separate; this export does not Boolean-fragment intersecting bodies.",
        'SetFactory("OpenCASCADE");',
        "Geometry.OCCBoundsUseStl = 1;",
        f"Mesh.MeshSizeMin = {_fmt(model.mesh.minimum_size_m)};",
        f"Mesh.MeshSizeMax = {_fmt(model.mesh.global_size_m)};",
        "Mesh.MshFileVersion = 4.1;",
        "",
    ]
    tags: dict[str, int] = {}
    for tag, obj in enumerate(model.geometry, start=1):
        tags[obj.id] = tag
        if isinstance(obj, BoxGeometry):
            p = obj.position
            lines.append(
                f"Box({tag}) = {{{_fmt(p.x_m)}, {_fmt(p.y_m)}, {_fmt(p.z_m)}, "
                f"{_fmt(obj.length_m)}, {_fmt(obj.width_m)}, {_fmt(obj.height_m)}}}; // {obj.name}"
            )
        elif isinstance(obj, CylinderGeometry):
            p = obj.position
            axis = {"x": (obj.height_m, 0, 0), "y": (0, obj.height_m, 0), "z": (0, 0, obj.height_m)}[obj.axis]
            lines.append(
                f"Cylinder({tag}) = {{{_fmt(p.x_m)}, {_fmt(p.y_m)}, {_fmt(p.z_m)}, "
                f"{_fmt(axis[0])}, {_fmt(axis[1])}, {_fmt(axis[2])}, {_fmt(obj.radius_m)}}}; // {obj.name}"
            )
        lines.extend(_rotation_commands(tag, obj))
        lines.append("")

    # Keep every exterior/interface face in the mesh file. Solver-specific
    # adapters can later split this catch-all group using the named groups below.
    lines.append('Physical Surface("PEx / all model surfaces", 1000) = {Surface{:}};')
    lines.append("")
    next_group = 1001
    grouped: set[str] = set()
    for region in model.regions:
        region_tags = [tags[g] for g in region.geometry_ids if g in tags]
        if region_tags:
            lines.append(f"Physical Volume({_quote_geo(region.name)}, {next_group}) = {{{', '.join(map(str, region_tags))}}};")
            grouped.update(g for g in region.geometry_ids if g in tags)
            next_group += 1
    for obj in model.geometry:
        if obj.id not in grouped:
            lines.append(f"Physical Volume({_quote_geo('Unassigned / ' + obj.name)}, {next_group}) = {{{tags[obj.id]}}};")
            next_group += 1

    lines.append("")
    # Named surface groups use geometric bounding-box queries. Axis-aligned box
    # faces and unrotated cylinder end caps are supported. Curved lateral cylinder groups
    # are retained in the model but deliberately not exported as false groups.
    by_id = {obj.id: obj for obj in model.geometry}
    selection_notes: list[str] = []
    for selection in model.named_selections:
        if selection.entity_dimension != "surface":
            continue
        selected_surfaces: list[str] = []
        for geometry_id in selection.geometry_ids:
            obj = by_id.get(geometry_id)
            if obj is None:
                continue
            if isinstance(obj, CylinderGeometry) and "lateral" in selection.subentities:
                selection_notes.append(f"// NOTE: {selection.name}: curved cylinder lateral selection needs a topology-aware mapping; not emitted.")
                continue
            if isinstance(obj, CylinderGeometry) and any(abs(a) > 1e-12 for a in (obj.rotation_deg.x_deg, obj.rotation_deg.y_deg, obj.rotation_deg.z_deg)):
                selection_notes.append(f"// NOTE: {selection.name}: rotated cylinder face selection requires a topology-aware mapping; not emitted.")
                continue
            if isinstance(obj, BoxGeometry) and any(abs(a) > 1e-12 for a in (obj.rotation_deg.x_deg, obj.rotation_deg.y_deg, obj.rotation_deg.z_deg)):
                selection_notes.append(f"// NOTE: {selection.name}: rotated box face selection requires topology-aware mapping; not emitted.")
                continue
            facets = geometry_facets(obj, 32)
            requested = set(selection.subentities)
            for subentity in requested:
                points = [p for facet in facets if facet.subentity == subentity for p in facet.vertices]
                if not points:
                    continue
                lo = [min(p[i] for p in points) for i in range(3)]
                hi = [max(p[i] for p in points) for i in range(3)]
                span = max(hi[i] - lo[i] for i in range(3))
                eps = max(span * 1e-7, 1e-8)
                bb = [lo[0]-eps, lo[1]-eps, lo[2]-eps, hi[0]+eps, hi[1]+eps, hi[2]+eps]
                var = f"_pex_s{next_group}_{len(selected_surfaces)}"
                lines.append(f"{var}() = Surface In BoundingBox {{{', '.join(_fmt(x) for x in bb)}}};")
                selected_surfaces.append(f"{var}()")
        if selected_surfaces:
            lines.append(f"Physical Surface({_quote_geo(selection.name)}, {next_group}) = {{{', '.join(selected_surfaces)}}};")
            next_group += 1
    lines.extend(selection_notes)
    lines.extend(["", "// Generate a 3D mesh with: gmsh -3 <this-file> -format msh4 -o model.msh", "// PEx has not certified mesh quality or solver compatibility.", ""])
    output.write_text("\n".join(lines), encoding="utf-8")
    return output


@dataclass(frozen=True)
class GmshRunResult:
    executable: str
    geometry_file: Path
    mesh_file: Path
    return_code: int
    stdout: str
    stderr: str


def run_gmsh_3d(model: EngineeringModel, project_root: Path, output: Path | None = None, executable: str | None = None, timeout_s: int = 1800) -> GmshRunResult:
    """Generate a 3D MSH4 mesh using an installed Gmsh CLI executable."""
    gmsh = executable or shutil.which("gmsh")
    if not gmsh:
        raise RuntimeError("Gmsh executable was not found on PATH. Install Gmsh or set its executable path.")
    root = Path(project_root).expanduser().resolve()
    geometry_file = export_gmsh_geo(model, root / "geometry" / "model.geo")
    mesh_file = Path(output).expanduser().resolve() if output else root / "mesh" / "model.msh"
    mesh_file.parent.mkdir(parents=True, exist_ok=True)
    command = [gmsh, "-3", str(geometry_file), "-format", "msh4", "-o", str(mesh_file)]
    completed = subprocess.run(command, cwd=root, capture_output=True, text=True, timeout=timeout_s, check=False)
    result = GmshRunResult(gmsh, geometry_file, mesh_file, completed.returncode, completed.stdout, completed.stderr)
    if completed.returncode != 0:
        raise RuntimeError(
            f"Gmsh failed with exit code {completed.returncode}.\n"
            f"Command: {' '.join(command)}\nSTDOUT:\n{completed.stdout[-5000:]}\nSTDERR:\n{completed.stderr[-5000:]}"
        )
    if not mesh_file.is_file() or mesh_file.stat().st_size == 0:
        raise RuntimeError("Gmsh returned success but no non-empty mesh file was created.")
    return result
