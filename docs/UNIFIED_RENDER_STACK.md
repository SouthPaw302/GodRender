# Unified render stack — qualification phase 1

GodRender is the canonical engine. MainV2-Lab main is pinned to 900e3e5749ed6fa13ad91524975a9e64661e6649; GodRender baseline is 7c7bbca807c465768f566ec526bf7330a977a629. The shard planner and preparation scripts are already byte-identical. Native rendering, specialist lifecycle, mesh scheduler, bounded recovery and ONNX partition runtime remain authoritative. Do not activate archived workflows.

The first integration closes the native fan-in lineage gap: full manifest and shot digests, engine commit, frame count, mode, FX, input and output digests and exact directory coverage are checked before encoding. Existing unbound shard receipts require rerendering; accepted historical films are not rewritten. Receipts establish consistency, not cryptographic worker authenticity.

Qualification: branch-scoped contracts, ONNX baseline comparison, negative shard tests and an actual synthetic two-shot film with decode verification. This is technical evidence only. No song assets or specialist model downloads are required. Later gates: matched 1/2/4/8 worker benchmarks, hosted fan-out failure/retry tests, checkpoint restoration and real specialist-to-film integration. Do not retire the lab repository or promote main until the required qualification passes.

## Repeatability gate

Three identical mixed-media workprints are rendered by six independent GitHub-hosted shot jobs and three independent fan-in jobs. The staged source includes the tracked canonical FX proof video and a generated fixture still/audio; it is not a new creative film. All three outputs must decode, contain 96 frames at 24 fps with audio, and have identical decoded video/audio hashes, exact source lineage and measured per-shot/assembly durations. Encoded MP4 byte equality is reported separately, not required. The prior single-host fixture remains a separate smoke test. A failed repetition prevents qualification.
