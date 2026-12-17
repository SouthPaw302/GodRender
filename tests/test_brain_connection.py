import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import brain_evidence
import brain_reference
from render import brain_sync


class BrainConnectionTests(unittest.TestCase):
    def test_lookup_reads_fixed_ranges_with_read_only_credentials(self):
        with patch.object(brain_reference, "_cache", None), \
             patch.object(brain_sync, "_credentials", return_value="token") as credentials, \
             patch.object(brain_sync, "_call", return_value={"valueRanges": [{"values": []}] * len(brain_reference.RANGES)}) as call:
            brain_reference.references("Private production prompt about rain")
        credentials.assert_called_once_with(read_only=True)
        method, url, token = call.call_args.args
        self.assertEqual((method, token), ("GET", "token"))
        self.assertTrue(urlsplit(url).path.endswith("/values:batchGet"))
        self.assertEqual(parse_qs(urlsplit(url).query), {"ranges": list(brain_reference.RANGES)})

    def test_recipe_uses_current_gate_and_labels_historical_proof(self):
        recipe = ["RCP-RAIN", "rain", '{"all":["rain"],"any":["street"],"none":["underwater"]}',
                  "FX2-ATM-002 → FX2-ATM-999", "both approved", "Confine rain to the window"]
        lineage = ["SALV-004", "archive", "rain on street", "reported proof", "historical review"]
        with patch.object(brain_reference, "_snapshot", return_value=[[recipe], [lineage], []]):
            result = brain_reference.references("rain on the street")
            self.assertIn("FX2-ATM-002 approved", result)
            self.assertIn("FX2-ATM-999 absent", result)
            self.assertIn("historical reference SALV-004", result)
            self.assertNotIn("RCP-RAIN", brain_reference.references("underwater rain on the street"))

    def test_recovery_catalog_available_without_drive(self):
        with patch.object(brain_reference, "_snapshot", return_value=None):
            result = brain_reference.references("FX2-ATM-005 cloud drift")
            self.assertIn("FX2-ATM-005", result)
            self.assertIn("proof_required", result)
            self.assertIn("unavailable", result)

    def test_reference_only_recipe_and_atlas_not_authority(self):
        recipe = ["RCP-REC", "cloud drift", '{"any":["cloud"]}', "No canonical ID", "research only", "Sky region"]
        atlas = ["CTH-X", "cloud drift", "", "", "", "", "", "", "", "", "regional sky motion"]
        with patch.object(brain_reference, "_snapshot", return_value=[[recipe], [], [], [atlas]]):
            result = brain_reference.references("cloud drift")
            self.assertIn("reference-only", result)
            self.assertIn("noncanonical reference", result)

    def test_publish_upgrades_render_outbox_and_reads_back_before_confirmation(self):
        proof = {"schema": "godrender.film-receipt.v1", "status": "TECHNICAL_RENDER_PASS_VISUAL_REVIEW_PENDING",
                 "production_complete": False, "human_visual_approval": False, "fixture": False,
                 "sha256": "a" * 64, "shards": [{"shot": "S01"}]}
        url = "https://github.com/SouthPaw302/GodRender/actions/runs/1234"
        row = brain_sync.proof_row(proof, url)
        with self.assertRaises(ValueError):
            brain_sync.proof_row(proof | {"fixture": True}, url)
        with tempfile.TemporaryDirectory() as folder:
            receipt = Path(folder) / "render_receipt.json"
            outbox = Path(folder) / "BRAIN_OUTBOX.json"
            receipt.write_text(json.dumps(proof), encoding="utf-8")
            outbox.write_text(json.dumps({"schema": "godrender.brain-proof.v1", "film_receipt": proof}), encoding="utf-8")
            with patch.object(brain_sync, "_credentials", return_value="token"), \
                 patch.object(brain_sync, "values", side_effect=[[], [[row[0]]], [row], [row[:2] + ["Different film"] + row[3:]]]) as reads, \
                 patch.object(brain_sync, "_call", return_value={"updates": {"updatedRange": "'EVIDENCE & GAPS'!A5:H5"}}) as append:
                self.assertEqual(brain_sync.publish(receipt, url)["status"], "PENDING_DRIVE_READBACK")
                self.assertEqual(brain_sync.sync_record(outbox)["status"], "PUBLISHED_VERIFIED_DRIVE")
                self.assertEqual(brain_sync.sync_record(outbox)["status"], "DRIVE_EVIDENCE_CONFLICT")
            self.assertEqual(append.call_count, 1)
            reads.assert_any_call("'EVIDENCE & GAPS'!A5:H5", "token")

    def test_studio_assembly_evidence_is_project_scoped_and_queued_without_credentials(self):
        assembly = {"schema": "godrender.assembly.v1", "sha256": "b" * 64, "shot_evidence": [{}],
                    "qc": {"decode_probe": "PASS", "duration_match": "PASS", "video_present": True, "audio_present": True}}
        with tempfile.TemporaryDirectory() as folder, patch.object(brain_evidence.base, "RUNTIME", Path(folder)):
            self.assertEqual(brain_evidence.assembly("one", assembly), "PENDING_VERIFIED_DRIVE_CREDENTIALS")
            self.assertEqual(len(brain_evidence.status("one")), 1)
            self.assertEqual(brain_evidence.status("two"), [])
