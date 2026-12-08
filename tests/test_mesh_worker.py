import unittest,tempfile
from pathlib import Path
from general.reusable.tools import mesh_worker as m
class WorkerTests(unittest.TestCase):
    def test_real_measurement(self):
        with tempfile.TemporaryDirectory() as d:
            row=m.measure(d,run_id=17,attempt=1,commit="a"*40,job="test",slot="cpu",request="b"*32)
            self.assertGreater(row["cpus"],0)
            self.assertEqual(m.verify(row,run_id=17,attempt=1,commit="a"*40,request="b"*32),row)
            with self.assertRaises(ValueError):m.verify(row,run_id=17,attempt=2,commit="a"*40)
    def test_capacity_not_ram_claim(self):
        self.assertEqual(m.capacity({"free_disk_bytes":1024},{"model_bytes":2048},disk_reserve=0)["decision"],"blocked")
        self.assertEqual(m.capacity({"free_disk_bytes":4096},{"model_bytes":2048},disk_reserve=0)["decision"],"disk_preflight_pass")
        self.assertEqual(m.capacity({}, {})["decision"],"unknown")
    def test_bounded_recovery(self):
        run={"run_attempt":1,"status":"completed","conclusion":"failure"}
        self.assertEqual(m.retry_decision(run),"eligible")
        self.assertEqual(m.retry_decision(run,pending_attempt=1),"retry_unconfirmed")
        self.assertEqual(m.retry_decision(run,has_import=True),"review_or_import_exists")
        self.assertEqual(m.retry_decision(run|{"run_attempt":2}),"exhausted")
        self.assertEqual(m.retry_decision(run|{"conclusion":"cancelled"}),"not_retryable")
        self.assertEqual(m.retry_decision(run|{"conclusion":"success"}),"not_retryable")
        self.assertEqual(m.retry_decision(run,supported=False),"unsupported_revision")
    def test_attempt_artifacts(self):
        self.assertEqual(m.artifact_name("a"*32,1),"godrender-specialist-"+"a"*32)
        self.assertTrue(m.artifact_name("a"*32,2).endswith("-a2"))
