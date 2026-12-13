import os
import pytest

from pathlib import Path

from pex.core.project_registry import (
    load_project,
    ProjectError,
)


def test_reference_project_loads():
    root = Path(__file__).parents[2]

    os.environ["DATA_CENTRE_V6_CASE"] = "/tmp/example-case"

    project, _ = load_project(
        root / "examples/data_centre_v6_reference/project.yaml"
    )

    assert project.project_id == "dc-v6-reference-001"
    assert project.assets[0].read_only is True


def test_missing_environment_variable(tmp_path):
    manifest = tmp_path / "project.yaml"

    manifest.write_text("""
schema_version: '0.1'
project_id: test
name: Test
units:
  length: m
  mass: kg
  time: s
  temperature: K
coordinate_frame:
  id: xyz
  axes: [X, Y, Z]
  handedness: right
assets:
  - id: test-case
    kind: solver_case
    path: '${PIE_TEST_UNSET}'
    read_only: true
studies: []
""")

    os.environ.pop("PIE_TEST_UNSET", None)

    with pytest.raises(ProjectError):
        load_project(manifest)
