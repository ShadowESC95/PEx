"""PEx solver capability catalogue and selection helpers."""
from .registry import ADAPTERS, AdapterProfile, probe_adapter

__all__ = ["ADAPTERS", "AdapterProfile", "probe_adapter"]
