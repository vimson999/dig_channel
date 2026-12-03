#!/usr/bin/env python3
"""Switch local/cloud Redis profiles per machine without touching PostgreSQL.

Keeps PostgreSQL (DATABASE_URL / DIRECT_DATABASE_URL) strictly untouched while
switching the five standard Redis runtime URLs between:
  - ``local``: machine-local loopback Redis (e.g. ``redis://127.0.0.1:6379``)
  - ``cloud``: remote shared Redis (via SSH tunnel ``:16379`` or Tailscale)

Each machine retains its own isolated logical DB triad (e.g. MacBook Pro
``7/8/9``, Mac mini ``4/5/6``) so local mode never collides with ``db0``
reserved for ``local_snapshot_cache`` and production infrastructure.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from datetime import datetime
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tempfile
import time
from typing import Callable, Dict, Iterable, List, Optional, Sequence, Tuple
from urllib.parse import urlsplit, urlunsplit


PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_ENV_FILE = PROJECT_ROOT / ".env"
DEFAULT_BACKUP_ROOT = PROJECT_ROOT / "runtime" / "config-backups"
DEFAULT_RESTART_SCRIPT = PROJECT_ROOT / "scripts" / "dev" / "restart-dev-stack.sh"
DEFAULT_LOCAL_BASE_URL = "redis://127.0.0.1:6379"

APP_REDIS_KEYS = (
    "REDIS_URL",
    "RATELIMIT_STORAGE_URL",
    "REPORT_VIDEO_PARSE_REDIS_URL",
)
BROKER_REDIS_KEY = "CELERY_BROKER_URL"
RESULT_REDIS_KEY = "CELERY_RESULT_BACKEND"
ALL_ACTIVE_REDIS_KEYS = APP_REDIS_KEYS + (BROKER_REDIS_KEY, RESULT_REDIS_KEY)

PIDBOX_REPLY_SUFFIX = ".reply.celery.pidbox"
PIDBOX_REPLY_BINDING_KEY = "_kombu.binding.reply.celery.pidbox"
LOCAL_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})


@dataclass(frozen=True)
class RedisProfile:
    local_base_url: str
    cloud_base_url: Optional[str]
    app_db: int
    broker_db: int
    result_db: int
    cloud_launchd_label: Optional[str] = None

    def urls_for(self, mode: str) -> Dict[str, str]:
        if mode == "local":
            base = self.local_base_url
        elif mode == "cloud":
            if not self.cloud_base_url:
                raise ValueError(
                    "REDIS_CLOUD_BASE_URL 未配置，且当前 .env 不是云端 Redis；"
                    "请先在 .env 中设置 REDIS_CLOUD_BASE_URL 后再切回 cloud。"
                )
            base = self.cloud_base_url
        else:
            raise ValueError(f"Unsupported Redis mode: {mode}")

        app_url = build_redis_url(base, self.app_db)
        broker_url = build_redis_url(base, self.broker_db)
        result_url = build_redis_url(base, self.result_db)
        urls = {key: app_url for key in APP_REDIS_KEYS}
        urls[BROKER_REDIS_KEY] = broker_url
        urls[RESULT_REDIS_KEY] = result_url
        return urls


def mask_redis_url(url: Optional[str]) -> str:
    """Return a credential-safe display string for a Redis URL."""
    if not url:
        return "<unset>"
    parsed = urlsplit(str(url).strip())
    if not parsed.scheme or not parsed.netloc:
        return "<invalid-url>"
    host = parsed.hostname or ""
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"
    port = f":{parsed.port}" if parsed.port else ""
    if parsed.password is not None:
        user = parsed.username or ""
        auth = f"{user}:***@"
    elif parsed.username:
        auth = f"{parsed.username}@"
    else:
        auth = ""
    return urlunsplit((parsed.scheme, f"{auth}{host}{port}", parsed.path, parsed.query, ""))


def split_redis_url(url: str) -> Tuple[str, Optional[int]]:
    """Split a Redis URL into (base_url_without_db_path, db_index_or_None)."""
    raw = str(url or "").strip()
    parsed = urlsplit(raw)
    if parsed.scheme not in {"redis", "rediss"} or not parsed.netloc:
        raise ValueError(f"Invalid Redis URL: {mask_redis_url(raw)}")

    path = (parsed.path or "").strip("/")
    db_index: Optional[int] = None
    if path:
        if not path.isdigit():
            raise ValueError(f"Invalid Redis DB path in URL: {mask_redis_url(raw)}")
        db_index = int(path)

    base = urlunsplit((parsed.scheme, parsed.netloc, "", parsed.query, ""))
    return base.rstrip("/"), db_index


def build_redis_url(base_url: str, db_index: int) -> str:
    """Combine a base Redis URL with a logical DB index."""
    base, _existing_db = split_redis_url(base_url)
    parsed = urlsplit(base)
    return urlunsplit((parsed.scheme, parsed.netloc, f"/{int(db_index)}", parsed.query, ""))


def is_local_redis_url(url: Optional[str]) -> bool:
    """True only for loopback Redis on standard local port 6379.

    Tunnel ports such as ``127.0.0.1:16379`` intentionally return ``False`` so
    SSH-tunneled cloud Redis is classified as ``cloud``.
    """
    if not url:
        return False
    parsed = urlsplit(str(url).strip())
    if parsed.scheme not in {"redis", "rediss"}:
        return False
    host = (parsed.hostname or "").lower()
    port = parsed.port or 6379
    return host in LOCAL_LOOPBACK_HOSTS and port == 6379


def parse_env_file(env_path: Path) -> Dict[str, str]:
    """Parse KEY=VALUE lines from an .env file without mutating os.environ."""
    result: Dict[str, str] = {}
    if not env_path.exists():
        return result
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        if line.startswith("export "):
            line = line[len("export "):].strip()
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
            value = value[1:-1]
        if key:
            result[key] = value
    return result


def detect_active_mode(env_map: Dict[str, str]) -> str:
    """Detect whether the active Redis URLs point to local, cloud, or mixed."""
    urls = [env_map.get(k) for k in (APP_REDIS_KEYS[0], BROKER_REDIS_KEY, RESULT_REDIS_KEY)]
    urls = [u for u in urls if u]
    if not urls:
        return "unset"
    local_flags = [is_local_redis_url(u) for u in urls]
    if all(local_flags):
        return "local"
    if not any(local_flags):
        return "cloud"
    return "mixed"


def _parse_db_int(raw: Optional[str], fallback: Optional[int], label: str) -> int:
    if raw is not None and str(raw).strip() != "":
        text = str(raw).strip()
        if not text.isdigit():
            raise ValueError(f"{label} 必须为整数 DB 编号，当前值: {text!r}")
        return int(text)
    if fallback is not None:
        return int(fallback)
    raise ValueError(f"无法推导 {label}，请在 .env 中配置 {label} 或标准 Redis URL。")


def resolve_profile(
    env_map: Dict[str, str],
    *,
    allow_db0: bool = False,
) -> RedisProfile:
    """Resolve machine-specific local/cloud Redis profile from .env values."""
    active_redis = env_map.get("REDIS_URL")
    active_broker = env_map.get(BROKER_REDIS_KEY) or active_redis
    active_result = env_map.get(RESULT_REDIS_KEY) or active_redis

    app_base, parsed_app_db = split_redis_url(active_redis) if active_redis else (None, None)
    _, parsed_broker_db = split_redis_url(active_broker) if active_broker else (None, None)
    _, parsed_result_db = split_redis_url(active_result) if active_result else (None, None)

    app_db = _parse_db_int(env_map.get("REDIS_APP_DB"), parsed_app_db, "REDIS_APP_DB")
    broker_db = _parse_db_int(env_map.get("REDIS_BROKER_DB"), parsed_broker_db, "REDIS_BROKER_DB")
    result_db = _parse_db_int(env_map.get("REDIS_RESULT_DB"), parsed_result_db, "REDIS_RESULT_DB")

    dbs = (app_db, broker_db, result_db)
    for name, db_num in zip(("REDIS_APP_DB", "REDIS_BROKER_DB", "REDIS_RESULT_DB"), dbs):
        if db_num < 0 or db_num > 15:
            raise ValueError(f"{name}={db_num} 超出 Redis 合法范围 (0..15)。")
        if db_num == 0 and not allow_db0:
            raise ValueError(
                f"拒绝使用 {name}=0：db0 为基础设施保留及本地 local_snapshot_cache 专用 "
                f"(redis://127.0.0.1:6379/0)；请使用本机专属三库组（如 MacBook Pro 7/8/9，"
                f"Mac mini 4/5/6），或显式传入 --allow-db0。"
            )
    if len(set(dbs)) != 3:
        raise ValueError(
            f"三库编号必须互不相同（当前 app={app_db}, broker={broker_db}, result={result_db}）。"
        )

    local_base = (env_map.get("REDIS_LOCAL_BASE_URL") or "").strip()
    if local_base:
        local_base, _ = split_redis_url(local_base)
    elif active_redis and is_local_redis_url(active_redis):
        local_base = app_base or DEFAULT_LOCAL_BASE_URL
    else:
        local_base = DEFAULT_LOCAL_BASE_URL

    cloud_base = (env_map.get("REDIS_CLOUD_BASE_URL") or "").strip() or None
    if cloud_base:
        cloud_base, _ = split_redis_url(cloud_base)
    elif active_redis and not is_local_redis_url(active_redis):
        cloud_base = app_base

    launchd_label = (env_map.get("REDIS_CLOUD_LAUNCHD_LABEL") or "").strip() or None

    return RedisProfile(
        local_base_url=local_base,
        cloud_base_url=cloud_base,
        app_db=app_db,
        broker_db=broker_db,
        result_db=result_db,
        cloud_launchd_label=launchd_label,
    )


def _default_redis_client(url: str, timeout: float = 4.0):
    import redis

    return redis.Redis.from_url(
        url,
        decode_responses=True,
        socket_connect_timeout=timeout,
        socket_timeout=timeout,
        retry_on_timeout=False,
    )


def probe_redis(
    url: str,
    *,
    client_factory: Callable[..., object] = _default_redis_client,
    timeout: float = 4.0,
) -> Tuple[bool, Optional[float], str]:
    """Ping a Redis endpoint and return (ok, latency_ms, detail)."""
    try:
        client = client_factory(url, timeout=timeout)
        t0 = time.perf_counter()
        ok = bool(client.ping())
        ms = (time.perf_counter() - t0) * 1000.0
        if ok:
            return True, ms, "PONG"
        return False, ms, "PING returned False"
    except Exception as exc:
        return False, None, f"{type(exc).__name__}: {exc}"


@dataclass(frozen=True)
class BrokerInspection:
    reachable: bool
    business_queues: Dict[str, int]
    pidbox_reply_keys: int
    pidbox_reply_bindings: int
    error: Optional[str] = None

    @property
    def total_pending(self) -> int:
        return sum(self.business_queues.values())


def inspect_broker_queues(
    broker_url: str,
    *,
    client_factory: Callable[..., object] = _default_redis_client,
    timeout: float = 4.0,
) -> BrokerInspection:
    """Inspect business queue depths and pidbox health in a Celery broker DB."""
    try:
        client = client_factory(broker_url, timeout=timeout)
        business_queues: Dict[str, int] = {}
        pidbox_reply_keys = 0
        for raw_key in client.scan_iter(match="*", count=200):
            key = raw_key.decode("utf-8", errors="replace") if isinstance(raw_key, bytes) else str(raw_key)
            if key.endswith(PIDBOX_REPLY_SUFFIX):
                pidbox_reply_keys += 1
                continue
            if key.startswith("_kombu.") or key in {"unacked", "unacked_index", "unacked_mutex"}:
                continue
            key_type = client.type(key)
            if isinstance(key_type, bytes):
                key_type = key_type.decode("utf-8", errors="replace")
            if key_type == "list":
                length = int(client.llen(key))
                if length > 0:
                    business_queues[key] = length
        bindings = int(client.scard(PIDBOX_REPLY_BINDING_KEY))
        return BrokerInspection(
            reachable=True,
            business_queues=dict(sorted(business_queues.items())),
            pidbox_reply_keys=pidbox_reply_keys,
            pidbox_reply_bindings=bindings,
        )
    except Exception as exc:
        return BrokerInspection(
            reachable=False,
            business_queues={},
            pidbox_reply_keys=0,
            pidbox_reply_bindings=0,
            error=f"{type(exc).__name__}: {exc}",
        )


def render_updated_env(original_text: str, updates: Dict[str, str]) -> str:
    """Update existing keys in-place and append missing profile keys neatly."""
    lines = original_text.splitlines()
    seen: set[str] = set()
    new_lines: List[str] = []

    for line in lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            new_lines.append(line)
            continue
        prefix = ""
        body = stripped
        if body.startswith("export "):
            prefix = "export "
            body = body[len("export "):].strip()
        key = body.split("=", 1)[0].strip()
        if key in updates:
            if key not in seen:
                new_lines.append(f"{prefix}{key}={updates[key]}")
                seen.add(key)
            continue
        new_lines.append(line)

    missing = [k for k in updates if k not in seen]
    if missing:
        if new_lines and new_lines[-1].strip() != "":
            new_lines.append("")
        new_lines.append("# Redis local/cloud switcher profile (managed by scripts/dev/switch-redis-mode.sh)")
        for key in missing:
            new_lines.append(f"{key}={updates[key]}")

    return "\n".join(new_lines) + "\n"


def backup_env_file(env_path: Path, backup_root: Path) -> Path:
    """Create a 0600 backup copy of .env before modification."""
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    backup_dir = backup_root / f"redis-mode-{stamp}"
    backup_dir.mkdir(parents=True, exist_ok=True)
    backup_file = backup_dir / ".env.bak"
    shutil.copy2(env_path, backup_file)
    os.chmod(backup_file, stat.S_IRUSR | stat.S_IWUSR)
    return backup_file


def atomic_write_env(env_path: Path, content: str) -> None:
    """Write .env atomically with 0600 permissions."""
    env_path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".env.redis-switch.", dir=str(env_path.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(content)
        os.chmod(tmp_path, stat.S_IRUSR | stat.S_IWUSR)
        os.replace(tmp_path, env_path)
    finally:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)


def _launchd_plist_path(label: str) -> Path:
    return Path.home() / "Library" / "LaunchAgents" / f"{label}.plist"


def ensure_cloud_tunnel_running(
    label: str,
    probe_url: str,
    *,
    wait_seconds: float = 8.0,
    client_factory: Callable[..., object] = _default_redis_client,
) -> Tuple[bool, str]:
    """Bootstrap/kickstart the optional macOS Redis SSH tunnel LaunchAgent."""
    plist = _launchd_plist_path(label)
    if not plist.exists():
        return False, f"LaunchAgent plist 不存在: {plist}"

    uid = os.getuid()
    domain_target = f"gui/{uid}/{label}"
    check = subprocess.run(
        ["launchctl", "print", domain_target],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=False,
    )
    if check.returncode == 0:
        subprocess.run(
            ["launchctl", "kickstart", "-k", domain_target],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
    else:
        subprocess.run(
            ["launchctl", "bootstrap", f"gui/{uid}", str(plist)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )

    deadline = time.monotonic() + wait_seconds
    last_detail = "waiting"
    while time.monotonic() < deadline:
        ok, ms, detail = probe_redis(probe_url, client_factory=client_factory, timeout=2.5)
        if ok:
            return True, f"已自动拉起隧道 {label} (PING {ms:.1f} ms)"
        last_detail = detail
        time.sleep(0.5)
    return False, f"拉起隧道 {label} 后 {wait_seconds:.0f}s 内仍未连通: {last_detail}"


def stop_cloud_tunnel(label: str) -> Tuple[bool, str]:
    """Stop the optional Redis-only SSH tunnel LaunchAgent (never touches PG tunnel)."""
    if label == "com.dig-ytb.tencent-ssh-tunnel":
        return False, "安全拦截：拒绝停止 PostgreSQL 隧道 com.dig-ytb.tencent-ssh-tunnel。"

    uid = os.getuid()
    domain_target = f"gui/{uid}/{label}"
    check = subprocess.run(
        ["launchctl", "print", domain_target],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=False,
    )
    if check.returncode != 0:
        return True, f"Redis 隧道 {label} 本身未在运行。"

    res = subprocess.run(
        ["launchctl", "bootout", domain_target],
        capture_output=True,
        text=True,
        check=False,
    )
    if res.returncode == 0:
        return True, f"已停止多余的 Redis 隧道 {label}（PostgreSQL 隧道保持不动）。"
    return False, f"停止隧道 {label} 失败: {(res.stderr or res.stdout).strip()}"


def build_env_updates(
    profile: RedisProfile,
    target_mode: str,
    existing_env: Dict[str, str],
) -> Dict[str, str]:
    """Compute the exact .env key updates for switching to target_mode."""
    active_urls = profile.urls_for(target_mode)
    updates: Dict[str, str] = {}
    for key in ALL_ACTIVE_REDIS_KEYS:
        if key in existing_env or key in (APP_REDIS_KEYS[0], BROKER_REDIS_KEY, RESULT_REDIS_KEY):
            updates[key] = active_urls[key]

    updates["REDIS_MODE"] = target_mode
    updates["REDIS_LOCAL_BASE_URL"] = profile.local_base_url
    if profile.cloud_base_url:
        updates["REDIS_CLOUD_BASE_URL"] = profile.cloud_base_url
    updates["REDIS_APP_DB"] = str(profile.app_db)
    updates["REDIS_BROKER_DB"] = str(profile.broker_db)
    updates["REDIS_RESULT_DB"] = str(profile.result_db)
    if profile.cloud_launchd_label:
        updates["REDIS_CLOUD_LAUNCHD_LABEL"] = profile.cloud_launchd_label
    return updates


def cmd_status(
    env_path: Path,
    *,
    allow_db0: bool = False,
    client_factory: Callable[..., object] = _default_redis_client,
) -> int:
    if not env_path.exists():
        print(f"❌ 找不到环境文件: {env_path}", file=sys.stderr)
        return 1

    env_map = parse_env_file(env_path)
    active_mode = detect_active_mode(env_map)
    print(f"当前 Redis 模式: {active_mode}  (env={env_path})")
    print(f"PostgreSQL 保持不变: DATABASE_URL={mask_redis_url(env_map.get('DATABASE_URL'))}")
    print("\n当前激活的 5 项 Redis 配置（已脱敏）：")
    for key in ALL_ACTIVE_REDIS_KEYS:
        if key in env_map:
            print(f"  {key:<30s} = {mask_redis_url(env_map.get(key))}")

    try:
        profile = resolve_profile(env_map, allow_db0=allow_db0)
    except ValueError as exc:
        print(f"\n⚠️ 无法完整解析双模式配置: {exc}", file=sys.stderr)
        return 1

    print("\n双模式档案：")
    print(f"  DB 三库组 (app / broker / result) = {profile.app_db} / {profile.broker_db} / {profile.result_db}")
    print(f"  REDIS_LOCAL_BASE_URL              = {mask_redis_url(profile.local_base_url)}")
    print(f"  REDIS_CLOUD_BASE_URL              = {mask_redis_url(profile.cloud_base_url)}")
    if profile.cloud_launchd_label:
        print(f"  REDIS_CLOUD_LAUNCHD_LABEL         = {profile.cloud_launchd_label}")

    print("\n连通性探测：")
    for mode in ("local", "cloud"):
        if mode == "cloud" and not profile.cloud_base_url:
            print(f"  [{mode:5s}] 未配置 REDIS_CLOUD_BASE_URL")
            continue
        urls = profile.urls_for(mode)
        ok, ms, detail = probe_redis(urls["REDIS_URL"], client_factory=client_factory)
        mark = "✅" if ok else "❌"
        ms_text = f"{ms:.1f} ms" if ms is not None else "-"
        marker = " <-- 当前" if mode == active_mode else ""
        print(f"  [{mode:5s}] {mark} {mask_redis_url(urls['REDIS_URL'])} ({ms_text}, {detail}){marker}")

    active_broker = env_map.get(BROKER_REDIS_KEY) or env_map.get("REDIS_URL")
    if active_broker:
        insp = inspect_broker_queues(active_broker, client_factory=client_factory)
        print(f"\n当前 Broker 队列检查 ({mask_redis_url(active_broker)})：")
        if not insp.reachable:
            print(f"  ❌ 无法检查队列: {insp.error}")
        else:
            if insp.business_queues:
                q_desc = ", ".join(f"{k}={v}" for k, v in insp.business_queues.items())
                print(f"  ⚠️ 业务队列非空: {q_desc}")
            else:
                print("  ✅ 业务队列全部清空 (0 待消费)")
            print(
                f"  pidbox 残留统计: reply_lists={insp.pidbox_reply_keys}, "
                f"_kombu.binding.reply.celery.pidbox={insp.pidbox_reply_bindings}"
            )
    return 0


def cmd_switch(
    target_mode: str,
    env_path: Path,
    *,
    backup_root: Path = DEFAULT_BACKUP_ROOT,
    restart: bool = False,
    restart_script: Path = DEFAULT_RESTART_SCRIPT,
    force: bool = False,
    dry_run: bool = False,
    keep_tunnel: bool = False,
    stop_tunnel_now: bool = False,
    allow_db0: bool = False,
    client_factory: Callable[..., object] = _default_redis_client,
) -> int:
    if not env_path.exists():
        print(f"❌ 找不到环境文件: {env_path}", file=sys.stderr)
        return 1

    original_text = env_path.read_text(encoding="utf-8")
    env_map = parse_env_file(env_path)
    current_mode = detect_active_mode(env_map)

    try:
        profile = resolve_profile(env_map, allow_db0=allow_db0)
        target_urls = profile.urls_for(target_mode)
    except ValueError as exc:
        print(f"❌ 配置校验失败: {exc}", file=sys.stderr)
        return 1

    print(
        f"准备切换 Redis 模式: {current_mode} -> {target_mode} "
        f"(DB 组 {profile.app_db}/{profile.broker_db}/{profile.result_db})"
    )

    # 1. If switching to cloud and launchd tunnel is configured, auto-start tunnel when unreachable.
    target_app_url = target_urls["REDIS_URL"]
    target_broker_url = target_urls[BROKER_REDIS_KEY]
    ok, ms, detail = probe_redis(target_app_url, client_factory=client_factory)
    if not ok and target_mode == "cloud" and profile.cloud_launchd_label and not dry_run:
        print(f"ℹ️ 目标云端 Redis 暂不可达，尝试拉起隧道 {profile.cloud_launchd_label}...")
        t_ok, t_msg = ensure_cloud_tunnel_running(
            profile.cloud_launchd_label,
            target_app_url,
            client_factory=client_factory,
        )
        print(f"  {t_msg}")
        if t_ok:
            ok, ms, detail = probe_redis(target_app_url, client_factory=client_factory)

    if not ok:
        print(
            f"❌ 目标 {target_mode} Redis 不可达 ({mask_redis_url(target_app_url)}): {detail}\n"
            f"   已中止切换，未修改 .env。",
            file=sys.stderr,
        )
        return 3
    print(f"✅ 目标 {target_mode} Redis 连通正常: {mask_redis_url(target_app_url)} ({ms:.1f} ms)")

    ok_broker, ms_broker, detail_broker = probe_redis(target_broker_url, client_factory=client_factory)
    if not ok_broker:
        print(
            f"❌ 目标 {target_mode} Broker DB 不可达 ({mask_redis_url(target_broker_url)}): {detail_broker}",
            file=sys.stderr,
        )
        return 3

    # 2. Check current broker DB for queued business tasks before switching across modes.
    current_broker = env_map.get(BROKER_REDIS_KEY) or env_map.get("REDIS_URL")
    if current_broker and current_mode != target_mode:
        insp = inspect_broker_queues(current_broker, client_factory=client_factory)
        if not insp.reachable:
            msg = f"当前旧 Broker ({mask_redis_url(current_broker)}) 无法访问: {insp.error}"
            if force:
                print(f"⚠️ {msg}（已指定 --force，继续切换）")
            else:
                print(
                    f"❌ {msg}\n   若确认旧 Broker 无待消费任务，可加 --force 强制切换。",
                    file=sys.stderr,
                )
                return 2
        elif insp.total_pending > 0:
            q_desc = ", ".join(f"{k}={v}" for k, v in insp.business_queues.items())
            if force:
                print(f"⚠️ 旧 Broker 存在排队任务 ({q_desc})，已指定 --force，跳过拦截（旧库数据原样保留不删）。")
            else:
                print(
                    f"❌ 拦截切换：旧 Broker ({mask_redis_url(current_broker)}) 仍有未消费业务队列: {q_desc}\n"
                    f"   请先确认这些任务已消费或为历史废弃任务，再加 --force 切换。",
                    file=sys.stderr,
                )
                return 2
        else:
            print(f"✅ 旧 Broker 业务队列检查通过 (0 待消费): {mask_redis_url(current_broker)}")

    updates = build_env_updates(profile, target_mode, env_map)
    new_text = render_updated_env(original_text, updates)

    if dry_run:
        print("\n[dry-run] 计划写入以下 .env 字段（已脱敏）：")
        for key, val in updates.items():
            shown = mask_redis_url(val) if "URL" in key else val
            print(f"  {key}={shown}")
        print("[dry-run] 未修改任何文件或进程。")
        return 0

    backup_file = backup_env_file(env_path, backup_root)
    atomic_write_env(env_path, new_text)
    print(f"✅ 已备份旧配置至: {backup_file}")
    print(f"✅ 已将 .env 切换为 {target_mode} 模式（PostgreSQL 配置未动）：")
    for key in ALL_ACTIVE_REDIS_KEYS:
        if key in updates:
            print(f"  {key:<30s} = {mask_redis_url(updates[key])}")

    # 3. Optional full stack restart.
    if restart:
        print(f"\n🔁 正在执行整栈重启: {restart_script}")
        res = subprocess.run([str(restart_script)], cwd=str(PROJECT_ROOT), check=False)
        if res.returncode != 0:
            print(
                f"❌ 整栈重启返回非零退出码 ({res.returncode})；.env 备份位于 {backup_file}。",
                file=sys.stderr,
            )
            return res.returncode

    # 4. Optional stop of redundant Redis-only SSH tunnel when on local mode.
    if target_mode == "local" and profile.cloud_launchd_label and not keep_tunnel:
        if restart or stop_tunnel_now:
            t_ok, t_msg = stop_cloud_tunnel(profile.cloud_launchd_label)
            print(f"{'✅' if t_ok else '⚠️'} {t_msg}")
        else:
            print(
                f"ℹ️ 未传 --restart，暂保留旧 Redis 隧道 {profile.cloud_launchd_label} 供旧进程平滑退出；\n"
                f"   重启服务后可运行 `launchctl bootout gui/$(id -u)/{profile.cloud_launchd_label}`，"
                f"或下次直接使用 `--restart` 自动停用。"
            )
    elif not restart:
        print("\nℹ️ 注意：仅更新了 .env，尚未重启 Flask 与 Celery worker；运行 `./scripts/dev/restart-dev-stack.sh` 使其生效。")

    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="switch-redis-mode.sh",
        description="按机器安全切换本机 Redis (local) 与远端云 Redis (cloud)，不修改 PostgreSQL 配置。",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_status = sub.add_parser("status", help="查看当前 Redis 模式、双端连通性与 Broker 队列积压")
    p_status.add_argument("--env-file", type=Path, default=DEFAULT_ENV_FILE)
    p_status.add_argument("--allow-db0", action="store_true")

    for mode in ("local", "cloud"):
        p_mode = sub.add_parser(mode, help=f"切换到 {mode} Redis 模式")
        p_mode.add_argument("--env-file", type=Path, default=DEFAULT_ENV_FILE)
        p_mode.add_argument("--restart", action="store_true", help="切换后立即调用 restart-dev-stack.sh 重启整栈")
        p_mode.add_argument("--force", action="store_true", help="忽略旧 Broker 非空业务队列或不可达拦截")
        p_mode.add_argument("--dry-run", action="store_true", help="仅预演变更，不写文件也不重启")
        p_mode.add_argument("--keep-tunnel", action="store_true", help="切到 local 时保留 Redis SSH 隧道不停止")
        p_mode.add_argument("--stop-tunnel", action="store_true", help="切到 local 且不 --restart 时也立即停掉 Redis SSH 隧道")
        p_mode.add_argument("--allow-db0", action="store_true", help="显式允许使用 db0（默认禁止以保护 local_snapshot_cache）")

    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "status":
        return cmd_status(args.env_file, allow_db0=args.allow_db0)
    return cmd_switch(
        args.command,
        args.env_file,
        restart=args.restart,
        force=args.force,
        dry_run=args.dry_run,
        keep_tunnel=args.keep_tunnel,
        stop_tunnel_now=args.stop_tunnel,
        allow_db0=args.allow_db0,
    )


if __name__ == "__main__":
    raise SystemExit(main())
