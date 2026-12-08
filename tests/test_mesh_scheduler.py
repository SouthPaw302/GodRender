"""Non-render NeuralMesh adaptation tests."""
import unittest
from general.reusable.tools.mesh_scheduler import allocate,posterior,descendants,reconcile
class MeshTests(unittest.TestCase):
    def row(self,id,state="ready",purpose="required",size=100,fan=0):
        return {"shot":"S01","id":id,"provider":"flux-edit-cpu","state":state,"purpose":purpose,"model_bytes":size,"downstream_count":fan}
    def test_budget_and_priority(self):
        rows=[self.row("candidate",purpose="candidate"),self.row("depth",fan=3),self.row("busy","running"),self.row("mask")]
        a=allocate(rows,workers=2,total_model_bytes=300)
        self.assertEqual(a["active_workers"],1);self.assertEqual([r["task_id"] for r in a["admitted"]],["depth"])
        self.assertEqual(len(a["deferred"]),2);self.assertFalse(a["dispatch_authorized"])
    def test_unknown_cost_not_invented(self):
        a=allocate([self.row("unknown",size=None)],total_model_bytes=300)
        self.assertEqual(a["admitted"],[]);self.assertIn("not verified",a["deferred"][0]["reason"])
    def test_reliability_observed_only(self):
        rows=[self.row("a","accepted")|{"request_id":"1"},self.row("b","failed")|{"request_id":"2"},self.row("c","needs_review")|{"request_id":"3"}]
        self.assertEqual(allocate(rows)["reliability"]["flux-edit-cpu"],{"wins":1,"trials":2,"posterior":.5})
        self.assertEqual(posterior(0,0),.5)
    def test_full_denominator_and_foreign_result(self):
        p={"shot":"S01","tasks":[{"id":"a","provider":"flux-edit-cpu","purpose":"required"},{"id":"b","provider":"flux-edit-cpu","purpose":"candidate"}]}
        result=reconcile(p,[self.row("a","accepted")|{"request_id":"1","review":{"accepted":True}}])
        self.assertEqual((result["accepted"],result["planned"]),(1,2))
        self.assertEqual(result["slots"][1]["state"],"missing")
        with self.assertRaises(ValueError):reconcile(p,[self.row("foreign")])
    def test_dependency_fanout(self):
        self.assertEqual(descendants([{"id":"a","depends_on":[]},{"id":"b","depends_on":["a"]},{"id":"c","depends_on":["b"]}]),{"a":2,"b":1,"c":0})
        with self.assertRaises(ValueError):descendants([{"id":"a","depends_on":["a"]}])
