import subprocess
import unittest
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[2]


class ZsxqAnalysisFrontendContractTest(unittest.TestCase):
    def test_page_has_one_entry_two_independent_tabs_and_history_regions(self):
        html = (PROJECT_ROOT / "src/frontend/zsxq-analysis.html").read_text()
        self.assertIn('href="css/zsxq-lab.css', html)
        self.assertIn('data-analysis-kind="pdf"', html)
        self.assertIn('data-analysis-kind="audio"', html)
        self.assertIn('data-analysis-kind="audio-pdf"', html)
        self.assertIn('id="items-sort-select"', html)
        self.assertIn('value="duration_desc"', html)
        self.assertIn('value="duration_asc"', html)
        self.assertIn('id="items-search-input"', html)
        self.assertIn('id="items-status-filter"', html)
        self.assertIn('id="analysis-upload-form"', html)
        self.assertIn('id="analysis-history-list"', html)
        self.assertIn('id="analysis-keyword-cloud"', html)
        self.assertIn('id="analysis-trend-chart"', html)

    def test_frontend_uses_separate_history_detail_and_item_endpoints(self):
        script = (
            PROJECT_ROOT / "src/frontend/js/zsxq-analysis.js"
        ).read_text()
        self.assertIn("/zsxq-analysis/runs", script)
        self.assertIn("/items", script)
        self.assertIn("/source", script)
        self.assertIn("state.kind", script)

    def test_audio_metrics_render_short_medium_and_long_duration_buckets(self):
        script = (
            PROJECT_ROOT / "src/frontend/js/zsxq-analysis.js"
        ).read_text(encoding="utf-8")

        self.assertIn("duration_distribution", script)
        self.assertIn("短 / 中 / 长", script)
        self.assertNotIn(
            "Promise.all([loadHistory('pdf'), loadHistory('audio')])", script
        )

    def test_upload_and_detail_responses_are_bound_to_request_tab(self):
        script = (
            PROJECT_ROOT / "src/frontend/js/zsxq-analysis.js"
        ).read_text(encoding="utf-8")

        self.assertIn("const fileAtRequest = state.selectedFile", script)
        self.assertIn("formData.append('kind', kindAtRequest)", script)
        self.assertIn("formData.append('file', fileAtRequest)", script)
        self.assertIn("state.currentRunByKind.set(kindAtRequest", script)
        self.assertIn("detailRequestSerial", script)
        self.assertNotIn("state.currentRunByKind.set(state.kind", script)

    def test_history_and_item_requests_reject_stale_responses(self):
        contract = (
            PROJECT_ROOT
            / "tests/frontend/zsxq_analysis_request_race_contract.js"
        )
        completed = subprocess.run(
            ["node", str(contract)],
            cwd=PROJECT_ROOT,
            check=False,
            capture_output=True,
            text=True,
        )
        self.assertEqual(
            completed.returncode,
            0,
            completed.stderr or completed.stdout,
        )

    def test_history_download_total_column_is_labeled_correctly(self):
        script = (
            PROJECT_ROOT / "src/frontend/js/zsxq-analysis.js"
        ).read_text(encoding="utf-8")

        self.assertIn('<span>下载总数</span>', script)
        self.assertNotIn('<span>分析时间</span>', script)

    def test_shared_navigation_knows_the_new_page(self):
        script = (
            PROJECT_ROOT / "src/frontend/js/shared-navigation.js"
        ).read_text()
        self.assertIn('"id": "zsxq-analysis"', script)
        self.assertIn('"href": "zsxq-analysis.html"', script)

    def test_frontend_script_has_valid_javascript_syntax(self):
        result = subprocess.run(
            ["node", "--check", str(PROJECT_ROOT / "src/frontend/js/zsxq-analysis.js")],
            cwd=PROJECT_ROOT,
            check=False,
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_frontend_supports_two_day_default_date_filter_and_single_roundtrip_cache(self):
        html = (PROJECT_ROOT / "src/frontend/zsxq-analysis.html").read_text(
            encoding="utf-8"
        )
        script = (
            PROJECT_ROOT / "src/frontend/js/zsxq-analysis.js"
        ).read_text(encoding="utf-8")

        self.assertIn('id="items-date-from"', html)
        self.assertIn('id="items-date-to"', html)
        self.assertIn('data-date-preset="2d"', html)
        self.assertIn('data-date-preset="all"', html)
        self.assertIn("applyDatePreset('2d'", script)
        self.assertIn("include_latest", script)
        self.assertIn("include_items=1", script)
        self.assertIn("applyClientItemFilters", script)


if __name__ == "__main__":
    unittest.main()
