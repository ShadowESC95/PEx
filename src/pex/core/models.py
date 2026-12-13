"""PEx shared engineering project models."""

from typing import Literal
from pydantic import BaseModel, ConfigDict, Field


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Units(StrictModel):
    length: Literal["m"]
    mass: Literal["kg"]
    time: Literal["s"]
    temperature: Literal["K"]


class CoordinateFrame(StrictModel):
    id: str
    axes: list[str] = Field(min_length=3, max_length=3)
    handedness: Literal["right"]


class Asset(StrictModel):
    id: str
    kind: Literal[
        "geometry", "mesh", "solver_case",
        "ifc", "result", "document"
    ]
    path: str
    read_only: bool = False
    source_hash: str | None = None


class Study(StrictModel):
    id: str
    name: str
    type: Literal[
        "steady", "transient", "parametric",
        "mesh_sensitivity", "coupled"
    ]
    solver: str
    case_asset_id: str | None = None
    notes: list[str] = Field(default_factory=list)


class ProjectManifest(StrictModel):
    schema_version: str
    project_id: str
    name: str
    description: str = ""
    units: Units
    coordinate_frame: CoordinateFrame
    assets: list[Asset]
    studies: list[Study]
