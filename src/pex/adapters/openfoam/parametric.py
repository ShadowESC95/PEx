"""PEx parametric study preparation for OpenFOAM."""

from __future__ import annotations

import hashlib
import json
import math
import re
import shutil
import subprocess

from datetime import datetime, timezone
from pathlib import Path

import yaml

from pex.adapters.openfoam.adapter import OpenFOAMError
from pex.adapters.openfoam.run_manager import (
    inspect_results,
    prepare_restart,
)


class ParametricStudyError(Exception):
    """Invalid parametric study or failed study preparation."""


ENTRY = "boundaryField/coldAisleSupply/value"
VECTOR_PATTERN = re.compile(
    r"uniform\s*\(\s*"
    r"([-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?)\s+"
    r"([-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?)\s+"
    r"([-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?)\s*\)"
)


def parse_uniform_vector(output: str) -> tuple[float, float, float]:
    """Parse a uniform OpenFOAM vector from foamDictionary output."""

    match = VECTOR_PATTERN.search(output)

    if not match:
        raise ParametricStudyError(
            f"Could not parse a uniform vector from: {output[:300]}"
        )

    return tuple(float(match.group(i)) for i in range(1, 4))


def load_velocity_study(study_file: str | Path) -> dict:
    """Load and validate a supply-velocity study YAML file."""

    path = Path(study_file).expanduser().resolve()

    if not path.is_file():
        raise ParametricStudyError(f"Study file not found: {path}")

    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise ParametricStudyError(f"Invalid study YAML: {exc}") from exc

    if not isinstance(raw, dict) or not isinstance(raw.get("study"), dict):
        raise ParametricStudyError(
            "Study YAML must contain a top-level 'study' mapping."
        )

    study = raw["study"]

    study_id = study.get("id")
    if not isinstance(study_id, str) or not re.fullmatch(
        r"[a-z][a-z0-9_]{2,63}", study_id
    ):
        raise ParametricStudyError(
            "Study id must use 3-64 lowercase letters, digits or underscores "
            "and start with a letter."
        )

    try:
        end_time = float(study["end_time"])
        reserve_gib = float(study.get("reserve_gib", 4.0))
    except (KeyError, TypeError, ValueError) as exc:
        raise ParametricStudyError(
            "Study must define a numeric end_time and reserve_gib."
        ) from exc

    if not math.isfinite(end_time) or end_time <= 0:
        raise ParametricStudyError("end_time must be finite and positive.")

    if not math.isfinite(reserve_gib) or reserve_gib < 4.0:
        raise ParametricStudyError(
            "reserve_gib must be finite and at least 4.0."
        )

    parameter = study.get("parameter")
    if parameter != "supply_velocity_m_s":
        raise ParametricStudyError(
            "This first implementation supports only "
            "supply_velocity_m_s."
        )

    variants = study.get("variants")
    if not isinstance(variants, list) or not 2 <= len(variants) <= 5:
        raise ParametricStudyError(
            "Define between two and five study variants."
        )

    validated_variants = []
    variant_ids = set()

    for item in variants:
        if not isinstance(item, dict):
            raise ParametricStudyError("Each variant must be a mapping.")

        variant_id = item.get("id")

        if not isinstance(variant_id, str) or not re.fullmatch(
            r"[a-z][a-z0-9_]{1,31}", variant_id
        ):
            raise ParametricStudyError(
                "Variant ids must use lowercase letters, digits or "
                "underscores and start with a letter."
            )

        if variant_id in variant_ids:
            raise ParametricStudyError(
                f"Duplicate variant id: {variant_id}"
            )

        variant_ids.add(variant_id)

        try:
            velocity = float(item["value_m_s"])
        except (KeyError, TypeError, ValueError) as exc:
            raise ParametricStudyError(
                f"Variant {variant_id} requires numeric value_m_s."
            ) from exc

        if not math.isfinite(velocity) or velocity <= 0:
            raise ParametricStudyError(
                f"Variant {variant_id} velocity must be finite and positive."
            )

        validated_variants.append({
            "id": variant_id,
            "value_m_s": velocity,
        })

    if "baseline" not in variant_ids:
        raise ParametricStudyError(
            "A variant with id 'baseline' is required."
        )

    engineering_metrics = study.get("engineering_metrics", True)
    if not isinstance(engineering_metrics, bool):
        raise ParametricStudyError(
            "engineering_metrics must be true or false."
        )

    return {
        "id": study_id,
        "description": str(study.get("description", "")),
        "parameter": parameter,
        "end_time": end_time,
        "reserve_gib": reserve_gib,
        "engineering_metrics": engineering_metrics,
        "variants": validated_variants,
        "study_file": str(path),
    }


