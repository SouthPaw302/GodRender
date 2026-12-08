# GodRender worker recovery and partition readiness

NeuralMesh baseline: 35f0d23a4eb0d45d3e423d1c741532cbcb04c719. Adapted runner measurement, bounded attempts and hash-bound numerical partitioning to the existing JEV specialist lifecycle.

## Execution controls
- All canonical production workflows remain explicit workflow_dispatch. Main remains publication-only.
- Seven specialist workflows measure actual CPU affinity/quota, architecture, RAM, available memory and free disk before model execution. Each publishes a small per-attempt capability artifact. Known registered model sizes are checked against measured free disk; unknown model sizes remain unknown, not fabricated memory estimates.
- scene.hardware reads these actual measurements for the locked project's jobs. Ephemeral hosted runner observations do not reserve another machine or guarantee future resources.
- scene.recover is an explicitly approved, project-budgeted recovery sweep. It reuses the original immutable run through GitHub's failed-job rerun endpoint. Maximum two attempts. It refuses success, cancellation, unknown attempts, old non-attempt-aware revisions, imported/reviewed output and ambiguous retry reservations. No background polling or retry dispatch on status/read calls.
- Result artifacts are attempt-specific on retries. Receipts bind actual run attempt and capability hash. A new attempt cannot import the first attempt's output. Existing historical first-attempt receipts remain compatible.
- The partition runtime validates exact ONNX graph bytes, extracts a declared typed boundary, disallows duplicated computation and unproven external/control-flow graphs, checks bounded tensor packets and independently compares the composed result against the full-model baseline. The CI numerical fixture uses separate prefix and suffix GitHub jobs. Synthetic proof is not production model approval. Run compatibility() to inspect the current registry. All production specialists remain whole-model until exact model-specific equivalence and resource improvement are demonstrated.
- No production render, media regeneration, live specialist retry or production model partitioning is authorized by this upgrade. Full production runtime validation remains a separate explicit stage.
