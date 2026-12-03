import importlib.util
from pathlib import Path
import stat
import sys
import pytest


PROJECT_ROOT = Path(__file__).resolve().parents[2]
SCRIPT_PATH = PROJECT_ROOT / "scripts" / "dev" / "switch_redis_mode.py"


def _load_module():
    spec = importlib.util.spec_from_file_location("switch_redis_mode", SCRIPT_PATH)
    module = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    sys.modules["switch_redis_mode"] = module
    spec.loader.exec_module(module)
    return module


mod = _load_module()


class _FakeRedis:
    def __init__(self, *, reachable=True, keys=None, bindings=0):
        self._reachable = reachable
        self._keys = keys or {}
        self._bindings = bindings

    def ping(self):
        if not self._reachable:
            raise ConnectionError("refused")
        return True

    def scan_iter(self, match="*", count=200):
        if not self._reachable:
            raise ConnectionError("refused")
        return iter(self._keys.keys())

    def type(self, key):
        return self._keys[key][0]

    def llen(self, key):
        return self._keys[key][1]

    def scard(self, key):
        return self._bindings


def test_mask_and_local_detection_distinguishes_ssh_tunnel_from_local():
    assert mod.mask_redis_url("redis://:s3cr3t@127.0.0.1:16379/8") == "redis://:***@127.0.0.1:16379/8"
    assert mod.mask_redis_url("redis://127.0.0.1:6379/7") == "redis://127.0.0.1:6379/7"
    assert mod.is_local_redis_url("redis://127.0.0.1:6379/7") is True
    assert mod.is_local_redis_url("redis://localhost:6379/4") is True
    # SSH tunnel on 127.0.0.1:16379 MUST be recognized as cloud, not local.
    assert mod.is_local_redis_url("redis://:pw@127.0.0.1:16379/8") is False
    assert mod.is_local_redis_url("redis://:pw@100.92.99.39:6379/5") is False


def test_resolve_profile_auto_bootstraps_mac_mini_and_macbook_pro_triads():
    mac_mini_env = {
        "REDIS_URL": "redis://:secret@100.92.99.39:6379/4",
        "CELERY_BROKER_URL": "redis://:secret@100.92.99.39:6379/5",
        "CELERY_RESULT_BACKEND": "redis://:secret@100.92.99.39:6379/6",
    }
    mini_profile = mod.resolve_profile(mac_mini_env)
    assert (mini_profile.app_db, mini_profile.broker_db, mini_profile.result_db) == (4, 5, 6)
    assert mini_profile.local_base_url == "redis://127.0.0.1:6379"
    assert mini_profile.cloud_base_url == "redis://:secret@100.92.99.39:6379"
    assert mini_profile.urls_for("local")["CELERY_BROKER_URL"] == "redis://127.0.0.1:6379/5"
    assert mini_profile.urls_for("cloud")["REDIS_URL"] == "redis://:secret@100.92.99.39:6379/4"

    macbook_env = {
        "REDIS_URL": "redis://:secret@127.0.0.1:16379/7",
        "CELERY_BROKER_URL": "redis://:secret@127.0.0.1:16379/8",
        "CELERY_RESULT_BACKEND": "redis://:secret@127.0.0.1:16379/9",
        "REDIS_CLOUD_LAUNCHD_LABEL": "com.dig-ytb.tencent-redis-ssh-tunnel",
    }
    mbp_profile = mod.resolve_profile(macbook_env)
    assert (mbp_profile.app_db, mbp_profile.broker_db, mbp_profile.result_db) == (7, 8, 9)
    assert mbp_profile.cloud_base_url == "redis://:secret@127.0.0.1:16379"
    assert mbp_profile.cloud_launchd_label == "com.dig-ytb.tencent-redis-ssh-tunnel"


def test_resolve_profile_rejects_db0_by_default():
    bad_env = {
        "REDIS_URL": "redis://127.0.0.1:6379/0",
        "CELERY_BROKER_URL": "redis://127.0.0.1:6379/1",
        "CELERY_RESULT_BACKEND": "redis://127.0.0.1:6379/2",
    }
    with pytest.raises(ValueError, match="REDIS_APP_DB=0"):
        mod.resolve_profile(bad_env)

    # Explicit opt-in still works when needed.
    profile = mod.resolve_profile(bad_env, allow_db0=True)
    assert profile.app_db == 0


