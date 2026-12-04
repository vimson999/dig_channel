import importlib.util
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch


PROJECT_ROOT = Path(__file__).resolve().parents[2]
GUARD_PATH = PROJECT_ROOT / "scripts" / "dev" / "check-boot-runtime-dependencies.py"


def load_guard_module():
    spec = importlib.util.spec_from_file_location("boot_runtime_guard", GUARD_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class BootRuntimeGuardTest(unittest.TestCase):
    def test_tailscale_identity_must_be_online_with_an_address(self):
        guard = load_guard_module()

        self.assertEqual(
            guard.validate_tailscale_status(
                {
                    "BackendState": "Running",
                    "TailscaleIPs": ["100.96.3.12"],
                    "Self": {"Online": True},
                }
            ),
            [],
        )
        self.assertEqual(
            guard.validate_tailscale_status(
                {
                    "BackendState": "NeedsLogin",
                    "TailscaleIPs": None,
                    "Self": {"Online": False},
                }
            ),
            [
                "Tailscale backend is NeedsLogin, expected Running",
                "Tailscale has no assigned IP",
                "Tailscale self node is offline",
            ],
        )

    def test_database_route_rejects_proxy_tun_fallback(self):
        guard = load_guard_module()

        healthy = """
           route to: 100.92.99.39
        destination: 100.64.0.0
          interface: utun5
        """
        fallback = """
           route to: 100.92.99.39
        destination: 100.92.99.39
              gateway: 198.18.0.1
          interface: utun0
        """

        self.assertEqual(guard.validate_private_route(healthy), [])
        self.assertEqual(
            guard.validate_private_route(fallback),
            ["private service route is using proxy TUN address 198.18.0.1"],
        )

    def test_private_route_requires_a_utun_interface(self):
        guard = load_guard_module()

        self.assertEqual(
            guard.validate_private_route(
                "gateway: 192.168.1.1\ninterface: en0\n"
            ),
            ["private service route is not using a utun interface"],
        )

    def test_postgresql_probe_executes_authenticated_query(self):
        guard = load_guard_module()
        connection = MagicMock()
        cursor = connection.cursor.return_value.__enter__.return_value

        with patch.object(guard.psycopg2, "connect", return_value=connection) as connect:
            guard.probe_runtime_url(
                "PostgreSQL",
                "postgresql://guard:secret@100.92.99.39:5432/runtime",
                2.2,
            )

        connect.assert_called_once_with(
            "postgresql://guard:secret@100.92.99.39:5432/runtime",
            connect_timeout=3,
            application_name="dig_ytb_boot_guard",
        )
        cursor.execute.assert_called_once_with("SELECT 1")
        connection.close.assert_called_once_with()

    def test_redis_probe_requires_ping_response(self):
        guard = load_guard_module()
        client = MagicMock()

        with patch.object(guard.redis.Redis, "from_url", return_value=client) as from_url:
            guard.probe_runtime_url(
                "Redis cache",
                "redis://:secret@100.92.99.39:6379/0",
                2.2,
            )

        from_url.assert_called_once_with(
            "redis://:secret@100.92.99.39:6379/0",
            socket_connect_timeout=2.2,
            socket_timeout=2.2,
        )
        client.ping.assert_called_once_with()
        client.close.assert_called_once_with()

    def test_loopback_hosts_are_not_treated_as_tailscale_private_routes(self):
        guard = load_guard_module()

        self.assertFalse(guard._is_private_ip("127.0.0.1"))
        self.assertFalse(guard._is_private_ip("localhost"))
        self.assertFalse(guard._is_private_ip("::1"))
        self.assertTrue(guard._is_private_ip("100.92.99.39"))
        self.assertTrue(guard._is_private_ip("192.168.1.10"))

    def test_all_loopback_ssh_tunnel_and_local_redis_skips_tailscale_check(self):
        guard = load_guard_module()
        env = {
            "DIRECT_DATABASE_URL": "postgresql://u:p@127.0.0.1:15432/show_ytb_data",
            "REDIS_URL": "redis://127.0.0.1:6379/7",
            "CELERY_BROKER_URL": "redis://127.0.0.1:6379/8",
            "CELERY_RESULT_BACKEND": "redis://127.0.0.1:6379/9",
        }
        with (
            patch.object(guard, "dotenv_values", return_value={}),
            patch.object(guard, "_run") as run_cmd,
            patch.object(guard, "probe_runtime_url") as probe,
        ):
            errors = guard.check_dependencies(environ=env, timeout=2.0)

        self.assertEqual(errors, [])
        run_cmd.assert_not_called()
        probed = [call.args[0] for call in probe.call_args_list]
        self.assertEqual(probed, ["PostgreSQL", "Redis cache"])

    def test_mixed_tailscale_pg_and_local_redis_checks_utun_only_for_private_host(self):
        guard = load_guard_module()
        env = {
            "DIRECT_DATABASE_URL": "postgresql://u:p@100.92.99.39:5432/show_ytb_data",
            "REDIS_URL": "redis://127.0.0.1:6379/4",
            "CELERY_BROKER_URL": "redis://127.0.0.1:6379/5",
            "CELERY_RESULT_BACKEND": "redis://127.0.0.1:6379/6",
        }

        def fake_run(cmd, timeout):
            if cmd[:2] == ["tailscale", "status"]:
                return '{"BackendState":"Running","TailscaleIPs":["100.96.3.12"],"Self":{"Online":true}}'
            if cmd == ["route", "-n", "get", "100.92.99.39"]:
                return "route to: 100.92.99.39\ninterface: utun5\n"
            raise AssertionError(f"Unexpected command: {cmd}")

        with (
            patch.object(guard, "dotenv_values", return_value={}),
            patch.object(guard, "_run", side_effect=fake_run) as run_cmd,
            patch.object(guard, "probe_runtime_url") as probe,
        ):
            errors = guard.check_dependencies(environ=env, timeout=2.0)

        self.assertEqual(errors, [])
        self.assertEqual(
            [call.args[0] for call in run_cmd.call_args_list],
            [["tailscale", "status", "--json"], ["route", "-n", "get", "100.92.99.39"]],
        )
        self.assertEqual(probe.call_count, 2)


if __name__ == "__main__":
    unittest.main()