def _foam_dictionary(executable: str, field: Path, set_value: str | None = None):
    command = [
        executable,
        str(field),
        "-entry",
        ENTRY,
    ]

    if set_value is None:
        command.append("-value")
    else:
        command.extend(["-set", set_value])

    result = subprocess.run(
        command,
        capture_output=True,
        text=True,
        check=False,
    )

    if result.returncode != 0:
        raise ParametricStudyError(
            f"foamDictionary failed for {field}:\n"
            f"{result.stderr[-2000:]}"
        )

    return result.stdout + "\n" + result.stderr


def read_supply_velocity(field: Path, executable: str | None = None) -> float:
    """Read the Y component of the cold-aisle supply velocity."""

    executable = executable or shutil.which("foamDictionary")

    if not executable:
        raise ParametricStudyError("foamDictionary executable not found.")

    output = _foam_dictionary(executable, field)
    vector = parse_uniform_vector(output)

    if abs(vector[0]) > 1e-12 or abs(vector[2]) > 1e-12:
        raise ParametricStudyError(
            "Expected supply velocity in the Y direction only; "
            f"found vector {vector}."
        )

    return vector[1]


def set_supply_velocity(
    field: Path,
    velocity: float,
    executable: str | None = None,
) -> None:
    """Set the supply velocity on an isolated field copy and verify it."""

    if not math.isfinite(velocity) or velocity <= 0:
        raise ParametricStudyError("Supply velocity must be positive and finite.")

    executable = executable or shutil.which("foamDictionary")

    if not executable:
        raise ParametricStudyError("foamDictionary executable not found.")

    value = f"uniform (0 {velocity:.12g} 0)"
    _foam_dictionary(executable, field, value)

    actual = read_supply_velocity(field, executable)

    if not math.isclose(actual, velocity, rel_tol=1e-9, abs_tol=1e-10):
        raise ParametricStudyError(
            f"Velocity verification failed: requested {velocity}, "
            f"read back {actual}."
        )


def _fixed_physics_snapshot(fv_models: Path) -> dict:
    """Verify and record the rack heat and porous resistance baseline."""

    if not fv_models.is_file():
        raise ParametricStudyError(f"Missing fvModels: {fv_models}")

    text = fv_models.read_text(encoding="utf-8")

    heat_count = len(re.findall(r"(?m)^\s*type\s+heatSource\s*;", text))
    porous_count = len(
        re.findall(r"(?m)^\s*type\s+porosityForce\s*;", text)
    )
    darcy_count = len(
        re.findall(r"(?m)^\s*type\s+DarcyForchheimer\s*;", text)
    )

    heat_values = [
        float(value)
        for value in re.findall(r"(?m)^\s*Q\s+([0-9.eE+-]+)\s*;", text)
    ]

    d_values = re.findall(
        r"(?m)^\s*d\s*\(\s*([^)]+)\s*\)\s*;", text
    )
    f_values = re.findall(
        r"(?m)^\s*f\s*\(\s*([^)]+)\s*\)\s*;", text
    )

    if (
        heat_count != 6
        or porous_count != 6
        or darcy_count != 6
        or len(heat_values) != 6
        or len(d_values) != 6
        or len(f_values) != 6
    ):
        raise ParametricStudyError(
            "The active fvModels does not match the expected six-rack "
            "heat-source and DarcyForchheimer configuration."
        )

    if any(not math.isclose(q, 1000.0) for q in heat_values):
        raise ParametricStudyError(
            "Expected six unchanged 1000 W rack heat sources."
        )

    def parse_coefficients(value: str) -> list[float]:
        return [float(part) for part in value.split()]

    d_vectors = [parse_coefficients(value) for value in d_values]
    f_vectors = [parse_coefficients(value) for value in f_values]

    expected_d = [1.54e8, 1.54e8, 1.54e7]
    zero_f = [0.0, 0.0, 0.0]

    for vector in d_vectors:
        if len(vector) != 3 or any(
            not math.isclose(a, b, rel_tol=1e-9)
            for a, b in zip(vector, expected_d)
        ):
            raise ParametricStudyError(
                "Rack Darcy coefficients differ from the inspected baseline."
            )

    for vector in f_vectors:
        if len(vector) != 3 or any(abs(value) > 1e-15 for value in vector):
            raise ParametricStudyError(
                "Rack Forchheimer coefficients are not all zero."
            )

    digest = hashlib.sha256(fv_models.read_bytes()).hexdigest()

    return {
        "rack_count": 6,
        "heat_sources": 6,
        "heat_source_w_each": 1000.0,
        "total_rack_heat_w": sum(heat_values),
        "porosity_models": 6,
        "darcy_coefficients_m2": expected_d,
        "forchheimer_coefficients_m": zero_f,
        "fvModels_sha256": digest,
    }



