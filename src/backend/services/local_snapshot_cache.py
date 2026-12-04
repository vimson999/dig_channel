"""Reusable RAM LRU, local Redis, and atomic SSD snapshot caching helpers."""

from __future__ import annotations

from collections import OrderedDict
import json
import os
from pathlib import Path
import tempfile
import threading
from typing import Any, Callable

from flask import current_app, has_app_context

try:
    import redis as _redis_pkg
except ImportError:  # pragma: no cover - optional in minimal images.
    _redis_pkg = None


_LOCAL_REDIS_CLIENT = None
_LOCAL_REDIS_CLIENT_URL: str | None = None
_LOCAL_REDIS_LOCK = threading.Lock()


def local_cache_redis():
    """Return fast loopback Redis (never remote Tailscale Redis) when available."""
    global _LOCAL_REDIS_CLIENT, _LOCAL_REDIS_CLIENT_URL
    if _redis_pkg is None:
        return None
    override = os.environ.get("LOCAL_SNAPSHOT_CACHE_REDIS_URL") or os.environ.get(
        "ZSXQ_ANALYSIS_QUEUE_REDIS_URL"
    )
    if has_app_context() and current_app.config.get("TESTING") and not override:
        return None
    redis_url = (override or "redis://127.0.0.1:6379/0").strip()
    if not redis_url or redis_url.lower() in {"none", "off", "disabled"}:
        return None
    with _LOCAL_REDIS_LOCK:
        if _LOCAL_REDIS_CLIENT is None or _LOCAL_REDIS_CLIENT_URL != redis_url:
            _LOCAL_REDIS_CLIENT = _redis_pkg.from_url(
                redis_url,
                socket_connect_timeout=0.35,
                socket_timeout=0.35,
                decode_responses=True,
            )
            _LOCAL_REDIS_CLIENT_URL = redis_url
        return _LOCAL_REDIS_CLIENT


def atomic_write_bytes(target: Path, data: bytes, *, prefix: str) -> None:
    temp_path: Path | None = None
    try:
        fd, temp_name = tempfile.mkstemp(
            prefix=prefix,
            suffix=".tmp",
            dir=str(target.parent),
        )
        temp_path = Path(temp_name)
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(temp_path, 0o600)
        os.replace(temp_path, target)
    except Exception:
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)
        raise


def cache_db_scope() -> str:
    if not has_app_context():
        return ""
    return str(current_app.config.get("SQLALCHEMY_DATABASE_URI") or "")


