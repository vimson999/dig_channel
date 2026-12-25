import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch


BACKEND_DIR = Path(__file__).resolve().parents[2] / "src" / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import celery_queue_routing  # noqa: E402


class CeleryQueueRoutingTest(unittest.TestCase):
    def test_sanitize_strips_local_suffix_and_normalizes_case(self):
        self.assertEqual(
            celery_queue_routing.sanitize_queue_host_tag("v9deMacBook-Pro.local"),
            "v9demacbook-pro",
        )
        self.assertEqual(
            celery_queue_routing.sanitize_queue_host_tag("Mac-mini-4.local"),
            "mac-mini-4",
        )
        self.assertEqual(
            celery_queue_routing.sanitize_queue_host_tag("  Host Name!  "),
            "host_name",
        )
        self.assertEqual(celery_queue_routing.sanitize_queue_host_tag(""), "default")

    def test_distinct_hosts_get_isolated_mp3_and_render_queues(self):
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("CELERY_HOST_TAG", None)
            os.environ.pop("CELERY_HOST_SCOPED_QUEUES", None)
            os.environ.pop("MP3_VIDEO_WORKFLOW_QUEUE", None)
            os.environ.pop("MP3_VIDEO_RENDER_QUEUE", None)

            with patch.object(celery_queue_routing.socket, "gethostname", return_value="v9deMacBook-Pro.local"):
                mbp_wf = celery_queue_routing.resolve_mp3_video_workflow_queue()
                mbp_render = celery_queue_routing.resolve_mp3_video_render_queue()

            with patch.object(celery_queue_routing.socket, "gethostname", return_value="Mac-mini-4.local"):
                mini_wf = celery_queue_routing.resolve_mp3_video_workflow_queue()
                mini_render = celery_queue_routing.resolve_mp3_video_render_queue()

        self.assertEqual(mbp_wf, "mp3_video_workflow.v9demacbook-pro")
        self.assertEqual(mini_wf, "mp3_video_workflow.mac-mini-4")
        self.assertNotEqual(mbp_wf, mini_wf)
        self.assertEqual(mbp_render, "render.v9demacbook-pro")
        self.assertEqual(mini_render, "render.mac-mini-4")
        self.assertNotEqual(mbp_render, mini_render)

    def test_disable_flag_restores_legacy_base_queues(self):
        with patch.dict(os.environ, {"CELERY_HOST_SCOPED_QUEUES": "0"}, clear=False):
            os.environ.pop("MP3_VIDEO_WORKFLOW_QUEUE", None)
            os.environ.pop("MP3_VIDEO_RENDER_QUEUE", None)
            self.assertEqual(celery_queue_routing.resolve_mp3_video_workflow_queue(), "mp3_video_workflow")
            self.assertEqual(celery_queue_routing.resolve_mp3_video_render_queue(), "render")

    def test_explicit_queue_and_host_tag_overrides(self):
        with patch.dict(
            os.environ,
            {
                "CELERY_HOST_TAG": "Studio-A",
                "CELERY_HOST_SCOPED_QUEUES": "1",
            },
            clear=False,
        ):
            os.environ.pop("MP3_VIDEO_WORKFLOW_QUEUE", None)
            os.environ.pop("MP3_VIDEO_RENDER_QUEUE", None)
            self.assertEqual(celery_queue_routing.resolve_mp3_video_workflow_queue(), "mp3_video_workflow.studio-a")
            self.assertEqual(celery_queue_routing.resolve_mp3_video_render_queue(), "render.studio-a")

        with patch.dict(
            os.environ,
            {
                "MP3_VIDEO_WORKFLOW_QUEUE": "custom_mp3_q",
                "MP3_VIDEO_RENDER_QUEUE": "custom_render_q",
            },
            clear=False,
        ):
            self.assertEqual(celery_queue_routing.resolve_mp3_video_workflow_queue(), "custom_mp3_q")
            self.assertEqual(celery_queue_routing.resolve_mp3_video_render_queue(), "custom_render_q")

    def test_celery_config_and_services_use_resolved_host_scoped_queues(self):
        import celery_config
        from apis.v1 import celery_monitor
        from services import mp3_video_workflow as mp3_service
        from tasks import mp3_video_workflow as mp3_task

        expected_wf = celery_queue_routing.resolve_mp3_video_workflow_queue()
        expected_render = celery_queue_routing.resolve_mp3_video_render_queue()
        declared_queues = {q.name for q in celery_config.celery_app.conf.task_queues}

        self.assertEqual(celery_config.MP3_VIDEO_WORKFLOW_QUEUE, expected_wf)
        self.assertEqual(celery_config.MP3_VIDEO_RENDER_QUEUE, expected_render)
        self.assertIn(expected_wf, declared_queues)
        self.assertIn(expected_render, declared_queues)
        self.assertIn("mp3_video_workflow", declared_queues)
        self.assertIn("render", declared_queues)
        self.assertEqual(
            celery_config.celery_app.conf.task_routes["tasks.mp3_video_workflow.process_job"]["queue"],
            expected_wf,
        )
        self.assertEqual(mp3_service.QUEUE_NAME, expected_wf)
        self.assertEqual(mp3_service.RENDER_QUEUE_NAME, expected_render)
        self.assertEqual(mp3_task.QUEUE_NAME, expected_wf)
        self.assertEqual(celery_monitor.SERVICES["mp3_video_workflow"]["queue"], expected_wf)


if __name__ == "__main__":
    unittest.main()
