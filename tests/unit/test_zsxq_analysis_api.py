import hashlib
import hmac
import io
import json
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from flask import Flask, request


BACKEND_DIR = Path(__file__).resolve().parents[2] / "src" / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from models import User, db  # noqa: E402
from services.zsxq_analysis_service import create_analysis_run  # noqa: E402
from services.zsxq_history_api_client_service import (  # noqa: E402
    ANALYSIS_WRITE_SCOPE,
    create_history_api_client,
)
from apis.v1 import zsxq_analysis as zsxq_analysis_api  # noqa: E402
from apis.v1.zsxq_analysis import bp  # noqa: E402


def _source(kind="pdf", name="AI大模型资料.pdf"):
    return json.dumps(
        {
            "schema": "zsxq-list-export/v1",
            "kind": kind,
            "exportedAt": "2026-09-02T02:31:01.385Z",
            "summary": {"total": 1},
            "items": [
                {
                    "downloadCount": 7,
                    "duration": 60 if kind == "audio" else 0,
                    "fileId": f"{kind}-1",
                    "fileSize": 100,
                    "groupName": "测试分组",
                    "name": name,
                    "status": "done",
                    "topicId": f"{kind}-topic",
                    "uploadTime": "2026-09-02T10:00:00+08:00",
                }
            ],
        },
        ensure_ascii=False,
    ).encode("utf-8")