def test_switch_blocks_on_pending_business_queue_and_succeeds_with_force(tmp_path):
    env_file = tmp_path / ".env"
    env_file.write_text(
        "\n".join([
            "# keep comment",
            "DATABASE_URL=postgresql://u:p@127.0.0.1:6432/show_ytb_data",
            "DIRECT_DATABASE_URL=postgresql://u:p@127.0.0.1:15432/show_ytb_data",
            "REDIS_URL=redis://:pw@127.0.0.1:16379/7",
            "RATELIMIT_STORAGE_URL=redis://:pw@127.0.0.1:16379/7",
            "REPORT_VIDEO_PARSE_REDIS_URL=redis://:pw@127.0.0.1:16379/7",
            "CELERY_BROKER_URL=redis://:pw@127.0.0.1:16379/8",
            "CELERY_RESULT_BACKEND=redis://:pw@127.0.0.1:16379/9",
        ]) + "\n",
        encoding="utf-8",
    )

    clients = {
        "redis://127.0.0.1:6379/7": _FakeRedis(reachable=True),
        "redis://127.0.0.1:6379/8": _FakeRedis(reachable=True),
        "redis://:pw@127.0.0.1:16379/7": _FakeRedis(reachable=True),
        "redis://:pw@127.0.0.1:16379/8": _FakeRedis(
            reachable=True,
            keys={
                "_kombu.binding.render": ("set", 1),
                "dead-uuid.reply.celery.pidbox": ("list", 15),
                "report_pdf_gemini": ("list", 2),
            },
            bindings=3,
        ),
    }

    def factory(url, timeout=4.0):
        return clients[url]

    # Blocked without --force because report_pdf_gemini has 2 items.
    rc = mod.cmd_switch(
        "local",
        env_file,
        backup_root=tmp_path / "backups",
        client_factory=factory,
    )
    assert rc == 2
    assert "127.0.0.1:16379/8" in env_file.read_text(encoding="utf-8")

    # Succeeds with --force, preserves PG URLs, backs up .env with 0600, saves cloud base.
    rc = mod.cmd_switch(
        "local",
        env_file,
        backup_root=tmp_path / "backups",
        force=True,
        client_factory=factory,
    )
    assert rc == 0
    updated = mod.parse_env_file(env_file)
    assert updated["DATABASE_URL"] == "postgresql://u:p@127.0.0.1:6432/show_ytb_data"
    assert updated["DIRECT_DATABASE_URL"] == "postgresql://u:p@127.0.0.1:15432/show_ytb_data"
    assert updated["REDIS_MODE"] == "local"
    assert updated["REDIS_URL"] == "redis://127.0.0.1:6379/7"
    assert updated["RATELIMIT_STORAGE_URL"] == "redis://127.0.0.1:6379/7"
    assert updated["REPORT_VIDEO_PARSE_REDIS_URL"] == "redis://127.0.0.1:6379/7"
    assert updated["CELERY_BROKER_URL"] == "redis://127.0.0.1:6379/8"
    assert updated["CELERY_RESULT_BACKEND"] == "redis://127.0.0.1:6379/9"
    assert updated["REDIS_CLOUD_BASE_URL"] == "redis://:pw@127.0.0.1:16379"
    assert updated["REDIS_APP_DB"] == "7"
    assert updated["REDIS_BROKER_DB"] == "8"
    assert updated["REDIS_RESULT_DB"] == "9"
    assert stat.S_IMODE(env_file.stat().st_mode) == 0o600

    # Round-trip back to cloud (local broker is empty, so no --force needed).
    rc_back = mod.cmd_switch(
        "cloud",
        env_file,
        backup_root=tmp_path / "backups",
        client_factory=factory,
    )
    assert rc_back == 0
    restored = mod.parse_env_file(env_file)
    assert restored["REDIS_MODE"] == "cloud"
    assert restored["REDIS_URL"] == "redis://:pw@127.0.0.1:16379/7"
    assert restored["CELERY_BROKER_URL"] == "redis://:pw@127.0.0.1:16379/8"
    assert restored["CELERY_RESULT_BACKEND"] == "redis://:pw@127.0.0.1:16379/9"


def test_switch_aborts_when_target_redis_unreachable(tmp_path):
    env_file = tmp_path / ".env"
    env_file.write_text(
        "\n".join([
            "REDIS_URL=redis://:pw@127.0.0.1:16379/7",
            "CELERY_BROKER_URL=redis://:pw@127.0.0.1:16379/8",
            "CELERY_RESULT_BACKEND=redis://:pw@127.0.0.1:16379/9",
        ]) + "\n",
        encoding="utf-8",
    )

    def factory(url, timeout=4.0):
        return _FakeRedis(reachable=False)

    rc = mod.cmd_switch(
        "local",
        env_file,
        backup_root=tmp_path / "backups",
        client_factory=factory,
    )
    assert rc == 3
    assert "127.0.0.1:16379/8" in env_file.read_text(encoding="utf-8")


def test_stop_cloud_tunnel_refuses_pg_tunnel_label():
    ok, msg = mod.stop_cloud_tunnel("com.dig-ytb.tencent-ssh-tunnel")
    assert ok is False
    assert "PostgreSQL" in msg
