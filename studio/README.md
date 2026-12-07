# GodRender Studio

The GodRender browser workstation uses a six-stage direction-to-release production workflow backed by Python, FFmpeg, reusable FX and explicit technical/creative acceptance.

## Start

At the **GodRender repository root**:

```bash
python godrender_boot.py
python studio/stack.py
```

Open `http://127.0.0.1:8080`. The full app lives in `studio/`; `studio/server.py` is a smaller fallback. Windows: `studio/start_windows.bat`. Termux: `bash studio/start_termux.sh`.

Studio listens on loopback unless configured otherwise. For LAN binding a strong access token is mandatory. Runtime media, proxies and logs are local by default; optional storage mirroring uses `rclone`.

## Workstation settings

Use `GODRENDER_HOST`, `GODRENDER_PORT`, `GODRENDER_STUDIO_TOKEN`, `GODRENDER_RUNTIME`, `GODRENDER_WORKERS`, and `GODRENDER_RCLONE_REMOTE` to configure the workstation.

## Interfaces

- `GET /api/health`, `/api/system`, `/api/core`, `/api/tools`
- `POST /api/core/bootstrap`, `/api/tools/call`
- `python studio/godrender_mcp.py` — native MCP entry.
- Tool families: project/media lifecycle, production stages, FX gate, shot proof, assembly, final QC, archive and optional harness.

## Using the production controls

- **Shots** uses assigned, hashed sources to render proofs. Open **Review proof** to play the actual clip and record your review. **Generated media** records requests and tracks uploaded results for review.
- **Assemble** lets you assign an approved FX transition and frame count to a particular cut before locking effects. Each transition uses the start frame of the incoming shot over the tail of the outgoing shot so the cut timestamps and song duration stay fixed. The assembly receipt records the transitions that ran.
- **Finish** plays the local assembly and can import a verified technical workprint from **GitHub renders**. A real dispatch needs a published song branch, a tracked manifest under that project's directory containing hash-pinned sources, and explicit approval in Studio. Set `GODRENDER_GITHUB_TOKEN` or `GH_TOKEN` with the required repository and Actions access. The imported film is a review candidate, and approval and archive continue to use the existing production and release records.
- **System activity** shows local model readiness and optional harness status. **Back up** appears when an `rclone` remote is configured.

## Rules and acceptance

GodRender is the single active project. Keep old song production methods discoverable through the [External Brain](https://docs.google.com/spreadsheets/d/1Xi2wSER-vEIjy52FTKA5RvMXNnGrTxoYiEoPhyXw77c/edit); never treat their footage as automatically approved.

Core bootstrap verifies a pinned **GodRender** checkout and its native production contracts. Studio shows an engine status when the source or attestation needs attention. See `docs/COMPATIBILITY_DEBT.md` for historical project formats.

## Verification

```bash
python tools/verify_consolidation.py
PYTHONPATH=studio python -m unittest discover -s tests -p 'test_*.py' -v
PYTHONPATH=studio python studio/selftest.py
```

The GitHub smoke test verifies boot, server endpoints, and sources; this does **not** substitute for a real film with accepted media, audio, FX and Director visual QC.
