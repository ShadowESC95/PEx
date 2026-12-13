from __future__ import annotations

import json
from pathlib import Path

import pytest

from pex.projects.path_resolver import (
    PathResolutionError,
    find_pex_root,
    legacy_path_for_canonical,
    resolve_legacy_path,
)


def _root(tmp_path: Path, aliases: list[dict]) -> Path:
    root = tmp_path / "PEx"
    (root / "src" / "pex").mkdir(parents=True)
    (root / "config").mkdir()
    (root / "config" / "path-aliases.json").write_text(json.dumps({"aliases": aliases}), encoding="utf-8")
    return root


def test_alias_resolves_moved_path_and_longest_prefix_wins(tmp_path):
    root = _root(
        tmp_path,
        [
            {"legacy_prefix": "/old/PEx", "canonical_path": "."},
            {"legacy_prefix": "/old/PEx/CFD/CASE", "canonical_path": "examples/case"},
        ],
    )
    (root / "examples" / "case" / "system").mkdir(parents=True)
    assert resolve_legacy_path("/old/PEx/CFD/CASE/system", root) == (root / "examples/case/system").resolve()


def test_existing_path_is_never_shadowed_by_an_alias(tmp_path):
    root = _root(tmp_path, [{"legacy_prefix": str(tmp_path / "PEx" / "real"), "canonical_path": "elsewhere"}])
    (root / "real").mkdir()
    (root / "elsewhere").mkdir()
    assert resolve_legacy_path("real", root) == (root / "real").resolve()


def test_missing_path_without_alias_raises_unless_optional(tmp_path):
    root = _root(tmp_path, [])
    with pytest.raises(PathResolutionError):
        resolve_legacy_path("/nowhere/case", root)
    assert resolve_legacy_path("missing", root, must_exist=False) == (root / "missing").resolve()


def test_alias_target_cannot_escape_the_root(tmp_path):
    root = _root(tmp_path, [{"legacy_prefix": "/old", "canonical_path": "../outside"}])
    with pytest.raises(PathResolutionError):
        resolve_legacy_path("/old/case", root)


def test_canonical_path_maps_back_to_its_legacy_location(tmp_path):
    root = _root(tmp_path, [{"legacy_prefix": "/old/PEx/CFD/CASE", "canonical_path": "examples/case"}])
    assert legacy_path_for_canonical(root / "examples/case/workspace", root) == Path("/old/PEx/CFD/CASE/workspace").resolve()
    assert legacy_path_for_canonical(root / "src", root) is None


def test_find_pex_root_walks_up_from_a_nested_path(tmp_path):
    root = _root(tmp_path, [])
    nested = root / "projects" / "demo"
    nested.mkdir(parents=True)
    assert find_pex_root(nested) == root.resolve()
    assert find_pex_root(tmp_path) is None
