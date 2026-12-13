# ADR 0002 — Canonical metadata, not one forced mesh format

- **Status:** Accepted
- **Decision:** Use stable platform region IDs and typed field metadata as the canonical semantic layer. Keep native meshes in their solver formats and exchange MED, MSH, CGNS, VTK or other formats where appropriate.
- **Reason:** The installed tools have overlapping but non-identical mesh requirements. A universal mesh conversion can lose boundary/zone semantics.
- **Consequences:** Every export/import has an explicit mapping table and validation report. Never rely solely on numeric patch or zone indices.
