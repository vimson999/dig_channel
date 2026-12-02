import hashlib
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image


BACKEND_DIR = Path(__file__).resolve().parents[2] / "src" / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from api.mp3_video_workflow import _resolve_bilibili_cover  # noqa: E402
from services import mp3_video_workflow as workflow  # noqa: E402


class AgentWsjCoverTest(unittest.TestCase):
    def test_generated_cover_becomes_video_and_upload_artifact(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "Downloads/1202/batches/batch-1/covers/audio/cover.png"
            source.parent.mkdir(parents=True)
            Image.new("RGB", (1440, 1080), "#8b1f22").save(source)
            source_sha256 = hashlib.sha256(source.read_bytes()).hexdigest()

            with patch.object(Path, "home", return_value=root), patch.object(
                workflow, "project_root", return_value=root,
            ):
                artifact = workflow.import_agent_wsj_cover("job-1", str(source), source_sha256)

            self.assertEqual(artifact["source_sha256"], source_sha256)
            self.assertEqual(artifact["source_path"], str(source.resolve()))
            with Image.open(artifact["path"]) as image:
                self.assertEqual(image.size, workflow.WSJ_ARTIFACT_SIZE)
            self.assertEqual(
                _resolve_bilibili_cover({"artifacts": {"wsj_cover": artifact}}, "wsj"),
                (artifact["path"], "wsj_cover"),
            )

            with patch.object(Path, "home", return_value=root):
                with self.assertRaisesRegex(ValueError, "SHA-256"):
                    workflow.validate_agent_wsj_cover(str(source), "0" * 64)


if __name__ == "__main__":
    unittest.main()
