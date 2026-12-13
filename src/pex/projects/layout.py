"""Standard project folder layouts and non-destructive PEx tree audits.

The platform repository and each engineering project are deliberately distinct:
PEx source code lives at the installation/repository root; engineering project
artifacts live below ``projects/<project-name>/`` and are grouped by discipline.
"""
from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import tempfile
from typing import Any

LAYOUT_VERSION = 2
LAYOUT_MANIFEST = ".pex-layout.json"

COMMON_DIRECTORIES = (
    "design/geometry",
    "design/topology",
    "design/materials",
    "design/loads",
    "design/boundary-conditions",
    "shared/assets",
    "shared/input-data",
    "shared/measured-data",
    "shared/reference",
    "studies",
    "verification",
    "validation",
    "reports",
    "archive",
)

DOMAIN_DIRECTORIES: dict[str, tuple[str, ...]] = {
    "CAD": ("source", "native", "exchange", "drawings", "exports"),
    "BIM": ("source", "federated-models", "coordination", "issues", "exports"),
    "CFD": ("model", "mesh", "setup", "runs", "results", "visualisation", "reports"),
    "THERM": ("model", "mesh", "setup", "runs", "results", "visualisation", "reports"),
    "MECH": ("model", "mesh", "setup", "runs", "results", "visualisation", "reports"),
    "ELEC": ("model", "mesh", "setup", "runs", "results", "visualisation", "reports"),
    "EM": ("model", "mesh", "setup", "runs", "results", "visualisation", "reports"),
    "CHEM": ("model", "mesh", "setup", "runs", "results", "visualisation", "reports"),
    "PROCESS": ("model", "equipment", "networks", "setup", "runs", "results", "reports"),
    "ACOUSTICS": ("model", "mesh", "setup", "runs", "results", "visualisation", "reports"),
    "MULTIPHYSICS": ("model", "interfaces", "coupling", "runs", "results", "verification", "reports"),
}

TEMPLATES: dict[str, tuple[str, ...]] = {
    "general": ("CAD", "BIM", "CFD", "THERM", "MECH", "ELEC", "MULTIPHYSICS"),
    "cad": ("CAD", "BIM"),
    "cfd": ("CAD", "BIM", "CFD", "THERM"),
    "thermal": ("CAD", "BIM", "THERM"),
    "mechanical": ("CAD", "BIM", "MECH"),
    "electrical": ("CAD", "BIM", "ELEC"),
    "electromagnetics": ("CAD", "BIM", "ELEC", "EM"),
    "process": ("CAD", "BIM", "CFD", "THERM", "CHEM", "PROCESS"),
    "acoustics": ("CAD", "BIM", "ACOUSTICS"),
    "multiphysics": tuple(DOMAIN_DIRECTORIES),
}

TEMPLATE_LABELS = {
    "general": "General engineering (CAD, BIM, CFD, thermal, mechanical, electrical, multiphysics)",
    "cad": "CAD / geometry / BIM",
    "cfd": "CFD / fluids (with CAD, BIM and thermal support)",
    "thermal": "Thermal analysis (with CAD and BIM)",
    "mechanical": "Mechanical / structural (with CAD and BIM)",
    "electrical": "Electrical (with CAD and BIM)",
    "electromagnetics": "Electromagnetics (with electrical, CAD and BIM)",
    "process": "Process engineering",
    "acoustics": "Acoustics",
    "multiphysics": "Multiphysics (all discipline areas)",
}

PLATFORM_ROOT_CATEGORIES = {
    "platform": {"src", "tests", "docs", "schemas", "config", "plugins", "tools"},
    "managed_projects": {"projects"},
    "examples_and_templates": {"examples", "templates"},
    "preserved_archive": {"archive"},
    "legacy_discipline_stores": {"CFD", "CAD", "BIM", "THERM", "MECH", "ELEC", "EM", "CHEM", "PF", "diffusion", "experiment", "foam", "validation", "FDS"},
    "research_resources": {"research", "research_docs", "research_scripts"},
    "runtime_and_shared_outputs": {"runs", "reports", "logs", "workspaces", "external"},
    "local_environment_and_test_caches": {".venv", ".tox", ".pytest_cache", ".mypy_cache", ".ruff_cache"},
}


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def normalise_template(template: str) -> str:
    key = str(template).strip().lower().replace(" ", "-")
    aliases = {"mech": "mechanical", "therm": "thermal", "elec": "electrical", "multi": "multiphysics"}
    key = aliases.get(key, key)
    if key not in TEMPLATES:
        choices = ", ".join(TEMPLATES)
        raise ValueError(f"Unknown project template {template!r}. Choose one of: {choices}.")
    return key


