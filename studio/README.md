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

### Whisper subtitle pilot

Open **Finish → Specialist jobs** and select Whisper to queue a public GitHub request, refresh or cancel it, import the verified result, and review or download its SRT. The stored subtitle receipt binds the request, source commit, input hash, model revision, GitHub run and output hashes. A subtitle review does not approve the film or change its picture, mix, or stage.

The workstation needs `GODRENDER_SPECIALIST_JOBS=1` and `GODRENDER_GITHUB_TOKEN` or `GH_TOKEN` with Actions access. The published native song branch must include the specialist workflow, locked shot packages or a later review stage, and `"optional_specialists": ["whisper-cpu"]` in its Operating Order. The matching local project must declare the same opt-in. Stage the authorized audio and a manifest on the published branch and add the same audio bytes to the Studio project. The pilot accepts up to two minutes of audio in WAV, MP3, M4A or FLAC. The GitHub repository and its artifacts are public, so this path requires explicit approval for both the source audio and its transcript.

Use a project manifest like this with the actual audio path and SHA-256.

```json
{
  "schema": "godrender.specialist-job.v1",
  "project_id": "example-song",
  "provider": "whisper-cpu",
  "public_input_and_outputs_approved": true,
  "source": {
    "path": "projects/example-song/media/dialogue.wav",
    "sha256": "<64 lowercase hexadecimal characters>"
  }
}
```

