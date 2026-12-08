import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from general.reusable.tools import specialist_contract as contract
from scripts.run_cpu_specialist import transcribe
import specialist_jobs


class SpecialistTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.job = {"request_id":"a"*32, "project_id":"song-a", "provider":"whisper-cpu",
                    "source_commit":"b"*40, "source_sha256":"c"*64, "branch":"song/song-a", "run_id":1}

    def test_public_consent_and_project_scope(self):
        manifest = {"schema":contract.JOB_SCHEMA, "project_id":"song-a", "provider":"whisper-cpu",
                    "public_input_and_outputs_approved":True,
                    "source":{"path":"projects/song-a/audio.wav", "sha256":"c"*64}}
        self.assertEqual(contract.manifest(manifest, "song-a")[0], "projects/song-a/audio.wav")
        with self.assertRaises(ValueError):
            contract.manifest(manifest | {"public_input_and_outputs_approved":False}, "song-a")
        with self.assertRaises(ValueError):
            contract.project_path("song-a", "projects/song-a/../song-b/audio.wav", {".wav"})
        with self.assertRaises(PermissionError):
            contract.require_opt_in({})

    @unittest.skipUnless(shutil.which("ffmpeg"), "FFmpeg is required for native motion proof")
    def test_generated_motion_preserves_duration_at_delivery_fps(self):
        from render.godrender_runtime import render_one

        motion = self.root / "motion.mp4"
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=64x64:r=8",
                        "-frames:v", "9", "-c:v", "libx264", str(motion)], check=True)
        settings = {"width":64,"height":64,"fps":24}
        shot = {"id":"wan-proof","mode":"video_fx","seconds":1.125,
                "video":{"path":motion.name,"sha256":contract.sha(motion)}}
        with patch("render.godrender_runtime.current_godrender_commit", return_value="a" * 40):
            result = render_one(settings, shot, self.root, self.root/"proof", preserve_video_timing=True)
        self.assertEqual(result["frames"], 27)
        self.assertEqual(result["source_video_timing"], {"fps":8.0,"decoded_frames":9})
        with self.assertRaisesRegex(ValueError, "shorter than the locked shot"):
            render_one(settings, shot | {"seconds":1.25}, self.root, self.root/"overlong",
                       preserve_video_timing=True)

    def test_sam_manifest_requires_a_pixel_box_on_a_still(self):
        manifest = {"schema":contract.JOB_SCHEMA,"provider":"sam2","project_id":"song-a",
                    "public_input_and_outputs_approved":True,
                    "source":{"path":"projects/song-a/shot.png","sha256":"c"*64}}
        self.assertEqual(contract.manifest(manifest | {"box_xyxy":[1,2,20,40]}, "song-a", "sam2")[0],
                         "projects/song-a/shot.png")
        for box in (None, [0,0,0,5], [-1,0,90,30], [0,0,True,10]):
            with self.subTest(box=box), self.assertRaises(ValueError):
                contract.manifest(manifest | {"box_xyxy":box}, "song-a", "sam2")

    def test_import_binds_project_run_and_output_bytes(self):
        for name in contract.OUTPUTS:
            (self.root / name).write_text("fixture", encoding="utf-8")
        receipt = self.job | {"schema":contract.RECEIPT_SCHEMA, "status":"technical_pass",
                              "creative_status":"needs_review", "model_revision":contract.provider("whisper-cpu")["revision"],
                              "outputs":{name:contract.sha(self.root/name) for name in contract.OUTPUTS}}
        contract.verify_receipt(receipt, self.job, self.root)
        for wrong in [{"project_id":"song-b"}, {"run_id":2}, {"creative_status":"accepted"}, {"source_commit":"d"*40}]:
            with self.subTest(wrong=wrong), self.assertRaises(ValueError):
                contract.verify_receipt(receipt | wrong, self.job, self.root)
        (self.root/"subtitles.srt").write_text("tampered", encoding="utf-8")
        with self.assertRaises(ValueError):
            contract.verify_receipt(receipt, self.job, self.root)

    def test_run_lookup_rejects_conflicting_or_foreign_runs(self):
        run = {"id":1, "display_title":"GodRender specialist "+"a"*32,
               "head_sha":"b"*40, "head_branch":"song/song-a", "event":"workflow_dispatch",
               "head_repository":{"full_name":"SouthPaw302/GodRender"}}
        with patch.object(specialist_jobs.actions, "_request", return_value={
            "workflow_runs":[run | {"head_branch":"song/song-b"}, run],
        }):
            self.assertEqual(specialist_jobs._run(self.job), run)
        with patch.object(specialist_jobs.actions, "_request", return_value={"workflow_runs":[run, run | {"id":2}]}):
            with self.assertRaises(RuntimeError):
                specialist_jobs._run(self.job)

    def test_wan_manifest_binds_the_native_generation_request(self):
        job={"schema":contract.JOB_SCHEMA,"project_id":"song-a","provider":"wan-cpu",
             "public_input_and_outputs_approved":True,
             "source":{"path":"projects/song-a/shot.png","sha256":"c"*64},
             "generation_request_id":"b"*12,"shot_id":"shot-001","prompt":"Breeze crosses water","seed":42}
        self.assertEqual(contract.manifest(job,"song-a","wan-cpu")[0], "projects/song-a/shot.png")
        with self.assertRaises(ValueError):
            contract.manifest(job | {"seed":True},"song-a","wan-cpu")
        request={"id":"b"*12,"shot_id":"shot-001","capability":"generated_continuation","prompt":job["prompt"]}
        with patch.object(specialist_jobs.production_generated,"status",return_value={"requests":[request]}):
            self.assertEqual(specialist_jobs._generation("song-a",job),request)
            with self.assertRaises(ValueError):
                specialist_jobs._generation("song-a",job | {"shot_id":"shot-002"})

    def test_stock_narration_requires_authorized_text_and_tested_language(self):
        import specialist_audio
        job={"schema":contract.JOB_SCHEMA,"provider":"qwen-tts","project_id":"song-a","language":"English",
             "public_input_and_outputs_approved":True,
             "source":{"path":"projects/song-a/narration.txt","sha256":"c"*64}}
        self.assertEqual(contract.manifest(job,"song-a","qwen-tts")[0],"projects/song-a/narration.txt")
        self.assertEqual(contract.manifest(job | {"provider":"qwen-tts-1.7b"},"song-a","qwen-tts-1.7b")[0],
                         "projects/song-a/narration.txt")
        with self.assertRaises(ValueError):
            contract.manifest(job | {"language":"auto"},"song-a","qwen-tts")
        self.assertEqual(specialist_audio._cue(0.65,-12),(650,-12))
        for start,gain in ((-1,0),(0,1),(float("nan"),0),(0,float("inf"))):
            with self.subTest(start=start,gain=gain), self.assertRaises(ValueError):
                specialist_audio._cue(start,gain)

    def test_new_workers_use_the_shared_runner_and_their_own_source_types(self):
        from scripts.run_extra_specialist import WORKERS

        self.assertEqual(set(WORKERS) | {"qwen-tts-1.7b"}, contract.EXTRA_PROVIDERS)
        fixtures = {
            "ltx-cpu": ("still.png", {"shot_id":"shot-001", "generation_request_id":"b"*12,
                                      "prompt":"Waves at dusk", "seed":42}),
            "fish-s2": ("dialogue.txt", {}),
            "mmaudio": ("picture.mp4", {"prompt":"Waves at dusk", "conditioned":True}),
            "mmaudio-44k": ("picture.mp4", {"prompt":"Waves at dusk", "conditioned":False}),
            "rife": ("picture.mp4", {"target_fps":24}),
            "real-esrgan": ("still.png", {}),
            "qwen-tts-1.7b": ("dialogue.txt", {"language":"English"}),
        }
        for provider, (name, settings) in fixtures.items():
            with self.subTest(provider=provider):
                source = {"path":f"projects/song-a/{name}", "sha256":"c"*64}
                spec = {"schema":contract.JOB_SCHEMA, "provider":provider, "project_id":"song-a", "source":source,
                        "public_input_and_outputs_approved":True, **settings}
                self.assertEqual(contract.manifest(spec, "song-a", provider), (source["path"], source["sha256"]))
                self.assertTrue(specialist_jobs._prefix(provider).endswith("godrender-extra-specialists.yml"))
                with self.assertRaises(ValueError):
                    contract.manifest(spec | {"source":source | {"path":"projects/another/asset.mp4"}},"song-a",provider)

    def test_research_stem_cues_require_documented_usage(self):
        import specialist_audio

        for provider in contract.RESEARCH_AUDIO:
            order = {"optional_specialists":[provider]}
            with self.subTest(provider=provider):
                with self.assertRaises(PermissionError):
                    contract.require_opt_in(order, provider)
                contract.require_opt_in(order | {"specialist_usage":{provider:"noncommercial_evaluation"}},provider)
        provider = "fish-s2"
        order = {"optional_specialists":[provider], "specialist_usage":{provider:"noncommercial_evaluation"}}
        (self.root/"OPERATING_ORDER.json").write_text(json.dumps(order), encoding="utf-8")
        receipt = {"provider":provider, "role":contract.RESEARCH_AUDIO[provider], "media":{"duration_seconds":1.0},
                   "outputs":{"stem.wav":"e"*64}}
        cue = {"request_id":self.job["request_id"], "role":receipt["role"], "receipt_sha256":"d"*64,
               "source_sha256":"e"*64, "start_ms":500, "gain_db":-15}
        with patch.object(specialist_audio, "_reviewed", return_value=(self.root/"stem.wav", receipt, "d"*64)):
            with patch.object(specialist_audio, "_plan", return_value={"stems":[cue]}), self.assertRaises(ValueError):
                specialist_audio.inputs("song-a", self.root, 2.0)
            scoped = cue | {"usage":"noncommercial_evaluation"}
            with patch.object(specialist_audio, "_plan", return_value={"stems":[scoped]}):
                self.assertEqual(specialist_audio.inputs("song-a", self.root, 2.0)[0][1], scoped)

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg and FFprobe are required")
    def test_research_workprint_does_not_become_the_final_assembly(self):
        import production_assembly as assembly

        def record(name, fields):
            path = self.root/name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(fields), encoding="utf-8")
            return path

        video, song = self.root/"shot.mp4", self.root/"song.wav"
        subprocess.run(["ffmpeg","-v","error","-f","lavfi","-i","testsrc2=s=64x64:r=24:d=1",
                        "-c:v","libx264",str(video)], check=True)
        subprocess.run(["ffmpeg","-v","error","-f","lavfi","-i","sine=frequency=150:duration=1",
                        "-c:a","pcm_s16le",str(song)], check=True)
        state_file = record("PROJECT_STATE.json", {"fx_lock_verified":True})
        before = state_file.read_bytes()
        lock = record("fx.lock.json", {})
        record("SCRIPT.json", {"locked":True, "target_fps":24, "total_frames":24,
                               "entries":[{"shot_id":"shot-001", "start_frame":0, "end_frame":23}]})
        package = record("shot_packages/shot-001/package.json", {})
        record("shot_proofs/shot-001.json", {"creative_status":"accepted", "technical_and_mode_checks_passed":True,
                                            "package_sha256":contract.sha(package),
                                            "proof_asset":{"asset_id":"video", "sha256":contract.sha(video)}})
        record("MUSIC_ANALYSIS.json", {"source_asset_id":"song"})
        assets = [{"id":"song", "project":"song-a", "status":"ready", "local_path":str(song), "sha256":contract.sha(song)},
                  {"id":"video", "project":"song-a", "status":"ready", "local_path":str(video),
                   "sha256":contract.sha(video), "metadata":{"duration_seconds":1.0}}]
        with patch.object(assembly,"_project",return_value=({"stage":"FX_LOCKED"},self.root,self.root)), \
             patch.object(assembly.production_fx,"verify",return_value={"ok":True,"lock_sha256":contract.sha(lock)}), \
             patch.object(assembly.specialist_audio,"inputs",return_value=[(song,{"start_ms":0,"gain_db":-15,"usage":"noncommercial_evaluation"})]), \
             patch.object(assembly.base,"STATE",{"assets":assets}), patch.object(assembly.base,"ASSET_ROOT",self.root/"assets"), \
             patch.object(assembly.base,"save_state"):
            result = assembly.assemble("song-a", width=64, height=64)
        self.assertTrue(result["research_workprint"])
        self.assertEqual(result["asset"]["kind"], "research_workprint")
        self.assertFalse(result["assembly_complete"])
        self.assertFalse((self.root/"ASSEMBLY.json").exists())
        self.assertEqual(state_file.read_bytes(), before)
        self.assertTrue((self.root/"assets"/result["asset"]["id"]/"research_receipt.json").is_file())

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg and FFprobe are required")
    def test_rife_output_uses_source_duration_and_requested_frame_count(self):
        import sys
        import numpy as np
        from scripts import run_extra_specialist as extra

        motion = self.root/"source.mp4"
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=64x64:r=8",
                        "-frames:v", "3", "-c:v", "libx264", str(motion)], check=True)

        def frame(_outputs, inputs):
            progress = inputs["timestep"][0]
            return [np.asarray(inputs["img0"]*(1-progress)+inputs["img1"]*progress, dtype=np.float32)]

        runtime = SimpleNamespace(SessionOptions=SimpleNamespace,
                                  InferenceSession=lambda *args, **kwargs:SimpleNamespace(run=frame))
        with patch.dict(sys.modules, {"onnxruntime":runtime}), patch.object(extra,"weights",return_value=self.root):
            result = extra.rife({}, motion, {"target_fps":24}, self.root/"enhanced.mp4")
        self.assertEqual(result, {"frames":9,"fps":24,"width":64,"height":64,"duration_seconds":0.375})

    def test_score_requires_a_bounded_tempo_and_key(self):
        job={"schema":contract.JOB_SCHEMA,"provider":"ace-step","project_id":"song-a","bpm":72,
             "keyscale":"D minor","public_input_and_outputs_approved":True,
             "source":{"path":"projects/song-a/score.txt","sha256":"c"*64}}
        self.assertEqual(contract.manifest(job,"song-a","ace-step")[0],"projects/song-a/score.txt")
        for settings in ({"bpm":200},{"bpm":True},{"keyscale":"arbitrary"}):
            with self.subTest(settings=settings),self.assertRaises(ValueError):
                contract.manifest(job | settings,"song-a","ace-step")

    def test_submit_is_idempotent_and_requires_explicit_consent(self):
        pid = "song-a"
        source = self.root/"audio.wav"
        source.write_bytes(b"fictional audio fixture")
        digest = contract.sha(source)
        order = {"optional_specialists":["whisper-cpu"]}
        (self.root/"OPERATING_ORDER.json").write_text(json.dumps(order))
        options = {"manifest":"projects/song-a/subtitles.json","provider":"whisper-cpu",
                   "asset_id":"source","approve_public_run":True}
        native = {"head":"a"*40,"remote_published":True,"branch":"song/song-a","path":self.root}
        local_asset = {"project":pid,"status":"ready","content_type":"audio/wav",
                       "sha256":digest,"local_path":str(source)}
        manifest = {"schema":contract.JOB_SCHEMA,"project_id":pid,"provider":"whisper-cpu",
                    "public_input_and_outputs_approved":True,
                    "source":{"path":"projects/song-a/audio.wav","sha256":digest}}
        with (
            patch.object(specialist_jobs, "enabled", return_value=True),
            patch.object(specialist_jobs.actions, "_token", return_value="fixture"),
            patch.object(specialist_jobs.actions, "_request") as dispatch,
            patch.object(specialist_jobs.native_workspaces, "status", return_value=native),
            patch.object(specialist_jobs.production_project, "status", return_value={"stage":"ASSEMBLED","project_dir":str(self.root)}),
            patch.object(specialist_jobs.base, "PROJECT_ROOT", self.root),
            patch.object(specialist_jobs.base, "find_asset", return_value=local_asset),
            patch.object(specialist_jobs, "_tracked", side_effect=[json.dumps(order), json.dumps(manifest), source.read_bytes()]*2),
        ):
            with self.assertRaises(PermissionError):
                specialist_jobs.submit(pid, options | {"approve_public_run":False})
            first = specialist_jobs.submit(pid, options)
            self.assertEqual(specialist_jobs.submit(pid, options), first)
            dispatch.assert_called_once()

    def test_timestamps_are_reviewable_and_bounded(self):
        model = SimpleNamespace(transcribe=lambda *a, **k: (
            [SimpleNamespace(start=0.25, end=1.1, text="  Test dialogue. ", words=[])],
            SimpleNamespace(language="en"),
        ))
        with patch.dict("sys.modules", {"faster_whisper":SimpleNamespace(WhisperModel=lambda *a, **k:model)}):
            subtitles, transcript = transcribe("input.wav", 1.0, self.root)
        self.assertIn("00:00:00,250 --> 00:00:01,000", subtitles)
        self.assertEqual(transcript["segments"][0]["text"], "Test dialogue.")

    def test_spatial_use_requires_accepted_same_source_receipt(self):
        from hashlib import sha256
        request = self.job | {"provider":"depth-anything"}
        with patch.object(specialist_jobs.base,"PROJECT_ROOT",self.root):
            directory = specialist_jobs._directory(self.job["project_id"])
            specialist_jobs._store(directory/(request["request_id"]+".json"),request)
            results = directory/request["request_id"]
            results.mkdir()
            data = b"depth fixture"
            (results/"depth.png").write_bytes(data)
            receipt = request | {"schema":contract.RECEIPT_SCHEMA,"status":"technical_pass","creative_status":"needs_review",
                                 "model_revision":contract.provider("depth-anything")["revision"],
                                 "outputs":{"depth.png":sha256(data).hexdigest()}}
            specialist_jobs._store(results/"receipt.json",receipt)
            args = (request["project_id"],request["request_id"],"depth-anything",request["source_sha256"])
            with self.assertRaises(ValueError):
                specialist_jobs.approved_visual(*args)
            specialist_jobs._store(results/"review.json",{"status":"accepted","receipt_sha256":contract.sha(results/"receipt.json")})
            self.assertEqual(specialist_jobs.approved_visual(*args)[0],results/"depth.png")
            with self.assertRaises(ValueError):
                specialist_jobs.approved_visual(*args[:3],"f"*64)
            (results/"depth.png").write_bytes(b"wrong")
            with self.assertRaises(ValueError):
                specialist_jobs.approved_visual(*args)
