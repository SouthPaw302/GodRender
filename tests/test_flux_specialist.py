"""FLUX specialist contract tests, no model downloads or production workspace."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from general.reusable.tools import specialist_contract as c
import specialist_jobs

class FluxTests(unittest.TestCase):
    def setUp(self):
        self.spec={"schema":c.JOB_SCHEMA,"provider":c.FLUX_PROVIDER,"project_id":"song-a",
                   "public_input_and_outputs_approved":True,"source":{"path":"projects/song-a/prompt.txt","sha256":"c"*64},
                   "shot_id":"shot-1","generation_request_id":"b"*12,"prompt":"An authored landscape","seed":42}

    def test_pinned_runner_candidate(self):
        p=c.provider(c.FLUX_PROVIDER)
        self.assertEqual(p["state"],"runner_candidate")
        self.assertEqual(len(p["components"]),12)
        self.assertEqual(p["revision"],"3a667e7e53b2dc2256ff362cb9b32a6f2c460029")
        self.assertEqual(c.manifest(self.spec,"song-a",c.FLUX_PROVIDER)[0],"projects/song-a/prompt.txt")
        for change in ({"seed":True},{"prompt":""},{"public_input_and_outputs_approved":False},
                       {"source":{"path":"projects/song-b/prompt.txt","sha256":"c"*64}}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                c.manifest(self.spec|change,"song-a",c.FLUX_PROVIDER)
        with self.assertRaises(PermissionError):
            c.require_opt_in({},c.FLUX_PROVIDER)

    def test_generation_binding(self):
        native={"id":"b"*12,"shot_id":"shot-1","capability":"generated_stills","prompt":self.spec["prompt"]}
        with patch.object(specialist_jobs.production_generated,"status",return_value={"requests":[native]}):
            self.assertEqual(specialist_jobs._generation("song-a",self.spec),native)
            with self.assertRaises(ValueError):
                specialist_jobs._generation("song-a",self.spec|{"prompt":"other"})
        with patch.object(specialist_jobs.production_generated,"status",return_value={"requests":[native|{"capability":"generated_continuation"}]}):
            with self.assertRaises(ValueError):
                specialist_jobs._generation("song-a",self.spec)

    def test_receipt_binding_and_tamper(self):
        p=c.provider(c.FLUX_PROVIDER)
        job=self.spec|{"request_id":"a"*32,"source_commit":"d"*40,"source_sha256":"c"*64,"run_id":7}
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            (root/c.FLUX_OUTPUT).write_bytes(b"fixture bytes")
            receipt=job|{"schema":c.RECEIPT_SCHEMA,"status":"technical_pass","creative_status":"needs_review",
                        "model_revision":p["revision"],"engine_sha256":p["engine_sha256"],"components":p["components"],
                        "media":c.FLUX_MEDIA,"steps":4,"device":"CPU","outputs":{c.FLUX_OUTPUT:c.sha(root/c.FLUX_OUTPUT)}}
            c.verify_receipt(receipt,job,root)
            for change in ({"seed":43},{"creative_status":"accepted"},{"engine_sha256":"e"*64},{"components":{}},
                           {"run_id":8},{"media":{}},{"steps":5}):
                with self.subTest(change=change),self.assertRaises(ValueError):
                    c.verify_receipt(receipt|change,job,root)
            (root/c.FLUX_OUTPUT).write_bytes(b"changed")
            with self.assertRaises(ValueError):
                c.verify_receipt(receipt,job,root)