Whisper uses the exact components recorded in [benchmark 47783707148](https://github.com/SouthPaw302/GodRender/actions/runs/47783707148). The registry lists other benchmarked providers with their current status.

### Depth and subject masks

The same dialog also runs **Depth Anything** and **SAM 2** on authorized public stills. Opt into `depth-anything` or `sam2` in both copies of the project Operating Order. Select the provider in the manifest and point its source to the exact Studio still. The visual runner accepts PNG and JPEG, up to 1024 pixels per side and 4 MiB. For SAM, add `"box_xyxy": [left, top, right, bottom]` using integer pixels in the decoded source image.

Import and review the map or mask in Studio. An accepted request ID can be used in **Shots → Render proof → Reviewed spatial inputs** for the same locked still. The depth map controls the native camera warp. The mask protects the selected region from that warp. Other selected effects still run through their own controls. The resulting proof records each spatial receipt and needs its own shot review.

### Short Wan motion

Select the `generated_continuation` media capability, lock the storyboard and create a generated media request for the shot. Opt into `wan-cpu` in both copies of the Operating Order. Use a public project still and include its approved hash in the specialist manifest. Set `provider` to `wan-cpu` and add the exact `shot_id`, `generation_request_id`, matching `prompt`, and integer `seed`.

The bounded runner produces nine 256 × 256 frames at 8 fps with the benchmarked tiny decoder. In **Finish → Specialist jobs**, import and register the motion candidate, then use **Shots → Generated media** to review and accept it. The native generation record retains the runner and receipt hashes. The clip covers 1.125 seconds, or 27 frames at 24 fps. Studio preserves this playback timing when rendering a shot proof and rejects a shot that requires more footage than the candidate contains.

### Qwen narration and workprint cues

Opt into `qwen-tts` in the local and published Operating Orders. In the job manifest set `provider` to `qwen-tts`, set `language` to `English` or `Spanish`, and use an approved public text file of up to 240 characters as the hash-pinned source. The pilot uses the benchmarked 0.6B stock narrator.

Import and listen to the WAV in **Finish → Specialist jobs**. After accepting it, give it an explicit start time and gain to include it during the next workprint assembly. GodRender preserves the original source song at unity gain and rejects a mix that exceeds the sample-peak limit. The mix plan and assembly receipt record the exact cues and hashes.

### ACE-Step instrumental scores

Opt into `ace-step` in both Operating Orders. Use an approved public brief of up to 500 characters, set `provider` to `ace-step`, and provide `bpm` from 60 to 130 and a `keyscale` such as `F minor`. The runner requests one 30-second instrumental stem, keeps raw peak evidence, and sets the candidate 3 dB below the raw generation.

Review and place the score through the same stem controls. This adds a cue to the workprint and keeps the locked song in the mix. The benchmarked MMAudio checkpoints are limited to noncommercial research under their published terms.

GodRender is the single active project. Keep old song production methods discoverable through the [External Brain](https://docs.google.com/spreadsheets/d/1Xi2wSER-vEIjy52FTKA5RvMXNnGrTxoYiEoPhyXw77c/edit); never treat their footage as automatically approved.

Core bootstrap verifies a pinned **GodRender** checkout and its native production contracts. Studio shows an engine status when the source or attestation needs attention. See `docs/COMPATIBILITY_DEBT.md` for historical project formats.

## Verification

```bash
python tools/verify_consolidation.py
PYTHONPATH=studio python -m unittest discover -s tests -p 'test_*.py' -v
PYTHONPATH=studio python studio/selftest.py
```

The GitHub smoke test verifies boot, server endpoints, and sources; this does **not** substitute for a real film with accepted media, audio, FX and Director visual QC.

### FLUX Klein INT4 generated stills

Use a Generated media request with the selected `generated_stills` capability and a locked storyboard. Opt into `flux-cpu` in the local and published Operating Orders and set `specialist_usage.flux-cpu` to `noncommercial_evaluation`. The manifest requires the exact `shot_id`, `generation_request_id`, `prompt`, integer `seed`, and a hash-pinned public UTF-8 file containing the same prompt (up to 500 characters). The pinned runner produces a four-step, 512 × 512 CPU still. Import and register the still in **Finish → Specialist jobs**, then review it in **Shots → Generated media**. [Original FLUX CPU benchmark](https://github.com/SouthPaw302/GodRender/actions/runs/47751641121) · [Checkpoint terms](https://huggingface.co/rupeshs/flux3-image-klein-int4-ov/blob/3a667e7e53b2dc2256ff362cb9b32a6f2c460029/LICENSE.md)

### Additional short-motion, voice, and enhancement profiles

Use the existing public specialist manifest, matching Studio asset, published song branch, and opt-in in both Operating Orders. Jobs run on the pinned CPU profiles and produce separate review candidates.

| Provider | Manifest and review |
| --- | --- |
| `ltx-cpu` | Opt in and record `specialist_usage.ltx-cpu` as `checkpoint_terms_accepted` after reviewing the pinned checkpoint terms. Use the same still, shot, prompt, generation request ID and seed fields as Wan. The original LTX-Video 2B INT8 profile produces nine 256 × 256 frames at 8 fps. Register and review it in Generated media. |
| `qwen-tts-1.7b` | Use the same approved narration text and English or Spanish preset as the 0.6B provider. Review, accept and place it on the same stem controls. |
| `fish-s2` | Set `specialist_usage.fish-s2` to `noncommercial_evaluation`. Provide approved dialogue text up to 240 characters. The result is available for audition, review and research export. |
| `mmaudio`, `mmaudio-44k` | Set the selected provider's `specialist_usage` to `noncommercial_evaluation`. Provide an approved MP4 and environmental `prompt`. Set `conditioned` to `true` to use its first 2.56 seconds as the conditioning source, or `false` for text-only inference with that project anchor. The 16 kHz and 44.1 kHz profiles support research audition, review and export. |
| `rife` | Select a silent 8 fps MP4 with 2–25 frames and even dimensions from 64 to 512 pixels. Set `target_fps` to `24` or `48`. The result keeps the original dimensions and duration. |
| `real-esrgan` | Select a PNG or JPEG from 64 to 512 pixels per side. The tiled x4plus profile outputs a separate 4× PNG. |

For RIFE and Real-ESRGAN, import and accept the candidate, then select **Add accepted derivative to Media** while the storyboard is locked. Assign the new asset when building shot packages. The package records the source hash and receipt.

You can place accepted Fish S2 and MMAudio stems as cues for noncommercial evaluation. Assembling with one of these cues adds a separate `research-workprint.mp4` to **Media**, along with its local render receipt. Remove the research cues before assembling a cut for final QC or release.

Built with Fish Audio. [Fish Audio Research License](https://huggingface.co/fishaudio/s2-pro/blob/main/LICENSE.md) · [MMAudio checkpoint terms](https://huggingface.co/hkchengrex/MMAudio)

### From specialist input to release

- In **Specialist jobs**, choose the provider, source, and settings. For generation, select an open shot request. **Stage approved input** records the project opt-in, approved source bytes, and manifest. **Publish song branch** sends the staged files to GitHub only after confirmation. The existing manifest field also supports independently authored jobs.
- After shot review, accept a Whisper result and use **Place accepted captions** to set its film offset. The next export includes a selectable subtitle track. The original SRT remains available for download.
- **Assemble** verifies that accepted shot receipts cover the locked effects. The renderer samples measured energy and transients at each frame's position on the film clock. If a proof needs changing, render and review it again before locking and assembling the cut.
- In **GitHub renders**, **Stage accepted cut** prepares the same reviewed picture, source song, cue placements and captions for the public runner. Publish the song branch before dispatch. The resulting GitHub workprint returns to Studio for technical review. Evaluation-only picture and sound produce a research workprint.
- After technical QC and creative acceptance, open **Verify release approval**. The repository owner posts the displayed export-specific approval and confirms full playback in a GitHub issue comment. Enter its link in Studio to authenticate the author, fully decode the exact export, and advance to final QC passed. Archive remains a separate action.

## Private chat

Open **Chat** in the Studio header. General chat is independent of the selected project. Conversations, pending replies, and notes saved under **Saved memory** are kept in `private-chat.sqlite3` under the Studio runtime directory. Closing the page does not cancel a reply. Restarting Studio resumes pending work. Keep this database private when making workstation backups.

By default Studio talks to the local Ollama service at `127.0.0.1:11434`. With Ollama running, `ollama pull qwen2.5:0.5b` installs the default chat model. Set `GODRENDER_CHAT_MODEL` to use another installed local chat model.

To use the on-demand GitHub runner, publish the private chat workflow to `main`. Make Node.js available to Studio, set `GODRENDER_CHAT_BACKEND=github`, and configure the existing GodRender Actions token. Configure the same random 32-byte hex key as `GODRENDER_CHAT_KEY` in Studio's environment and as a repository Actions secret. The workflow receives encrypted context and returns an encrypted reply. Conversation text and saved memory stay out of Git and Drive. A limited number of recent turns and saved notes are included in each model request.

### Project consultation

Select a project in Studio, open **Chat**, and choose **Current project**. The owner and production agent share those conversations. Replies show the project evidence supplied to the model. The assistant reads the current operating order and stage, and includes the matching script entry when you mention a shot such as `S09`. Consultation does not edit the film or grant approval.

Use **Apply as director direction** to save your exact message in the existing Director Brain. This action uses the production guard and is available to the owner. Use **Hold camera on the still** when rendering a proof that calls for a deliberate static composition.

Open **Production agent access** to create a token for that project. Pass it privately as `GODRENDER_PROJECT_CHAT_TOKEN` to the production agent. Creating a new token replaces the previous one. Revoke it from the same panel when needed. A token can read project consultation and add questions or findings, with no access to private chat, other projects, or the production Tool API. Use loopback for an agent on the workstation or an HTTPS Studio URL for an authorized remote agent.

```text
python studio/project_agent_client.py context
python studio/project_agent_client.py --shot S09 ask "What is the approved camera direction?"
python studio/project_agent_client.py finding "The lighting preview matches the scripted cue."
```

The client uses the latest project conversation unless you pass `--chat`. If a reply takes longer than the client waits, it stays in the same conversation and is visible in Studio. Agent findings are labeled separately from the user's direction.

### Drive Brain connection

When Studio has access, project consultation looks up relevant recipes and prior proofs from the existing Drive Brain. Recipe effect IDs are checked against the current GodRender FX registry. The records are advisory and cannot authorize an edit or approve a film.

Provide the existing `GODRENDER_DRIVE_SA_JSON` service account to Studio and share the Brain sheet with that account. Studio uses `google-auth` and `requests` for this connection. Real GitHub renders and verified Studio assemblies queue technical evidence. Studio retries from its local outbox and shows verified, pending, and conflicting records under **Current project** in Chat. A Drive write counts as verified only after the exact evidence row is read back. A row with the same identity and different data is surfaced for review. The Brain records evidence metadata, not the film bytes or chat transcripts.
