"""Read-only verification of bridge receipts and downloaded ZIP artifacts."""
import hashlib
import zipfile
from pathlib import Path

def execution_state(receipt, run):
    if type(receipt.get("run")) is not int or receipt["run"] != run.get("id"):
        raise ValueError("run mismatch")
    if run.get("status") != "completed":
        return "pending"
    conclusion = run.get("conclusion")
    if not conclusion:
        raise ValueError("missing conclusion")
    return "synchronized" if receipt.get("status") == conclusion else "refresh-required"

def verify_archive(path, digest):
    with Path(path).open("rb") as stream:
        actual = hashlib.file_digest(stream, "sha256").hexdigest()
    if actual != digest.removeprefix("sha256:"):
        raise ValueError("checksum mismatch")
    with zipfile.ZipFile(path) as archive:
        if archive.testzip() is not None:
            raise ValueError("corrupt archive")
    return actual

if __name__ == "__main__":
    import tempfile
    import unittest
    class Tests(unittest.TestCase):
        def test_states(self):
            for receipt, status, conclusion, expected in [
                ("queued", "in_progress", None, "pending"),
                ("queued", "completed", "success", "refresh-required"),
                ("success", "completed", "success", "synchronized"),
                ("failure", "completed", "failure", "synchronized")]:
                self.assertEqual(execution_state({"run": 1, "status": receipt},
                    {"id": 1, "status": status, "conclusion": conclusion}), expected)
        def test_mismatch(self):
            with self.assertRaises(ValueError):
                execution_state({"run": 1}, {"id": 2})
        def test_archive(self):
            with tempfile.TemporaryDirectory() as directory:
                path = Path(directory) / "test.zip"
                with zipfile.ZipFile(path, "w") as archive:
                    archive.writestr("fixture.txt", "bridge")
                digest = hashlib.sha256(path.read_bytes()).hexdigest()
                self.assertEqual(verify_archive(path, digest), digest)
                with self.assertRaises(ValueError):
                    verify_archive(path, "0"*64)
    unittest.main()
