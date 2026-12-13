"""PEx project registration and read-only asset inspection."""

from pathlib import Path
import hashlib
import os
import re
import yaml

from pydantic import ValidationError
from .models import ProjectManifest
from .platform_info import apply_user_environment


VARIABLE = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")


class ProjectError(ValueError):
    pass


def platform_root(manifest_path: Path) -> Path:
    for parent in [manifest_path.parent, *manifest_path.parents]:
        if (parent / "pyproject.toml").exists():
            return parent
    return manifest_path.parent


def load_local_environment(root: Path) -> None:
    apply_user_environment()
    for env_file in (
        root / ".env.local",
        root / "config" / "local_paths.env",
    ):
        if not env_file.is_file():
            continue

        for line in env_file.read_text().splitlines():
            line = line.strip()

            if not line or line.startswith("#"):
                continue

            if line.startswith("export "):
                line = line[7:].strip()

            key, separator, value = line.partition("=")

            if not separator:
                continue

            value = value.strip().strip('"').strip("'")
            os.environ.setdefault(key.strip(), value)

    # Default to the existing reference case location.
    guidance_root = os.getenv("PHYSICS_GUIDANCE_ROOT")

    if guidance_root and not os.getenv("DATA_CENTRE_V6_CASE"):
        os.environ["DATA_CENTRE_V6_CASE"] = str(
            Path(guidance_root)
            / "CFD/DATA_CENTRE/variants/ventilated_room_v6_porous_racks"
        )


def expand_variables(value: str) -> str:
    def replace(match):
        key = match.group(1)

        if key not in os.environ:
            raise ProjectError(
                f"Required environment variable is missing: {key}"
            )

        return os.environ[key]

    return VARIABLE.sub(replace, value)


def load_project(path: str | Path):
    manifest_path = Path(path).expanduser().resolve()

    if not manifest_path.is_file():
        raise ProjectError(f"Manifest not found: {manifest_path}")

    root = platform_root(manifest_path)
    load_local_environment(root)

    try:
        raw = yaml.safe_load(
            manifest_path.read_text(encoding="utf-8")
        )

        if not isinstance(raw, dict):
            raise ProjectError("Manifest must contain a YAML mapping.")

        for asset in raw.get("assets", []):
            asset["path"] = expand_variables(str(asset["path"]))

        project = ProjectManifest.model_validate(raw)

    except (yaml.YAMLError, ValidationError, KeyError) as exc:
        raise ProjectError(str(exc)) from exc

    asset_ids = [asset.id for asset in project.assets]

    if len(asset_ids) != len(set(asset_ids)):
        raise ProjectError("Duplicate asset identifiers found.")

    study_ids = [study.id for study in project.studies]

    if len(study_ids) != len(set(study_ids)):
        raise ProjectError("Duplicate study identifiers found.")

    known_assets = set(asset_ids)

    for study in project.studies:
        if study.case_asset_id and study.case_asset_id not in known_assets:
            raise ProjectError(
                f"Study references unknown asset: {study.case_asset_id}"
            )

    return project, manifest_path.parent


def resolve_asset_path(asset_path: str, project_dir: Path) -> Path:
    path = Path(asset_path).expanduser()

    if not path.is_absolute():
        path = project_dir / path

    return path.resolve()


def sha256_path(path: Path) -> str:
    """Explicitly calculate an asset hash; large directories may take time."""
    digest = hashlib.sha256()

    if path.is_file():
        with path.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(chunk)

    elif path.is_dir():
        for item in sorted(p for p in path.rglob("*") if p.is_file()):
            digest.update(str(item.relative_to(path)).encode())

            with item.open("rb") as stream:
                for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                    digest.update(chunk)
    else:
        raise ProjectError(f"Asset does not exist: {path}")

    return digest.hexdigest()


def inspect_assets(project, project_dir: Path, hash_assets=False):
    """Inspect registered assets without modifying their source."""
    results = []

    for asset in project.assets:
        path = resolve_asset_path(asset.path, project_dir)

        item = {
            "id": asset.id,
            "kind": asset.kind,
            "path": str(path),
            "exists": path.exists(),
            "read_only": asset.read_only,
            "sha256": None,
        }

        # Hashing is opt-in to avoid unexpectedly reading multi-GB CFD cases.
        if hash_assets and path.exists():
            item["sha256"] = sha256_path(path)

        results.append(item)

    return results