class ZsxqAnalysisApiTest(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.app = Flask(__name__)
        self.app.config.update(
            TESTING=True,
            SECRET_KEY="test-secret-key",
            SQLALCHEMY_DATABASE_URI="sqlite:///:memory:",
            SQLALCHEMY_TRACK_MODIFICATIONS=False,
            ZSXQ_ANALYSIS_ARTIFACT_ROOT=self.temp_dir.name,
        )
        db.init_app(self.app)
        self.ctx = self.app.app_context()
        self.ctx.push()
        db.create_all()
        db.session.add_all(
            [
                User(
                    username="api-one",
                    email="api-one@example.com",
                    password_hash="x",
                ),
                User(
                    username="api-two",
                    email="api-two@example.com",
                    password_hash="x",
                ),
            ]
        )
        db.session.commit()
        self.app.register_blueprint(bp)
        self.client = self.app.test_client()

    def tearDown(self):
        db.session.remove()
        db.drop_all()
        self.ctx.pop()
        self.temp_dir.cleanup()

    def test_all_endpoints_require_login(self):
        with patch("utils.auth_utils.get_current_user", return_value=None):
            response = self.client.get("/api/v1/zsxq-analysis/runs")
        self.assertEqual(response.status_code, 401)
        self.assertFalse(response.get_json()["success"])

    def test_history_list_is_user_and_kind_scoped_and_narrow(self):
        pdf_one = create_analysis_run(
            user_id=1, source_bytes=_source("pdf"), source_filename="one.json"
        )
        create_analysis_run(
            user_id=2,
            source_bytes=_source("pdf", "另一个资料.pdf"),
            source_filename="two.json",
        )
        create_analysis_run(
            user_id=1,
            source_bytes=_source("audio", "闭门会.mp3"),
            source_filename="audio.json",
        )

        with patch(
            "utils.auth_utils.get_current_user",
            return_value=SimpleNamespace(id=1),
        ):
            response = self.client.get("/api/v1/zsxq-analysis/runs?kind=pdf")

        self.assertEqual(response.status_code, 200)
        payload = response.get_json()["data"]
        self.assertEqual(payload["pagination"]["total"], 1)
        self.assertEqual(payload["items"][0]["id"], pdf_one.id)
        self.assertEqual(payload["items"][0]["kind"], "pdf")
        self.assertNotIn("source_artifact_path", payload["items"][0])
        self.assertNotIn("items", payload["items"][0])
        self.assertNotIn("keywords", payload["items"][0])

    def test_history_list_requires_one_explicit_kind(self):
        with patch(
            "utils.auth_utils.get_current_user",
            return_value=SimpleNamespace(id=1),
        ):
            response = self.client.get("/api/v1/zsxq-analysis/runs")

        self.assertEqual(response.status_code, 400)
        self.assertIn("kind", response.get_json()["error"]["message"])

    def test_other_users_cannot_read_detail_items_or_source(self):
        other_run = create_analysis_run(
            user_id=2,
            source_bytes=_source("pdf"),
            source_filename="other.json",
        )

        with patch(
            "utils.auth_utils.get_current_user",
            return_value=SimpleNamespace(id=1),
        ):
            detail = self.client.get(
                f"/api/v1/zsxq-analysis/runs/{other_run.id}"
            )
            items = self.client.get(
                f"/api/v1/zsxq-analysis/runs/{other_run.id}/items"
            )
            source = self.client.get(
                f"/api/v1/zsxq-analysis/runs/{other_run.id}/source"
            )

        self.assertEqual(detail.status_code, 404)
        self.assertEqual(items.status_code, 404)
        self.assertEqual(source.status_code, 404)

    def test_upload_persists_one_run_and_source_endpoint_returns_exact_bytes(
        self,
    ):
        source = _source("pdf")
        with patch(
            "utils.auth_utils.get_current_user",
            return_value=SimpleNamespace(id=1),
        ):
            response = self.client.post(
                "/api/v1/zsxq-analysis/runs",
                data={
                    "kind": "pdf",
                    "file": (io.BytesIO(source), "upload.json"),
                },
                content_type="multipart/form-data",
            )

        self.assertEqual(response.status_code, 201)
        run_id = response.get_json()["data"]["run"]["id"]
        with patch(
            "utils.auth_utils.get_current_user",
            return_value=SimpleNamespace(id=1),
        ):
            source_response = self.client.get(
                f"/api/v1/zsxq-analysis/runs/{run_id}/source"
            )
        self.assertEqual(source_response.status_code, 200)
        self.assertEqual(source_response.data, source)

    def test_upload_rejects_cross_tab_kind(self):
        with patch(
            "utils.auth_utils.get_current_user",
            return_value=SimpleNamespace(id=1),
        ):
            response = self.client.post(
                "/api/v1/zsxq-analysis/runs",
                data={
                    "kind": "audio",
                    "file": (io.BytesIO(_source("pdf")), "pdf.json"),
                },
                content_type="multipart/form-data",
            )
        self.assertEqual(response.status_code, 400)
        self.assertIn("Tab", response.get_json()["error"]["message"])

    def test_upload_releases_auth_session_before_reading_file_stream(self):
        observed_transaction_states = []
        with self.app.test_request_context(
            "/api/v1/zsxq-analysis/runs",
            method="POST",
            data={
                "kind": "pdf",
                "file": (io.BytesIO(_source("pdf")), "upload.json"),
            },
            content_type="multipart/form-data",
        ):
            upload = request.files["file"]
            source_stream = upload.stream

            class TrackingStream:
                def read(self, *args, **kwargs):
                    observed_transaction_states.append(
                        db.session().in_transaction()
                    )
                    return source_stream.read(*args, **kwargs)

            upload.stream = TrackingStream()
            current_user = db.session.get(User, 1)
            self.assertTrue(db.session().in_transaction())

            response = self.app.make_response(
                zsxq_analysis_api.create_run.__wrapped__(current_user)
            )

        self.assertEqual(response.status_code, 201)
        self.assertEqual(observed_transaction_states, [False])

    def test_push_accepts_logged_in_user_and_audio_pdf_filtering(self):
        source = _source("audio-pdf", "闭门调研_纪要.pdf")
        with patch(
            "utils.auth_utils.get_current_user",
            return_value=SimpleNamespace(id=1),
        ):
            response = self.client.post(
                "/api/v1/zsxq-analysis/runs/push?kind=audio-pdf",
                data=source,
                content_type="application/json",
            )
        self.assertEqual(response.status_code, 201)
        data = response.get_json()["data"]
        self.assertEqual(data["run"]["kind"], "audio-pdf")
        self.assertIn("kind=audio-pdf", data["view_url"])

        with patch(
            "utils.auth_utils.get_current_user",
            return_value=SimpleNamespace(id=1),
        ):
            items_resp = self.client.get(
                f"/api/v1/zsxq-analysis/runs/{data['run']['id']}/items?q=闭门&min_downloads=5&sort=downloads_asc"
            )
        self.assertEqual(items_resp.status_code, 200)
        self.assertEqual(items_resp.get_json()["data"]["pagination"]["total"], 1)

    def test_push_accepts_signed_write_client_and_rejects_read_only_client(self):
        read_only = create_history_api_client(tenant_id="t1", name="只读客户端")
        writer = create_history_api_client(
            tenant_id="t2",
            name="推送客户端",
            scopes=[ANALYSIS_WRITE_SCOPE],
            created_by_user_id=1,
        )
        body = _source("audio-pdf", "署名纪要.pdf")

        def signed_headers(client):
            timestamp = str(int(time.time()))
            signing_string = "\n".join(
                [
                    client["app_id"],
                    timestamp,
                    "POST",
                    "/api/v1/zsxq-analysis/runs/push",
                    hashlib.sha256(body).hexdigest(),
                ]
            )
            signature = hmac.new(
                client["secret"].encode("utf-8"),
                signing_string.encode("utf-8"),
                hashlib.sha256,
            ).hexdigest()
            return {
                "X-App-Id": client["app_id"],
                "X-Timestamp": timestamp,
                "X-Signature": signature,
            }

        with patch("utils.auth_utils.get_current_user", return_value=None):
            denied = self.client.post(
                "/api/v1/zsxq-analysis/runs/push",
                data=body,
                content_type="application/json",
                headers=signed_headers(read_only),
            )
            accepted = self.client.post(
                "/api/v1/zsxq-analysis/runs/push",
                data=body,
                content_type="application/json",
                headers=signed_headers(writer),
            )

        self.assertEqual(denied.status_code, 401)
        self.assertEqual(accepted.status_code, 201)
        self.assertEqual(accepted.get_json()["data"]["run"]["kind"], "audio-pdf")

    def test_push_accepts_pdf_and_audio_kinds(self):
        with patch(
            "utils.auth_utils.get_current_user",
            return_value=SimpleNamespace(id=1),
        ):
            pdf_resp = self.client.post(
                "/api/v1/zsxq-analysis/runs/push?kind=pdf",
                data=_source("pdf", "标准研报.pdf"),
                content_type="application/json",
            )
            audio_resp = self.client.post(
                "/api/v1/zsxq-analysis/runs/push?kind=audio",
                data=_source("audio", "闭门录音.mp3"),
                content_type="application/json",
            )

        self.assertEqual(pdf_resp.status_code, 201)
        self.assertEqual(pdf_resp.get_json()["data"]["run"]["kind"], "pdf")
        self.assertIn("kind=pdf", pdf_resp.get_json()["data"]["view_url"])

        self.assertEqual(audio_resp.status_code, 201)
        self.assertEqual(audio_resp.get_json()["data"]["run"]["kind"], "audio")
        self.assertIn("kind=audio", audio_resp.get_json()["data"]["view_url"])

    def test_runs_include_latest_detail_and_items_date_filter(self):
        payload = json.dumps(
            {
                "schema": "zsxq-list-export/v1",
                "kind": "audio-pdf",
                "exportedAt": "2026-11-27T09:00:00.000Z",
                "summary": {"total": 3},
                "items": [
                    {
                        "name": "今日高热纪要.pdf",
                        "downloadCount": 30,
                        "fileSize": 2048,
                        "status": "done",
                        "fileId": "ap-1",
                        "uploadTime": "2026-11-27T08:00:00+08:00",
                    },
                    {
                        "name": "昨日纪要.pdf",
                        "downloadCount": 15,
                        "fileSize": 1024,
                        "status": "done",
                        "fileId": "ap-2",
                        "uploadTime": "2026-11-26T18:00:00+08:00",
                    },
                    {
                        "name": "五天前旧纪要.pdf",
                        "downloadCount": 50,
                        "fileSize": 4096,
                        "status": "done",
                        "fileId": "ap-3",
                        "uploadTime": "2026-11-22T10:00:00+08:00",
                    },
                ],
            },
            ensure_ascii=False,
        ).encode("utf-8")

        with patch(
            "utils.auth_utils.get_current_user",
            return_value=SimpleNamespace(id=1),
        ):
            push_resp = self.client.post(
                "/api/v1/zsxq-analysis/runs/push?kind=audio-pdf",
                data=payload,
                content_type="application/json",
            )
            self.assertEqual(push_resp.status_code, 201)
            run_id = push_resp.get_json()["data"]["run"]["id"]

            runs_resp = self.client.get(
                "/api/v1/zsxq-analysis/runs?kind=audio-pdf&include_latest=1"
            )
            detail_resp = self.client.get(
                f"/api/v1/zsxq-analysis/runs/{run_id}?include_items=1"
            )
            filtered_resp = self.client.get(
                f"/api/v1/zsxq-analysis/runs/{run_id}/items?date_from=2026-11-26&date_to=2026-11-27"
            )
            bad_date_resp = self.client.get(
                f"/api/v1/zsxq-analysis/runs/{run_id}/items?date_from=2026/11/26"
            )

        self.assertEqual(runs_resp.status_code, 200)
        runs_data = runs_resp.get_json()["data"]
        self.assertNotIn("items", runs_data["items"][0])
        self.assertEqual(runs_data["latest_detail"]["run"]["id"], run_id)
        self.assertEqual(len(runs_data["latest_detail"]["items"]), 3)

        self.assertEqual(detail_resp.status_code, 200)
        self.assertEqual(len(detail_resp.get_json()["data"]["items"]), 3)

        self.assertEqual(filtered_resp.status_code, 200)
        filtered_items = filtered_resp.get_json()["data"]["items"]
        self.assertEqual(
            [item["file_id"] for item in filtered_items],
            ["ap-1", "ap-2"],
        )

        self.assertEqual(bad_date_resp.status_code, 400)

    def test_async_push_returns_queued_run_and_all_read_endpoints_work_before_db_drain(self):
        from services.zsxq_analysis_service import drain_pending_ingest_jobs, get_analysis_run

        payload = json.dumps(
            {
                "schema": "zsxq-list-export/v1",
                "kind": "audio-pdf",
                "exportedAt": "2026-11-27T09:00:00.000Z",
                "summary": {"total": 2},
                "items": [
                    {
                        "name": "异步队列今日.pdf",
                        "downloadCount": 18,
                        "status": "done",
                        "fileId": "aq-1",
                        "uploadTime": "2026-11-27T08:00:00+08:00",
                    },
                    {
                        "name": "异步队列三天前.pdf",
                        "downloadCount": 30,
                        "status": "done",
                        "fileId": "aq-2",
                        "uploadTime": "2026-11-24T08:00:00+08:00",
                    },
                ],
            },
            ensure_ascii=False,
        ).encode("utf-8")

        with patch.dict("os.environ", {"ZSXQ_ANALYSIS_ASYNC_QUEUE": "1"}), patch(
            "utils.auth_utils.get_current_user",
            return_value=SimpleNamespace(id=1),
        ):
            push_resp = self.client.post(
                "/api/v1/zsxq-analysis/runs/push?kind=audio-pdf",
                data=payload,
                content_type="application/json",
            )
            self.assertEqual(push_resp.status_code, 201)
            run_id = push_resp.get_json()["data"]["run"]["id"]
            self.assertEqual(push_resp.get_json()["data"]["run"]["status"], "queued")
            self.assertIsNone(get_analysis_run(user_id=1, run_id=run_id))

            runs_resp = self.client.get(
                "/api/v1/zsxq-analysis/runs?kind=audio-pdf&include_latest=1"
            )
            detail_resp = self.client.get(
                f"/api/v1/zsxq-analysis/runs/{run_id}?include_items=1"
            )
            items_resp = self.client.get(
                f"/api/v1/zsxq-analysis/runs/{run_id}/items?date_from=2026-11-26&date_to=2026-11-27"
            )
            source_resp = self.client.get(
                f"/api/v1/zsxq-analysis/runs/{run_id}/source"
            )

        self.assertEqual(runs_resp.status_code, 200)
        self.assertEqual(
            runs_resp.get_json()["data"]["latest_detail"]["run"]["id"],
            run_id,
        )
        self.assertEqual(detail_resp.status_code, 200)
        self.assertEqual(len(detail_resp.get_json()["data"]["items"]), 2)
        self.assertEqual(items_resp.status_code, 200)
        self.assertEqual(
            [item["file_id"] for item in items_resp.get_json()["data"]["items"]],
            ["aq-1"],
        )
        self.assertEqual(source_resp.status_code, 200)
        self.assertEqual(source_resp.data, payload)
        source_resp.close()

        self.assertEqual(drain_pending_ingest_jobs(max_jobs=10), 1)
        self.assertEqual(get_analysis_run(user_id=1, run_id=run_id).status, "completed")


if __name__ == "__main__":
    unittest.main()
