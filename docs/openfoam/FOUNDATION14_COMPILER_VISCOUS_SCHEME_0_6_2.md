# PEx 0.6.2 — Foundation 14 incompressible viscous-stress scheme correction

## Reason for this patch

A Foundation 14 runtime smoke test of a PEx-generated laminar duct case exposed
that the generated `system/fvSchemes` contained the advective `div(phi,U)`
scheme but omitted the viscous-stress divergence scheme. The smoke-test copy
only ran after the missing term was added manually. That meant the original
compiler output had not yet been validated for solver execution.

## Change

The compiler now emits the Foundation 14 incompressible viscous-stress entry
for both steady and transient laminar cases:

```text
div((nuEff*dev2(T(grad(U))))) Gauss linear;
```

This entry is present in the official OpenFOAM Foundation 14
`incompressibleFluid/airFoil2D` tutorial `system/fvSchemes`:
https://github.com/OpenFOAM/OpenFOAM-14/blob/master/tutorials/incompressibleFluid/airFoil2D/system/fvSchemes

The patch does not change model scope, boundary mapping, material conversion,
solver controls, mesh handling, or solver execution policy. It continues to
reject unsupported physics and never executes a solver during compilation.

## Regression coverage

Compiler generation tests assert that the viscous-stress divergence is written
for both steady and transient modes, and that generated `fvSchemes` contains
both the advective and viscous terms.

## Runtime acceptance

Automated Python tests do not replace Foundation 14 runtime checks. After
installation, regenerate into a new output directory (the compiler refuses to
overwrite existing generated cases), run `foamDictionary`, `checkMesh`, then a
controlled solver test. Solver convergence and mass conservation must be
assessed separately from a zero exit code.
