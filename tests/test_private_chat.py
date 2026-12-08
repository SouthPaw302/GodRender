import json
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4

import chat_runner
from private_chat import PrivateChat


class PrivateChatTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.chat = PrivateChat(self.root)
        self.chat.initialize()
        mode = patch.dict("os.environ", {"GODRENDER_CHAT_BACKEND": "local"})
        mode.start()
        self.addCleanup(mode.stop)

    def send(self, body, **fields):
        return self.chat.submit({"action": "send", "id": str(uuid4()), "body": body, **fields})

    def test_reply_survives_reopening_and_memory_is_explicit(self):
        self.chat.submit({"action": "memory", "body": "Keep replies brief."})
        first = self.send("This is a private conversation.")
        self.chat.finish(first["id"], "complete", reply="Understood.")
        reopened = PrivateChat(self.root)
        reopened.initialize()
        self.assertEqual(reopened.state(first["chat"])["turns"][0]["reply"], "Understood.")
        unrelated = self.send("Another conversation.")
        with reopened.database() as db:
            context = db.execute("SELECT context FROM turns WHERE id=?", (unrelated["id"],)).fetchone()[0]
        self.assertNotIn("This is a private conversation.", context)
        self.assertIn("Keep replies brief.", context)
        self.assertEqual(reopened.state("")["turns"], [])

    def test_same_conversation_history_is_passed_to_model(self):
        first = self.send("I prefer Claude Debussy.")
        self.chat.finish(first["id"], "complete", reply="Got it.")
        second = self.send("Who did I mention?", chat=first["chat"])
        with self.chat.database() as db:
            context = db.execute("SELECT context FROM turns WHERE id=?", (second["id"],)).fetchone()[0]
        self.assertEqual([message["role"] for message in json.loads(context)],
                         ["system", "user", "assistant", "user"])
        self.assertIn("Claude Debussy", context)

    def test_duplicate_submission_and_local_recovery(self):
        request = {"action": "send", "id": str(uuid4()), "body": "Hello"}
        first = self.chat.submit(request)
        self.assertEqual(self.chat.submit(request), first)
        with self.assertRaisesRegex(ValueError, "pending"):
            self.send("Another message", chat=first["chat"])
        with self.chat.database() as db:
            db.execute("UPDATE turns SET status='local',check_after=0 WHERE id=?", (first["id"],))
        reopened = PrivateChat(self.root)
        reopened.initialize()
        self.assertEqual(reopened.state(first["chat"])["turns"][0]["status"], "queued")

    def test_project_chat_shares_agent_finding_and_excludes_private_memory(self):
        self.chat.submit({"action": "memory", "body": "Private owner notes"})
        private = self.send("Don't share this chat.")
        finding = self.chat.submit({"action": "finding", "id": str(uuid4()), "body": "Cue needs review"},
                                   scope="movie-a", actor="agent")
        question = self.chat.submit({"action": "send", "id": str(uuid4()), "body": "Which cue?", "chat": finding["chat"]},
                                    scope="movie-a", facts="SCRIPT.json: S09 flash")
        view = self.chat.state(finding["chat"], scope="movie-a")
        self.assertEqual([row["actor"] for row in view["turns"]], ["agent", "owner"])
        self.assertNotIn("memory", view)
        model_context = view["turns"][1]["evidence"]
        self.assertIn("S09 flash", model_context)
        self.assertIn("Cue needs review", model_context)
        self.assertNotIn("Private owner notes", model_context)
        for scope in ("", "movie-b"):
            self.assertEqual(self.chat.state(finding["chat"], scope=scope)["turns"], [])
        self.assertEqual(self.chat.state(private["chat"], scope="movie-a")["turns"], [])
        with self.assertRaisesRegex(ValueError, "request ID"):
            self.chat.submit({"action": "send", "id": question["id"], "body": "Which cue?"},
                             scope="movie-b", actor="agent")

    def test_agent_access_can_be_rotated_and_revoked(self):
        first = self.chat.access("movie-a", True)["token"]
        self.assertEqual(self.chat.agent_project(f"Bearer {first}"), "movie-a")
        second = self.chat.access("movie-a", True)["token"]
        self.assertIsNone(self.chat.agent_project(f"Bearer {first}"))
        self.assertEqual(self.chat.agent_project(f"Bearer {second}"), "movie-a")
        self.chat.access("movie-a", False)
        self.assertIsNone(self.chat.agent_project(f"Bearer {second}"))

    def test_direction_requires_owner_and_successful_production_update(self):
        note = {"action": "direction", "id": str(uuid4()), "body": "Hold on Claire in S11."}
        callback = unittest.mock.Mock(side_effect=RuntimeError("Production guard denied this update"))
        with self.assertRaises(ValueError):
            self.chat.submit(note, scope="movie-a", actor="agent", apply_direction=callback)
        callback.assert_not_called()
        with self.assertRaises(RuntimeError):
            self.chat.submit(note, scope="movie-a", apply_direction=callback)
        self.assertEqual(self.chat.state(None, scope="movie-a")["turns"], [])
        callback.side_effect = None
        result = self.chat.submit(note, scope="movie-a", apply_direction=callback)
        self.assertEqual(result, self.chat.submit(note, scope="movie-a", apply_direction=callback))
        self.assertEqual(callback.call_count, 2)
        self.assertEqual(self.chat.state(result["chat"], scope="movie-a")["turns"][0]["status"], "direction")

    def test_encrypted_packets_are_bound_to_request_and_direction(self):
        if not shutil.which("node"):
            self.skipTest("Node.js is required for the encrypted runner")
        with patch.dict("os.environ", {"GODRENDER_CHAT_KEY": "01" * 32}):
            packet = chat_runner.seal("私の質問", "one", "request")
            self.assertEqual(chat_runner.unseal(packet, "one", "request"), "私の質問")
            with self.assertRaises(ValueError):
                chat_runner.unseal(packet, "two", "request")
            with self.assertRaises(ValueError):
                chat_runner.unseal(packet, "one", "reply")
