# Scene 02 — private audio mastering QC (2026-12-08)

Status: **technical_workprint_pass_creative_review_pending**. No human acceptance or commercial-release authorization implied. Original accepted cut and score remain unchanged; main was not modified.

## Production evidence
- Picture run: https://github.com/SouthPaw302/GodRender/actions/runs/48039243143
- Native audio run: https://github.com/SouthPaw302/GodRender/actions/runs/48045485170 (native boot, production/recut/workflow contracts passed; six dialogue and three FX candidates succeeded).
- FX01 failed because decoded video conditioning was 2.52s, below MMAudio's 2.56s minimum. Recovery uses same pinned MMAudio with text conditioning, not a replacement engine: https://github.com/SouthPaw302/GodRender/actions/runs/48046720272. Recovery artifact 16162006642 verified; no successful cues regenerated.
- All ten WAVs independently verified locally against native receipts, worker capability seals, expected run/commit/requests, media properties and SHA-256. Original aggregate reconcile was skipped after FX01 failure; independent cross-run reconciliation was performed locally. Private mastering uses the exact native render/stem_mix.py (SHA256 93d606445e67e905fbf5857684e0d093b11fb2101f9b0d759e5b770aa4deb60b) and FFmpeg; not a full local Studio bootstrap.
- Four Qwen TTS Daniel cues, two Fish S2 Claire cues; four MMAudio effects (rain, thunder, relay, bag/cloth). Dialogue D03 and D06 pitch-preserving retiming factors 1.024 and 1.188; Daniel telephone EQ. Source score first 96 seconds, separate ducked derivative. No old film audio reused.
- 96 seconds, 2304 frames, 1600x900, 24 fps, 48 kHz stereo AAC, selectable English dialogue subtitles. Original encoded video stream packet hash identical (SHA256 161be66f6342dcf5aced47712e4dc7c3f3947895d654ff980b503dc75ac36c6b). Full A/V decode passed; mix peak -2.833569 dBFS, decoded AAC peak -2.840526 dBFS; no clipping.
- Native project stage remains storyboard locked pending director approval. Full human audition/creative review has not been completed. Stock voice profiles are candidates. Final 12 seconds remain pose progression rather than verified continuous character motion. Research-only Fish/MMAudio/FLUX usage restrictions remain.

## Private Drive archive
Folder: https://drive.google.com/drive/folders/1jlyoRt_qQXIq-_ndmROCmHEsQnmkdKV_
- Complete workprint: https://drive.google.com/file/d/1IJUAh8WTNabiivse5yknuo3k6ylJ1ag3/view — SHA256 cc12eacf35e38cfb85446c0ad5296a1e29409d14a80fff5751af5cc280b290f3, 103164172 bytes.
- Audio stems/QC archive: https://drive.google.com/file/d/11EKQCh0laYUab_b4voU0gmuSrLYXrWgM/view — SHA256 f3bbdaf347e9a7e516e60ae07bbda7d966e25fcdd1b91be928d6df924d0d3b79, 96032181 bytes. Contains five WAV buses/mix, cue sheet, all ten source stems and receipts, capability data, reproducible private mastering and reconciliation code, native mixer and plan.
- Master receipt: https://drive.google.com/file/d/1htX4r-SiR5NJq8kZxNaZCBS9XYMSWplz/view — SHA256 546dd5be21bb0e49a787b274f86d1974af475ee67b01ca804adf4d09df7b3ca1, 12383 bytes.
All three uploaded files verified against local size and SHA256 and private sharing status. Rain-pending preview retained separately, superseded by this workprint. No score bytes or derived mix published to GitHub.
