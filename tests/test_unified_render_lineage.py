"""Native fan-in rejects stale or foreign receipts before invoking FFmpeg."""
import copy
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from render.godrender_runtime import assemble, manifest_digest, sha256, verify_shard

class UnifiedLineageTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.shot = {"id":"s01","mode":"still_fx","seconds":1,"fx_ids":[],
                     "image":{"path":"scene.png","sha256":"a"*64}}
        self.data = {"fps":24,"shots":[self.shot]}
        self.commit = "b"*40
        self.video = self.root/"s01.mp4"
        self.video.write_bytes(b"fixture")
        self.receipt = {"schema":"godrender.shot-receipt.v1","shot":"s01",
                        "mode":"still_fx","video":"s01.mp4","source_main_sha":self.commit,
                        "manifest_sha256":manifest_digest(self.data),
                        "shot_sha256":manifest_digest(self.shot),"frames":24,"fx_executed":[],
                        "status":"TECHNICAL_RENDER_PASS_VISUAL_REVIEW_PENDING",
                        "human_approval":False,"source_sha256":"a"*64,
                        "video_sha256":sha256(self.video)}

    def verify(self, receipt=None, data=None):
        return verify_shard(data or self.data, self.shot,
                            self.receipt if receipt is None else receipt, self.video, self.commit)

    def test_valid(self):
        self.assertEqual(self.verify(), self.receipt)

    def test_foreign_and_stale_lineage(self):
        for key, value in (("shot","s02"),("source_main_sha","c"*40),
                           ("manifest_sha256","c"*64),("shot_sha256","d"*64),
                           ("frames",23),("mode","video_fx"),("fx_executed",["unplanned"]),
                           ("source_sha256","e"*64),("human_approval",True),("schema","unknown")):
            with self.subTest(key=key), self.assertRaises(RuntimeError):
                self.verify(self.receipt | {key:value})

    def test_legacy_unbound_receipt(self):
        rec = self.receipt.copy()
        rec.pop("manifest_sha256")
        with self.assertRaises(RuntimeError):
            self.verify(rec)

    def test_changed_manifest(self):
        modified = copy.deepcopy(self.data)
        modified["seed"] = 99
        with self.assertRaises(RuntimeError):
            self.verify(data=modified)

    def test_tampered_video(self):
        self.video.write_bytes(b"tampered")
        with self.assertRaises(RuntimeError):
            self.verify()

    def test_missing_and_foreign_coverage(self):
        shards = self.root/"shards"
        shards.mkdir()
        with patch("render.godrender_runtime.current_godrender_commit", return_value=self.commit):
            with self.assertRaisesRegex(RuntimeError,"missing"):
                assemble(self.data,self.root,shards,self.root/"out")
            (shards/"s01").mkdir()
            (shards/"unexpected").mkdir()
            with self.assertRaisesRegex(RuntimeError,"extra"):
                assemble(self.data,self.root,shards,self.root/"out")

if __name__ == "__main__":
    unittest.main()
