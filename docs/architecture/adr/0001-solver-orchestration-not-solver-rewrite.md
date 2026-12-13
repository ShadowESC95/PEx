# ADR 0001 — Orchestrate existing solvers rather than rewrite them

- **Status:** Accepted
- **Decision:** PEx is an integrated model and workflow platform. OpenFOAM, Code_Saturne and Elmer remain independent numerical engines.
- **Reason:** The project already has functioning specialist solvers and validated work. Replacing them would greatly expand numerical verification scope and risk invalidating existing results.
- **Consequences:** Solver adapters, model/field contracts, conversion tools and test cases are first-class platform components. Solver-native settings remain visible and versioned.
