"""Local workspace persistence and validation for PEx Desktop."""
from __future__ import annotations
import json, os, re, tempfile, uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

WORKSPACE_FILENAME = "pex-workspace.json"
LEGACY_WORKSPACE_FILENAME = "pie-workspace.json"
SCHEMA_VERSION = 1

def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()

def new_project_document(name: str = "Untitled engineering project") -> dict[str, Any]:
    now = utc_now()
    return {
        "schema_version": SCHEMA_VERSION, "id": str(uuid.uuid4()),
        "created_utc": now, "updated_utc": now,
        "project": {"name": name, "description": "", "discipline": "General engineering", "application": "Engineering design and analysis", "study_type": "Not selected", "units": "SI", "owner": ""},
        "brief": {"problem_statement": "", "objectives": "", "deliverables": "", "acceptance_criteria": "", "operating_conditions": "", "assumptions": "", "data_sources": []},
        "geometry": {"source_type": "Not selected", "source_path": "", "units": "m", "length_m": 0.0, "width_m": 0.0, "height_m": 0.0, "equipment": []},
        "regions": [],
        "boundaries": [],
        "mesh": {"engine": "Not selected", "global_size_m": 0.0, "minimum_size_m": 0.0, "growth_rate": 1.2, "boundary_layers": 0, "first_layer_height_m": 0.0, "curvature_refinement": False, "quality_target": "Balanced", "strategy_checks": ["Refine geometric details and narrow features relevant to the objective", "Resolve material, region and interface transitions", "Refine near loads, sources and boundary-condition application zones", "Check mesh quality metrics appropriate to the discretisation", "Perform mesh sensitivity or grid-independence checks"]},
        "physics": {"models": [], "turbulence_model": "Not selected", "buoyancy_model": "Off", "radiation_model": "Off", "porous_media_model": "None", "gravity_m_s2": 0.0, "reference_temperature_K": 293.15},
        "solver": {"engine": "Not selected", "solver": "Not selected", "run_mode": "Not selected", "start_time_s": 0.0, "end_time_s": 0.0, "time_step_s": 0.0, "write_interval_s": 0.0, "maximum_iterations": 0, "absolute_tolerance": 1e-8, "relative_tolerance": 1e-4, "parallel": False, "cores": 1},
        "verification": {"mass_balance_tolerance_percent": 1.0, "energy_balance_tolerance_percent": 2.0, "required_checks": ["Geometry integrity and region connectivity", "Boundary-condition completeness and dimensional consistency", "Mesh quality and topology", "Numerical convergence or solver stability", "Global conservation / balance checks where applicable", "Energy / power balance where applicable", "Material or constitutive response bounds", "Physical plausibility and range checks", "Sensitivity to key assumptions and inputs", "Comparison against measurements or trusted benchmark"]},
        "results": {"files": []},
        "integration": {"solver_handoff_state": "Not generated", "notes": "Structured GUI project definition. Solver handoff requires adapter mapping and validation."},
    }

@dataclass(frozen=True)
class ValidationItem:
    severity: str
    stage: str
    code: str
    message: str
    action: str

class WorkspaceError(RuntimeError):
    pass

