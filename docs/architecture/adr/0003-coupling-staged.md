# ADR 0003 — Introduce coupling in staged, verified increments

- **Status:** Accepted
- **Decision:** Begin with independent solver runs and one-way field transfer. Add two-way coupling only when both solver participants, field mapping, time synchronization and conservation criteria are verified.
- **Reason:** A coupled run can appear numerically stable while transferring the wrong units, regions, normals or heat flux.
- **Consequences:** OpenFOAM/preCICE is the first coupling candidate. Elmer and Code_Saturne bridges remain experimental until separately tested.
