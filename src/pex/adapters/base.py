"""Base adapter contract (design sketch, not yet a stable public API)."""
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any

@dataclass(frozen=True)
class AdapterCapabilities:
    solver_id: str
    version: str | None
    features: tuple[str, ...]

class SolverAdapter(ABC):
    @abstractmethod
    def probe(self) -> AdapterCapabilities:
        """Detect the installed solver and return verified capabilities."""
        raise NotImplementedError

    @abstractmethod
    def validate_case(self, case_path: str) -> list[str]:
        """Return validation errors; do not modify the case."""
        raise NotImplementedError

    @abstractmethod
    def run(self, study: dict[str, Any], workdir: str) -> int:
        """Execute a declared study in a platform-managed working directory."""
        raise NotImplementedError
