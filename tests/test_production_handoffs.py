import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from render import godrender_runtime as runtime
from render.timeline_inputs import controls, sample
from general.reusable.tools import specialist_contract as contract
import production_assembly
import production_proofs
import specialist_captions


class ProductionHandoffTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)

    def write(self, name, document):
        path = self.root/name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(document), encoding="utf-8")
        return path

    def test_proof_asset_checks_apply_to_the_assembly_entry_point(self):
        valid = {"project":"test","status":"ready","sha256":"a"*64}
        production_proofs.validate_proof_asset(valid,"test","s01","b"*64)
        cases = [{"kind":"research_workprint"},{"kind":"assembly_workprint"},
                 {"origin":"generated","creative_status":"candidate"},
                 {"render_shot_id":"s02","render_package_sha256":"b"*64}]
        for change in cases:
            with self.subTest(change=change), self.assertRaises(ValueError):
                production_proofs.validate_proof_asset(valid | change,"test","s01","b"*64)

    def test_locked_fx_are_proved_and_noncommercial_source_is_inherited(self):
        path=self.root/"clip.mp4"
        path.write_bytes(b"hashed approved fixture")
        package=self.write("shot_packages/s01/package.json",{"media_evidence":[{"asset_id":"still"}]})
        shot_fx={"shot":"s01","video_sha256":runtime.sha256(path),"fx_executed":["FX2-ATM-002"]}
        receipt=self.write("proof-receipt.json",shot_fx)
        proof={"creative_status":"accepted","technical_and_mode_checks_passed":True,"package_sha256":runtime.sha256(package),
               "proof_asset":{"asset_id":"proof","sha256":runtime.sha256(path)},"render_receipt_sha256":runtime.sha256(receipt)}
        self.write("shot_proofs/s01.json",proof)
        assets={"proof":{"project":"test","status":"ready","sha256":runtime.sha256(path),
                         "local_path":str(path),"render_receipt":str(receipt)},
                "still":{"generation":{"provider":"flux-cpu"},"creative_status":"accepted"}}
        with patch.object(production_assembly,"_asset",side_effect=assets.get):
            cut=production_assembly.approved_pictures("test",self.root,[{"shot_id":"s01"}],{"effects":[{"id":"FX2-ATM-002"}]})
            self.assertTrue(cut[0][-1])
            with self.assertRaisesRegex(ValueError,"locked FX"):
                production_assembly.approved_pictures("test",self.root,[{"shot_id":"s01"}],{"effects":[{"id":"FX2-ATM-001"}]})
            self.write("proof-receipt.json",shot_fx | {"fx_executed":["FX2-ATM-001"]})
            with self.assertRaisesRegex(ValueError,"changed after approval"):
                production_assembly.approved_pictures("test",self.root,[{"shot_id":"s01"}],{})

    def test_measured_controls_sample_across_the_film_clock(self):
        curve=controls({"source":"decoded_pcm_rms_flux","points":[{"seconds":0,"energy":0,"transient":1},
                                                                     {"seconds":2,"energy":1,"transient":0}]})
        self.assertEqual(sample(curve,1.5,(0,0)),(.75,.25))
        self.assertEqual(sample(curve,4,(0,0)),(1,0))

    def test_native_release_authenticates_the_exact_cut_before_full_decode(self):
        from studio import production_final_qc as final_qc

        movie,song=self.root/"cut.mp4",self.root/"song.wav"
        movie.write_bytes(b"approved export bytes")
        song.write_bytes(b"analyzed song bytes")
        digest=runtime.sha256(movie)
        source,engine="a"*40,"b"*40
        script=self.write("SCRIPT.json",{"total_frames":24,"target_fps":24,"entries":[{"shot_id":"s01"}]})
        self.write("MUSIC_ANALYSIS.json",{"source_asset_id":"song"})
        lock=self.write("fx.lock.json",{})
        self.write("FINAL_QC.json",{"technical_pass":True,"final_pass":True,"creative":{"status":"accepted"},
                                    "assembly_sha256":digest,"script_sha256":runtime.sha256(script),
                                    "fx_lock_sha256":runtime.sha256(lock)})
        assembly={"source_sha":source,"engine_sha":engine,"output_asset_id":"cut","sha256":digest,
                  "source_audio_asset_id":"song","source_audio_sha256":runtime.sha256(song),
                  "shot_evidence":[{"sha256":"verified-shot"}]}
        self.write("ASSEMBLY.json",assembly)
        assets={"cut":{"project":"test","kind":"assembly_workprint","local_path":str(movie)},
                "song":{"project":"test","id":"song","local_path":str(song)}}
        comment={"id":123,"user":{"login":"SouthPaw302","type":"User"},
                 "html_url":"https://github.com/SouthPaw302/GodRender/issues/123#issuecomment-123",
                 "body":f"GODRENDER-RELEASE-ACCEPT test {digest} {source}\nI watched entire film at normal speed."}
        streams=[{"codec_type":"video","nb_read_frames":"24"},{"codec_type":"audio","channels":2}]
        probe=SimpleNamespace(returncode=0,stdout=json.dumps({"streams":streams,"format":{"duration":"1.0"}}))
        with patch.object(final_qc,"_project",return_value=({"stage":"ASSEMBLED","main_commit":engine},self.root,self.root)), \
             patch.object(final_qc,"_asset",side_effect=assets.get), \
             patch.object(final_qc.production_fx,"verify",return_value={"ok":True,"lock_sha256":runtime.sha256(lock)}), \
             patch.object(final_qc.production_assembly,"status",return_value={"assembly_complete":True,"assembly":assembly}), \
             patch.object(final_qc.production_assembly,"approved_pictures",return_value=[(None,{"sha256":"verified-shot"},None,{},False)]), \
             patch("scripts.release_gate._approval_from_github",return_value=comment) as github, \
             patch.object(final_qc,"_run",side_effect=[probe,SimpleNamespace(returncode=0)]) as run:
            github.return_value=comment | {"body":comment["body"].replace(digest,"c"*64)}
            with self.assertRaises(PermissionError):
                final_qc.release_evidence("test",123)
            run.assert_not_called()
            github.return_value=comment
            result=final_qc.release_evidence("test",123)
            self.assertTrue(result["decoded_full_export"])
            self.assertIn("-xerror",run.call_args.args[0])
            self.assertEqual(result["export_sha256"],digest)

    def test_caption_track_requires_receipt_approval_and_uses_the_placed_offset(self):
        self.write("OPERATING_ORDER.json",{"optional_specialists":["whisper-cpu"]})
        request="a"*32
        result=self.root/request
        result.mkdir()
        (result/"subtitles.srt").write_text("test",encoding="utf-8")
        self.write(request+"/transcript.json",{"language":"en","segments":[{"start":0.1,"end":0.6,"text":"hello"}]})
        job={"provider":"whisper-cpu","project_id":"test","source_commit":"b"*40,"source_sha256":"c"*64,"request_id":request}
        receipt=self.write(request+"/receipt.json",job | {"schema":contract.RECEIPT_SCHEMA,"status":"technical_pass","creative_status":"needs_review",
            "model_revision":contract.provider("whisper-cpu")["revision"],"run_id":1,
            "outputs":{name:contract.sha(result/name) for name in contract.OUTPUTS}})
        self.write(request+"/review.json",{"status":"accepted","receipt_sha256":contract.sha(receipt)})
        with patch.object(specialist_captions.specialist_jobs,"_read_job",return_value=(None,job)), \
             patch.object(specialist_captions.specialist_jobs,"_directory",return_value=self.root):
            text,_=specialist_captions.track("test",self.root,2,plan={"request_id":request,"start_ms":500})
            self.assertIn("00:00:00,600 --> 00:00:01,100",text)
            with self.assertRaisesRegex(ValueError,"outside"):
                specialist_captions.track("test",self.root,1,plan={"request_id":request,"start_ms":500})

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg required")
    def test_runner_mixes_verified_stems_and_keeps_subtitles_without_truncating_picture(self):
        manifest_path=self.root/"manifest.json"
        data=runtime.fixture(self.root,manifest_path)
        subtitle=self.root/"dialogue.srt"
        subtitle.write_text("1\n00:00:00,050 --> 00:00:00,250\nhello\n",encoding="utf-8")
        stem=self.root/"music.wav"
        data["audio_stems"]=[{"path":stem.name,"sha256":runtime.sha256(stem),"start_ms":0,"gain_db":-12}]
        data["captions"]={"path":subtitle.name,"sha256":runtime.sha256(subtitle)}
        manifest_path.write_text(json.dumps(data),encoding="utf-8")
        data=runtime.manifest_load(manifest_path,self.root)
        shards=self.root/"shards"
        with patch.object(runtime,"current_godrender_commit",return_value="a"*40):
            for shot in data["shots"]:
                runtime.render_one(data,shot,self.root,shards/shot["id"])
            receipt=runtime.assemble(data,self.root,shards,self.root/"out")
        self.assertEqual(receipt["frames_expected"],96)
        movie=self.root/"out"/"godrender_review.mp4"
        info=json.loads(subprocess.check_output(["ffprobe","-v","error","-show_streams","-of","json",str(movie)]))
        by_type={row["codec_type"]:row for row in info["streams"]}
        self.assertEqual(int(by_type["video"]["nb_frames"]),96)
        self.assertEqual(by_type["subtitle"]["codec_name"],"mov_text")
        self.assertIn("specialist_mix",receipt)