class ProjectWorkspace:
    def __init__(self, root: Path, document: dict[str, Any] | None = None):
        self.root = Path(root).expanduser().resolve()
        self.file = self.root / WORKSPACE_FILENAME
        self.document = document or new_project_document(self.root.name)

    @classmethod
    def create(cls, root: Path, name: str, template: str = "general") -> "ProjectWorkspace":
        root = Path(root).expanduser().resolve(); root.mkdir(parents=True, exist_ok=True)
        document = new_project_document(name)
        workspace = cls(root, document)
        if workspace.file.exists(): raise WorkspaceError(f"Workspace already exists: {workspace.file}")
        workspace.save()
        try:
            # Keep the actual directory convention in one shared service used by
            # both the GUI and CLI. Existing workspaces are never rearranged here.
            from pex.projects.layout import apply_project_layout, normalise_template
            key = normalise_template(template)
            discipline_by_template = {
                "general": "General engineering", "cad": "CAD / BIM", "cfd": "Thermal / fluids",
                "thermal": "Thermal / fluids", "mechanical": "Mechanical / structural",
                "electrical": "Electromagnetics", "electromagnetics": "Electromagnetics",
                "process": "Chemical / process", "acoustics": "Acoustics", "multiphysics": "Multiphysics",
            }
            workspace.document["project"]["discipline"] = discipline_by_template[key]
            apply_project_layout(root, template=key)
            workspace.save()
        except (OSError, ValueError) as exc:
            workspace.file.unlink(missing_ok=True)
            raise WorkspaceError(f"Cannot initialise project folder layout: {exc}") from exc
        return workspace

    @classmethod
    def open(cls, root: Path) -> "ProjectWorkspace":
        root = Path(root).expanduser().resolve(); file = root / WORKSPACE_FILENAME
        if not file.is_file():
            legacy_file = root / LEGACY_WORKSPACE_FILENAME
            if legacy_file.is_file():
                file = legacy_file
        if not file.is_file(): raise WorkspaceError(f"No {WORKSPACE_FILENAME} found in {root}")
        try: document = json.loads(file.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc: raise WorkspaceError(f"Cannot read workspace: {exc}") from exc
        if not isinstance(document, dict) or document.get("schema_version") != SCHEMA_VERSION:
            raise WorkspaceError("Unsupported or invalid PEx workspace schema.")
        return cls(root, document)

    def save(self) -> Path:
        self.root.mkdir(parents=True, exist_ok=True); self.document["updated_utc"] = utc_now()
        payload = json.dumps(self.document, indent=2, ensure_ascii=False, allow_nan=False)
        tmp_name = None
        try:
            with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=self.root, prefix=".pie-workspace.", suffix=".tmp", delete=False) as handle:
                tmp_name = handle.name; handle.write(payload); handle.flush(); os.fsync(handle.fileno())
            os.replace(tmp_name, self.file)
        except OSError as exc:
            if tmp_name:
                try: Path(tmp_name).unlink(missing_ok=True)
                except OSError: pass
            raise WorkspaceError(f"Cannot save workspace: {exc}") from exc
        return self.file

    def validate(self) -> list[ValidationItem]:
        d = self.document; findings: list[ValidationItem] = []
        def add(severity, stage, code, message, action):
            findings.append(ValidationItem(severity, stage, code, message, action))
        p = d.get("project", {})
        if not str(p.get("name", "")).strip(): add("error", "Project brief", "PROJECT_NAME", "Project name is missing.", "Enter a project name.")
        brief = d.get("brief", {})
        if not str(brief.get("problem_statement", "")).strip(): add("warning", "Project brief", "BRIEF_EMPTY", "The engineering problem has not been described.", "Describe the system, design question and intended use.")
        if not str(brief.get("objectives", "")).strip(): add("warning", "Project brief", "OBJECTIVES_EMPTY", "No measurable objectives are defined.", "Add objectives and acceptance criteria.")
        g = d.get("geometry", {})
        dims = [g.get(k) for k in ("length_m", "width_m", "height_m")]
        if not all(isinstance(v, (int, float)) and v > 0 for v in dims): add("error", "Geometry", "GEOMETRY_DIMENSIONS", "All envelope dimensions must be positive.", "Enter positive length, width and height in metres.")
        equipment = g.get("equipment", []); names = [str(x.get("name", "")).strip() for x in equipment if isinstance(x, dict)]
        if len(names) != len(set(names)): add("error", "Geometry", "EQUIPMENT_DUPLICATE", "Equipment names must be unique.", "Rename duplicate equipment items.")
        for item in equipment:
            if not str(item.get("name", "")).strip(): add("error", "Geometry", "EQUIPMENT_NAME", "An equipment record has no name.", "Name every equipment item.")
            if not isinstance(item.get("quantity", 1), (int, float)) or item.get("quantity", 1) < 1: add("error", "Geometry", "EQUIPMENT_QUANTITY", f"Equipment '{item.get('name', 'unnamed')}' has an invalid quantity.", "Set quantity to a positive whole number.")
            for key, label in (("power_w", "power"), ("airflow_m3_s", "airflow")):
                value = item.get(key, 0)
                if not isinstance(value, (int, float)) or value < 0: add("error", "Geometry", "EQUIPMENT_VALUE", f"Equipment '{item.get('name', 'unnamed')}' has invalid {label}.", "Use a non-negative numeric value in the displayed units.")
        source_path = str(g.get("source_path", "")).strip()
        if source_path:
            candidate = Path(source_path).expanduser()
            if not candidate.is_absolute(): candidate = self.root / candidate
            if not candidate.exists(): add("warning", "Geometry", "GEOMETRY_SOURCE_MISSING", "The geometry or case source path does not currently exist.", "Check the file path or relink the source data.")
        if not equipment: add("info", "Geometry", "EQUIPMENT_EMPTY", "No HVAC equipment, fans, racks or heat sources have been added.", "Add the physical equipment that belongs in this model.")
        regions = d.get("regions", []); region_names = [str(x.get("name", "")).strip() for x in regions if isinstance(x, dict)]
        if not regions: add("error", "Regions & boundaries", "REGIONS_EMPTY", "No physical regions are defined.", "Define at least one fluid, solid or porous region.")
        if len(region_names) != len(set(region_names)): add("error", "Regions & boundaries", "REGION_DUPLICATE", "Region names must be unique.", "Rename duplicate regions.")
        for region in regions:
            if not str(region.get("name", "")).strip(): add("error", "Regions & boundaries", "REGION_NAME", "A physical region has no name.", "Name every fluid, solid or porous region.")
            if not str(region.get("material", "")).strip(): add("warning", "Regions & boundaries", "REGION_MATERIAL", f"Region '{region.get('name', 'unnamed')}' has no material assigned.", "Assign a material or explicitly define a user material before solving.")
        valid_regions = set(region_names)
        boundary_names = [str(x.get("name", "")).strip() for x in d.get("boundaries", [])]
        if len(boundary_names) != len(set(boundary_names)): add("error", "Regions & boundaries", "BOUNDARY_DUPLICATE", "Boundary names must be unique.", "Rename duplicate boundaries.")
        for b in d.get("boundaries", []):
            if not str(b.get("name", "")).strip(): add("error", "Regions & boundaries", "BOUNDARY_NAME", "A boundary has no name.", "Name each boundary patch or interface.")
            if b.get("region") not in valid_regions: add("error", "Regions & boundaries", "BOUNDARY_REGION", f"Boundary '{b.get('name', 'unnamed')}' references an unknown region.", "Assign it to a defined region.")
            if not str(b.get("condition", "")).strip() or not str(b.get("units", "")).strip(): add("error", "Regions & boundaries", "BOUNDARY_CONDITION", f"Boundary '{b.get('name', 'unnamed')}' is missing a physical condition or units.", "Specify the physical quantity, value and units explicitly.")
        types = {str(x.get("boundary_type", "")).lower() for x in d.get("boundaries", [])}
        if not {"inlet", "outlet"}.issubset(types): add("warning", "Regions & boundaries", "INLET_OUTLET_MISSING", "The boundary set lacks an inlet or outlet.", "For ventilated flow, define inlet and outlet boundaries. Other applications may need different boundary types.")
        m = d.get("mesh", {}); size, min_size = m.get("global_size_m"), m.get("minimum_size_m")
        if not all(isinstance(v, (int, float)) and v > 0 for v in (size, min_size)): add("error", "Mesh", "MESH_SIZE", "Global and minimum mesh sizes must be positive.", "Set valid mesh sizes in metres.")
        elif min_size > size: add("error", "Mesh", "MESH_SIZE_ORDER", "Minimum mesh size cannot exceed global mesh size.", "Reduce minimum size or increase global size.")
        if not isinstance(m.get("growth_rate"), (int, float)) or m["growth_rate"] < 1: add("error", "Mesh", "MESH_GROWTH", "Mesh growth rate must be at least 1.0.", "Set a valid growth rate.")
        if not isinstance(m.get("boundary_layers", 0), int) or m.get("boundary_layers", 0) < 0: add("error", "Mesh", "MESH_LAYERS", "Boundary-layer count must be a non-negative integer.", "Set a valid number of prism / inflation layers.")
        if not d.get("physics", {}).get("models"): add("error", "Physics", "PHYSICS_EMPTY", "No physics models are selected.", "Select models appropriate to the engineering question.")
        s = d.get("solver", {})
        selected_engine = str(s.get("engine", "")).strip().lower()
        selected_solver = str(s.get("solver", "")).strip().lower()
        if selected_engine in {"", "not selected"} or selected_solver in {"", "not selected"}:
            add("error", "Solver", "SOLVER_MISSING", "Solver engine or formulation has not been selected.", "Select a supported solver configuration after the required physics and model are defined.")
        if s.get("run_mode") == "Transient" and not all(isinstance(s.get(k), (int, float)) and s[k] > 0 for k in ("time_step_s", "end_time_s")): add("error", "Solver", "TIME_CONTROLS", "Transient time step and end time must be positive.", "Set valid time controls.")
        if not d.get("verification", {}).get("required_checks"): add("warning", "Verification", "VERIFY_EMPTY", "No verification checklist is configured.", "Select checks appropriate to this analysis.")
        for dataset in d.get("brief", {}).get("data_sources", []):
            source = str(dataset.get("path", "")).strip()
            if source:
                candidate = Path(source).expanduser()
                if not candidate.is_absolute(): candidate = self.root / candidate
                if not candidate.exists(): add("warning", "Brief & data", "DATA_SOURCE_MISSING", f"Input data source '{dataset.get('name', source)}' cannot be found.", "Relink the data source or update its path.")
        result_files = d.get("results", {}).get("files", [])
        for result in result_files:
            result_path = str(result.get("path", "")).strip()
            if result_path:
                candidate = Path(result_path).expanduser()
                if not candidate.is_absolute(): candidate = self.root / candidate
                if not candidate.exists(): add("warning", "Results", "RESULT_FILE_MISSING", f"Result file '{result.get('name', result_path)}' cannot be found.", "Relink or remove the missing result attachment.")
        if not result_files: add("info", "Results", "RESULTS_EMPTY", "No result artefacts have been attached yet.", "Attach solver outputs after a simulation.")
        if not any(x.severity == "error" for x in findings): add("success", "Workflow", "STRUCTURE_VALID", "The project definition passed structural checks.", "Review assumptions and adapter support before launching a solver.")
        return findings

    def export_specification(self) -> Path:
        output = self.root / "pex-project-spec.json"
        payload = {"format": "PEx solver-neutral project specification", "schema_version": 1,
                   "exported_utc": utc_now(), "solver_executable": False,
                   "notice": "Structured specification, not a guaranteed solver input deck. A compatible adapter must map and validate each feature before execution.",
                   "project": self.document, "validation": [x.__dict__ for x in self.validate()]}
        output.write_text(json.dumps(payload, indent=2, ensure_ascii=False, allow_nan=False), encoding="utf-8")
        return output

    def write_report(self) -> Path:
        d = self.document; findings = self.validate(); g = d["geometry"]
        lines = [f"# {d['project'].get('name', 'PEx engineering project')}", "",
                 "> Generated by PEx Desktop. This describes the project definition; it does not certify simulation results.", "",
                 "## Project overview", f"- Discipline: {d['project'].get('discipline', '')}",
                 f"- Application: {d['project'].get('application', '')}", f"- Study type: {d['project'].get('study_type', '')}",
                 f"- Units: {d['project'].get('units', 'SI')}", "", "## Engineering brief",
                 d["brief"].get("problem_statement", "Not supplied."), "", "### Objectives", d["brief"].get("objectives", "Not supplied."),
                 "", "### Operating conditions and assumptions", d["brief"].get("operating_conditions", "Not supplied."),
                 d["brief"].get("assumptions", ""), "", "## Geometry and equipment",
                 f"Envelope: {g.get('length_m')} m × {g.get('width_m')} m × {g.get('height_m')} m", "",
                 "| Name | Type | Qty | Size L×W×H (m) | Power (W) | Airflow (m³/s) | Fan Δp (Pa) | Speed (rpm) |", "|---|---|---:|---:|---:|---:|---:|---:|"]
        for x in g.get("equipment", []):
            size = " × ".join(str(x.get(k, 0)) for k in ("length_m", "width_m", "height_m"))
            lines.append(f"| {x.get('name','')} | {x.get('equipment_type','')} | {x.get('quantity',1)} | {size} | {x.get('power_w',0)} | {x.get('airflow_m3_s',0)} | {x.get('pressure_rise_pa',0)} | {x.get('rotational_speed_rpm',0)} |")
        lines += ["", "## Regions", "", "| Region | Type | Material |", "|---|---|---|"]
        for x in d.get("regions", []): lines.append(f"| {x.get('name','')} | {x.get('region_type','')} | {x.get('material','')} |")
        lines += ["", "## Boundaries", "", "| Boundary | Region | Type | Condition | Value |", "|---|---|---|---|---|"]
        for x in d.get("boundaries", []): lines.append(f"| {x.get('name','')} | {x.get('region','')} | {x.get('boundary_type','')} | {x.get('condition','')} | {x.get('value','')} {x.get('units','')} |")
        lines += ["", "## Mesh", f"- Engine: {d['mesh'].get('engine')}", f"- Global size: {d['mesh'].get('global_size_m')} m", f"- Minimum size: {d['mesh'].get('minimum_size_m')} m", f"- Growth rate: {d['mesh'].get('growth_rate')}", f"- Boundary layers: {d['mesh'].get('boundary_layers')}", "", "## Physics", f"- Models: {', '.join(d['physics'].get('models', []))}", f"- Turbulence: {d['physics'].get('turbulence_model')}", f"- Buoyancy: {d['physics'].get('buoyancy_model')}", f"- Radiation: {d['physics'].get('radiation_model')}", "", "## Solver configuration", f"- Engine: {d['solver'].get('engine')}", f"- Formulation: {d['solver'].get('solver')}", f"- Run mode: {d['solver'].get('run_mode')}", f"- Parallel: {d['solver'].get('parallel')} ({d['solver'].get('cores')} cores)", "", "## Verification checklist", ""]
        for x in d.get("verification", {}).get("required_checks", []): lines.append(f"- [ ] {x}")
        lines += ["", "## Project-definition validation", "", "| Severity | Stage | Finding | Action |", "|---|---|---|---|"]
        for x in findings: lines.append(f"| {x.severity.upper()} | {x.stage} | {x.message} | {x.action} |")
        lines += ["", "## Execution status", "", "This GUI build has not translated this specification into solver-specific input or executed it.", "An adapter must validate geometry, physics, boundary conditions and numerical controls before execution."]
        outdir = self.root / "reports"; outdir.mkdir(exist_ok=True); output = outdir / "engineering-project-definition.md"
        output.write_text("\n".join(lines) + "\n", encoding="utf-8"); return output
