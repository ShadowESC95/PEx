"""Reversible, hash-verified PEx repository migration engine.

The first migration profile consolidates the Data Centre and ventilation-study
reference examples. Unclassified research, FDS, wind-turbine source stores,
archives, application code, tests, and local environments are intentionally
left in place.

All filesystem mutations require the explicit ``--apply`` CLI flag. Moves are
same-filesystem directory renames; cross-filesystem moves are blocked rather
than silently falling back to large copies.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from pex.projects.path_resolver import PathResolutionError, resolve_legacy_path


PLAN_SCHEMA_VERSION = 1
JOURNAL_SCHEMA_VERSION = 1
DEFAULT_MOVE_MAP = (
    ("CFD/DATA_CENTRE", "examples/data-centre-v6/source-bundle", "Complete Data Centre source bundle, including all historical variants."),
    ("projects/data-centre-v6", "examples/data-centre-v6/workspace", "Imported PEx workspace and its managed run history."),
    ("projects/data-centre", "examples/data-centre-v6/legacy-import", "Legacy import record and supplemental source package."),
    ("runs/openfoam", "examples/data-centre-v6/cfd/runs/openfoam", "Historical OpenFOAM runs, studies, diagnostics and parent-run lineage."),
    ("projects/ventilation-study", "examples/ventilation-study", "PEx ventilation engineering demonstration workspace."),
)


class MigrationError(RuntimeError):
    """Raised when a migration plan cannot be safely generated or applied."""


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _json_load(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise MigrationError(f"Cannot read JSON file {path}: {exc}") from exc
    if not isinstance(value, dict):
        raise MigrationError(f"Expected a JSON object in {path}.")
    return value


def _json_write_atomic(path: Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(value, indent=2, sort_keys=False, ensure_ascii=False) + "\n"
    fd, temp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp_name, path)
    except Exception:
        try:
            os.unlink(temp_name)
        except OSError:
            pass
        raise


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _safe_relative(value: str) -> Path:
    path = Path(value)
    if path.is_absolute() or not path.parts or ".." in path.parts:
        raise MigrationError(f"Unsafe repository-relative path: {value}")
    return path


def _path_inside(root: Path, relative: str) -> Path:
    candidate = (root / _safe_relative(relative)).resolve(strict=False)
    try:
        candidate.relative_to(root.resolve())
    except ValueError as exc:
        raise MigrationError(f"Path escapes the PEx root: {relative}") from exc
    return candidate


def _nearest_existing(path: Path) -> Path:
    current = path
    while not current.exists() and current != current.parent:
        current = current.parent
    if not current.exists():
        raise MigrationError(f"No existing ancestor for destination parent: {path}")
    return current


def _legacy_research_root() -> Path:
    """Root of the pre-PEx research checkout that the layout migration moved from.

    Defaults to ``~/Desktop/physics-guidance-main``; set ``PEX_LEGACY_ROOT`` to override.
    """
    configured = os.environ.get("PEX_LEGACY_ROOT")
    return Path(configured).expanduser() if configured else Path.home() / "Desktop" / "physics-guidance-main"


def _historical_aliases(root: Path) -> list[dict[str, str]]:
    """Build longest-prefix aliases from old PEx roots to canonical paths."""
    mapping = {
        "CFD/DATA_CENTRE": "examples/data-centre-v6/source-bundle",
        "projects/data-centre-v6": "examples/data-centre-v6/workspace",
        "projects/data-centre": "examples/data-centre-v6/legacy-import",
        "runs/openfoam": "examples/data-centre-v6/cfd/runs/openfoam",
        "projects/ventilation-study": "examples/ventilation-study",
    }
    legacy = _legacy_research_root()
    historical_roots = [legacy / "MULTIPHYSICS_PLATFORM", legacy, legacy / "PEx"]
    aliases: dict[str, dict[str, str]] = {}
    for source_rel, target_rel in mapping.items():
        aliases[str((root / source_rel).resolve(strict=False))] = {
            "legacy_prefix": str((root / source_rel).resolve(strict=False)),
            "canonical_path": target_rel,
            "reason": "Pre-migration PEx path retained for provenance and run lineage.",
        }
        for old_root in historical_roots:
            old = (old_root / source_rel).resolve(strict=False)
            aliases[str(old)] = {
                "legacy_prefix": str(old),
                "canonical_path": target_rel,
                "reason": "Historical migrated source/workspace/run path retained for provenance.",
            }
    # The former top-level CFD tree lived beside MULTIPHYSICS_PLATFORM in the
    # old research root; include the explicit paths found in run manifests.
    extra = {
        str(legacy / "CFD/DATA_CENTRE"): "examples/data-centre-v6/source-bundle",
        str(legacy / "MULTIPHYSICS_PLATFORM/CFD/DATA_CENTRE"): "examples/data-centre-v6/source-bundle",
        str(legacy / "MULTIPHYSICS_PLATFORM/runs/openfoam"): "examples/data-centre-v6/cfd/runs/openfoam",
        str(legacy / "PEx/projects/ventilation-study"): "examples/ventilation-study",
    }
    for legacy, canonical in extra.items():
        aliases[legacy] = {
            "legacy_prefix": legacy,
            "canonical_path": canonical,
            "reason": "Explicit legacy absolute path discovered in migrated project/run evidence.",
        }
    return sorted(aliases.values(), key=lambda item: len(item["legacy_prefix"]), reverse=True)


def _load_related_inventory_files(inventory_path: Path) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    run_lineage: list[dict[str, Any]] = []
    path_references: list[dict[str, Any]] = []
    parent = inventory_path.parent
    lineage_path = parent / "run-lineage.json"
    references_path = parent / "legacy-path-references.json"
    if lineage_path.is_file():
        try:
            value = json.loads(lineage_path.read_text(encoding="utf-8"))
            if isinstance(value, list):
                run_lineage = [item for item in value if isinstance(item, dict)]
        except (OSError, json.JSONDecodeError) as exc:
            raise MigrationError(f"Cannot read {lineage_path}: {exc}") from exc
    if references_path.is_file():
        try:
            value = json.loads(references_path.read_text(encoding="utf-8"))
            if isinstance(value, list):
                path_references = [item for item in value if isinstance(item, dict)]
        except (OSError, json.JSONDecodeError) as exc:
            raise MigrationError(f"Cannot read {references_path}: {exc}") from exc
    return run_lineage, path_references


def build_migration_plan(
    inventory_path: str | Path,
    *,
    root_override: str | Path | None = None,
    output_path: str | Path | None = None,
    allow_offline: bool = False,
) -> dict[str, Any]:
    """Generate a reviewable migration plan from the read-only hash inventory.

    ``allow_offline`` is only for producing a plan from a transferred inventory
    when the PEx filesystem is not mounted.  The resulting plan cannot be
    applied until the on-machine dry-run revalidates every source and target.
    """
    inv_path = Path(inventory_path).expanduser().resolve()
    inventory = _json_load(inv_path)
    if inventory.get("schema_version") != 1 or inventory.get("read_only") is not True:
        raise MigrationError("Unsupported inventory schema or inventory is not marked read_only.")
    root = Path(root_override or inventory.get("root", "")).expanduser().resolve()
    if not root.is_dir() and not allow_offline:
        raise MigrationError(f"PEx root does not exist: {root}")
    inventory_root = Path(str(inventory.get("root", ""))).expanduser().resolve()
    if root != inventory_root:
        raise MigrationError("The supplied PEx root differs from the root recorded in the inventory. Regenerate the inventory at the current root.")
    trees = inventory.get("trees")
    if not isinstance(trees, dict):
        raise MigrationError("Inventory does not contain a valid trees mapping.")

    operations: list[dict[str, Any]] = []
    missing: list[str] = []
    for source_rel, destination_rel, rationale in DEFAULT_MOVE_MAP:
        record = trees.get(source_rel)
        if not isinstance(record, dict) or record.get("missing"):
            missing.append(source_rel)
            continue
        source = _path_inside(root, source_rel)
        destination = _path_inside(root, destination_rel)
        if not allow_offline:
            if not source.is_dir() or source.is_symlink():
                raise MigrationError(f"Migration source is not a real directory: {source}")
            if destination.exists() or destination.is_symlink():
                raise MigrationError(f"Migration destination already exists: {destination}")
        if source == destination or source in destination.parents or destination in source.parents:
            raise MigrationError(f"Overlapping source/destination paths are not permitted: {source_rel} -> {destination_rel}")
        operations.append({
            "operation_id": f"move-{len(operations) + 1:02d}",
            "operation": "rename_directory",
            "source": source_rel,
            "destination": destination_rel,
            "rationale": rationale,
            "expected": {
                "directory_count": int(record.get("directory_count", 0)),
                "file_count": int(record.get("file_count", 0)),
                "symlink_count": int(record.get("symlink_count", 0)),
                "logical_bytes": int(record.get("logical_bytes", 0)),
                "source_device_id_at_inventory": int(record.get("device_id", -1)),
                "directories": record.get("directories", []),
                "files": record.get("files", []),
                "symlinks": record.get("symlinks", []),
            },
            "same_filesystem": "recheck_nearest_existing_destination_ancestor_at_apply",
            "status": "planned",
        })

    if missing:
        raise MigrationError("The following required migration sources are missing from the inventory: " + ", ".join(missing))

    run_lineage, path_references = _load_related_inventory_files(inv_path)
    if len(run_lineage) != int(inventory.get("run_manifest_count", len(run_lineage))):
        raise MigrationError("Run-lineage inventory count does not match the main inventory.")

    aliases = _historical_aliases(root)
    # Store only source-file/line summaries in the plan. Full original lines
    # remain in legacy-path-references.json and are not rewritten.
    refs_by_file: dict[str, int] = {}
    for item in path_references:
        name = str(item.get("path", "(unknown)"))
        refs_by_file[name] = refs_by_file.get(name, 0) + 1

    total_files = sum(op["expected"]["file_count"] for op in operations)
    total_dirs = sum(op["expected"]["directory_count"] for op in operations)
    total_bytes = sum(op["expected"]["logical_bytes"] for op in operations)
    plan: dict[str, Any] = {
        "schema_version": PLAN_SCHEMA_VERSION,
        "plan_id": "pex-layout-migration-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid.uuid4().hex[:6],
        "generated_utc": _utc_now(),
        "root": str(root),
        "inventory": str(inv_path),
        "inventory_generated_utc": inventory.get("generated_utc"),
        "inventory_sha256": hashlib.sha256(inv_path.read_bytes()).hexdigest(),
        "read_only_plan": True,
        "generated_offline_from_inventory": bool(allow_offline),
        "scope": "Consolidate Data Centre and ventilation reference examples; leave research and unclassified stores in place.",
        "operations": operations,
        "summary": {
            "operation_count": len(operations),
            "directory_count": total_dirs,
            "file_count": total_files,
            "logical_bytes": total_bytes,
            "logical_gib": round(total_bytes / (1024 ** 3), 3),
            "run_manifest_count": len(run_lineage),
            "legacy_path_reference_count": len(path_references),
            "unique_legacy_reference_files": len(refs_by_file),
        },
        "run_lineage": run_lineage,
        "legacy_reference_summary": {
            "total_references": len(path_references),
            "unique_files": len(refs_by_file),
            "top_files": sorted(
                ({"path": k, "references": v} for k, v in refs_by_file.items()),
                key=lambda x: (-x["references"], x["path"]),
            )[:30],
            "policy": "Preserve historical text/log evidence unchanged. Resolve runtime path fields via config/path-aliases.json; do not bulk-rewrite log tails or prose.",
        },
        "path_aliases": aliases,
        "catalog_updates": {
            "project_catalog": "projects/catalog.json",
            "example_catalog": "examples/catalog.json",
            "path_alias_registry": "config/path-aliases.json",
            "policy": "Preserve stable IDs, update moved entries to canonical example paths, and retain original path/kind fields as provenance.",
        },
        "excluded_from_automatic_migration": [
            {"path": "CFD/FDS", "reason": "Contains fire-dynamics projects; individual project boundaries have not been identified."},
            {"path": "CFD/WIND_TURBINE", "reason": "Project scope and ownership need case-level review before example/project registration."},
            {"path": "diffusion", "reason": "Research model checkpoints and scripts require dependency/ownership mapping."},
            {"path": "experiment", "reason": "Experimental datasets require provenance and parent research project identification."},
            {"path": "MECH", "reason": "Research assets may be part of a broader material-design project; dependencies not yet proven."},
            {"path": "PF", "reason": "Phase-field research ownership/dependencies not yet proven."},
            {"path": "THERM", "reason": "Thermal validation artifacts require dependency and duplicate-hash review."},
            {"path": "validation", "reason": "Validation assets require parent project assignment."},
            {"path": "foam", "reason": "OpenFOAM scripts/data need to be classified as shared tools or a research project."},
            {"path": ".pie_backups", "reason": "Historical backup; preserve unchanged."},
            {"path": "archive", "reason": "Preserved platform archive; do not nest or rewrite during project migration."},
        ],
        "safety_gates": [
            "No active solver, mesher, ParaView render, or pytest process is writing to a migration source.",
            "All source hashes still match the supplied inventory immediately before apply.",
            "Every source and destination parent is on the same filesystem; cross-device moves are blocked.",
            "Every destination is absent and every source is inside the recorded PEx root.",
            "Each source is re-hash-verified immediately before its rename, then each destination is re-verified after all moves and before catalogue changes.",
            "No review, solver, mesher, rendering or other process writes inside any migration source/destination tree while migration is active.",
            "Run lineage source_case and study_source_run fields resolve through the path alias registry.",
            "Project/example catalog updates preserve original records and are journalled for rollback.",
        ],
        "status": "review_required",
    }
    if output_path:
        out = Path(output_path).expanduser().resolve()
        _json_write_atomic(out, plan)
        _write_plan_markdown(plan, out.with_suffix(".md"))
    return plan


def _write_plan_markdown(plan: dict[str, Any], path: Path) -> None:
    lines = [
        "# PEx repository migration plan",
        "",
        f"- Plan: `{plan['plan_id']}`",
        f"- Root: `{plan['root']}`",
        f"- Generated: `{plan['generated_utc']}`",
        f"- Status: **{plan['status']}**",
        "",
        "## Proposed directory moves",
        "",
        "| Source | Destination | Directories | Files | Logical size |",
        "|---|---|---:|---:|---:|",
    ]
    for op in plan["operations"]:
        expected = op["expected"]
        gib = expected["logical_bytes"] / (1024 ** 3)
        lines.append(f"| `{op['source']}` | `{op['destination']}` | {expected['directory_count']:,} | {expected['file_count']:,} | {gib:.2f} GiB |")
    summary = plan["summary"]
    lines.extend([
        "",
        f"Total: **{summary['directory_count']:,} directories, {summary['file_count']:,} files, {summary['logical_gib']:.2f} GiB**.",
        "",
        "## Run lineage and historical references",
        "",
        f"- Run manifests: {summary['run_manifest_count']}",
        f"- Historical path references: {summary['legacy_path_reference_count']} across {summary['unique_legacy_reference_files']} files.",
        "- Historical report/log text is preserved unchanged; active path fields are handled by the alias registry.",
        "",
        "## Excluded from automatic migration",
        "",
    ])
    for item in plan["excluded_from_automatic_migration"]:
        lines.append(f"- `{item['path']}` — {item['reason']}")
    lines.extend([
        "",
        "## Safety requirements",
        "",
    ])
    for item in plan["safety_gates"]:
        lines.append(f"- [ ] {item}")
    lines.extend([
        "",
        "**This plan is not an execution record. No files have been moved.**",
        "",
    ])
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines), encoding="utf-8")


def _tree_shape(path: Path) -> tuple[list[str], list[dict[str, Any]], list[dict[str, str]], int]:
    directories: list[str] = []
    files: list[dict[str, Any]] = []
    symlinks: list[dict[str, str]] = []
    total = 0
    for current, dirnames, filenames in os.walk(path, topdown=True, followlinks=False):
        current_path = Path(current)
        kept: list[str] = []
        for name in sorted(dirnames):
            child = current_path / name
            rel = child.relative_to(path).as_posix()
            if child.is_symlink():
                symlinks.append({"path": rel, "target": os.readlink(child), "kind": "directory_symlink"})
            else:
                directories.append(rel)
                kept.append(name)
        dirnames[:] = kept
        for name in sorted(filenames):
            child = current_path / name
            rel = child.relative_to(path).as_posix()
            if child.is_symlink():
                symlinks.append({"path": rel, "target": os.readlink(child), "kind": "file_symlink"})
                continue
            if not child.is_file():
                continue
            st = child.stat()
            files.append({"path": rel, "size_bytes": st.st_size})
            total += st.st_size
    return sorted(directories), sorted(files, key=lambda x: x["path"]), sorted(symlinks, key=lambda x: x["path"]), total


def verify_tree(path: str | Path, expected: dict[str, Any], *, hashes: bool = True) -> dict[str, Any]:
    """Compare a moved directory with the inventory record."""
    tree = Path(path)
    if not tree.is_dir() or tree.is_symlink():
        raise MigrationError(f"Expected a real directory: {tree}")
    actual_dirs, actual_files, actual_links, actual_bytes = _tree_shape(tree)
    expected_dirs = sorted(expected.get("directories", []))
    expected_files = sorted(expected.get("files", []), key=lambda x: x.get("path", ""))
    expected_links = sorted(expected.get("symlinks", []), key=lambda x: x.get("path", ""))
    problems: list[str] = []
    if actual_dirs != expected_dirs:
        missing = sorted(set(expected_dirs) - set(actual_dirs))
        extra = sorted(set(actual_dirs) - set(expected_dirs))
        problems.append(f"directory set mismatch (missing={len(missing)}, extra={len(extra)})")
    if [x["path"] for x in actual_files] != [x.get("path") for x in expected_files]:
        missing = sorted({x.get("path") for x in expected_files} - {x["path"] for x in actual_files})
        extra = sorted({x["path"] for x in actual_files} - {x.get("path") for x in expected_files})
        problems.append(f"file set mismatch (missing={len(missing)}, extra={len(extra)})")
    if actual_links != expected_links:
        problems.append("symlink inventory mismatch")
    if actual_bytes != int(expected.get("logical_bytes", actual_bytes)):
        problems.append(f"logical byte mismatch ({actual_bytes} != {expected.get('logical_bytes')})")
    if len(actual_files) != int(expected.get("file_count", len(actual_files))):
        problems.append(f"file count mismatch ({len(actual_files)} != {expected.get('file_count')})")
    if len(actual_dirs) != int(expected.get("directory_count", len(actual_dirs))):
        problems.append(f"directory count mismatch ({len(actual_dirs)} != {expected.get('directory_count')})")
    if len(actual_links) != int(expected.get("symlink_count", len(actual_links))):
        problems.append(f"symlink count mismatch ({len(actual_links)} != {expected.get('symlink_count')})")

    if hashes and not problems:
        for item in expected_files:
            file_path = tree / str(item["path"])
            digest = sha256_file(file_path)
            if digest != item.get("sha256"):
                problems.append(f"SHA-256 mismatch: {item['path']}")
                break
    if problems:
        raise MigrationError(f"Integrity verification failed for {tree}: " + "; ".join(problems))
    return {
        "path": str(tree),
        "directory_count": len(actual_dirs),
        "file_count": len(actual_files),
        "symlink_count": len(actual_links),
        "logical_bytes": actual_bytes,
        "sha256_verified": bool(hashes),
        "status": "verified",
    }


def _validate_plan(plan: dict[str, Any], *, verify_hashes: bool = False, progress: Callable[[str], None] | None = None) -> dict[str, Any]:
    if plan.get("schema_version") != PLAN_SCHEMA_VERSION:
        raise MigrationError("Unsupported migration plan schema.")
    root = Path(str(plan.get("root", ""))).expanduser().resolve()
    if not root.is_dir():
        raise MigrationError(f"PEx root not found: {root}")
    results: list[dict[str, Any]] = []
    seen_sources: list[Path] = []
    seen_destinations: list[Path] = []
    blockers: list[str] = []
    for operation in plan.get("operations", []):
        source_rel = str(operation.get("source", ""))
        destination_rel = str(operation.get("destination", ""))
        try:
            source = _path_inside(root, source_rel)
            destination = _path_inside(root, destination_rel)
        except MigrationError as exc:
            blockers.append(str(exc))
            continue
        if not source.is_dir() or source.is_symlink():
            blockers.append(f"Source missing or not a real directory: {source_rel}")
            continue
        if destination.exists() or destination.is_symlink():
            blockers.append(f"Destination already exists: {destination_rel}")
            continue
        if any(source == old or source in old.parents or old in source.parents for old in seen_sources):
            blockers.append(f"Overlapping source operation: {source_rel}")
        if any(destination == old or destination in old.parents or old in destination.parents for old in seen_destinations):
            blockers.append(f"Overlapping destination operation: {destination_rel}")
        seen_sources.append(source)
        seen_destinations.append(destination)
        source_dev = source.stat().st_dev
        destination_parent = _nearest_existing(destination.parent)
        destination_dev = destination_parent.stat().st_dev
        if source_dev != destination_dev:
            blockers.append(
                f"Cross-filesystem migration blocked for {source_rel} -> {destination_rel} "
                f"(source device {source_dev}, destination ancestor device {destination_dev})."
            )
        expected = operation.get("expected", {})
        dirs, files, links, logical = _tree_shape(source)
        fast_mismatch = (
            len(dirs) != int(expected.get("directory_count", -1))
            or len(files) != int(expected.get("file_count", -1))
            or len(links) != int(expected.get("symlink_count", -1))
            or logical != int(expected.get("logical_bytes", -1))
        )
        if fast_mismatch:
            blockers.append(f"Source tree shape or size changed since inventory: {source_rel}")
        if verify_hashes and not fast_mismatch:
            try:
                if progress:
                    progress(f"SHA-256 preflight: {source_rel} ({expected.get('file_count', 0):,} files)")
                verify_tree(source, expected, hashes=True)
            except MigrationError as exc:
                blockers.append(str(exc))
        results.append({
            "operation_id": operation.get("operation_id"),
            "source": source_rel,
            "destination": destination_rel,
            "source_device_id": source_dev,
            "destination_parent_device_id": destination_dev,
            "same_filesystem": source_dev == destination_dev,
            "shape_matches_inventory": not fast_mismatch,
            "hashes_checked": verify_hashes,
            "status": "blocked" if fast_mismatch or source_dev != destination_dev or destination.exists() else "ready",
        })
    return {"root": str(root), "status": "blocked" if blockers else "ready", "operations": results, "blockers": blockers}



def _verify_inventory_binding(plan: dict[str, Any]) -> None:
    inventory_value = plan.get("inventory")
    expected = plan.get("inventory_sha256")
    if not inventory_value or not expected:
        raise MigrationError("Migration plan is not bound to a source inventory.")
    inventory_path = Path(str(inventory_value)).expanduser().resolve()
    if not inventory_path.is_file():
        raise MigrationError(f"Source inventory referenced by the plan is missing: {inventory_path}")
    actual = hashlib.sha256(inventory_path.read_bytes()).hexdigest()
    if actual != expected:
        raise MigrationError("Source inventory has changed since the migration plan was generated; regenerate the plan.")

def dry_run_migration(plan_path: str | Path, *, verify_hashes: bool = False, progress: Callable[[str], None] | None = None) -> dict[str, Any]:
    plan_file = Path(plan_path).expanduser().resolve()
    plan = _json_load(plan_file)
    _verify_inventory_binding(plan)
    result = _validate_plan(plan, verify_hashes=verify_hashes, progress=progress)
    result["plan_id"] = plan.get("plan_id")
    result["dry_run"] = True
    result["note"] = "No files were moved or changed."
    return result


def _update_json_file(root: Path, relative: str, transform, file_actions: list[dict[str, Any]], action: str) -> None:
    path = _path_inside(root, relative)
    prior_bytes = path.read_bytes() if path.is_file() else None
    if path.exists() and not path.is_file():
        raise MigrationError(f"Metadata target exists but is not a file: {path}")
    current: dict[str, Any] = {}
    if prior_bytes is not None:
        try:
            current = json.loads(prior_bytes.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise MigrationError(f"Existing metadata file is not valid JSON: {path}") from exc
        if not isinstance(current, dict):
            raise MigrationError(f"Existing metadata file must contain a JSON object: {path}")
    updated = transform(current)
    if not isinstance(updated, dict):
        raise MigrationError(f"Metadata transform returned an invalid object for {path}")
    _json_write_atomic(path, updated)
    new_bytes = path.read_bytes()
    file_actions.append({
        "path": relative,
        "action": action,
        "existed_before": prior_bytes is not None,
        "prior_content_utf8": prior_bytes.decode("utf-8") if prior_bytes is not None else None,
        "prior_sha256": hashlib.sha256(prior_bytes).hexdigest() if prior_bytes is not None else None,
        "new_sha256": hashlib.sha256(new_bytes).hexdigest(),
        "status": "written",
    })


def _merge_alias_registry(current: dict[str, Any], aliases: list[dict[str, str]]) -> dict[str, Any]:
    output = dict(current)
    existing = output.get("aliases", [])
    if not isinstance(existing, list):
        raise MigrationError("Existing config/path-aliases.json has invalid 'aliases'.")
    by_legacy = {str(item.get("legacy_prefix")): dict(item) for item in existing if isinstance(item, dict) and item.get("legacy_prefix")}
    for item in aliases:
        key = item["legacy_prefix"]
        old = by_legacy.get(key)
        if old and old.get("canonical_path") != item["canonical_path"]:
            raise MigrationError(f"Conflicting path alias already registered: {key}")
        by_legacy[key] = dict(item)
    output["schema_version"] = 1
    output["aliases"] = sorted(by_legacy.values(), key=lambda x: len(str(x.get("legacy_prefix", ""))), reverse=True)
    output["updated_utc"] = _utc_now()
    return output


def _merge_example_catalog(current: dict[str, Any]) -> dict[str, Any]:
    output = dict(current)
    records = output.get("examples", [])
    if not isinstance(records, list):
        raise MigrationError("Existing examples/catalog.json has invalid 'examples'.")
    by_id = {str(item.get("id")): dict(item) for item in records if isinstance(item, dict) and item.get("id")}
    entries = [
        {
            "id": "data-centre-v6-porous-racks",
            "name": "Data Centre v6 — airflow and thermal engineering (reference example)",
            "kind": "reference_example",
            "root_from_pex_root": "examples/data-centre-v6",
            "source_bundle": "examples/data-centre-v6/source-bundle",
            "workspace": "examples/data-centre-v6/workspace",
            "authoritative_variant": "source-bundle/variants/ventilated_room_v6_porous_racks",
            "runs": "examples/data-centre-v6/cfd/runs/openfoam",
            "disciplines": ["CAD", "BIM", "CFD", "THERM", "MULTIPHYSICS"],
            "historical_run_manifests": 12,
            "historical_path_references": 553,
            "status": "migrated_reference_example",
        },
        {
            "id": "ventilation-study-demo",
            "name": "Ventilation Engineering Study (PEx demonstration)",
            "kind": "reference_example",
            "root_from_pex_root": "examples/ventilation-study",
            "workspace": "examples/ventilation-study",
            "disciplines": ["CAD", "CFD", "MULTIPHYSICS"],
            "status": "migrated_reference_example",
        },
    ]
    for item in entries:
        existing = by_id.get(item["id"], {})
        merged = dict(existing)
        merged.update(item)
        by_id[item["id"]] = merged
    output["schema_version"] = 1
    output["examples"] = sorted(by_id.values(), key=lambda x: str(x.get("name", "")))
    output["updated_utc"] = _utc_now()
    return output


def _update_project_catalog(current: dict[str, Any]) -> dict[str, Any]:
    output = dict(current)
    items = output.get("projects", [])
    if not isinstance(items, list):
        raise MigrationError("Existing projects/catalog.json has invalid 'projects'.")
    for item in items:
        if not isinstance(item, dict):
            continue
        identifier = item.get("id")
        if identifier == "data-centre-v6-porous-racks":
            item.setdefault("original_root_from_pex_root", item.get("root_from_pex_root"))
            item.setdefault("original_kind", item.get("kind"))
            item["kind"] = "pex_example"
            item["root_from_pex_root"] = "examples/data-centre-v6"
            item["pex_project_record"] = "examples/data-centre-v6/workspace/pex-workspace.json"
            item["authoritative_variant"] = "source-bundle/variants/ventilated_room_v6_porous_racks"
            item["status"] = "migrated_reference_example"
        elif identifier == "ventilation-study-demo":
            item.setdefault("original_root_from_pex_root", item.get("root_from_pex_root"))
            item.setdefault("original_kind", item.get("kind"))
            item["kind"] = "pex_example"
            item["root_from_pex_root"] = "examples/ventilation-study"
            item["status"] = "migrated_reference_example"
    output["updated_utc"] = _utc_now()
    return output


def _write_metadata(root: Path, plan: dict[str, Any], file_actions: list[dict[str, Any]]) -> None:
    aliases = plan.get("path_aliases", [])
    _update_json_file(
        root,
        "config/path-aliases.json",
        lambda current: _merge_alias_registry(current, aliases),
        file_actions,
        "merge_path_alias_registry",
    )
    _update_json_file(
        root,
        "examples/catalog.json",
        _merge_example_catalog,
        file_actions,
        "merge_example_catalog",
    )
    catalog = root / "projects" / "catalog.json"
    if catalog.is_file():
        _update_json_file(
            root,
            "projects/catalog.json",
            _update_project_catalog,
            file_actions,
            "update_project_catalog_paths",
        )


def _write_journal(path: Path, journal: dict[str, Any]) -> None:
    _json_write_atomic(path, journal)


def apply_migration(
    plan_path: str | Path,
    *,
    journal_path: str | Path,
    verify_hashes: bool = True,
    progress: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """Apply the planned same-filesystem renames and create a rollback journal."""
    if not verify_hashes:
        raise MigrationError("Hash verification is mandatory for migration execution.")
    plan_file = Path(plan_path).expanduser().resolve()
    plan = _json_load(plan_file)
    _verify_inventory_binding(plan)
    check = _validate_plan(plan, verify_hashes=True, progress=progress)
    if check["blockers"]:
        raise MigrationError("Migration preflight blocked:\n- " + "\n- ".join(check["blockers"]))
    root = Path(plan["root"]).expanduser().resolve()
    journal_file = Path(journal_path).expanduser().resolve()
    try:
        journal_file.relative_to(root)
    except ValueError:
        pass
    else:
        raise MigrationError("Place the migration journal outside the PEx root so it remains available during rollback.")
    if journal_file.exists():
        raise MigrationError(f"Migration journal already exists: {journal_file}")

    journal = {
        "schema_version": JOURNAL_SCHEMA_VERSION,
        "migration_id": plan["plan_id"],
        "plan_path": str(plan_file),
        "plan_sha256": hashlib.sha256(plan_file.read_bytes()).hexdigest(),
        "root": str(root),
        "started_utc": _utc_now(),
        "updated_utc": _utc_now(),
        "status": "applying",
        "operations": [
            {"operation_id": op["operation_id"], "source": op["source"], "destination": op["destination"], "status": "planned", "expected": op["expected"]}
            for op in plan["operations"]
        ],
        "metadata_actions": [],
        "created_directories": [],
        "verification": None,
    }
    _write_journal(journal_file, journal)
    journal_file.parent.mkdir(parents=True, exist_ok=True)

    try:
        for index, operation in enumerate(plan["operations"]):
            source = _path_inside(root, operation["source"])
            destination = _path_inside(root, operation["destination"])
            journal["operations"][index]["status"] = "moving"
            journal["operations"][index]["started_utc"] = _utc_now()
            _write_journal(journal_file, journal)

            missing_parents: list[Path] = []
            parent = destination.parent
            while not parent.exists() and parent != root:
                missing_parents.append(parent)
                parent = parent.parent
            for directory in reversed(missing_parents):
                directory.mkdir()
                rel = directory.relative_to(root).as_posix()
                journal["created_directories"].append(rel)
                _write_journal(journal_file, journal)

            source_dev = source.stat().st_dev
            target_parent_dev = destination.parent.stat().st_dev
            if source_dev != target_parent_dev:
                raise MigrationError(f"Cross-device move blocked: {source} -> {destination}")
            if destination.exists() or destination.is_symlink():
                raise MigrationError(f"Destination appeared during migration: {destination}")
            if progress:
                progress(f"Final pre-move SHA-256 check: {operation['source']} ({operation['expected'].get('file_count', 0):,} files)")
            source_verified = verify_tree(source, operation["expected"], hashes=True)
            journal["operations"][index]["source_pre_move_verification"] = source_verified
            journal["operations"][index]["source_pre_move_verified_utc"] = _utc_now()
            _write_journal(journal_file, journal)
            os.rename(source, destination)
            if progress:
                progress(f"Renamed {operation['source']} -> {operation['destination']}; verifying moved tree.")
            journal["operations"][index]["status"] = "moved"
            journal["operations"][index]["moved_utc"] = _utc_now()
            _write_journal(journal_file, journal)

            try:
                verified = verify_tree(destination, operation["expected"], hashes=True)
            except MigrationError:
                # A post-rename integrity failure is returned to the original
                # path immediately where possible.  This preserves the bytes
                # even if they drifted after preflight, without overwriting.
                if destination.is_dir() and not source.exists():
                    os.rename(destination, source)
                    journal["operations"][index]["status"] = "returned_to_source_after_integrity_failure"
                    journal["operations"][index]["returned_utc"] = _utc_now()
                    _write_journal(journal_file, journal)
                raise
            journal["operations"][index]["verification"] = verified
            journal["operations"][index]["status"] = "verified"
            journal["operations"][index]["verified_utc"] = _utc_now()
            _write_journal(journal_file, journal)

        # A later tree may have been modified while earlier trees were moving.
        # Re-hash every destination as one final barrier before touching catalogues.
        final_tree_verification: list[dict[str, Any]] = []
        for operation in plan["operations"]:
            destination = _path_inside(root, operation["destination"])
            if progress:
                progress(f"Final destination SHA-256 check: {operation['destination']} ({operation['expected'].get('file_count', 0):,} files)")
            verified = verify_tree(destination, operation["expected"], hashes=True)
            final_tree_verification.append({
                "operation_id": operation["operation_id"],
                "destination": operation["destination"],
                "verification": verified,
            })
        journal["verification"] = {
            "status": "all_destinations_verified_before_metadata",
            "verified_utc": _utc_now(),
            "trees": final_tree_verification,
        }
        _write_journal(journal_file, journal)

        _write_metadata(root, plan, journal["metadata_actions"])
        journal["status"] = "moved_and_verified"
        journal["updated_utc"] = _utc_now()
        journal["completed_utc"] = _utc_now()
        _write_journal(journal_file, journal)
        return journal
    except Exception as exc:
        journal["status"] = "partial_failure"
        journal["failure"] = f"{type(exc).__name__}: {exc}"
        journal["updated_utc"] = _utc_now()
        _write_journal(journal_file, journal)
        raise MigrationError(
            f"Migration stopped safely: {exc}. No further operations were started. "
            f"Use `pex project migrate-rollback {journal_file}` after inspecting the journal."
        ) from exc


def _prior_metadata_hash(action: dict[str, Any]) -> str | None:
    prior = action.get("prior_sha256")
    if prior:
        return str(prior)
    content = action.get("prior_content_utf8")
    if content is None:
        return None
    return hashlib.sha256(str(content).encode("utf-8")).hexdigest()


def _preflight_metadata_restore(root: Path, actions: list[dict[str, Any]]) -> None:
    """Validate every metadata target before rollback changes any file."""
    for action in reversed(actions):
        path = _path_inside(root, str(action["path"]))
        existed_before = bool(action.get("existed_before"))
        prior_hash = _prior_metadata_hash(action)
        status = str(action.get("status", "written"))

        if existed_before and path.is_file() and prior_hash and sha256_file(path) == prior_hash:
            # A previous rollback attempt already restored this file.
            continue
        if not existed_before and not path.exists() and not path.is_symlink():
            # A previous rollback attempt already removed this generated file.
            continue
        if status == "restored":
            raise MigrationError(f"Metadata marked restored but does not match its original state: {path}")
        if not path.is_file() or path.is_symlink():
            raise MigrationError(f"Metadata file is missing or not a regular file; refusing rollback: {path}")
        if sha256_file(path) != action.get("new_sha256"):
            raise MigrationError(f"Metadata file changed since migration; refusing rollback overwrite: {path}")


def _restore_metadata_actions(root: Path, actions: list[dict[str, Any]]) -> None:
    """Restore metadata idempotently after a complete rollback preflight."""
    _preflight_metadata_restore(root, actions)
    for action in reversed(actions):
        path = _path_inside(root, str(action["path"]))
        existed_before = bool(action.get("existed_before"))
        prior_hash = _prior_metadata_hash(action)

        if existed_before and path.is_file() and prior_hash and sha256_file(path) == prior_hash:
            action["status"] = "restored"
            continue
        if not existed_before and not path.exists() and not path.is_symlink():
            action["status"] = "restored"
            continue

        if existed_before:
            old = str(action.get("prior_content_utf8") or "").encode("utf-8")
            fd, temp_name = tempfile.mkstemp(prefix=f".{path.name}.rollback.", suffix=".tmp", dir=path.parent)
            try:
                with os.fdopen(fd, "wb") as stream:
                    stream.write(old)
                    stream.flush()
                    os.fsync(stream.fileno())
                os.replace(temp_name, path)
            except Exception:
                try:
                    os.unlink(temp_name)
                except OSError:
                    pass
                raise
        else:
            path.unlink()
        action["status"] = "restored"


def _preflight_rollback_operations(root: Path, operations: list[dict[str, Any]]) -> dict[str, str]:
    """Validate the entire rollback before restoring metadata or renaming trees."""
    actions: dict[str, str] = {}
    accepted = {"planned", "moving", "moved", "verified", "rolled_back", "rolled_back_noop", "returned_to_source_after_integrity_failure"}
    for operation in reversed(operations):
        operation_id = str(operation.get("operation_id", "<unknown>"))
        status = str(operation.get("status", "planned"))
        if status not in accepted:
            raise MigrationError(f"Unsupported operation state during rollback: {operation_id}={status}")
        source = _path_inside(root, str(operation["source"]))
        destination = _path_inside(root, str(operation["destination"]))
        source_present = source.exists() or source.is_symlink()
        destination_present = destination.exists() or destination.is_symlink()

        if source_present and destination_present:
            raise MigrationError(f"Both original and destination paths exist; refusing ambiguous rollback: {source} / {destination}")
        if source_present:
            if not source.is_dir() or source.is_symlink():
                raise MigrationError(f"Original rollback path is not a real directory: {source}")
            verify_tree(source, operation["expected"], hashes=True)
            if destination_present:
                raise MigrationError(f"Unexpected destination object during rollback: {destination}")
            actions[operation_id] = "already_at_source"
            continue
        if not destination_present or not destination.is_dir() or destination.is_symlink():
            raise MigrationError(f"Rollback destination is missing or not a real directory: {destination}")
        verify_tree(destination, operation["expected"], hashes=True)
        target_parent = _nearest_existing(source.parent)
        if target_parent.stat().st_dev != destination.stat().st_dev:
            raise MigrationError(f"Cross-device rollback blocked: {destination} -> {source}")
        actions[operation_id] = "move_back"
    return actions


def rollback_migration(journal_path: str | Path) -> dict[str, Any]:
    """Preflight the whole rollback, then reverse moves idempotently.

    A failed preflight makes no metadata or directory changes.  Re-running a
    rollback after a prior partial attempt is safe when already-restored paths
    and metadata still match their recorded original state.
    """
    journal_file = Path(journal_path).expanduser().resolve()
    journal = _json_load(journal_file)
    if journal.get("schema_version") != JOURNAL_SCHEMA_VERSION:
        raise MigrationError("Unsupported migration journal schema.")
    root = Path(str(journal.get("root", ""))).expanduser().resolve()

    # Critical: validate every tree and every metadata target first.  Do not
    # restore catalogues or begin reverse renames until all checks pass.
    operation_actions = _preflight_rollback_operations(root, journal.get("operations", []))
    _preflight_metadata_restore(root, journal.get("metadata_actions", []))

    _restore_metadata_actions(root, journal.get("metadata_actions", []))
    for operation in reversed(journal.get("operations", [])):
        operation_id = str(operation.get("operation_id", "<unknown>"))
        action = operation_actions[operation_id]
        if action == "already_at_source":
            operation["status"] = "rolled_back_noop"
            operation.setdefault("rolled_back_utc", _utc_now())
            journal["updated_utc"] = _utc_now()
            _write_journal(journal_file, journal)
            continue

        source = _path_inside(root, str(operation["source"]))
        destination = _path_inside(root, str(operation["destination"]))
        source.parent.mkdir(parents=True, exist_ok=True)
        # Device compatibility was checked during the whole-journal preflight.
        os.rename(destination, source)
        operation["status"] = "rolled_back"
        operation["rolled_back_utc"] = _utc_now()
        journal["updated_utc"] = _utc_now()
        _write_journal(journal_file, journal)

    for relative in reversed(journal.get("created_directories", [])):
        path = _path_inside(root, relative)
        try:
            path.rmdir()
        except OSError:
            # Keep any directory that now contains user data.
            pass
    journal["status"] = "rolled_back"
    journal["updated_utc"] = _utc_now()
    journal["rolled_back_utc"] = _utc_now()
    _write_journal(journal_file, journal)
    return journal


def verify_migration(journal_path: str | Path, *, progress: Callable[[str], None] | None = None) -> dict[str, Any]:
    """Recheck moved tree hashes, catalog/alias files, and run source lineage."""
    journal_file = Path(journal_path).expanduser().resolve()
    journal = _json_load(journal_file)
    root = Path(str(journal.get("root", ""))).expanduser().resolve()
    if journal.get("status") not in {"moved_and_verified", "verified"}:
        raise MigrationError(f"Journal is not in a completed migration state: {journal.get('status')}")
    trees: list[dict[str, Any]] = []
    for operation in journal.get("operations", []):
        source = _path_inside(root, str(operation["source"]))
        destination = _path_inside(root, str(operation["destination"]))
        if source.exists():
            raise MigrationError(f"Original source path still exists after migration: {source}")
        if progress:
            progress(f"Re-verifying SHA-256: {operation['destination']}")
        trees.append(verify_tree(destination, operation["expected"], hashes=True))

    metadata: list[dict[str, Any]] = []
    for action in journal.get("metadata_actions", []):
        path = _path_inside(root, str(action["path"]))
        if not path.is_file() or sha256_file(path) != action.get("new_sha256"):
            raise MigrationError(f"Migration metadata verification failed: {path}")
        metadata.append({"path": str(path), "status": "verified"})

    aliases = load_alias_registry(root)
    if not aliases:
        raise MigrationError("Path alias registry is missing or empty after migration.")
    # Every moved run.json must retain its parent/source references.  The
    # uploaded run-lineage inventory covers the global OpenFOAM tree (12); the
    # imported PEx workspace may contain additional managed run manifests.
    moved_roots = [
        _path_inside(root, str(item["destination"]))
        for item in journal.get("operations", [])
    ]
    manifest_set: set[Path] = set()
    for moved_root in moved_roots:
        if moved_root.is_dir():
            manifest_set.update(moved_root.rglob("run.json"))
    run_manifests = sorted(manifest_set)
    global_run_root = root / "examples" / "data-centre-v6" / "cfd" / "runs" / "openfoam"
    global_run_manifest_count = len(list(global_run_root.rglob("run.json"))) if global_run_root.is_dir() else 0
    run_checks: list[dict[str, Any]] = []
    for manifest_path in run_manifests:
        try:
            data = _json_load(manifest_path)
        except MigrationError:
            raise
        fields = {}
        for key in ("source_case", "study_source_run"):
            value = data.get(key)
            if not value:
                continue
            try:
                resolved = resolve_legacy_path(str(value), root, must_exist=True)
                fields[key] = str(resolved)
            except PathResolutionError as exc:
                raise MigrationError(f"Run lineage path cannot be resolved in {manifest_path}: {key}={value}: {exc}") from exc
        run_checks.append({"manifest": str(manifest_path.relative_to(root)), "run_id": data.get("run_id"), "resolved_fields": fields, "status": "verified"})

    result = {
        "status": "verified",
        "migration_id": journal.get("migration_id"),
        "trees": trees,
        "metadata": metadata,
        "run_manifest_count": global_run_manifest_count,
        "all_moved_run_manifest_count": len(run_manifests),
        "run_lineage": run_checks,
        "verified_utc": _utc_now(),
    }
    journal["verification"] = result
    journal["status"] = "verified"
    journal["updated_utc"] = _utc_now()
    _write_journal(journal_file, journal)
    return result


def load_alias_registry(pex_root: str | Path) -> list[dict[str, Any]]:
    from pex.projects.path_resolver import load_path_aliases
    return load_path_aliases(pex_root)


def resolve_project_path(path: str | Path, pex_root: str | Path, *, must_exist: bool = True) -> Path:
    """Public wrapper used by CLI and path-aware adapters."""
    try:
        return resolve_legacy_path(path, pex_root, must_exist=must_exist)
    except PathResolutionError as exc:
        raise MigrationError(str(exc)) from exc
