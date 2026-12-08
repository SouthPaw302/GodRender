"""Contract-only tests: no model download, movie rendering, or runner dispatch."""
import copy,json,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from general.reusable.tools import scene_coverage as g,scene_planner as p,specialist_contract as c
from general.reusable.tools.execution_ledger import record_coverage,verify_coverage
from render.illustration_stage import parameters
from render.specialist_consumption import verify_source
from render.film_consumption import reconcile

class StackUpgradeTests(unittest.TestCase):
    def graph(self,operations,permitted,choose=None):
        return p.operations_plan(shot_id="S01",direction="Preserve canon and expand the source library",mode="hybrid",media_capabilities=["source_images","godot_scene","generated_stills"],operations=operations,permitted=permitted,choose=choose)
    def test_all_specialists_accounted_and_model_replay(self):
        plan=self.graph([{"id":"variation","operation":"reference_variation"},{"id":"motion","operation":"motion","depends_on":["variation"],"args":{"source_task":"variation"}}],["flux-edit-cpu","wan-cpu","ltx-cpu"],lambda req:"B")
        self.assertEqual(set(plan["evaluated"]),set(g.inventory()))
        self.assertEqual(plan["tasks"][0]["provider"],"flux-edit-cpu")
        self.assertEqual(plan["tasks"][0]["purpose"],"candidate")
        self.assertEqual(plan["tasks"][1]["provider"],"wan-cpu")
        self.assertIn("WF-GODOT-SCENE",plan["required_workflows"])
        self.assertFalse(plan["dispatch_authorized"]);self.assertTrue(p.verify_operations(plan))
        changed=copy.deepcopy(plan);changed["required_workflows"]=[]
        with self.assertRaises(ValueError):p.verify_operations(changed)
        changed=copy.deepcopy(plan);changed["tasks"][1]["provider"]="ltx-cpu"
        with self.assertRaises(ValueError):p.verify_operations(changed)
    def test_dependency_cycle_and_unauthorized(self):
        with self.assertRaises(ValueError):self.graph([{"id":"x","operation":"depth","depends_on":["x"]}],["depth-anything"])
        plan=self.graph([{"id":"x","operation":"reference_variation"}],[])
        self.assertEqual(plan["tasks"][0]["status"],"blocked")
    def test_no_implicit_exclusions(self):
        with self.assertRaises(ValueError):p.compile_plan({"id":"S01","mode":"godot"},direction="move",scope="approved_source_shot")
    def test_flux_reference_contract_and_tamper(self):
        provider=c.FLUX_EDIT_PROVIDER;model=c.provider(provider)
        self.assertEqual(model["revision"],c.provider(c.FLUX_PROVIDER)["revision"])
        spec={"schema":c.JOB_SCHEMA,"provider":provider,"project_id":"song-a","public_input_and_outputs_approved":True,"source":{"path":"projects/song-a/original.png","sha256":"c"*64},"shot_id":"S01","generation_request_id":"b"*12,"prompt":"Shift the viewpoint slightly","seed":42,"edit_size":[1024,576]}
        self.assertEqual(c.manifest(spec,"song-a",provider)[0],"projects/song-a/original.png")
        with self.assertRaises(ValueError):c.manifest(spec|{"edit_size":[1025,576]},"song-a",provider)
        with self.assertRaises(PermissionError):c.require_opt_in({"optional_specialists":[provider]},provider)
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);file=root/c.FLUX_OUTPUT;file.write_bytes(b"contract fixture bytes only")
            job=spec|{"request_id":"a"*32,"source_commit":"d"*40,"source_sha256":"c"*64,"run_id":7}
            receipt=job|{"schema":c.RECEIPT_SCHEMA,"status":"technical_pass","creative_status":"needs_review","model_revision":model["revision"],"engine_sha256":model["engine_sha256"],"components":model["components"],"media":c.edit_media(spec["edit_size"]),"steps":4,"device":"CPU","outputs":{c.FLUX_OUTPUT:c.sha(file)},"operation":"reference_image_edit","reference_sha256":"c"*64,"usage":"noncommercial_evaluation"}
            c.verify_receipt(receipt,job,root)
            with self.assertRaises(ValueError):c.verify_receipt(receipt|{"reference_sha256":"e"*64},job,root)
            ev={"request":job,"receipt":receipt,"receipt_document_sha256":g.digest(receipt),"asset_sha256":c.sha(file),"creative_status":"accepted","usage":"noncommercial_evaluation"}
            shot={"id":"S01","mode":"still_fx","image":{"path":file.name,"sha256":c.sha(file)},"source_specialist":ev}
            self.assertEqual(verify_source(shot,root)["provider"],provider)
            file.write_bytes(b"tampered")
            with self.assertRaises(ValueError):verify_source(shot,root)
    def test_exact_shot_ledger_no_reuse(self):
        shot={"id":"S01","mode":"godot","fx_ids":["FX2-ATM-002"]}
        plan=g.draft(shot)
        for row in plan["entries"].values():
            if row["status"]=="pending":row.update(status="excluded",reason="Contract fixture: no other inputs")
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);video=root/"fixture.bin";video.write_bytes(b"contract fixture, not rendered")
            rec={"shot":"S01","mode":"godot","video_sha256":c.sha(video),"frames":24,"godot_graphical_output":True,"fx_executed":["FX2-ATM-002"]}
            rec["scene_coverage"]=g.receipt(plan,shot,rec)
            ledger=root/"ledger.json";record_coverage(ledger,plan=plan,shot=shot,receipt=rec,video=video)
            self.assertTrue(verify_coverage(ledger,rec["scene_coverage"]))
            changed=rec["scene_coverage"]|{"shot":"S02"}
            with self.assertRaises(ValueError):verify_coverage(ledger,changed)
            video.write_bytes(b"changed")
            with self.assertRaises(ValueError):record_coverage(ledger,plan=plan,shot=shot,receipt=rec,video=video)
    def test_native_parameters_require_real_masks(self):
        with self.assertRaises(ValueError):parameters({"depth_shift":.02},fps=24,duration=5,start=0,roles={"source"})
        with self.assertRaises(ValueError):parameters({"practical_strength":.5},fps=24,duration=5,start=0,roles={"source"})
        result=parameters({"depth_shift":.02,"rain_strength":.7},fps=24,duration=5,start=0,roles={"source","depth","subject"})
        self.assertEqual(result["depth_shift"],.02)
    def test_film_evidence_requires_stream(self):
        with tempfile.TemporaryDirectory() as d:
            video=Path(d)/"fixture.bin";video.write_bytes(b"contract fixture")
            stem={"provider":"qwen-tts","request_id":"a"*32,"receipt_sha256":"b"*64,"source_sha256":"c"*64,"run_id":1,"model_revision":"rev","start_ms":0,"gain_db":-3}
            with self.assertRaises(ValueError):reconcile(video=video,shots=[],stems=[stem],audio_present=False)
            receipt=reconcile(video=video,shots=[],stems=[stem],audio_present=True)
            self.assertEqual(receipt["specialist_consumption"][0]["provider"],"qwen-tts")
            self.assertFalse(receipt["creative_approval"])
