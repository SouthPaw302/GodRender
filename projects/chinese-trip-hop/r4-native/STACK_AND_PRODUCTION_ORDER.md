# R4 — stack inventory and production order

Engine authority: `514ae9945498abca7c295a589694444abda76939` (PR 26). Song branch only. R3 run 50004322488 is the preserved technical review baseline: 42 shots, 6,145 frames, 24 fps, original soundtrack, 13 return GIFs.

| Component | Existing authority | Next use |
| --- | --- | --- |
| Source restoration | restore_source.py / SOURCE_INVENTORY | immutable original artwork |
| Depth Anything V2 | revision2_depth.py, run 49987242147 | relative depth, verified hash |
| SAM 2 | revision2_passes.py, run 49992675459 | subject, train, sky, windows, lamps |
| Canonical FX | general/reusable/fx_v2/executor.py | native postproduction, previous return GIFs |
| Native painterly motion | general/reusable/painterly-motion | use when warranted; not new generative motion |
| Native Godot | render/godrender_runtime.py, studio/godot_stage.py, worlds/illustration-stage/godot | existing compatibility shader + real Movie Maker graphical render |
| Godot proof | tests/prove_native_godot.py, historical AIVideoEdit runner 38692112937 | verified software GL route, not proof of new shots |
| Generative motion | Wan rejected; LTX usage gate not resolved; Gemini two supplied clips | S018 and S032 only |
| Audio | Beat This! and original soundtrack; Whisper candidate match 9/44 | retain audio; no fabricated lyric sync |
| Interpolation | RIFE registered | only if needed; Gemini clips already 24fps |
| Assembly | render/film_transitions.py + FFmpeg | preserve locked frame positions and existing transitions |
| QC | export_variety_qc, frame checks, SHA receipts | independent technical and visual review |

## R4 execution
1. Native Godot representative **full-shot** candidates: S005 radio, S007 classroom, S008 lamp/radio, S016 approaching train, S033 departing train, S034 dawn valley. Render on six GitHub CPU runners. Reuse exact source/depth/masks/parent receipts; don't rerun models.
2. Inspect comparative proof and actual movies. Preserve original R3 treatments unless a replacement passes review. Train sprites use independent native Path2D/PathFollow2D. No independent wheel or character skeleton claims until actual rigged proof.
3. Stage the two silent, exact-duration Gemini hero candidates. See R4_HERO_STAGING.json; original attachment bytes currently not in GitHub. No Drive transport.
4. Assemble using the accepted candidate shots plus verified unchanged R3 clips. Preserve every timeline position, soundtrack, and all 13 recurring GIF placements. Compare against R3, retain native render provenance.
5. Full-film technical and creative review. No PR merger or SOUL activation.

Decisions: first proof is bounded to six non-return shots, so the existing thirteen return treatments are not overwritten. New shader extends pinned native illustration stage; object motion is a separate sprite layer. This is a candidate workflow, not full-film approval.
