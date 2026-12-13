# PEx Portability Architecture

## Design objective

PEx must separate its application layer from operating-system-specific
paths, software installations, processor architectures and solver runtimes.

## Core requirements

- Python application independent of engineering software installation paths.
- Per-user TOML configuration.
- Automatic executable discovery.
- pathlib-based filesystem operations.
- OS-aware configuration directories.
- Separate MPI selection for each solver.
- Hardware-aware resource reporting.
- Optional GPU capabilities.
- Portable project-relative asset references.
- Explicit solver and version compatibility checks.

## Supported host families

- Linux
- Windows
- macOS

## Supported processor architectures

- x86_64
- ARM64 where supported by the relevant dependencies and solver.

Other architectures may be supported through validated builds.

## Solver runtime strategy

The PEx application is independent of its numerical engines.

A solver adapter must declare:

- Supported operating systems.
- Supported CPU architectures.
- Compatible solver versions.
- MPI implementation and version requirements.
- Required runtime libraries.
- GPU requirements, if applicable.
- Input and output formats.
- Known compatibility restrictions.

Solver processes must receive their own environment.
PEx must not globally overwrite MPI, PATH or shared library settings
for unrelated applications.

## Hardware resource management

Resource allocation must account for:

- Available CPU cores.
- Available memory.
- Free storage.
- CPU architecture.
- Available GPU runtimes.
- User-defined resource limits.

PEx must not assume every machine has a discrete GPU or unlimited RAM.

## Execution backends

1. Native local execution.
2. Linux containers where appropriate.
3. WSL2 for supported Windows/Linux solver workflows.
4. macOS Linux virtual machines where required.
5. Remote Linux workstations and HPC systems.
6. Slurm and PBS scheduler adapters.

## Reproducibility

Every simulation run must record:

- PEx version.
- Solver name and version.
- Operating system.
- CPU architecture.
- MPI implementation.
- Solver configuration.
- Mesh identity.
- Project and asset identifiers.
- Resource allocation.
- Execution environment.

## Portability policy

No developer-specific home directories, usernames or installation paths
may appear in committed application source code.

Machine-specific configuration must remain outside the repository.