class SnapshotCacheStore:
    """Three-tier (RAM LRU -> local Redis -> SSD) immutable snapshot & SWR index cache."""

    def __init__(
        self,
        *,
        namespace: str,
        root_getter: Callable[[], Path],
        cache_version: int = 1,
        max_memory_entries: int = 16,
        redis_ttl_seconds: int = 604800,
    ) -> None:
        self.namespace = namespace
        self.root_getter = root_getter
        self.cache_version = cache_version
        self.max_memory_entries = max_memory_entries
        self.redis_ttl_seconds = redis_ttl_seconds
        self._detail_lru: OrderedDict[tuple[str, int, str], dict[str, Any]] = OrderedDict()
        self._detail_lock = threading.RLock()
        self._index_map: dict[tuple[str, int], dict[str, Any]] = {}
        self._index_refreshing: set[tuple[str, int]] = set()
        self._index_lock = threading.RLock()

    def _scope_root(self) -> str:
        try:
            return str(self.root_getter().resolve())
        except Exception:
            return ""

    def _detail_scope_key(self, *, user_id: int, run_id: str) -> tuple[str, str, int, str]:
        return (cache_db_scope(), self._scope_root(), int(user_id), str(run_id))

    def _index_scope_key(self, *, user_id: int) -> tuple[str, str, int]:
        return (cache_db_scope(), self._scope_root(), int(user_id))

    def _detail_path(self, *, user_id: int, run_id: str) -> Path:
        root = self.root_getter().resolve()
        target = (root / "cache" / "users" / str(int(user_id)) / f"{str(run_id)}.json").resolve()
        target.relative_to(root)
        return target

    def _index_path(self, *, user_id: int) -> Path:
        root = self.root_getter().resolve()
        target = (root / "cache" / "runs_index" / f"{int(user_id)}.json").resolve()
        target.relative_to(root)
        return target

    def _put_detail_mem(self, key: tuple[str, str, int, str], detail: dict[str, Any]) -> None:
        with self._detail_lock:
            self._detail_lru[key] = detail
            self._detail_lru.move_to_end(key)
            while len(self._detail_lru) > self.max_memory_entries:
                self._detail_lru.popitem(last=False)

    def get_detail(self, *, user_id: int, run_id: str) -> dict[str, Any] | None:
        scope_key = self._detail_scope_key(user_id=user_id, run_id=run_id)
        with self._detail_lock:
            cached = self._detail_lru.get(scope_key)
            if cached is not None:
                self._detail_lru.move_to_end(scope_key)
                return cached

        envelope = None
        redis_key = f"{self.namespace}:detail:{int(user_id)}:{str(run_id)}"
        redis_client = local_cache_redis()
        if redis_client is not None:
            try:
                raw = redis_client.get(redis_key)
                if raw:
                    envelope = json.loads(raw)
            except Exception:
                envelope = None

        if envelope is None:
            try:
                path = self._detail_path(user_id=user_id, run_id=run_id)
                if not path.is_file():
                    return None
                envelope = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError, TypeError):
                return None

        if (
            not isinstance(envelope, dict)
            or envelope.get("cache_version") != self.cache_version
            or int(envelope.get("user_id") or -1) != int(user_id)
        ):
            return None
        detail = envelope.get("detail")
        if not isinstance(detail, dict) or detail.get("run", {}).get("id") != str(run_id):
            return None

        self._put_detail_mem(scope_key, detail)
        if redis_client is not None:
            try:
                redis_client.setex(redis_key, self.redis_ttl_seconds, json.dumps(envelope, ensure_ascii=False))
            except Exception:
                pass
        return detail

    def put_detail(self, *, user_id: int, run_id: str, detail: dict[str, Any]) -> None:
        if not isinstance(detail, dict) or detail.get("run", {}).get("id") != str(run_id):
            return
        scope_key = self._detail_scope_key(user_id=user_id, run_id=run_id)
        self._put_detail_mem(scope_key, detail)
        payload_str = json.dumps(
            {
                "cache_version": self.cache_version,
                "user_id": int(user_id),
                "detail": detail,
            },
            ensure_ascii=False,
        )
        redis_client = local_cache_redis()
        if redis_client is not None:
            try:
                redis_client.setex(
                    f"{self.namespace}:detail:{int(user_id)}:{str(run_id)}",
                    self.redis_ttl_seconds,
                    payload_str,
                )
            except Exception:
                pass
        try:
            path = self._detail_path(user_id=user_id, run_id=run_id)
            path.parent.mkdir(parents=True, exist_ok=True)
            atomic_write_bytes(path, payload_str.encode("utf-8"), prefix=f".{run_id}.cache.")
        except (OSError, ValueError, TypeError):
            pass

    def get_index(self, *, user_id: int) -> dict[str, Any] | None:
        scope_key = self._index_scope_key(user_id=user_id)
        with self._index_lock:
            payload = self._index_map.get(scope_key)
        if payload is None:
            redis_client = local_cache_redis()
            if redis_client is not None:
                try:
                    raw = redis_client.get(f"{self.namespace}:runs_index:{int(user_id)}")
                    if raw:
                        payload = json.loads(raw)
                except Exception:
                    payload = None
        if payload is None:
            try:
                path = self._index_path(user_id=user_id)
                if path.is_file():
                    payload = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError, TypeError):
                payload = None
        if (
            not isinstance(payload, dict)
            or payload.get("cache_version") != self.cache_version
            or not isinstance(payload.get("rows"), list)
        ):
            return None
        with self._index_lock:
            self._index_map[scope_key] = payload
        return payload

    def put_index(self, *, user_id: int, rows: list[dict[str, Any]], total: int, cached_at: float) -> None:
        payload = {
            "cache_version": self.cache_version,
            "cached_at": cached_at,
            "total": int(total),
            "rows": list(rows),
        }
        scope_key = self._index_scope_key(user_id=user_id)
        with self._index_lock:
            self._index_map[scope_key] = payload
        encoded = json.dumps(payload, ensure_ascii=False)
        redis_client = local_cache_redis()
        if redis_client is not None:
            try:
                redis_client.setex(
                    f"{self.namespace}:runs_index:{int(user_id)}",
                    self.redis_ttl_seconds,
                    encoded,
                )
            except Exception:
                pass
        try:
            path = self._index_path(user_id=user_id)
            path.parent.mkdir(parents=True, exist_ok=True)
            atomic_write_bytes(path, encoded.encode("utf-8"), prefix=f".{user_id}.index.")
        except (OSError, ValueError, TypeError):
            pass

    def upsert_index_entry(self, *, user_id: int, row: dict[str, Any], cached_at: float) -> None:
        existing = self.get_index(user_id=user_id)
        if existing is None:
            self.put_index(user_id=user_id, rows=[row], total=1, cached_at=cached_at)
            return
        prev_rows = [r for r in existing.get("rows", []) if r.get("id") != row.get("id")]
        had_row = len(prev_rows) != len(existing.get("rows", []))
        new_rows = [row, *prev_rows][:20]
        new_total = int(existing.get("total") or len(prev_rows)) + (0 if had_row else 1)
        self.put_index(user_id=user_id, rows=new_rows, total=new_total, cached_at=cached_at)

    def try_schedule_refresh(self, *, user_id: int, target_fn: Callable[[], None], thread_name: str) -> bool:
        scope_key = self._index_scope_key(user_id=user_id)
        with self._index_lock:
            if scope_key in self._index_refreshing:
                return False
            self._index_refreshing.add(scope_key)

        def _wrapped():
            try:
                target_fn()
            finally:
                with self._index_lock:
                    self._index_refreshing.discard(scope_key)

        threading.Thread(target=_wrapped, name=thread_name, daemon=True).start()
        return True
