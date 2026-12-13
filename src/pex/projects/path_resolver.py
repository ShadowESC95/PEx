"""Resolve historical PEx paths through a project-root alias registry.

The resolver deliberately preserves original paths in source manifests.  It
provides a separate compatibility layer so migrations do not have to rewrite
historical solver logs, study lineage, or provenance records.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any


class PathResolutionError(ValueError):
    """Raised when a path alias is invalid or cannot be resolved."""


def _normalise(path: str | Path) -> Path:
    value = os.path.expandvars(str(path))
    return Path(value).expanduser().resolve(strict=False)


def load_path_aliases(pex_root: str | Path) -> list[dict[str, Any]]:
    root = Path(pex_root).expanduser().resolve()
    alias_file = root / "config" / "path-aliases.json"
    if not alias_file.is_file():
        return []
    try:
        data = json.loads(alias_file.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise PathResolutionError(f"Cannot read path alias registry {alias_file}: {exc}") from exc
    if not isinstance(data, dict) or not isinstance(data.get("aliases", []), list):
        raise PathResolutionError(f"Invalid path alias registry: {alias_file}")
    aliases: list[dict[str, Any]] = []
    for item in data.get("aliases", []):
        if not isinstance(item, dict) or not item.get("legacy_prefix") or not item.get("canonical_path"):
            continue
        aliases.append(item)
    return sorted(aliases, key=lambda x: len(str(x["legacy_prefix"])), reverse=True)


def resolve_legacy_path(
    path: str | Path,
    pex_root: str | Path,
    *,
    must_exist: bool = True,
) -> Path:
    """Resolve an absolute or root-relative path, applying the longest alias.

    Existing paths always win.  Aliases are applied only after a direct lookup
    fails, preventing a compatibility mapping from shadowing a real asset.
    """
    root = Path(pex_root).expanduser().resolve()
    raw = Path(os.path.expandvars(str(path))).expanduser()
    direct = (raw if raw.is_absolute() else root / raw).resolve(strict=False)
    if direct.exists():
        return direct

    aliases = load_path_aliases(root)
    candidate = _normalise(raw if raw.is_absolute() else root / raw)
    for item in aliases:
        prefix = _normalise(str(item["legacy_prefix"]))
        try:
            suffix = candidate.relative_to(prefix)
        except ValueError:
            continue
        canonical_rel = Path(str(item["canonical_path"]))
        if canonical_rel.is_absolute() or ".." in canonical_rel.parts:
            raise PathResolutionError(f"Unsafe canonical alias target: {canonical_rel}")
        resolved = (root / canonical_rel / suffix).resolve(strict=False)
        if must_exist and not resolved.exists():
            continue
        return resolved

    if must_exist:
        raise PathResolutionError(f"Path does not exist and no matching PEx path alias was found: {path}")
    return direct


def legacy_path_for_canonical(
    canonical_path: str | Path,
    pex_root: str | Path,
) -> Path | None:
    """Return the longest registered legacy prefix for a canonical path.

    Used to reinterpret relative manifest paths written before a workspace was
    moved.  The returned path need not exist.
    """
    root = Path(pex_root).expanduser().resolve()
    candidate = _normalise(canonical_path)
    matches: list[tuple[int, Path, Path]] = []
    for item in load_path_aliases(root):
        canonical_rel = Path(str(item["canonical_path"]))
        if canonical_rel.is_absolute() or ".." in canonical_rel.parts:
            continue
        canonical_prefix = (root / canonical_rel).resolve(strict=False)
        try:
            suffix = candidate.relative_to(canonical_prefix)
        except ValueError:
            continue
        matches.append((len(str(canonical_prefix)), _normalise(str(item["legacy_prefix"])), suffix))
    if not matches:
        return None
    _, legacy_prefix, suffix = max(matches, key=lambda row: row[0])
    return (legacy_prefix / suffix).resolve(strict=False)


def find_pex_root(path: str | Path) -> Path | None:
    """Find the PEx root by walking upward from a project or asset path."""
    candidate = Path(path).expanduser().resolve(strict=False)
    if candidate.is_file():
        candidate = candidate.parent
    for parent in (candidate, *candidate.parents):
        if (parent / "src" / "pex").is_dir() and (parent / "config").is_dir():
            return parent
    return None