def activate_engineering_measurements(system: Path) -> list[str]:
    """Activate rack, thermal and native rack-phi measurements.

    Existing matching PEx dictionaries and an existing functions block
    are reused. This supports restart cases prepared from an already
    instrumented baseline.
    """

    system = Path(system)

    sources = {
        "functions.allRackMetrics": "functions.pexRackMetrics",
        "functions.thermalBoundary": "functions.pexThermalBoundary",
        "functions.rackPhiCV": "functions.pexRackPhiCV",
        "functions.rackPhiDirectional": "functions.pexRackPhiDirectional",
    }
    control_dict = system / "controlDict"

    for name in [*sources, "controlDict"]:
        item = system / name
        if not item.is_file():
            raise ParametricStudyError(
                f"Required engineering configuration missing: {item}"
            )

    def remove_header(content: str, source: Path) -> str:
        cleaned, count = re.subn(
            r"\AFoamFile\s*\{[^{}]*\}\s*",
            "",
            content,
            count=1,
            flags=re.S,
        )
        if count != 1:
            raise ParametricStudyError(
                f"Cannot safely process FoamFile header: {source}"
            )
        return cleaned

    output_texts = {}

    for source_name, output_name in sources.items():
        source = system / source_name
        content = remove_header(
            source.read_text(encoding="utf-8"), source
        )

        if source_name == "functions.allRackMetrics":
            content, replacements = re.subn(
                r'fields\s*\(\s*U\s+T\s+p\s+p_rgh\s+"mag\(U\)"\s+"mag\(Uz\)"\s*\)\s*;',
                "fields (U T p p_rgh);",
                content,
            )
            if replacements != 6:
                raise ParametricStudyError(
                    "Expected six rack metrics field lists; "
                    f"found and updated {replacements}."
                )

        elif source_name == "functions.rackPhiCV":
            count = len(re.findall(
                r"(?m)^\s*rack[1-6]BoundaryFlux\s*$", content
            ))
            if count != 6 or len(re.findall(
                r"(?m)^\s*fields\s*\(\s*phi\s*\)\s*;", content
            )) != 6:
                raise ParametricStudyError(
                    "Rack aggregate phi dictionary must contain six "
                    "orientedSum(phi) measurements."
                )

        elif source_name == "functions.rackPhiDirectional":
            count = len(re.findall(
                r"(?m)^\s*rack[1-6]_(?:xMin|xMax|yMin|yMax|zMin|zMax)Flux\s*$",
                content,
            ))
            if count != 36 or len(re.findall(
                r"(?m)^\s*fields\s*\(\s*phi\s*\)\s*;", content
            )) != 36:
                raise ParametricStudyError(
                    "Rack directional phi dictionary must contain 36 "
                    "orientedSum(phi) measurements."
                )

        output_texts[output_name] = content

    # Cases instrumented by earlier PEx releases hold the same dictionaries
    # under a "functions.pie*" name. Keep using that name in such a case so a
    # restart does not include each function object twice.
    existing_control = control_dict.read_text(encoding="utf-8")

    def _name_in_case(name: str) -> str:
        former = "functions.pie" + name.removeprefix("functions.pex")
        if (system / former).is_file() and f'#include "{former}"' in existing_control:
            return former
        return name

    output_texts = {_name_in_case(name): text for name, text in output_texts.items()}

    # Validate any existing output before writing anything.
    for output_name, content in output_texts.items():
        output = system / output_name
        if output.exists():
            if output.read_text(encoding="utf-8").strip() != content.strip():
                raise ParametricStudyError(
                    f"Existing engineering dictionary differs from "
                    f"the source: {output}"
                )

    control_text = control_dict.read_text(encoding="utf-8")
    include_names = list(output_texts)

    pattern = re.compile(
        r"(?ms)^functions\s*\{\s*\n(.*?)^\}"
    )
    matches = list(pattern.finditer(control_text))

    if len(matches) > 1:
        raise ParametricStudyError(
            "controlDict contains multiple functions blocks."
        )

    if matches:
        match = matches[0]
        body = match.group(1)
        additions = [
            f'    #include "{name}"'
            for name in include_names
            if f'#include "{name}"' not in body
        ]

        if additions:
            updated_body = body.rstrip() + "\n" + "\n".join(additions) + "\n"
            control_text = (
                control_text[:match.start(1)]
                + updated_body
                + control_text[match.end(1):]
            )
    else:
        if re.search(r"(?m)^\s*functions\s*\{", control_text):
            raise ParametricStudyError(
                "Found a functions block in an unsupported layout; "
                "refusing to alter controlDict."
            )

        block = "\n\nfunctions\n{\n"
        block += "\n".join(
            f'    #include "{name}"' for name in include_names
        )
        block += "\n}\n"
        control_text = control_text.rstrip() + block

    for output_name, content in output_texts.items():
        output = system / output_name
        if not output.exists():
            output.write_text(content, encoding="utf-8")

    control_dict.write_text(control_text, encoding="utf-8")
    return include_names


