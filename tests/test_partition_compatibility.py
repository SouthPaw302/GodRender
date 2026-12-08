import unittest
from general.reusable.tools.partition_runtime import compatibility
from general.reusable.tools.scene_coverage import inventory
class PartitionPolicyTests(unittest.TestCase):
    def test_every_model_accounted_and_never_implicit(self):
        result=compatibility()
        ids={r["id"] for r in result["providers"]}
        expected={k.split(":",1)[1] for k in inventory() if k.startswith(("model:","specialist:"))}
        self.assertEqual(ids,expected)
        self.assertFalse(result["automatic_partitioning"])
        self.assertTrue(all(not r["partition_authorized"] and r["execution"]=="whole_model" for r in result["providers"]))
