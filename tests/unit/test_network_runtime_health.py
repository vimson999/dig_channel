import contextlib
import importlib.util
import io
import json
import subprocess
import sys
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "diagnostics" / "network_runtime_health.py"
TARGET = "100.92.99.39"
VALUES = {
    "DATABASE_URL": "postgresql://user:secret@127.0.0.1:6432/runtime",
    "DIRECT_DATABASE_URL": "postgresql://user:secret@100.92.99.39:5432/runtime",
    "REDIS_URL": "redis://:secret@100.92.99.39:6379/0",
    "CELERY_BROKER_URL": "redis://:secret@100.92.99.39:6379/1",
    "CELERY_RESULT_BACKEND": "redis://:secret@100.92.99.39:6379/1",
}


class NetworkRuntimeHealthTest(unittest.TestCase):
    def load_module(self):
        self.assertTrue(SCRIPT.exists(), "one-shot network diagnostic is not implemented")
        spec = importlib.util.spec_from_file_location("network_runtime_health", SCRIPT)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def healthy_command(self, command, timeout):
        if command[:2] == ["tailscale", "status"]:
            return {"ok": True, "stdout": json.dumps({
                "BackendState": "Running", "TailscaleIPs": ["100.81.112.56"],
                "Self": {"Online": True}, "Health": [],
                "Peer": {"key": {"TailscaleIPs": [TARGET], "Relay": "lax"}},
            })}
        if command[:2] == ["tailscale", "ping"]:
            self.assertIn("--until-direct=false", command)
            self.assertLessEqual(timeout, 11)
            return {"ok": True, "stdout": (
                "pong from server (100.92.99.39) via 121.4.126.31:41641 in 31ms\n" * 3
            )}
        if command[:3] == ["route", "-n", "get"]:
            return {"ok": True, "stdout": "interface: utun4\ngateway: 100.81.112.56\n"}
        self.fail(f"unexpected command: {command[0]}")

    def test_control_plane_failure_does_not_hide_working_data_plane(self):
        module = self.load_module()

        def command(command, timeout):
            result = self.healthy_command(command, timeout)
            if command[:2] == ["tailscale", "status"]:
                payload = json.loads(result["stdout"])
                payload["Self"]["Online"] = False
                payload["Health"] = ["Can't reach the Tailscale coordination server."]
                result["stdout"] = json.dumps(payload)
            return result

        report = module.collect_report(
            VALUES, command_runner=command,
            probe_runner=lambda *_: {"ok": True, "elapsed_ms": 30.0},
        )
        self.assertFalse(report["ok"])
        self.assertFalse(report["coordination"]["ok"])
        self.assertIn("coordination_unreachable", report["coordination"]["issues"])
        self.assertEqual(report["path"]["kind"], "direct")
        self.assertTrue(all(item["ok"] for item in report["services"].values()))
        self.assertTrue(report["checked_at"].endswith("+08:00"))

    def test_relay_metadata_does_not_override_observed_direct_pings(self):
        module = self.load_module()
        report = module.collect_report(
            VALUES, command_runner=self.healthy_command,
            probe_runner=lambda *_: {"ok": True, "elapsed_ms": 30.0},
        )
        self.assertTrue(report["ok"])
        self.assertEqual(report["path"]["kind"], "direct")
        self.assertEqual(report["path"]["rtt_ms"], [31.0, 31.0, 31.0])

    def test_observed_relay_is_reported_without_claiming_service_failure(self):
        module = self.load_module()
        result = module.summarize_ping(
            "pong from server (100.92.99.39) via DERP(lax) in 0.4s\n" * 2,
            expected_count=2, command_ok=True,
        )
        self.assertTrue(result["ok"])
        self.assertEqual(result["kind"], "relay")
        self.assertEqual(result["rtt_ms"], [400.0, 400.0])
        partial = module.summarize_ping(
            "pong from server (100.92.99.39) via DERP(lax) in 400ms\ntimed out\n",
            expected_count=2, command_ok=False,
        )
        self.assertFalse(partial["ok"])
        self.assertEqual(partial["received"], 1)

    def test_failed_postgres_probe_does_not_skip_redis_or_pooled_database(self):
        module = self.load_module()
        called = []

        def probe(kind, url, timeout):
            called.append((kind, url))
            if kind == "postgres" and "100.92.99.39" in url:
                return {"ok": False, "error_type": "TimeoutExpired"}
            return {"ok": True, "elapsed_ms": 20.0}

        report = module.collect_report(
            VALUES, command_runner=self.healthy_command, probe_runner=probe,
        )
        self.assertFalse(report["ok"])
        self.assertFalse(report["services"]["postgres_direct"]["ok"])
        self.assertTrue(report["services"]["postgres_pool"]["ok"])
        self.assertTrue(report["services"]["redis_broker"]["ok"])
        self.assertIn(("redis", VALUES["REDIS_URL"]), called)
        self.assertIn(("redis", VALUES["CELERY_BROKER_URL"]), called)
        self.assertNotIn("secret", json.dumps(report))

    def test_probe_credentials_are_sent_over_stdin_and_failure_text_is_discarded(self):
        module = self.load_module()
        calls = []

        def run(command, **kwargs):
            calls.append((command, kwargs))
            raise subprocess.TimeoutExpired(command, kwargs["timeout"], output="secret")

        with patch.object(module.subprocess, "run", side_effect=run):
            result = module.run_probe("postgres", VALUES["DATABASE_URL"], 0.25)
        self.assertEqual(result["error_type"], "TimeoutExpired")
        self.assertNotIn("secret", json.dumps(result))
        self.assertNotIn("secret", " ".join(calls[0][0]))
        self.assertEqual(json.loads(calls[0][1]["input"])["url"], VALUES["DATABASE_URL"])
        self.assertEqual(calls[0][1]["timeout"], 0.25)

    def test_real_child_deadline_returns_without_waiting_for_stalled_probe(self):
        module = self.load_module()
        run = subprocess.run

        def stalled_child(command, **kwargs):
            return run([sys.executable, "-c", "import time; time.sleep(10)"], **kwargs)

        start = time.monotonic()
        with patch.object(module.subprocess, "run", side_effect=stalled_child):
            result = module.run_probe("redis", VALUES["REDIS_URL"], 0.15)
        self.assertFalse(result["ok"])
        self.assertEqual(result["error_type"], "TimeoutExpired")
        self.assertLess(time.monotonic() - start, 2)

    def test_postgres_child_only_executes_select_one_and_closes_connection(self):
        module = self.load_module()
        statements, closed = [], []

        class Cursor:
            def __enter__(self): return self
            def __exit__(self, *_): pass
            def execute(self, sql): statements.append(sql)
            def fetchone(self): return (1,)

        connection = SimpleNamespace(cursor=Cursor, close=lambda: closed.append(True))
        postgres = SimpleNamespace(connect=lambda *_, **__: connection)
        with patch.dict(sys.modules, {"psycopg2": postgres}):
            result = module.probe_protocol("postgres", VALUES["DATABASE_URL"], 1)
        self.assertTrue(result["ok"])
        self.assertEqual(statements, ["SELECT 1"])
        self.assertEqual(closed, [True])
        self.assertGreaterEqual(result["connect_ms"], 0)
        self.assertGreaterEqual(result["query_ms"], 0)

    def test_redis_child_requires_successful_ping_and_closes_client(self):
        module = self.load_module()
        closed = []
        client = SimpleNamespace(ping=lambda: False, close=lambda: closed.append(True))
        redis = SimpleNamespace(Redis=SimpleNamespace(from_url=lambda *_, **__: client))
        with patch.dict(sys.modules, {"redis": redis}):
            result = module.probe_protocol("redis", VALUES["REDIS_URL"], 1)
        self.assertFalse(result["ok"])
        self.assertEqual(closed, [True])

    def test_missing_dependency_returns_json_and_nonzero_without_exception_secrets(self):
        module = self.load_module()
        output = io.StringIO()
        with patch.object(module, "load_values", side_effect=ImportError("secret DSN")), \
                contextlib.redirect_stdout(output):
            code = module.main([])
        report = json.loads(output.getvalue())
        self.assertNotEqual(code, 0)
        self.assertFalse(report["ok"])
        self.assertEqual(report["error_type"], "ImportError")
        self.assertNotIn("secret", output.getvalue())

    def test_proxy_tun_fallback_and_missing_urls_fail_closed(self):
        module = self.load_module()

        def command(command, timeout):
            result = self.healthy_command(command, timeout)
            if command[:3] == ["route", "-n", "get"]:
                result["stdout"] = "gateway: 198.18.0.1\ninterface: utun0\n"
            return result

        report = module.collect_report(
            {"DIRECT_DATABASE_URL": VALUES["DIRECT_DATABASE_URL"]},
            command_runner=command, probe_runner=lambda *_: {"ok": True},
        )
        self.assertFalse(report["ok"])
        self.assertFalse(report["route"]["ok"])
        self.assertFalse(report["services"]["redis_cache"]["ok"])

    def test_slow_database_handshake_is_degraded_even_when_query_is_fast(self):
        module = self.load_module()
        report = module.collect_report(
            VALUES, command_runner=self.healthy_command,
            probe_runner=lambda kind, *_: {
                "ok": True, "connect_ms": 1200 if kind == "postgres" else 20,
                "query_ms": 30, "elapsed_ms": 1230 if kind == "postgres" else 50,
            },
        )
        self.assertFalse(report["ok"])
        self.assertTrue(report["services"]["postgres_direct"]["reachable"])
        self.assertTrue(report["services"]["postgres_direct"]["slow"])
        self.assertTrue(report["services"]["redis_cache"]["ok"])

    def test_running_without_assigned_ip_is_not_healthy(self):
        module = self.load_module()

        def command(command, timeout):
            result = self.healthy_command(command, timeout)
            if command[:2] == ["tailscale", "status"]:
                payload = json.loads(result["stdout"])
                payload.pop("TailscaleIPs")
                result["stdout"] = json.dumps(payload)
            return result

        report = module.collect_report(
            VALUES, command_runner=command,
            probe_runner=lambda *_: {"ok": True, "elapsed_ms": 30},
        )
        self.assertFalse(report["coordination"]["ok"])
        self.assertIn("missing_tailscale_ip", report["coordination"]["issues"])


if __name__ == "__main__":
    unittest.main()
