"""Data Centre v6 reference-project review extension.

This is an optional example provider. The PEx core review engine remains
project-neutral and discovers this module through its entry-point registry.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any


def review_data_centre_v6(
    *, project_root: Path, run_dir: Path | None = None, reserve_gib: float = 4.0
) -> dict[str, Any] | None:
    """Return Data Centre-specific checks only for the imported example project."""
    manifest_path = project_root / "import" / "import-manifest.json"
    if not manifest_path.is_file():
        return None
    try:
        import json
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    importer = str(manifest.get("importer", "")).casefold()
    source_case = str(manifest.get("source_case", "")).casefold()
    if "data centre v6" not in importer and "ventilated_room_v6_porous_racks" not in source_case:
        return None
    from pex.projects.design_review import review_design_project

    result = review_design_project(
        project_root,
        run_dir=run_dir,
        reserve_gib=reserve_gib,
        write_report=False,
    )
    mapping = {
        "project": "define",
        "resources": "solve",
        "geometry": "model",
        "physics": "physics",
        "mesh": "mesh",
        "solver": "solve",
        "execution": "solve",
        "results": "verify",
        "delivery": "deliver",
    }
    stages = []
    for stage in result.get("stages", []):
        target = mapping.get(stage.get("id"), "define")
        checks = []
        for item in stage.get("checks", []):
            check = dict(item)
            check["code"] = f"datacentre-{check.get('code', 'check')}"
            check["message"] = f"[Data Centre v6 example] {check.get('message', '')}"
            checks.append(check)
        if checks:
            stages.append({"id": stage.get("id"), "target_stage": target, "checks": checks})
    return {"provider": "data-centre-v6-reference", "stages": stages}
