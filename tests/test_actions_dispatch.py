"""Native publishing and remote dispatch require explicit approval and configured token."""
import sys,unittest
from pathlib import Path
from unittest import mock
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/"studio"))
import native_workspaces,github_actions
class ActionsTests(unittest.TestCase):
    def test_dispatch_without_approval_is_denied(self):
        with self.assertRaises(PermissionError):
            github_actions.dispatch(project_id="p",ref="song/p",manifest="projects/p/render.json",fixture=False,
                    approval=False,native_status={"remote_published":True,"branch":"song/p"})
    def test_dispatch_unpublished_branch_is_denied(self):
        with self.assertRaises(RuntimeError):
            github_actions.dispatch(project_id="p",ref="song/p",manifest="",fixture=True,
                    approval=True,native_status={"remote_published":False,"branch":"song/p"})
    def test_native_publish_requires_explicit_approval(self):
        with self.assertRaises(PermissionError):
            native_workspaces.publish("p")
    def test_dispatch_without_token_is_denied(self):
        with mock.patch.dict("os.environ",{"GODRENDER_GITHUB_TOKEN":"","GH_TOKEN":""}):
            with self.assertRaises(RuntimeError):
                github_actions.dispatch(project_id="p",ref="song/p",manifest="",fixture=True,
                    approval=True,native_status={"remote_published":True,"branch":"song/p"})
    def test_cannot_import_workprint_from_other_song_or_fixture_ci(self):
        run={"head_branch":"song/p","event":"workflow_dispatch","conclusion":"success",
             "head_repository":{"full_name":github_actions.REPO},
             "path":".github/workflows/"+github_actions.WORKFLOW}
        for changes in [{"head_branch":"song/other"},{"event":"pull_request"},{"conclusion":"failure"}]:
            with self.subTest(changes=changes), mock.patch.object(github_actions,"_request",return_value=run|changes) as request:
                with self.assertRaises(ValueError):
                    github_actions.download_workprint("song/p",42,None)
                request.assert_called_once()
    def test_real_manifest_must_belong_to_dispatched_project(self):
        with self.assertRaisesRegex(ValueError,"selected song"):
            github_actions.dispatch(project_id="p",ref="song/p",manifest="projects/other/render.json",fixture=False,
                approval=True,native_status={"remote_published":True,"branch":"song/p"})
if __name__=="__main__":unittest.main()