def project_layout_paths(template: str = "general") -> list[str]:
    """Return the ordered relative directory paths for a project template."""
    key = normalise_template(template)
    paths = list(COMMON_DIRECTORIES)
    for domain in TEMPLATES[key]:
        paths.extend(f"{domain}/{name}" for name in DOMAIN_DIRECTORIES[domain])
    # Stable de-duplication, preserving the visible folder flow.
    return list(dict.fromkeys(paths))


def _atomic_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_name: str | None = None
    try:
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, prefix=f".{path.name}.", suffix=".tmp", delete=False) as handle:
            temp_name = handle.name
            json.dump(payload, handle, indent=2, ensure_ascii=False)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_name, path)
    except OSError:
        if temp_name:
            Path(temp_name).unlink(missing_ok=True)
        raise


def apply_project_layout(root: str | Path, template: str = "general") -> dict[str, Any]:
    """Create missing standard folders; never move, overwrite or delete project data."""
    project_root = Path(root).expanduser().resolve()
    if not project_root.is_dir():
        raise ValueError(f"Project directory does not exist: {project_root}")
    key = normalise_template(template)
    manifest_path = project_root / LAYOUT_MANIFEST
    current: dict[str, Any] = {}
    if manifest_path.is_file():
        try:
            loaded = json.loads(manifest_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                current = loaded
        except (OSError, json.JSONDecodeError) as exc:
            raise ValueError(f"Cannot read existing layout manifest {manifest_path}: {exc}") from exc

    raw_domains = current.get("domains", [])
    raw_templates = current.get("templates_applied", [])
    if not isinstance(raw_domains, list) or not all(isinstance(item, str) for item in raw_domains):
        raise ValueError(f"Invalid domain list in existing layout manifest: {manifest_path}")
    if not isinstance(raw_templates, list) or not all(isinstance(item, str) for item in raw_templates):
        raise ValueError(f"Invalid template list in existing layout manifest: {manifest_path}")
    previous_domains = set(raw_domains)
    requested_domains = set(TEMPLATES[key])
    domains = sorted(previous_domains | requested_domains)
    paths = list(COMMON_DIRECTORIES)
    for domain in domains:
        if domain not in DOMAIN_DIRECTORIES:
            raise ValueError(f"Unknown domain in existing layout manifest: {domain}")
        paths.extend(f"{domain}/{name}" for name in DOMAIN_DIRECTORIES[domain])

    created: list[str] = []
    existing: list[str] = []
    for relative in dict.fromkeys(paths):
        candidate = project_root / relative
        # A file at any ancestor would make this path impossible; detect it
        # before mkdir so users receive an actionable layout error.
        for ancestor in reversed(candidate.parents):
            if ancestor == project_root:
                continue
            if ancestor.exists() and not ancestor.is_dir():
                raise ValueError(f"Expected a directory but found a file: {ancestor}")
        if candidate.exists() and not candidate.is_dir():
            raise ValueError(f"Expected a directory but found a file: {candidate}")
        if candidate.is_dir():
            existing.append(relative)
        else:
            candidate.mkdir(parents=True, exist_ok=True)
            created.append(relative)

    manifest = {
        "layout_version": LAYOUT_VERSION,
        "template": key,
        "templates_applied": sorted(set(raw_templates) | {key}),
        "domains": domains,
        "created_utc": current.get("created_utc", _utc_now()),
        "updated_utc": _utc_now(),
        "policy": "Additive only: layout application creates missing directories and never moves or deletes project data.",
    }
    _atomic_json(manifest_path, manifest)
    guide = project_root / "PROJECT_LAYOUT.md"
    if not guide.exists():
        guide.write_text(project_layout_guide(project_root.name, domains), encoding="utf-8")
    return {"root": str(project_root), "template": key, "domains": domains, "created": created, "existing": existing, "manifest": str(manifest_path)}


def project_layout_guide(project_name: str, domains: list[str] | tuple[str, ...]) -> str:
    lines = [
        f"# {project_name} — PEx project layout",
        "",
        "This directory is one engineering project. Discipline-specific design data, solver setup, runs and results are kept below the matching discipline folder.",
        "",
        "## Shared project records",
        "",
        "- `pex-workspace.json` — PEx workspace metadata and brief.",
        "- `engineering-model.json` — canonical, solver-neutral engineering model when available.",
        "- `design/` — project-wide geometry, topology, materials, loads and boundary-condition definitions.",
        "- `shared/` — common assets, source data, measurements and references used by more than one discipline.",
        "- `studies/` — named scenarios, parametric studies and design alternatives.",
        "- `verification/` and `validation/` — numerical verification and comparison with analytical, experimental or benchmark evidence.",
        "- `reports/` — project-level design reviews and consolidated deliverables.",
        "- `archive/` — superseded project artefacts retained as historical evidence.",
        "",
        "## Discipline areas",
        "",
    ]
    for domain in domains:
        if domain == "CAD":
            lines.append("- `CAD/` — native CAD, imported source models, neutral exchanges, drawings and exports. Canonical project geometry is referenced from `design/geometry/`.")
        elif domain == "BIM":
            lines.append("- `BIM/` — source and federated models, coordination issues and exports; preserve original IFC/BIM files as source evidence.")
        elif domain == "MULTIPHYSICS":
            lines.append("- `MULTIPHYSICS/` — coupled model, interfaces, coupling configuration, managed runs and coupled results.")
        else:
            lines.append(f"- `{domain}/` — discipline model, mesh, solver setup, managed runs, results, visualisation and discipline reports.")
    lines += [
        "",
        "## Data ownership rules",
        "",
        "1. Keep original imported/source data unchanged in `CAD/source/`, `BIM/source/`, or the relevant discipline source area.",
        "2. Put solver working copies and raw solver output under `<DISCIPLINE>/runs/<adapter>/<run-id>/`.",
        "3. Put curated engineering quantities, comparison tables and derived datasets under `<DISCIPLINE>/results/` or `studies/<study-id>/`.",
        "4. Keep visualisation states and rendered figures under `<DISCIPLINE>/visualisation/` and consolidated reports under `reports/`.",
        "5. Use paths relative to this project root in manifests wherever possible. Do not copy shared assets into every discipline folder.",
        "6. Applying or updating a layout is additive. It does not rename, move or delete existing project files.",
        "",
    ]
    return "\n".join(lines)


def render_project_tree(root: str | Path, *, depth: int = 3, show_files: bool = False) -> str:
    """Render a bounded tree; optionally include file names at visible levels."""
    project_root = Path(root).expanduser().resolve()
    if not project_root.is_dir():
        raise ValueError(f"Directory does not exist: {project_root}")
    if depth < 1:
        raise ValueError("depth must be at least 1")
    lines = [project_root.name + "/"]

    def visit(path: Path, prefix: str, level: int) -> None:
        if level >= depth:
            return
        try:
            child_dirs = [p for p in path.iterdir() if p.is_dir() and not p.is_symlink()]
            child_files = [p for p in path.iterdir() if p.is_file() and not p.is_symlink()] if show_files else []
            children: list[tuple[Path, bool]] = [(p, True) for p in child_dirs] + [(p, False) for p in child_files]
            children.sort(key=lambda pair: (not pair[1], pair[0].name.casefold()))
        except OSError as exc:
            lines.append(prefix + f"└── [unreadable: {exc}]")
            return
        for index, (child, is_dir) in enumerate(children):
            last = index == len(children) - 1
            lines.append(prefix + ("└── " if last else "├── ") + child.name + ("/" if is_dir else ""))
            if is_dir:
                visit(child, prefix + ("    " if last else "│   "), level + 1)

    visit(project_root, "", 0)
    return "\n".join(lines)


def _root_category(name: str) -> str:
    for category, names in PLATFORM_ROOT_CATEGORIES.items():
        if name in names:
            return category
    return "unclassified_review_before_moving"


def audit_platform_tree(root: str | Path) -> dict[str, Any]:
    """Inventory a PEx root; classify top-level stores but never alter files."""
    base = Path(root).expanduser().resolve()
    if not base.is_dir():
        raise ValueError(f"PEx root does not exist: {base}")
    rows: dict[str, dict[str, Any]] = {}
    total_dirs = total_files = total_symlinks = total_bytes = 0
    extensions: Counter[str] = Counter()
    errors: list[str] = []

    def record_walk_error(exc: OSError) -> None:
        errors.append(str(exc))

    for current, dirnames, filenames in os.walk(base, topdown=True, followlinks=False, onerror=record_walk_error):
        current_path = Path(current)
        rel = current_path.relative_to(base)
        top = rel.parts[0] if rel.parts else "(root files)"
        row = rows.setdefault(top, {"category": "root_files" if top == "(root files)" else _root_category(top), "directories": 0, "files": 0, "symlinks": 0, "logical_bytes": 0})
        # Do not recurse into the VCS internals; all other directories are included
        # so the totals can be compared with `tree` output on the user's machine.
        if ".git" in dirnames:
            dirnames.remove(".git")
        symlink_dirs = [name for name in dirnames if (current_path / name).is_symlink()]
        if symlink_dirs:
            for name in symlink_dirs:
                dirnames.remove(name)
            total_symlinks += len(symlink_dirs)
            row["symlinks"] += len(symlink_dirs)
        total_dirs += len(dirnames)
        row["directories"] += len(dirnames)
        for name in filenames:
            item = current_path / name
            try:
                info = item.lstat()
            except OSError as exc:
                errors.append(f"{item}: {exc}")
                continue
            if item.is_symlink():
                total_symlinks += 1
                row["symlinks"] += 1
                continue
            if item.is_file():
                size = info.st_size
                total_files += 1
                total_bytes += size
                row["files"] += 1
                row["logical_bytes"] += size
                suffix = item.suffix.lower() or "[no extension]"
                extensions[suffix] += 1

    # Count root-level files, which os.walk includes in the first iteration.
    summary_rows = [
        {"path": name, **values}
        for name, values in sorted(rows.items(), key=lambda pair: pair[0].casefold())
    ]
    return {
        "root": str(base),
        "generated_utc": _utc_now(),
        "directories": total_dirs,
        "files": total_files,
        "symlinks": total_symlinks,
        "logical_bytes": total_bytes,
        "top_level": summary_rows,
        "extensions": extensions.most_common(20),
        "scan_errors": errors,
        "policy": "Read-only inventory. Classification is advisory; no files or directories are moved.",
    }


def write_tree_audit(report: dict[str, Any], output_dir: str | Path) -> tuple[Path, Path]:
    out = Path(output_dir).expanduser().resolve()
    out.mkdir(parents=True, exist_ok=True)
    json_path = out / "project-tree-audit.json"
    markdown_path = out / "project-tree-audit.md"
    _atomic_json(json_path, report)
    lines = [
        "# PEx project-tree audit",
        "",
        f"- Root: `{report['root']}`",
        f"- Directories: **{report['directories']:,}**",
        f"- Files: **{report['files']:,}**",
        f"- Symlinks: **{report['symlinks']:,}**",
        f"- Logical file size: **{report['logical_bytes'] / (1024**3):.2f} GiB**",
        "",
        "## Top-level directory inventory",
        "",
        "| Area | Classification | Directories below it | Files | Logical size |",
        "|---|---|---:|---:|---:|",
    ]
    for item in report["top_level"]:
        lines.append(f"| `{item['path']}` | {item['category']} | {item['directories']:,} | {item['files']:,} | {item['logical_bytes'] / (1024**3):.2f} GiB |")
    lines += [
        "",
        "## Suggested interpretation",
        "",
        "- `platform` contains maintained PEx application code, tests, schemas and documentation.",
        "- `managed_projects` should become the normal home for all new engineering projects, each with its own CAD/CFD/THERM/MECH/ELEC areas as needed.",
        "- `legacy_discipline_stores` are preserved source/research stores. Assign their contents to named projects before relocating anything.",
        "- `runtime_and_shared_outputs` should be reviewed for project ownership; new solver runs should live inside their owning project and discipline.",
        "- `unclassified_review_before_moving` requires manual review; do not bulk-move by folder name alone.",
        "",
        "No files were moved, renamed or deleted by this audit.",
    ]
    markdown_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return json_path, markdown_path