def prepare_velocity_study(
    base_run: str | Path,
    study_file: str | Path,
    runs_root: str | Path,
) -> dict:
    """Prepare isolated supply-velocity variants from a validated run."""

    base = Path(base_run).expanduser().resolve()
    root = Path(runs_root).expanduser().resolve()

    if not base.is_dir():
        raise ParametricStudyError(f"Base run directory not found: {base}")

    config = load_velocity_study(study_file)

    base_results = inspect_results(base)["report"]

    if not base_results["validated_completion"]:
        raise ParametricStudyError(
            "Base run has not passed completion validation."
        )

    latest_time = base_results["latest_written_time"]
    if latest_time is None:
        raise ParametricStudyError("Base run has no written time directory.")

    latest_dir = max(
        (
            item for item in base.iterdir()
            if item.is_dir()
            and _is_time_directory(item.name)
        ),
        key=lambda item: float(item.name),
    )

    source_velocity = read_supply_velocity(latest_dir / "U")
    baseline = next(
        item for item in config["variants"]
        if item["id"] == "baseline"
    )

    if not math.isclose(
        source_velocity,
        baseline["value_m_s"],
        rel_tol=1e-9,
        abs_tol=1e-10,
    ):
        raise ParametricStudyError(
            "Baseline variant does not match the source run. "
            f"Source={source_velocity} m/s; "
            f"study baseline={baseline['value_m_s']} m/s."
        )

    fixed_physics = _fixed_physics_snapshot(
        base / "constant" / "fvModels"
    )

    study_dir = root / "studies" / config["id"]

    if study_dir.exists():
        raise ParametricStudyError(
            f"Study output already exists: {study_dir}. "
            "Choose a new study id to avoid overwriting runs."
        )

    study_dir.mkdir(parents=True, exist_ok=False)
    prepared_runs = []

    try:
        for variant in config["variants"]:
            result = prepare_restart(
                base,
                study_dir,
                config["end_time"],
                config["reserve_gib"],
            )

            run_dir = Path(result["run_dir"])
            field = run_dir / latest_dir.name / "U"

            set_supply_velocity(field, variant["value_m_s"])

            enabled_function_dictionaries = []
            if config["engineering_metrics"]:
                enabled_function_dictionaries = (
                    activate_engineering_measurements(run_dir / "system")
                )

            copied_fixed_physics = _fixed_physics_snapshot(
                run_dir / "constant" / "fvModels"
            )

            if (
                copied_fixed_physics["fvModels_sha256"]
                != fixed_physics["fvModels_sha256"]
            ):
                raise ParametricStudyError(
                    "Rack heat or porous model changed in variant copy."
                )

            metadata_path = run_dir / "run.json"
            metadata = json.loads(
                metadata_path.read_text(encoding="utf-8")
            )

            metadata.update({
                "study_id": config["id"],
                "variant_id": variant["id"],
                "study_parameter": config["parameter"],
                "study_value": variant["value_m_s"],
                "study_units": "m/s",
                "study_source_run": str(base),
                "fixed_physics": fixed_physics,
                "engineering_metrics_enabled": config["engineering_metrics"],
                "enabled_function_dictionaries": enabled_function_dictionaries,
            })

            metadata_path.write_text(
                json.dumps(metadata, indent=2),
                encoding="utf-8",
            )

            prepared_runs.append({
                "variant_id": variant["id"],
                "supply_velocity_m_s": variant["value_m_s"],
                "run_id": result["run_id"],
                "run_dir": str(run_dir),
                "initial_copy_bytes": result["initial_copy_bytes"],
            })

        study_manifest = {
            "schema_version": "1.0",
            "study_id": config["id"],
            "description": config["description"],
            "created_utc": datetime.now(timezone.utc).isoformat(),
            "source_run": str(base),
            "source_latest_time": latest_time,
            "target_end_time": config["end_time"],
            "parameter": config["parameter"],
            "fixed_physics": fixed_physics,
            "engineering_metrics_enabled": config["engineering_metrics"],
            "state": "prepared",
            "variants": prepared_runs,
        }

        manifest_path = study_dir / "study.json"
        manifest_path.write_text(
            json.dumps(study_manifest, indent=2),
            encoding="utf-8",
        )

    except Exception:
        shutil.rmtree(study_dir, ignore_errors=True)
        raise

    return {
        "study_dir": str(study_dir),
        "manifest": str(manifest_path),
        "study": study_manifest,
    }


def _is_time_directory(name: str) -> bool:
    try:
        return math.isfinite(float(name))
    except ValueError:
        return False
