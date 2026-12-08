import json,tempfile,unittest
from pathlib import Path
from general.reusable.tools import scene_coverage as g
from general.reusable.tools.execution_ledger import verify_ledger
class SceneCoverageTests(unittest.TestCase):
    def setUp(self):
        self.shot={"id":"S01","mode":"godot","fx_ids":["FX2-ATM-002"]}
        self.plan=g.draft(self.shot)
        for row in self.plan["entries"].values():
            if row["status"]=="pending":row.update(status="excluded",reason="Fixture has no applicable input for this capability")
    def test_full_inventory_and_godot(self):
        self.assertIn("workflow:WF-GODOT-SCENE",g.validate(self.plan,self.shot))
        self.assertIn("specialist:depth-anything",self.plan["entries"])
    def test_omitted_entry(self):
        del self.plan["entries"]["backend:godot"]
        with self.assertRaises(ValueError):g.validate(self.plan,self.shot)
    def test_required_exclusion(self):
        self.plan["entries"]["backend:godot"]["status"]="excluded"
        with self.assertRaises(ValueError):g.validate(self.plan,self.shot)
    def test_empty_ledger(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"ledger.json"
            p.write_text(json.dumps({"schema":"godrender.production-execution-ledger.v1","events":[]}))
            self.assertTrue(verify_ledger(p))
    def test_model_loading_not_consumption(self):
        self.plan["entries"]["specialist:wan-cpu"]={"status":"selected","reason":"motion"}
        result={"shot":"S01","mode":"godot","video_sha256":"a"*64,"frames":24,"godot_graphical_output":True,"fx_executed":["FX2-ATM-002"]}
        with self.assertRaises(ValueError):g.receipt(self.plan,self.shot,result)
    def test_actual_receipt(self):
        result={"shot":"S01","mode":"godot","video_sha256":"a"*64,"frames":24,"godot_graphical_output":True,"fx_executed":["FX2-ATM-002"]}
        self.assertIn("backend:godot",g.receipt(self.plan,self.shot,result)["executed_and_consumed"])
        result.pop("godot_graphical_output")
        with self.assertRaises(ValueError):g.receipt(self.plan,self.shot,result)
