import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from flask import Flask


BACKEND_DIR = Path(__file__).resolve().parents[2] / "src" / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from apis.v1.codex_pdf_analyses import bp as codex_pdf_bp  # noqa: E402
from models import User, db  # noqa: E402
from services.codex_pdf_analysis_service import (  # noqa: E402
    SECTION_ORDINALS,
    SUBMISSION_SCHEMA,
    _SNAPSHOT_STORE,
    get_codex_pdf_analysis_detail,
    list_codex_pdf_analysis_runs,
    save_codex_pdf_analysis,
)


def _sample_submission():
    sections = []
    for module_code, ordinal in sorted(SECTION_ORDINALS.items(), key=lambda pair: pair[1]):
        sections.append(
            {
                "module_code": module_code,
                "title": f"模块 {module_code}",
                "ordinal": ordinal,
                "summary_text": "结构化摘要",
                "evidence_state": "sufficient",
                "blocks": [
                    {
                        "kind": "finding",
                        "title": "核心结论",
                        "text": "单段发现说明",
                    }
                ],
            }
        )
    return {
        "schema": SUBMISSION_SCHEMA,
        "contract_version": "v2",
        "analysis_version": "codex-pdf-analysis/v2.0",
        "source": {
            "filename": "codex_sample.json",
            "exported_at": "2026-11-27T09:00:00Z",
            "sha256": "a" * 64,
            "record_count": 10,
            "total_download_count": 120,
        },
        "overall_summary": "整体分析摘要",
        "selected_candidate_title": "主推选题：AI 算力景气",
        "data_quality_note": "样本完整",
        "sources": [
            {
                "source_key": "src-1",
                "name": "高盛-算力产业链跟踪.pdf",
                "institution": "高盛",
                "report_date_text": "2026-11-27",
                "upload_time_text": "今天 09:00",
                "status": "done",
                "download_count": 42,
            }
        ],
        "sections": sections,
        "topics": [
            {
                "topic_name": "AI 算力",
                "classification_scope": "primary",
                "rank": 1,
                "pdf_count": 10,
                "total_download_count": 120,
                "average_download_count": 12.0,
                "institution_count": 1,
                "keywords_text": "算力, 芯片",
            }
        ],
        "rankings": [
            {
                "ranking_type": "single_pdf_top",
                "rank": 1,
                "source_key": "src-1",
                "topic_name": "AI 算力",
            }
        ],
        "targets": [
            {
                "ticker": "NVDA",
                "display_name": "英伟达",
                "main_topic": "AI 算力",
                "pdf_count": 1,
                "total_download_count": 42,
                "average_download_count": 42.0,
                "institution_count": 1,
                "institutions_text": "高盛",
                "aggregation_note": "高频追踪",
            }
        ],
        "candidates": [
            {
                "candidate_key": "cand-1",
                "track_code": "company_industry",
                "title": "主推选题：AI 算力景气",
                "parent_question": "资本开支周期是否延续？",
                "audience": "机构投资与产业研究者",
                "priority": 1,
                "new_evidence": "头部云厂商上修指引",
                "rationale": "下载热度与主题密度均居首位",
                "uncertainty_text": "供应链交期波动",
                "is_primary": True,
                "ordinal": 1,
            }
        ],
        "candidate_sources": [
            {
                "candidate_key": "cand-1",
                "source_key": "src-1",
                "source_role": "primary_report",
                "selection_reason": "核心数据支持",
            }
        ],
        "section_sources": [
            {
                "module_code": "overview",
                "source_key": "src-1",
                "source_role": "primary_report",
                "evidence_note": "总览引证",
            }
        ],
    }


class CodexPdfAnalysisCacheApiTest(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.app = Flask(__name__)
        self.app.config.update(
            TESTING=True,
            SECRET_KEY="test-secret-key",
            SQLALCHEMY_DATABASE_URI="sqlite:///:memory:",
            SQLALCHEMY_TRACK_MODIFICATIONS=False,
            CODEX_PDF_ANALYSIS_CACHE_ROOT=self.temp_dir.name,
        )
        db.init_app(self.app)
        self.ctx = self.app.app_context()
        self.ctx.push()
        db.create_all()
        db.session.add_all(
            [
                User(
                    username="codex-one",
                    email="codex-one@example.com",
                    password_hash="x",
                ),
                User(
                    username="codex-two",
                    email="codex-two@example.com",
                    password_hash="x",
                ),
            ]
        )
        db.session.commit()
        self.app.register_blueprint(codex_pdf_bp)
        self.client = self.app.test_client()

    def tearDown(self):
        db.session.remove()
        db.drop_all()
        self.ctx.pop()
        self.temp_dir.cleanup()

    def test_detail_caches_across_ram_and_ssd_and_enforces_user_scope(self):
        run = save_codex_pdf_analysis(1, _sample_submission())
        run_id = run.id

        with patch("utils.auth_utils.get_current_user", return_value=SimpleNamespace(id=1)):
            list_resp = self.client.get("/api/v1/codex-pdf-analyses/?page=1&per_page=20&include_latest=1")
        self.assertEqual(list_resp.status_code, 200)
        data = list_resp.get_json()["data"]
        self.assertEqual(data["pagination"]["total"], 1)
        self.assertEqual(data["latest_detail"]["run"]["id"], run_id)
        self.assertEqual(len(data["latest_detail"]["sections"]), 10)

        with _SNAPSHOT_STORE._detail_lock:
            _SNAPSHOT_STORE._detail_lru.clear()

        with patch(
            "services.codex_pdf_analysis_service.CodexPdfAnalysisRun.query",
            side_effect=AssertionError("SSD snapshot cache should serve detail without querying DB"),
        ):
            reloaded = get_codex_pdf_analysis_detail(1, run_id)
        self.assertIsNotNone(reloaded)
        self.assertEqual(reloaded["run"]["id"], run_id)
        self.assertEqual(len(reloaded["sources"]), 1)

        with patch("utils.auth_utils.get_current_user", return_value=SimpleNamespace(id=2)):
            forbidden = self.client.get(f"/api/v1/codex-pdf-analyses/{run_id}")
        self.assertEqual(forbidden.status_code, 404)

    def test_live_runs_index_swr_serves_cached_runs_immediately(self):
        run = save_codex_pdf_analysis(1, _sample_submission())
        run_id = run.id
        with patch.dict(os.environ, {"CODEX_PDF_ANALYSIS_CACHE_ENABLED": "1"}):
            rows, total = list_codex_pdf_analysis_runs(1, page=1, per_page=20)
            self.assertEqual(total, 1)
            self.assertEqual(rows[0]["id"], run_id)

            with patch(
                "services.codex_pdf_analysis_service.CodexPdfAnalysisRun.query",
                side_effect=AssertionError("Fresh cached runs_index should serve without querying DB"),
            ):
                cached_rows, cached_total = list_codex_pdf_analysis_runs(1, page=1, per_page=20)
            self.assertEqual(cached_total, 1)
            self.assertEqual(cached_rows[0]["id"], run_id)


if __name__ == "__main__":
    unittest.main()
