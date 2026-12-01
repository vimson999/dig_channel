"""Parse, analyze, and persist ZSXQ list-export JSON snapshots.

The service intentionally keeps the source payload out of the database.  It
normalizes the bounded upload into relational projections and stores the exact
uploaded bytes as a user-scoped audit artifact for explicit source downloads.
"""

from __future__ import annotations

from collections import OrderedDict, defaultdict
from dataclasses import dataclass
from datetime import datetime, time, timedelta
import hashlib
import json
import logging
import os
from pathlib import Path
import re
import shutil
import tempfile
import threading
from threading import RLock
from statistics import mean, median
from typing import Any, Iterable
import uuid

from flask import current_app, has_app_context
from sqlalchemy import desc, func, insert

try:
    import redis as _redis_pkg
except ImportError:  # pragma: no cover - optional in minimal test images.
    _redis_pkg = None

try:  # Optional; the lexicon fallback keeps minimal installs usable.
    import jieba as _jieba
except ImportError:  # pragma: no cover - depends on the deployment extra set.
    _jieba = None

from models import (
    ZsxqAnalysisItem,
    ZsxqAnalysisKeyword,
    ZsxqAnalysisRun,
    ZsxqAnalysisTopic,
    db,
)


SUPPORTED_KINDS = frozenset({"pdf", "audio", "audio-pdf"})
SUPPORTED_STATUSES = frozenset({"done", "pending", "failed", "processing"})
SOURCE_SCHEMA = "zsxq-list-export/v1"
ANALYSIS_VERSION = "zsxq-list-metadata/v1"
MAX_SOURCE_BYTES = 5 * 1024 * 1024
MAX_ITEM_COUNT = 5000
MAX_KEYWORDS = 80
MAX_SOURCE_FILENAME_LENGTH = 255

PROJECT_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_ARTIFACT_ROOT = PROJECT_ROOT / "data" / "zsxq_analysis"
DETAIL_CACHE_VERSION = 1
RUNS_INDEX_CACHE_VERSION = 1
_DETAIL_CACHE_MAX_ENTRIES = 16
_DETAIL_CACHE: OrderedDict[tuple[str, int, str], dict[str, Any]] = OrderedDict()
_DETAIL_CACHE_LOCK = RLock()
_RUNS_INDEX_CACHE: dict[tuple[str, int, str], dict[str, Any]] = {}
_RUNS_INDEX_LOCK = RLock()
_RUNS_INDEX_REFRESH_IN_FLIGHT: set[tuple[str, int, str]] = set()
_RUNS_INDEX_FRESH_TTL_SECONDS = 60.0
_SNAPSHOT_READY_STATUSES = frozenset({"completed", "queued", "persisting"})

_INGEST_REDIS_QUEUE_KEY = "zsxq:analysis:ingest_queue"
_INGEST_WAKE_EVENT = threading.Event()
_INGEST_WORKER_LOCK = threading.Lock()
_INGEST_DRAIN_LOCK = threading.Lock()
_INGEST_WORKER_PID: int | None = None
_INGEST_WORKER_THREAD: threading.Thread | None = None
_INGEST_APP_REF = None
_LOCAL_REDIS_CLIENT = None
_LOCAL_REDIS_CLIENT_URL: str | None = None
_LOCAL_REDIS_LOCK = threading.Lock()

logger = logging.getLogger(__name__)


class ZsxqAnalysisValidationError(ValueError):
    """Raised when an uploaded list export is not analyzable."""


@dataclass(frozen=True)
class NormalizedAnalysis:
    kind: str
    source_schema: str
    source_exported_at: datetime | None
    items: tuple[dict[str, Any], ...]
    summary: dict[str, Any]
    topics: tuple[dict[str, Any], ...]
    keywords: tuple[dict[str, Any], ...]
    analysis_version: str = ANALYSIS_VERSION


# These are deliberately small, explainable vocabulary hints for filenames.
# They are not presented as semantic understanding of the underlying files.
_KNOWN_KEYWORDS: tuple[tuple[str, str], ...] = (
    ("数据中心", "phrase"),
    ("系统集成", "phrase"),
    ("人工智能", "phrase"),
    ("产业链", "phrase"),
    ("大模型", "phrase"),
    ("云计算", "phrase"),
    ("投资者日", "phrase"),
    ("电话会", "phrase"),
    ("策略会", "phrase"),
    ("闭门会", "phrase"),
    ("机器人", "phrase"),
    ("半导体", "phrase"),
    ("新能源", "phrase"),
    ("数据", "phrase"),
    ("算力", "phrase"),
    ("芯片", "phrase"),
    ("储能", "phrase"),
    ("光伏", "phrase"),
    ("汽车", "phrase"),
    ("医药", "phrase"),
    ("消费", "phrase"),
    ("房地产", "phrase"),
    ("银行", "phrase"),
    ("证券", "phrase"),
    ("保险", "phrase"),
    ("宏观", "phrase"),
    ("科技", "phrase"),
    ("业绩", "phrase"),
    ("中报", "phrase"),
    ("出海", "phrase"),
    ("跨境", "phrase"),
    ("电商", "phrase"),
    ("制造", "phrase"),
    ("金融", "phrase"),
    ("港股", "phrase"),
    ("美股", "phrase"),
    ("A股", "phrase"),
    ("AI", "latin"),
    ("AIDC", "latin"),
)
_KEYWORD_STOPWORDS = frozenset(
    {
        "文件",
        "资料",
        "下载",
        "线上",
        "交流",
        "参考",
        "横向",
        "未覆盖",
        "公司",
        "报告",
        "研究",
        "会议",
        "分享",
        "最新",
        "完整版",
        "音频",
        "附件",
    }
)
_LATIN_STOPWORDS = frozenset(
    {
        "PDF",
        "MP3",
        "M4A",
        "WAV",
        "HK",
        "SZ",
        "SH",
        "US",
        "TW",
        "KS",
        "OQ",
        "SS",
        "Q26",
    }
)
_CJK_RUN_RE = re.compile(r"[\u3400-\u9fff]{2,}")
_LATIN_TOKEN_RE = re.compile(
    r"(?<![A-Za-z])[A-Za-z][A-Za-z0-9+&.-]{1,}(?![A-Za-z0-9])"
)
_TICKER_RE = re.compile(
    r"(?<!\d)(?:\d{3,6}\.(?:SZ|SH|HK|US|TW|KS|OQ|SS)|\d{4}HK)(?!\d)", re.I
)
_DATE_SUFFIX_RE = re.compile(
    r"(?:[-_ ]?(?:19|20)\d{2}[-_ ]?\d{2}[-_ ]?\d{2}|[-_ ]?\d{6,8})$"
)
_EXTENSION_RE = re.compile(r"\.(?:pdf|mp3|m4a|wav|flac|aac|ogg|opus)$", re.I)
_DUPLICATE_SUFFIX_RE = re.compile(r"\s*\(\d+\)$")

if _jieba is not None:
    for _keyword, _category in _KNOWN_KEYWORDS:
        _jieba.add_word(_keyword)


def analyze_source_bytes(
    source_bytes: bytes,
    *,
    filename: str | None = None,
    expected_kind: str | None = None,
) -> NormalizedAnalysis:
    """Validate and analyze one bounded upload without opening a DB session."""

    del filename  # Reserved for future filename-specific diagnostics.
    if not isinstance(source_bytes, (bytes, bytearray)):
        raise ZsxqAnalysisValidationError("上传内容必须是 JSON 文件")
    if len(source_bytes) == 0:
        raise ZsxqAnalysisValidationError("上传文件不能为空")
    if len(source_bytes) > MAX_SOURCE_BYTES:
        raise ZsxqAnalysisValidationError("JSON 文件不能超过 5 MiB")

    try:
        payload = json.loads(bytes(source_bytes).decode("utf-8-sig"))
    except UnicodeDecodeError as exc:
        raise ZsxqAnalysisValidationError("JSON 文件必须使用 UTF-8 编码") from exc
    except json.JSONDecodeError as exc:
        raise ZsxqAnalysisValidationError(
            f"JSON 格式错误：第 {exc.lineno} 行第 {exc.colno} 列"
        ) from exc

    return normalize_export_payload(payload, expected_kind=expected_kind)


def normalize_export_payload(
    payload: Any,
    *,
    expected_kind: str | None = None,
) -> NormalizedAnalysis:
    """Normalize the known `zsxq-list-export/v1` contract."""

    if not isinstance(payload, dict):
        raise ZsxqAnalysisValidationError("JSON 顶层必须是对象")
    if payload.get("schema") != SOURCE_SCHEMA:
        raise ZsxqAnalysisValidationError(f"只支持 {SOURCE_SCHEMA} 数据")

    kind = _text(payload.get("kind"), "kind", max_length=16).lower()
    if kind not in SUPPORTED_KINDS:
        raise ZsxqAnalysisValidationError("kind 只能是 pdf、audio 或 audio-pdf")
    if expected_kind and str(expected_kind).strip().lower() != kind:
        raise ZsxqAnalysisValidationError("上传文件类型与当前 Tab 不一致")

    exported_at_text = _text(
        payload.get("exportedAt"), "exportedAt", max_length=100
    )
    if not isinstance(payload.get("summary"), dict):
        raise ZsxqAnalysisValidationError("summary 必须是对象")

    raw_items = payload.get("items")
    if not isinstance(raw_items, list):
        raise ZsxqAnalysisValidationError("items 必须是数组")
    if len(raw_items) > MAX_ITEM_COUNT:
        raise ZsxqAnalysisValidationError(f"单次最多分析 {MAX_ITEM_COUNT} 条记录")

    normalized_items: list[dict[str, Any]] = []
    seen_file_ids: set[str] = set()
    duplicate_file_id_count = 0
    for item_index, raw_item in enumerate(raw_items):
        if not isinstance(raw_item, dict):
            raise ZsxqAnalysisValidationError(f"items[{item_index}] 必须是对象")

        file_id = (
            _optional_text(raw_item.get("fileId"), max_length=160)
            or f"item-{item_index}"
        )
        name = _text(
            raw_item.get("name"), f"items[{item_index}].name", max_length=2000
        )
        status = _text(
            raw_item.get("status"),
            f"items[{item_index}].status",
            max_length=24,
        ).lower()
        if status not in SUPPORTED_STATUSES:
            raise ZsxqAnalysisValidationError(
                f"items[{item_index}].status 不支持：{status}"
            )

        duplicate = file_id in seen_file_ids
        if duplicate:
            duplicate_file_id_count += 1
        seen_file_ids.add(file_id)

        upload_time_text = _optional_text(
            raw_item.get("uploadTime"), max_length=100
        )
        normalized_items.append(
            {
                "kind": kind,
                "item_index": item_index,
                "file_id": file_id,
                "topic_id": _optional_text(
                    raw_item.get("topicId"), max_length=160
                ),
                "name": name,
                "normalized_name": _normalize_filename(name),
                "group_name": _optional_text(
                    raw_item.get("groupName"), max_length=255
                ),
                "status": status,
                "download_count": _non_negative_int(
                    raw_item.get("downloadCount", 0),
                    f"items[{item_index}].downloadCount",
                ),
                "file_size_bytes": _non_negative_int(
                    raw_item.get("fileSize", 0),
                    f"items[{item_index}].fileSize",
                ),
                "duration_seconds": _non_negative_int(
                    raw_item.get("duration", 0),
                    f"items[{item_index}].duration",
                ),
                "upload_time_text": upload_time_text,
                "upload_time": _parse_datetime(
                    upload_time_text, f"items[{item_index}].uploadTime"
                ),
                "is_duplicate_file": duplicate,
            }
        )

    summary = _build_summary(normalized_items, duplicate_file_id_count)
    topics = _build_topic_projections(normalized_items)
    keywords = _build_keyword_projections(normalized_items, kind)
    return NormalizedAnalysis(
        kind=kind,
        source_schema=SOURCE_SCHEMA,
        source_exported_at=_parse_datetime(
            exported_at_text,
            "exportedAt",
        ),
        items=tuple(normalized_items),
        summary=summary,
        topics=tuple(topics),
        keywords=tuple(keywords),
    )


@dataclass(frozen=True)
class QueuedAnalysisRun:
    """Immediate summary handle returned before async DB persistence finishes."""

    id: str
    user_id: int
    kind: str
    source_filename: str
    status: str
    analysis_version: str
    source_artifact_path: str
    _cached_summary_dict: dict[str, Any]

    def to_summary_dict(self) -> dict[str, Any]:
        return dict(self._cached_summary_dict)


def _should_queue_async(async_persist: bool | None = None) -> bool:
    if async_persist is not None:
        return bool(async_persist)
    override = os.environ.get("ZSXQ_ANALYSIS_ASYNC_QUEUE")
    if override is not None:
        return str(override).strip().lower() in {"1", "true", "yes", "on"}
    if not has_app_context():
        return False
    if current_app.config.get("TESTING"):
        return False
    return db.engine.dialect.name == "postgresql"


def _local_queue_redis():
    """Return fast local Redis (never Tailscale remote Redis) when configured/available."""
    global _LOCAL_REDIS_CLIENT, _LOCAL_REDIS_CLIENT_URL
    if _redis_pkg is None:
        return None
    override = os.environ.get("ZSXQ_ANALYSIS_QUEUE_REDIS_URL")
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


def _build_projection_dicts(
    *,
    run_id: str,
    normalized: NormalizedAnalysis,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    item_rows = [
        {
            "id": str(uuid.uuid4()),
            "run_id": run_id,
            **{key: value for key, value in item.items() if key != "kind"},
        }
        for item in normalized.items
    ]
    topic_rows = [
        {"id": str(uuid.uuid4()), "run_id": run_id, **topic}
        for topic in normalized.topics
    ]
    keyword_rows = [
        {
            "id": str(uuid.uuid4()),
            "run_id": run_id,
            **{key: value for key, value in keyword.items() if key != "kind"},
        }
        for keyword in normalized.keywords
    ]
    return item_rows, topic_rows, keyword_rows


def _detail_payload_from_rows(
    *,
    summary: dict[str, Any],
    item_rows: list[dict[str, Any]],
    topic_rows: list[dict[str, Any]],
    keyword_rows: list[dict[str, Any]],
) -> dict[str, Any]:
    return _assemble_run_detail_payload(
        summary=summary,
        keywords=[
            {
                "keyword": row["keyword"],
                "category": row["category"],
                "rank": row["rank"],
                "item_count": row["item_count"],
                "total_download_count": row["total_download_count"],
            }
            for row in keyword_rows[:MAX_KEYWORDS]
        ],
        topics=[
            {
                "topic_id": row["topic_id"],
                "rank": row["rank"],
                "item_count": row["item_count"],
                "done_count": row["done_count"],
                "total_download_count": row["total_download_count"],
                "max_download_count": row["max_download_count"],
                "latest_upload_time": (
                    row["latest_upload_time"].isoformat()
                    if row.get("latest_upload_time")
                    else None
                ),
                "representative_name": row.get("representative_name"),
            }
            for row in topic_rows[:100]
        ],
        items=[
            {
                "id": row["id"],
                "item_index": row["item_index"],
                "file_id": row["file_id"],
                "topic_id": row["topic_id"],
                "name": row["name"],
                "normalized_name": row["normalized_name"],
                "group_name": row["group_name"],
                "status": row["status"],
                "download_count": row["download_count"],
                "file_size_bytes": row["file_size_bytes"],
                "duration_seconds": row["duration_seconds"],
                "upload_time": (
                    row["upload_time"].isoformat() if row.get("upload_time") else None
                ),
                "upload_time_text": row["upload_time_text"],
                "is_duplicate_file": bool(row["is_duplicate_file"]),
            }
            for row in item_rows
        ],
        top_item_limit=20,
        include_items=True,
    )


def _persist_normalized_run(
    *,
    run_id: str,
    user_id: int,
    source_filename: str,
    source_sha256: str,
    source_size_bytes: int,
    artifact_relative_path: str,
    normalized: NormalizedAnalysis,
    item_rows: list[dict[str, Any]],
    topic_rows: list[dict[str, Any]],
    keyword_rows: list[dict[str, Any]],
    created_at: datetime | None = None,
    completed_at: datetime | None = None,
) -> ZsxqAnalysisRun:
    existing = db.session.get(ZsxqAnalysisRun, str(run_id))
    if existing is not None:
        existing._cached_summary_dict = existing.to_summary_dict()
        return existing

    summary = normalized.summary
    now_utc = datetime.utcnow()
    run = ZsxqAnalysisRun(
        id=run_id,
        user_id=int(user_id),
        kind=normalized.kind,
        source_schema=normalized.source_schema,
        source_filename=source_filename,
        source_exported_at=normalized.source_exported_at,
        source_sha256=source_sha256,
        source_size_bytes=source_size_bytes,
        source_artifact_path=artifact_relative_path,
        analysis_version=normalized.analysis_version,
        status="completed",
        item_count=summary["item_count"],
        done_count=summary["done_count"],
        pending_count=summary["pending_count"],
        failed_count=summary["failed_count"],
        processing_count=summary["processing_count"],
        total_download_count=summary["total_download_count"],
        download_count_min=summary["download_count_min"],
        download_count_max=summary["download_count_max"],
        download_count_avg=summary["download_count_avg"],
        download_count_median=summary["download_count_median"],
        total_file_size_bytes=summary["total_file_size_bytes"],
        total_duration_seconds=summary["total_duration_seconds"],
        duration_avg_seconds=summary["duration_avg_seconds"],
        duration_median_seconds=summary["duration_median_seconds"],
        duration_nonzero_count=summary["duration_nonzero_count"],
        unique_topic_count=summary["unique_topic_count"],
        duplicate_file_id_count=summary["duplicate_file_id_count"],
        period_start=summary["period_start"],
        period_end=summary["period_end"],
        created_at=created_at or now_utc,
        completed_at=completed_at or now_utc,
    )
    db.session.add(run)
    db.session.flush()
    chunk_size = 500 if db.engine.dialect.name == "postgresql" else 50
    _bulk_insert_rows(ZsxqAnalysisItem, item_rows, chunk_size=chunk_size)
    _bulk_insert_rows(ZsxqAnalysisTopic, topic_rows, chunk_size=chunk_size)
    _bulk_insert_rows(ZsxqAnalysisKeyword, keyword_rows, chunk_size=chunk_size)
    cached_summary = run.to_summary_dict()
    db.session.commit()
    run._cached_summary_dict = cached_summary
    return run


def create_analysis_run(
    *,
    user_id: int,
    source_bytes: bytes,
    source_filename: str | None = None,
    expected_kind: str | None = None,
    async_persist: bool | None = None,
) -> ZsxqAnalysisRun | QueuedAnalysisRun:
    """Analyze a snapshot immediately and persist either asynchronously or synchronously."""

    if user_id is None:
        raise ZsxqAnalysisValidationError("缺少用户身份")
    raw_bytes = bytes(source_bytes)
    normalized = analyze_source_bytes(
        raw_bytes,
        filename=source_filename,
        expected_kind=expected_kind,
    )
    run_id = str(uuid.uuid4())
    source_filename = _display_filename(source_filename)
    source_sha256 = hashlib.sha256(raw_bytes).hexdigest()
    artifact_path, artifact_relative_path = _write_source_artifact(
        user_id=user_id,
        run_id=run_id,
        source_bytes=raw_bytes,
    )
    item_rows, topic_rows, keyword_rows = _build_projection_dicts(
        run_id=run_id,
        normalized=normalized,
    )

    if _should_queue_async(async_persist):
        summary = normalized.summary
        now_utc = datetime.utcnow()
        queued_summary = {
            "id": run_id,
            "kind": normalized.kind,
            "source_filename": source_filename,
            "source_schema": normalized.source_schema,
            "source_exported_at": (
                normalized.source_exported_at.isoformat()
                if normalized.source_exported_at
                else None
            ),
            "analysis_version": normalized.analysis_version,
            "status": "queued",
            "error_message": None,
            "source_sha256_prefix": source_sha256[:12],
            "source_size_bytes": len(raw_bytes),
            "item_count": summary["item_count"],
            "done_count": summary["done_count"],
            "pending_count": summary["pending_count"],
            "failed_count": summary["failed_count"],
            "processing_count": summary["processing_count"],
            "total_download_count": summary["total_download_count"],
            "download_count_min": summary["download_count_min"],
            "download_count_max": summary["download_count_max"],
            "download_count_avg": summary["download_count_avg"],
            "download_count_median": summary["download_count_median"],
            "total_file_size_bytes": summary["total_file_size_bytes"],
            "total_duration_seconds": summary["total_duration_seconds"],
            "duration_avg_seconds": summary["duration_avg_seconds"],
            "duration_median_seconds": summary["duration_median_seconds"],
            "duration_nonzero_count": summary["duration_nonzero_count"],
            "unique_topic_count": summary["unique_topic_count"],
            "duplicate_file_id_count": summary["duplicate_file_id_count"],
            "period_start": (
                summary["period_start"].isoformat() if summary["period_start"] else None
            ),
            "period_end": (
                summary["period_end"].isoformat() if summary["period_end"] else None
            ),
            "duration_distribution": [],
            "created_at": now_utc.isoformat(),
            "completed_at": None,
            "source_available": artifact_path.is_file(),
        }
        detail_with_items = _detail_payload_from_rows(
            summary=queued_summary,
            item_rows=item_rows,
            topic_rows=topic_rows,
            keyword_rows=keyword_rows,
        )
        _store_cached_detail(
            user_id=int(user_id),
            run_id=run_id,
            detail_with_items=detail_with_items,
        )
        _enqueue_ingest_job(
            job={
                "run_id": run_id,
                "user_id": int(user_id),
                "kind": normalized.kind,
                "source_filename": source_filename,
                "source_sha256": source_sha256,
                "source_size_bytes": len(raw_bytes),
                "source_artifact_path": artifact_relative_path,
                "created_at": now_utc.isoformat(),
                "summary": _history_summary_from_full(queued_summary),
            }
        )
        if has_app_context():
            start_zsxq_analysis_ingest_worker(current_app._get_current_object())
        return QueuedAnalysisRun(
            id=run_id,
            user_id=int(user_id),
            kind=normalized.kind,
            source_filename=source_filename,
            status="queued",
            analysis_version=normalized.analysis_version,
            source_artifact_path=artifact_relative_path,
            _cached_summary_dict=queued_summary,
        )

    try:
        run = _persist_normalized_run(
            run_id=run_id,
            user_id=int(user_id),
            source_filename=source_filename,
            source_sha256=source_sha256,
            source_size_bytes=len(raw_bytes),
            artifact_relative_path=artifact_relative_path,
            normalized=normalized,
            item_rows=item_rows,
            topic_rows=topic_rows,
            keyword_rows=keyword_rows,
        )
        cached_summary = run._cached_summary_dict
    except Exception:
        db.session.rollback()
        _remove_artifact(artifact_path)
        raise

    cached_summary["source_available"] = artifact_path.is_file()
    detail_with_items = _detail_payload_from_rows(
        summary=cached_summary,
        item_rows=item_rows,
        topic_rows=topic_rows,
        keyword_rows=keyword_rows,
    )
    _store_cached_detail(
        user_id=int(user_id),
        run_id=run_id,
        detail_with_items=detail_with_items,
    )
    _upsert_runs_index_entry(
        user_id=int(user_id),
        kind=normalized.kind,
        row=_history_summary_from_full(cached_summary),
    )
    return run


def _bulk_insert_rows(model_cls, rows: list[dict[str, Any]], *, chunk_size: int) -> None:
    if not rows:
        return
    table = model_cls.__table__
    for offset in range(0, len(rows), chunk_size):
        db.session.execute(insert(table).values(rows[offset : offset + chunk_size]))


def _run_db_with_retry(callback):
    from services.runtime_guard import is_retryable_db_error, release_db_session_quietly

    for attempt in range(2):
        try:
            return callback()
        except Exception as exc:
            if attempt or not is_retryable_db_error(exc):
                raise
            logger.warning("zsxq_analysis DB read invalidated; retrying once error=%s", type(exc).__name__)
            release_db_session_quietly()
    return None


def _is_live_runs_cache_enabled() -> bool:
    if os.environ.get("ZSXQ_ANALYSIS_ASYNC_QUEUE") is not None:
        return _should_queue_async()
    if has_app_context() and current_app.config.get("TESTING"):
        return False
    return has_app_context() and db.engine.dialect.name == "postgresql"


def _merge_pending_and_db_runs(
    pending_rows: list[dict[str, Any]],
    db_rows: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    seen_ids = {row["id"] for row in db_rows if row.get("id")}
    extra_pending = [row for row in pending_rows if row.get("id") and row["id"] not in seen_ids]
    merged = extra_pending + list(db_rows)
    merged.sort(key=lambda row: (str(row.get("created_at") or ""), str(row.get("id") or "")), reverse=True)
    return merged


def _schedule_runs_index_refresh(app, *, user_id: int, kind: str) -> None:
    scope_key = (_cache_db_scope(), int(user_id), kind)
    with _RUNS_INDEX_LOCK:
        if scope_key in _RUNS_INDEX_REFRESH_IN_FLIGHT:
            return
        _RUNS_INDEX_REFRESH_IN_FLIGHT.add(scope_key)

    def _runner():
        try:
            with app.app_context():
                try:
                    rows, _ = list_analysis_runs(
                        user_id=user_id,
                        kind=kind,
                        page=1,
                        per_page=20,
                        force_refresh=True,
                    )
                    if rows:
                        latest_id = rows[0]["id"]
                        if get_cached_analysis_run_detail(
                            user_id=user_id,
                            run_id=latest_id,
                            kind=kind,
                            analysis_version=rows[0].get("analysis_version"),
                            include_items=True,
                        ) is None:
                            run_obj = get_analysis_run(user_id=user_id, run_id=latest_id)
                            if run_obj is not None:
                                build_analysis_run_detail(run_obj, include_items=True)
                finally:
                    from services.runtime_guard import release_db_session_quietly

                    release_db_session_quietly()
        except Exception:
            pass
        finally:
            with _RUNS_INDEX_LOCK:
                _RUNS_INDEX_REFRESH_IN_FLIGHT.discard(scope_key)

    threading.Thread(
        target=_runner,
        name=f"zsxq-analysis-runs-refresh-{kind}",
        daemon=True,
    ).start()


def list_analysis_runs(
    *,
    user_id: int,
    kind: str | None,
    page: int,
    per_page: int,
    force_refresh: bool = False,
) -> tuple[list[dict[str, Any]], int]:
    """Read narrow history rows, merging pending queued runs and local resilient index."""

    normalized_kind = _validate_kind_filter(kind)
    pending_rows = _list_pending_run_summaries(user_id=int(user_id), kind=normalized_kind)

    if (
        page == 1
        and not force_refresh
        and _is_live_runs_cache_enabled()
    ):
        cached_index = _read_runs_index_cache(
            user_id=int(user_id),
            kind=normalized_kind,
            allow_stale=True,
        )
        if cached_index is not None:
            now_ts = datetime.utcnow().timestamp()
            age = now_ts - float(cached_index.get("cached_at") or 0.0)
            if (
                age > _RUNS_INDEX_FRESH_TTL_SECONDS
                and has_app_context()
                and not current_app.config.get("TESTING")
            ):
                _schedule_runs_index_refresh(
                    current_app._get_current_object(),
                    user_id=int(user_id),
                    kind=normalized_kind,
                )
            merged = _merge_pending_and_db_runs(pending_rows, cached_index["rows"])
            total = max(int(cached_index.get("total") or 0), len(cached_index["rows"])) + len(
                [r for r in pending_rows if r.get("id") not in {c.get("id") for c in cached_index["rows"]}]
            )
            return merged[:per_page], total

    def _query_db_runs():
        query = db.session.query(
            ZsxqAnalysisRun.id,
            ZsxqAnalysisRun.kind,
            ZsxqAnalysisRun.source_filename,
            ZsxqAnalysisRun.status,
            ZsxqAnalysisRun.analysis_version,
            ZsxqAnalysisRun.source_sha256,
            ZsxqAnalysisRun.source_size_bytes,
            ZsxqAnalysisRun.item_count,
            ZsxqAnalysisRun.done_count,
            ZsxqAnalysisRun.pending_count,
            ZsxqAnalysisRun.failed_count,
            ZsxqAnalysisRun.processing_count,
            ZsxqAnalysisRun.total_download_count,
            ZsxqAnalysisRun.total_duration_seconds,
            ZsxqAnalysisRun.created_at,
            ZsxqAnalysisRun.completed_at,
        ).filter(ZsxqAnalysisRun.user_id == int(user_id))
        if normalized_kind:
            query = query.filter(ZsxqAnalysisRun.kind == normalized_kind)

        rows = (
            query.order_by(
                desc(ZsxqAnalysisRun.created_at), desc(ZsxqAnalysisRun.id)
            )
            .offset((page - 1) * per_page)
            .limit(per_page)
            .all()
        )
        if page == 1 and len(rows) < per_page:
            total_count = len(rows)
        else:
            total_count = int(
                db.session.query(func.count(ZsxqAnalysisRun.id))
                .filter(ZsxqAnalysisRun.user_id == int(user_id))
                .filter(
                    ZsxqAnalysisRun.kind == normalized_kind
                    if normalized_kind
                    else True
                )
                .scalar()
                or 0
            )
        return [_history_row_to_dict(row) for row in rows], total_count

    try:
        db_dicts, db_total = _run_db_with_retry(_query_db_runs)
        if page == 1:
            _write_runs_index_cache(
                user_id=int(user_id),
                kind=normalized_kind,
                rows=db_dicts,
                total=db_total,
            )
            merged = _merge_pending_and_db_runs(pending_rows, db_dicts)
            extra_count = len({r["id"] for r in merged} - {r["id"] for r in db_dicts})
            return merged[:per_page], db_total + extra_count
        return db_dicts, db_total
    except Exception as exc:
        from services.runtime_guard import is_retryable_db_error

        if not is_retryable_db_error(exc):
            raise
        stale_index = _read_runs_index_cache(
            user_id=int(user_id),
            kind=normalized_kind,
            allow_stale=True,
        )
        if stale_index is None and not pending_rows:
            raise
        logger.warning(
            "zsxq_analysis runs DB unavailable; serving local cache/queue user_id=%s kind=%s",
            user_id,
            normalized_kind,
        )
        cached_rows = stale_index["rows"] if stale_index else []
        cached_total = int(stale_index.get("total") or len(cached_rows)) if stale_index else 0
        merged = _merge_pending_and_db_runs(pending_rows, cached_rows) if page == 1 else cached_rows
        extra_count = len({r["id"] for r in merged} - {r["id"] for r in cached_rows})
        return merged[:per_page], cached_total + extra_count


def get_analysis_run(*, user_id: int, run_id: str) -> ZsxqAnalysisRun | None:
    return _run_db_with_retry(
        lambda: (
            db.session.query(ZsxqAnalysisRun)
            .filter(
                ZsxqAnalysisRun.id == str(run_id),
                ZsxqAnalysisRun.user_id == int(user_id),
            )
            .first()
        )
    )


def build_analysis_run_detail(
    run: ZsxqAnalysisRun,
    *,
    keyword_limit: int = MAX_KEYWORDS,
    topic_limit: int = 100,
    top_item_limit: int = 20,
    include_items: bool = False,
) -> dict[str, Any]:
    """Build one detail response from structured projections only."""

    can_use_cache = (
        keyword_limit == MAX_KEYWORDS
        and topic_limit == 100
        and top_item_limit == 20
        and run.status in _SNAPSHOT_READY_STATUSES
    )
    if can_use_cache:
        cached = get_cached_analysis_run_detail(
            user_id=run.user_id,
            run_id=run.id,
            kind=run.kind,
            analysis_version=run.analysis_version,
            include_items=include_items,
            run=run,
        )
        if cached is not None:
            return cached

    keywords = (
        db.session.query(ZsxqAnalysisKeyword)
        .filter(ZsxqAnalysisKeyword.run_id == run.id)
        .order_by(ZsxqAnalysisKeyword.rank.asc())
        .limit(keyword_limit)
        .all()
    )
    topics = (
        db.session.query(ZsxqAnalysisTopic)
        .filter(ZsxqAnalysisTopic.run_id == run.id)
        .order_by(ZsxqAnalysisTopic.rank.asc())
        .limit(topic_limit)
        .all()
    )
    all_items = (
        db.session.query(ZsxqAnalysisItem)
        .filter(ZsxqAnalysisItem.run_id == run.id)
        .order_by(ZsxqAnalysisItem.item_index.asc())
        .all()
    )
    summary = run.to_summary_dict()
    summary["source_available"] = _is_source_available(run.user_id, run.id, run=run)
    payload = _assemble_run_detail_payload(
        summary=summary,
        keywords=[row.to_dict() for row in keywords],
        topics=[row.to_dict() for row in topics],
        items=[row.to_dict() for row in all_items],
        top_item_limit=top_item_limit,
        include_items=True if can_use_cache else include_items,
    )
    if can_use_cache:
        _store_cached_detail(
            user_id=run.user_id,
            run_id=run.id,
            detail_with_items=payload,
        )
        if not include_items:
            payload = {
                key: value for key, value in payload.items() if key != "items"
            }
    return payload


def _parse_filter_date(value: str | None, field: str) -> datetime | None:
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    try:
        parsed_date = datetime.strptime(text, "%Y-%m-%d").date()
    except ValueError as exc:
        raise ZsxqAnalysisValidationError(f"{field} 必须是 YYYY-MM-DD 格式") from exc
    return datetime.combine(parsed_date, time.min)


def list_analysis_items(
    *,
    user_id: int,
    run_id: str,
    page: int,
    per_page: int,
    status: str | None = None,
    sort: str = "downloads",
    q: str | None = None,
    min_downloads: int | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    verified_run: ZsxqAnalysisRun | None = None,
) -> tuple[list[dict[str, Any]], int]:
    """Return paginated item projections after checking run ownership."""

    run = verified_run if verified_run is not None else get_analysis_run(user_id=user_id, run_id=run_id)
    if run is None:
        return [], 0

    query = db.session.query(ZsxqAnalysisItem).filter(
        ZsxqAnalysisItem.run_id == run.id
    )
    if status:
        normalized_status = str(status).strip().lower()
        if normalized_status not in SUPPORTED_STATUSES:
            raise ZsxqAnalysisValidationError("status 参数不受支持")
        query = query.filter(ZsxqAnalysisItem.status == normalized_status)

    if q is not None:
        search_text = str(q).strip()
        if search_text:
            escaped = (
                search_text.replace("\\", "\\\\")
                .replace("%", "\\%")
                .replace("_", "\\_")
            )
            query = query.filter(
                ZsxqAnalysisItem.name.ilike(f"%{escaped}%", escape="\\")
            )

    if min_downloads is not None:
        if isinstance(min_downloads, bool) or int(min_downloads) < 0:
            raise ZsxqAnalysisValidationError("min_downloads 必须是非负整数")
        query = query.filter(
            ZsxqAnalysisItem.download_count >= int(min_downloads)
        )

    start_dt = _parse_filter_date(date_from, "date_from")
    end_dt = _parse_filter_date(date_to, "date_to")
    if start_dt is not None:
        query = query.filter(ZsxqAnalysisItem.upload_time >= start_dt)
    if end_dt is not None:
        query = query.filter(ZsxqAnalysisItem.upload_time < end_dt + timedelta(days=1))

    sort_key = str(sort or "downloads").strip().lower()
    order_clauses = {
        "downloads": (
            ZsxqAnalysisItem.download_count.desc(),
            ZsxqAnalysisItem.upload_time.desc().nullslast(),
            ZsxqAnalysisItem.item_index.asc(),
        ),
        "downloads_desc": (
            ZsxqAnalysisItem.download_count.desc(),
            ZsxqAnalysisItem.upload_time.desc().nullslast(),
            ZsxqAnalysisItem.item_index.asc(),
        ),
        "downloads_asc": (
            ZsxqAnalysisItem.download_count.asc(),
            ZsxqAnalysisItem.upload_time.desc().nullslast(),
            ZsxqAnalysisItem.item_index.asc(),
        ),
        "latest": (
            ZsxqAnalysisItem.upload_time.desc().nullslast(),
            ZsxqAnalysisItem.download_count.desc(),
            ZsxqAnalysisItem.item_index.asc(),
        ),
        "upload_time_desc": (
            ZsxqAnalysisItem.upload_time.desc().nullslast(),
            ZsxqAnalysisItem.download_count.desc(),
            ZsxqAnalysisItem.item_index.asc(),
        ),
        "oldest": (
            ZsxqAnalysisItem.upload_time.asc().nullslast(),
            ZsxqAnalysisItem.download_count.desc(),
            ZsxqAnalysisItem.item_index.asc(),
        ),
        "upload_time_asc": (
            ZsxqAnalysisItem.upload_time.asc().nullslast(),
            ZsxqAnalysisItem.download_count.desc(),
            ZsxqAnalysisItem.item_index.asc(),
        ),
        "size_desc": (
            ZsxqAnalysisItem.file_size_bytes.desc(),
            ZsxqAnalysisItem.download_count.desc(),
            ZsxqAnalysisItem.item_index.asc(),
        ),
        "size_asc": (
            ZsxqAnalysisItem.file_size_bytes.asc(),
            ZsxqAnalysisItem.download_count.desc(),
            ZsxqAnalysisItem.item_index.asc(),
        ),
        "duration_desc": (
            ZsxqAnalysisItem.duration_seconds.desc(),
            ZsxqAnalysisItem.download_count.desc(),
            ZsxqAnalysisItem.item_index.asc(),
        ),
        "duration_asc": (
            ZsxqAnalysisItem.duration_seconds.asc(),
            ZsxqAnalysisItem.download_count.desc(),
            ZsxqAnalysisItem.item_index.asc(),
        ),
        "index": (ZsxqAnalysisItem.item_index.asc(),),
    }.get(sort_key)
    if order_clauses is None:
        raise ZsxqAnalysisValidationError(
            "sort 只能是 downloads、downloads_asc、latest、oldest、size_desc、size_asc、duration_desc、duration_asc 或 index"
        )

    rows = (
        query.order_by(*order_clauses)
        .offset((page - 1) * per_page)
        .limit(per_page)
        .all()
    )
    if page == 1 and len(rows) < per_page:
        total = len(rows)
    else:
        total = int(query.order_by(None).count())
    return [row.to_dict() for row in rows], total


def resolve_source_artifact(run: ZsxqAnalysisRun) -> Path:
    """Resolve a stored artifact while rejecting path traversal."""

    root = _artifact_root().resolve()
    relative = Path(run.source_artifact_path or "")
    if relative.is_absolute() or ".." in relative.parts:
        raise FileNotFoundError("invalid source artifact path")
    target = (root / relative).resolve()
    try:
        target.relative_to(root)
    except ValueError as exc:
        raise FileNotFoundError("invalid source artifact path") from exc
    return target


def _build_summary(
    items: Iterable[dict[str, Any]], duplicate_file_id_count: int
) -> dict[str, Any]:
    rows = list(items)
    downloads = [int(row["download_count"]) for row in rows]
    durations = [int(row["duration_seconds"]) for row in rows]
    upload_times = [
        row["upload_time"] for row in rows if row.get("upload_time")
    ]
    status_counts = {status: 0 for status in SUPPORTED_STATUSES}
    for row in rows:
        status_counts[row["status"]] += 1

    return {
        "item_count": len(rows),
        "done_count": status_counts["done"],
        "pending_count": status_counts["pending"],
        "failed_count": status_counts["failed"],
        "processing_count": status_counts["processing"],
        "total_download_count": sum(downloads),
        "download_count_min": min(downloads) if downloads else 0,
        "download_count_max": max(downloads) if downloads else 0,
        "download_count_avg": float(mean(downloads)) if downloads else 0,
        "download_count_median": float(median(downloads)) if downloads else 0,
        "total_file_size_bytes": sum(
            int(row["file_size_bytes"]) for row in rows
        ),
        "total_duration_seconds": sum(durations),
        "duration_avg_seconds": float(mean(durations)) if durations else 0,
        "duration_median_seconds": float(median(durations))
        if durations
        else 0,
        "duration_nonzero_count": sum(
            1 for duration in durations if duration > 0
        ),
        "unique_topic_count": len(
            {row["topic_id"] for row in rows if row.get("topic_id")}
        ),
        "duplicate_file_id_count": duplicate_file_id_count,
        "period_start": min(upload_times) if upload_times else None,
        "period_end": max(upload_times) if upload_times else None,
    }


def _build_topic_projections(
    items: Iterable[dict[str, Any]]
) -> list[dict[str, Any]]:
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for item in items:
        topic_id = item.get("topic_id")
        if topic_id:
            grouped[topic_id].append(item)

    ordered = sorted(
        grouped.items(),
        key=lambda pair: (
            -len(pair[1]),
            -sum(row["download_count"] for row in pair[1]),
            pair[0],
        ),
    )
    result = []
    for rank, (topic_id, rows) in enumerate(ordered, start=1):
        representative = max(
            rows,
            key=lambda row: (
                row["download_count"],
                row.get("upload_time") or datetime.min,
                -row["item_index"],
            ),
        )
        upload_times = [
            row["upload_time"] for row in rows if row.get("upload_time")
        ]
        result.append(
            {
                "topic_id": topic_id,
                "rank": rank,
                "item_count": len(rows),
                "done_count": sum(row["status"] == "done" for row in rows),
                "total_download_count": sum(
                    row["download_count"] for row in rows
                ),
                "max_download_count": max(
                    row["download_count"] for row in rows
                ),
                "latest_upload_time": max(upload_times)
                if upload_times
                else None,
                "representative_name": representative["name"],
            }
        )
    return result


def _build_keyword_projections(
    items: Iterable[dict[str, Any]], kind: str
) -> list[dict[str, Any]]:
    stats: dict[str, dict[str, Any]] = {}
    for item in items:
        candidates = _keyword_candidates(item["normalized_name"])
        for keyword, category in candidates.items():
            bucket = stats.setdefault(
                keyword,
                {
                    "kind": kind,
                    "keyword": keyword,
                    "category": category,
                    "item_count": 0,
                    "total_download_count": 0,
                },
            )
            # Known vocabulary wins if a generic n-gram found the same text.
            if bucket["category"] == "generic" and category != "generic":
                bucket["category"] = category
            bucket["item_count"] += 1
            bucket["total_download_count"] += item["download_count"]

    filtered = [
        bucket
        for bucket in stats.values()
        if bucket["category"] != "generic" or bucket["item_count"] >= 2
    ]
    filtered.sort(
        key=lambda bucket: (
            -bucket["item_count"],
            -bucket["total_download_count"],
            bucket["keyword"],
        )
    )
    result = []
    for rank, bucket in enumerate(filtered[:MAX_KEYWORDS], start=1):
        result.append(
            {
                "kind": kind,
                "keyword": bucket["keyword"],
                "category": bucket["category"],
                "rank": rank,
                "item_count": bucket["item_count"],
                "total_download_count": bucket["total_download_count"],
            }
        )
    return result


def _keyword_candidates(value: str) -> dict[str, str]:
    text = value or ""
    candidates: dict[str, str] = {}
    lowered = text.casefold()
    known_terms = {keyword for keyword, _category in _KNOWN_KEYWORDS}
    for keyword, category in _KNOWN_KEYWORDS:
        if keyword.casefold() in lowered:
            candidates[keyword] = category

    for ticker in _TICKER_RE.findall(text):
        candidates[ticker.upper()] = "ticker"

    for token in _LATIN_TOKEN_RE.findall(text):
        normalized = token.strip("._+-").upper()
        if len(normalized) >= 2 and normalized not in _LATIN_STOPWORDS:
            candidates.setdefault(normalized, "latin")

    if _jieba is not None:
        tokens = _jieba.lcut(text, cut_all=False)
        for token in tokens:
            token = token.strip(" -_·,，。:：()（）[]【】")
            if (
                len(token) < 2
                or token in _KEYWORD_STOPWORDS
                or token in known_terms
            ):
                continue
            if token.isdigit() or not _CJK_RUN_RE.search(token):
                continue
            candidates.setdefault(token, "generic")
    else:
        # Keep the fallback conservative: a noisy n-gram cloud is worse than
        # a smaller cloud containing only short, explainable filename terms.
        for run in _CJK_RUN_RE.findall(text):
            if (
                len(run) <= 4
                and run not in _KEYWORD_STOPWORDS
                and run not in known_terms
            ):
                candidates.setdefault(run, "generic")
    return candidates


def _normalize_filename(value: str) -> str:
    normalized = " ".join(str(value or "").replace("\x00", "").split())
    normalized = _EXTENSION_RE.sub("", normalized)
    normalized = _DUPLICATE_SUFFIX_RE.sub("", normalized)
    normalized = _DATE_SUFFIX_RE.sub("", normalized)
    return normalized.strip(" -_·") or "未命名文件"


def _text(value: Any, field: str, *, max_length: int) -> str:
    if value is None or isinstance(value, bool):
        raise ZsxqAnalysisValidationError(f"{field} 不能为空")
    text = str(value).replace("\x00", "").strip()
    if not text:
        raise ZsxqAnalysisValidationError(f"{field} 不能为空")
    if len(text) > max_length:
        raise ZsxqAnalysisValidationError(f"{field} 过长")
    return text


def _optional_text(value: Any, *, max_length: int) -> str | None:
    if value is None:
        return None
    if isinstance(value, bool):
        raise ZsxqAnalysisValidationError("文本字段格式错误")
    text = str(value).replace("\x00", "").strip()
    if not text:
        return None
    if len(text) > max_length:
        raise ZsxqAnalysisValidationError("文本字段过长")
    return text


def _non_negative_int(value: Any, field: str) -> int:
    if value is None:
        return 0
    if isinstance(value, bool):
        raise ZsxqAnalysisValidationError(f"{field} 必须是非负整数")
    try:
        number = int(value)
    except (TypeError, ValueError) as exc:
        raise ZsxqAnalysisValidationError(f"{field} 必须是非负整数") from exc
    if number < 0 or (isinstance(value, float) and number != value):
        raise ZsxqAnalysisValidationError(f"{field} 必须是非负整数")
    return number


def _parse_datetime(value: str | None, field: str) -> datetime | None:
    if not value or value in {"未知", "-"}:
        return None
    normalized = str(value).strip()
    if field != "exportedAt":
        normalized = normalized.replace("/", "-")
        now = datetime.now()
        if normalized.startswith(("今天", "昨天")):
            base_date = now.date() if normalized.startswith("今天") else (now - timedelta(days=1)).date()
            time_part = normalized[2:].strip()
            normalized = f"{base_date.isoformat()} {time_part}" if time_part else base_date.isoformat()
        elif re.fullmatch(r"\d{2}-\d{2}(?:[ T]\d{2}:\d{2}(?::\d{2})?)?", normalized):
            normalized = f"{now.year}-{normalized}"
    try:
        parsed = datetime.fromisoformat(normalized.replace("Z", "+00:00"))
    except (TypeError, ValueError) as exc:
        raise ZsxqAnalysisValidationError(f"{field} 必须是 ISO 8601 时间") from exc
    # Store the source-local wall clock as a naive datetime, matching the
    # project's existing timestamp convention and preserving date buckets.
    return parsed.replace(tzinfo=None) if parsed.tzinfo else parsed


def _display_filename(value: str | None) -> str:
    name = (
        os.path.basename(str(value or "analysis.json"))
        .replace("\x00", "")
        .strip()
    )
    name = name.replace("\\", "_").replace("/", "_")
    return (name or "analysis.json")[:MAX_SOURCE_FILENAME_LENGTH]


def _history_row_to_dict(row: Any) -> dict[str, Any]:
    return {
        "id": row.id,
        "kind": row.kind,
        "source_filename": row.source_filename,
        "status": row.status,
        "analysis_version": row.analysis_version,
        "source_sha256_prefix": (row.source_sha256 or "")[:12],
        "source_size_bytes": row.source_size_bytes or 0,
        "item_count": row.item_count or 0,
        "done_count": row.done_count or 0,
        "pending_count": row.pending_count or 0,
        "failed_count": row.failed_count or 0,
        "processing_count": row.processing_count or 0,
        "total_download_count": row.total_download_count or 0,
        "total_duration_seconds": row.total_duration_seconds or 0,
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "completed_at": row.completed_at.isoformat()
        if row.completed_at
        else None,
    }


def _row_field(row: Any, key: str, default: Any = None) -> Any:
    if isinstance(row, dict):
        return row.get(key, default)
    return getattr(row, key, default)


def _item_timestamp_score(raw_time: Any) -> float:
    if raw_time is None:
        return float("-inf")
    if isinstance(raw_time, datetime):
        return raw_time.timestamp()
    try:
        return datetime.fromisoformat(str(raw_time)).timestamp()
    except ValueError:
        return float("-inf")


def _build_timeline_from_rows(rows: Iterable[Any]) -> list[dict[str, Any]]:
    buckets: dict[str, dict[str, int]] = {}
    for row in rows:
        raw_time = _row_field(row, "upload_time")
        if raw_time is None:
            continue
        day = (
            raw_time.date().isoformat()
            if isinstance(raw_time, datetime)
            else str(raw_time)[:10]
        )
        bucket = buckets.setdefault(
            day,
            {
                "date": day,
                "item_count": 0,
                "download_count": 0,
                "duration_seconds": 0,
            },
        )
        bucket["item_count"] += 1
        bucket["download_count"] += int(_row_field(row, "download_count", 0) or 0)
        bucket["duration_seconds"] += int(_row_field(row, "duration_seconds", 0) or 0)
    return [buckets[key] for key in sorted(buckets)]


def _build_duration_distribution_from_rows(rows: Iterable[Any]) -> list[dict[str, Any]]:
    durations = [int(_row_field(row, "duration_seconds", 0) or 0) for row in rows]
    return [
        {
            "key": "unknown",
            "label": "未知时长",
            "count": sum(duration <= 0 for duration in durations),
        },
        {
            "key": "short",
            "label": "短音频（少于 15 分钟）",
            "count": sum(0 < duration < 15 * 60 for duration in durations),
        },
        {
            "key": "medium",
            "label": "中等音频（15-45 分钟）",
            "count": sum(
                15 * 60 <= duration < 45 * 60 for duration in durations
            ),
        },
        {
            "key": "long",
            "label": "长音频（至少 45 分钟）",
            "count": sum(duration >= 45 * 60 for duration in durations),
        },
    ]


def _assemble_run_detail_payload(
    *,
    summary: dict[str, Any],
    keywords: list[dict[str, Any]],
    topics: list[dict[str, Any]],
    items: list[dict[str, Any]],
    top_item_limit: int,
    include_items: bool,
) -> dict[str, Any]:
    top_items = sorted(
        items,
        key=lambda row: (
            -(int(row.get("download_count") or 0)),
            -_item_timestamp_score(row.get("upload_time")),
            int(row.get("item_index") or 0),
        ),
    )[:top_item_limit]
    summary_copy = dict(summary)
    summary_copy["duration_distribution"] = (
        _build_duration_distribution_from_rows(items)
        if summary_copy.get("kind") == "audio"
        else []
    )
    payload: dict[str, Any] = {
        "run": summary_copy,
        "keywords": keywords,
        "topics": topics,
        "top_items": top_items,
        "timeline": _build_timeline_from_rows(items),
    }
    if include_items:
        payload["items"] = items
    return payload


def _cache_db_scope() -> str:
    if not has_app_context():
        return ""
    return str(current_app.config.get("SQLALCHEMY_DATABASE_URI") or "")


def _detail_cache_path(*, user_id: int, run_id: str) -> Path:
    root = _artifact_root().resolve()
    relative = Path("cache") / "users" / str(int(user_id)) / f"{str(run_id)}.json"
    target = (root / relative).resolve()
    target.relative_to(root)
    return target


def _is_source_available(
    user_id: int, run_id: str, run: ZsxqAnalysisRun | None = None
) -> bool:
    if run is not None:
        try:
            return resolve_source_artifact(run).is_file()
        except FileNotFoundError:
            return False
    root = _artifact_root().resolve()
    candidate = (root / "users" / str(int(user_id)) / f"{str(run_id)}.json").resolve()
    try:
        candidate.relative_to(root)
    except ValueError:
        return False
    return candidate.is_file()


def _put_detail_cache_memory(scope_key: tuple[str, int, str], detail: dict[str, Any]) -> None:
    with _DETAIL_CACHE_LOCK:
        _DETAIL_CACHE[scope_key] = detail
        _DETAIL_CACHE.move_to_end(scope_key)
        while len(_DETAIL_CACHE) > _DETAIL_CACHE_MAX_ENTRIES:
            _DETAIL_CACHE.popitem(last=False)


def _valid_cached_detail(
    detail: Any,
    *,
    run_id: str,
    kind: str | None = None,
    analysis_version: str | None = None,
) -> bool:
    if not isinstance(detail, dict):
        return False
    run_meta = detail.get("run")
    items = detail.get("items")
    if not isinstance(run_meta, dict) or not isinstance(items, list):
        return False
    if run_meta.get("id") != str(run_id) or run_meta.get("status") not in _SNAPSHOT_READY_STATUSES:
        return False
    if kind and run_meta.get("kind") != kind:
        return False
    if analysis_version and run_meta.get("analysis_version") != analysis_version:
        return False
    return len(items) == int(run_meta.get("item_count") or 0)


def _redis_detail_key(*, user_id: int, run_id: str) -> str:
    return f"zsxq:analysis:detail:{int(user_id)}:{str(run_id)}"


def _redis_pending_hash_key(*, user_id: int, kind: str) -> str:
    return f"zsxq:analysis:pending_runs:{int(user_id)}:{kind}"


def _redis_runs_index_key(*, user_id: int, kind: str) -> str:
    return f"zsxq:analysis:runs_index:{int(user_id)}:{kind}"


def _history_summary_from_full(full_summary: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": full_summary["id"],
        "kind": full_summary["kind"],
        "source_filename": full_summary.get("source_filename"),
        "status": full_summary.get("status"),
        "analysis_version": full_summary.get("analysis_version"),
        "source_sha256_prefix": full_summary.get("source_sha256_prefix") or "",
        "source_size_bytes": full_summary.get("source_size_bytes") or 0,
        "item_count": full_summary.get("item_count") or 0,
        "done_count": full_summary.get("done_count") or 0,
        "pending_count": full_summary.get("pending_count") or 0,
        "failed_count": full_summary.get("failed_count") or 0,
        "processing_count": full_summary.get("processing_count") or 0,
        "total_download_count": full_summary.get("total_download_count") or 0,
        "total_duration_seconds": full_summary.get("total_duration_seconds") or 0,
        "created_at": full_summary.get("created_at"),
        "completed_at": full_summary.get("completed_at"),
    }


def _runs_index_path(*, user_id: int, kind: str) -> Path:
    root = _artifact_root().resolve()
    target = (root / "cache" / "runs_index" / f"{int(user_id)}_{kind}.json").resolve()
    target.relative_to(root)
    return target


def _write_runs_index_cache(
    *, user_id: int, kind: str, rows: list[dict[str, Any]], total: int
) -> None:
    payload = {
        "version": RUNS_INDEX_CACHE_VERSION,
        "cached_at": datetime.utcnow().timestamp(),
        "total": int(total),
        "rows": list(rows),
    }
    scope_key = (_cache_db_scope(), int(user_id), kind)
    with _RUNS_INDEX_LOCK:
        _RUNS_INDEX_CACHE[scope_key] = payload
    encoded = json.dumps(payload, ensure_ascii=False)
    redis_client = _local_queue_redis()
    if redis_client is not None:
        try:
            redis_client.setex(_redis_runs_index_key(user_id=user_id, kind=kind), 604800, encoded)
        except Exception:
            pass
    try:
        path = _runs_index_path(user_id=user_id, kind=kind)
        path.parent.mkdir(parents=True, exist_ok=True)
        _atomic_write_bytes(path, encoded.encode("utf-8"), prefix=f".{user_id}_{kind}.")
    except (OSError, ValueError, TypeError):
        pass


def _upsert_runs_index_entry(*, user_id: int, kind: str, row: dict[str, Any]) -> None:
    existing = _read_runs_index_cache(user_id=user_id, kind=kind, allow_stale=True)
    if existing is None:
        _write_runs_index_cache(user_id=user_id, kind=kind, rows=[row], total=1)
        return
    prev_rows = [r for r in existing.get("rows", []) if r.get("id") != row.get("id")]
    had_row = len(prev_rows) != len(existing.get("rows", []))
    new_rows = [row, *prev_rows][:20]
    new_total = int(existing.get("total") or len(prev_rows)) + (0 if had_row else 1)
    _write_runs_index_cache(user_id=user_id, kind=kind, rows=new_rows, total=new_total)


def _read_runs_index_cache(
    *, user_id: int, kind: str, allow_stale: bool
) -> dict[str, Any] | None:
    now_ts = datetime.utcnow().timestamp()
    scope_key = (_cache_db_scope(), int(user_id), kind)
    with _RUNS_INDEX_LOCK:
        payload = _RUNS_INDEX_CACHE.get(scope_key)
    if payload is None:
        redis_client = _local_queue_redis()
        if redis_client is not None:
            try:
                raw = redis_client.get(_redis_runs_index_key(user_id=user_id, kind=kind))
                if raw:
                    payload = json.loads(raw)
            except Exception:
                payload = None
    if payload is None:
        try:
            path = _runs_index_path(user_id=user_id, kind=kind)
            if path.is_file():
                payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError, TypeError):
            payload = None
    if (
        not isinstance(payload, dict)
        or payload.get("version") != RUNS_INDEX_CACHE_VERSION
        or not isinstance(payload.get("rows"), list)
    ):
        return None
    if not allow_stale and (now_ts - float(payload.get("cached_at") or 0.0)) > _RUNS_INDEX_FRESH_TTL_SECONDS:
        return None
    with _RUNS_INDEX_LOCK:
        _RUNS_INDEX_CACHE[scope_key] = payload
    return payload


def _project_cached_detail(
    detail: dict[str, Any],
    *,
    user_id: int,
    run_id: str,
    include_items: bool,
    run: ZsxqAnalysisRun | None = None,
) -> dict[str, Any]:
    run_copy = dict(detail["run"])
    run_copy["source_available"] = _is_source_available(user_id, run_id, run=run)
    projected: dict[str, Any] = {
        "run": run_copy,
        "keywords": list(detail.get("keywords") or []),
        "topics": list(detail.get("topics") or []),
        "top_items": list(detail.get("top_items") or []),
        "timeline": list(detail.get("timeline") or []),
    }
    if include_items:
        projected["items"] = list(detail.get("items") or [])
    return projected


def get_cached_analysis_run_detail(
    *,
    user_id: int,
    run_id: str,
    kind: str | None = None,
    analysis_version: str | None = None,
    include_items: bool = True,
    run: ZsxqAnalysisRun | None = None,
) -> dict[str, Any] | None:
    """Return a validated detail snapshot from RAM, local Redis, or local SSD cache."""

    scope_key = (_cache_db_scope(), int(user_id), str(run_id))
    with _DETAIL_CACHE_LOCK:
        cached_mem = _DETAIL_CACHE.get(scope_key)
        if cached_mem is not None and _valid_cached_detail(
            cached_mem,
            run_id=run_id,
            kind=kind,
            analysis_version=analysis_version,
        ):
            _DETAIL_CACHE.move_to_end(scope_key)
            return _project_cached_detail(
                cached_mem,
                user_id=user_id,
                run_id=run_id,
                include_items=include_items,
                run=run,
            )

    envelope = None
    redis_client = _local_queue_redis()
    if redis_client is not None:
        try:
            raw_redis = redis_client.get(_redis_detail_key(user_id=user_id, run_id=run_id))
            if raw_redis:
                envelope = json.loads(raw_redis)
        except Exception:
            envelope = None

    if envelope is None:
        try:
            cache_path = _detail_cache_path(user_id=user_id, run_id=run_id)
            if not cache_path.is_file():
                return None
            envelope = json.loads(cache_path.read_text(encoding="utf-8"))
        except (OSError, ValueError, TypeError):
            return None

    if (
        not isinstance(envelope, dict)
        or envelope.get("cache_version") != DETAIL_CACHE_VERSION
        or int(envelope.get("user_id") or -1) != int(user_id)
    ):
        return None
    detail = envelope.get("detail")
    if not _valid_cached_detail(
        detail,
        run_id=run_id,
        kind=kind,
        analysis_version=analysis_version,
    ):
        return None

    _put_detail_cache_memory(scope_key, detail)
    return _project_cached_detail(
        detail,
        user_id=user_id,
        run_id=run_id,
        include_items=include_items,
        run=run,
    )


def _store_cached_detail(
    *, user_id: int, run_id: str, detail_with_items: dict[str, Any]
) -> None:
    if not _valid_cached_detail(detail_with_items, run_id=run_id):
        return
    scope_key = (_cache_db_scope(), int(user_id), str(run_id))
    _put_detail_cache_memory(scope_key, detail_with_items)
    payload_str = json.dumps(
        {
            "cache_version": DETAIL_CACHE_VERSION,
            "user_id": int(user_id),
            "detail": detail_with_items,
        },
        ensure_ascii=False,
    )
    redis_client = _local_queue_redis()
    if redis_client is not None:
        try:
            redis_client.setex(_redis_detail_key(user_id=user_id, run_id=run_id), 604800, payload_str)
        except Exception:
            pass
    try:
        cache_path = _detail_cache_path(user_id=user_id, run_id=run_id)
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        _atomic_write_bytes(cache_path, payload_str.encode("utf-8"), prefix=f".{run_id}.cache.")
    except (OSError, ValueError, TypeError):
        pass


def _update_cached_run_status(
    *,
    user_id: int,
    run_id: str,
    status: str,
    completed_at: str | None = None,
) -> None:
    detail = get_cached_analysis_run_detail(user_id=user_id, run_id=run_id, include_items=True)
    if detail is None:
        return
    run_meta = dict(detail["run"])
    run_meta["status"] = status
    if completed_at is not None:
        run_meta["completed_at"] = completed_at
    updated = {**detail, "run": run_meta}
    _store_cached_detail(user_id=user_id, run_id=run_id, detail_with_items=updated)


def _ingest_queue_dir() -> Path:
    root = _artifact_root().resolve()
    target = (root / "ingest_queue").resolve()
    target.relative_to(root)
    return target


def _ingest_failed_dir() -> Path:
    root = _artifact_root().resolve()
    target = (root / "ingest_failed").resolve()
    target.relative_to(root)
    return target


def _ingest_spool_path(run_id: str) -> Path:
    return _ingest_queue_dir() / f"{str(run_id)}.json"


def _enqueue_ingest_job(*, job: dict[str, Any]) -> None:
    queue_dir = _ingest_queue_dir()
    queue_dir.mkdir(parents=True, exist_ok=True)
    run_id = str(job["run_id"])
    job_json = json.dumps(job, ensure_ascii=False)
    _atomic_write_bytes(
        _ingest_spool_path(run_id),
        job_json.encode("utf-8"),
        prefix=f".{run_id}.job.",
    )
    redis_client = _local_queue_redis()
    if redis_client is not None:
        try:
            redis_client.hset(
                _redis_pending_hash_key(user_id=job["user_id"], kind=job["kind"]),
                run_id,
                json.dumps(job["summary"], ensure_ascii=False),
            )
            redis_client.lpush(_INGEST_REDIS_QUEUE_KEY, job_json)
        except Exception:
            pass
    _INGEST_WAKE_EVENT.set()


def _list_pending_run_summaries(*, user_id: int, kind: str) -> list[dict[str, Any]]:
    by_id: dict[str, dict[str, Any]] = {}
    redis_client = _local_queue_redis()
    if redis_client is not None:
        try:
            raw_map = redis_client.hgetall(_redis_pending_hash_key(user_id=user_id, kind=kind))
            for run_id, raw_summary in (raw_map or {}).items():
                parsed = json.loads(raw_summary)
                if isinstance(parsed, dict):
                    by_id[str(run_id)] = parsed
        except Exception:
            pass
    queue_dir = _ingest_queue_dir()
    if queue_dir.is_dir():
        for spool_file in queue_dir.glob("*.json"):
            try:
                job = json.loads(spool_file.read_text(encoding="utf-8"))
                if int(job.get("user_id") or -1) == int(user_id) and job.get("kind") == kind:
                    summary = job.get("summary")
                    if isinstance(summary, dict) and summary.get("id"):
                        by_id.setdefault(str(summary["id"]), summary)
            except (OSError, ValueError, TypeError):
                continue
    rows = list(by_id.values())
    rows.sort(key=lambda row: (str(row.get("created_at") or ""), str(row.get("id") or "")), reverse=True)
    return rows


def resolve_user_source_artifact(*, user_id: int, run_id: str) -> Path | None:
    """Resolve user-scoped source JSON directly when a queued run has not committed yet."""
    root = _artifact_root().resolve()
    candidate = (root / "users" / str(int(user_id)) / f"{str(run_id)}.json").resolve()
    try:
        candidate.relative_to(root)
    except ValueError:
        return None
    return candidate if candidate.is_file() else None


def filter_and_paginate_cached_items(
    *,
    items: list[dict[str, Any]],
    page: int,
    per_page: int,
    status: str | None = None,
    sort: str = "downloads",
    q: str | None = None,
    min_downloads: int | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
) -> tuple[list[dict[str, Any]], int]:
    """Filter, sort, and paginate cached item dicts identically to list_analysis_items."""
    normalized_status = str(status).strip().lower() if status else None
    if normalized_status and normalized_status not in SUPPORTED_STATUSES:
        raise ZsxqAnalysisValidationError("status 参数不受支持")
    if min_downloads is not None and (isinstance(min_downloads, bool) or int(min_downloads) < 0):
        raise ZsxqAnalysisValidationError("min_downloads 必须是非负整数")
    min_dl = int(min_downloads) if min_downloads is not None else None
    start_dt = _parse_filter_date(date_from, "date_from")
    end_dt = _parse_filter_date(date_to, "date_to")
    end_exclusive = end_dt + timedelta(days=1) if end_dt is not None else None
    search_text = str(q or "").strip().casefold()

    filtered = []
    for item in items:
        if normalized_status and item.get("status") != normalized_status:
            continue
        if min_dl is not None and int(item.get("download_count") or 0) < min_dl:
            continue
        if search_text and search_text not in str(item.get("name") or "").casefold():
            continue
        if start_dt is not None or end_exclusive is not None:
            raw_time = item.get("upload_time")
            if not raw_time:
                continue
            try:
                parsed_time = datetime.fromisoformat(str(raw_time))
            except ValueError:
                continue
            if start_dt is not None and parsed_time < start_dt:
                continue
            if end_exclusive is not None and parsed_time >= end_exclusive:
                continue
        filtered.append(item)

    sort_key = str(sort or "downloads").strip().lower()
    if sort_key in {"downloads", "downloads_desc"}:
        filtered.sort(key=lambda r: (-int(r.get("download_count") or 0), -_item_timestamp_score(r.get("upload_time")), int(r.get("item_index") or 0)))
    elif sort_key == "downloads_asc":
        filtered.sort(key=lambda r: (int(r.get("download_count") or 0), -_item_timestamp_score(r.get("upload_time")), int(r.get("item_index") or 0)))
    elif sort_key in {"latest", "upload_time_desc"}:
        filtered.sort(key=lambda r: (r.get("upload_time") is None, -_item_timestamp_score(r.get("upload_time")), -int(r.get("download_count") or 0), int(r.get("item_index") or 0)))
    elif sort_key in {"oldest", "upload_time_asc"}:
        filtered.sort(key=lambda r: (r.get("upload_time") is None, _item_timestamp_score(r.get("upload_time")), -int(r.get("download_count") or 0), int(r.get("item_index") or 0)))
    elif sort_key == "size_desc":
        filtered.sort(key=lambda r: (-int(r.get("file_size_bytes") or 0), -int(r.get("download_count") or 0), int(r.get("item_index") or 0)))
    elif sort_key == "size_asc":
        filtered.sort(key=lambda r: (int(r.get("file_size_bytes") or 0), -int(r.get("download_count") or 0), int(r.get("item_index") or 0)))
    elif sort_key == "duration_desc":
        filtered.sort(key=lambda r: (-int(r.get("duration_seconds") or 0), -int(r.get("download_count") or 0), int(r.get("item_index") or 0)))
    elif sort_key == "duration_asc":
        filtered.sort(key=lambda r: (int(r.get("duration_seconds") or 0), -int(r.get("download_count") or 0), int(r.get("item_index") or 0)))
    elif sort_key == "index":
        filtered.sort(key=lambda r: int(r.get("item_index") or 0))
    else:
        raise ZsxqAnalysisValidationError(
            "sort 只能是 downloads、downloads_asc、latest、oldest、size_desc、size_asc、duration_desc、duration_asc 或 index"
        )

    total = len(filtered)
    start = (page - 1) * per_page
    return filtered[start : start + per_page], total


def _persist_one_queued_job(job: dict[str, Any]) -> None:
    run_id = str(job["run_id"])
    user_id = int(job["user_id"])
    kind = str(job["kind"])
    source_path = resolve_user_source_artifact(user_id=user_id, run_id=run_id)
    if source_path is None:
        raise FileNotFoundError(f"Missing queued source artifact for {run_id}")
    raw_bytes = source_path.read_bytes()
    normalized = analyze_source_bytes(
        raw_bytes,
        filename=job.get("source_filename"),
        expected_kind=kind,
    )
    cached_detail = get_cached_analysis_run_detail(user_id=user_id, run_id=run_id, include_items=True)
    if cached_detail and len(cached_detail.get("items") or []) == len(normalized.items):
        item_rows = [
            {
                "id": str(item.get("id") or uuid.uuid4()),
                "run_id": run_id,
                **{k: v for k, v in norm_item.items() if k != "kind"},
            }
            for item, norm_item in zip(cached_detail["items"], normalized.items)
        ]
        topic_rows = [{"id": str(uuid.uuid4()), "run_id": run_id, **t} for t in normalized.topics]
        keyword_rows = [{"id": str(uuid.uuid4()), "run_id": run_id, **{k: v for k, v in kw.items() if k != "kind"}} for kw in normalized.keywords]
    else:
        item_rows, topic_rows, keyword_rows = _build_projection_dicts(run_id=run_id, normalized=normalized)

    created_at = None
    if job.get("created_at"):
        try:
            created_at = datetime.fromisoformat(str(job["created_at"]))
        except ValueError:
            created_at = None

    _update_cached_run_status(user_id=user_id, run_id=run_id, status="persisting")
    run = _persist_normalized_run(
        run_id=run_id,
        user_id=user_id,
        source_filename=_display_filename(job.get("source_filename")),
        source_sha256=str(job.get("source_sha256") or hashlib.sha256(raw_bytes).hexdigest()),
        source_size_bytes=len(raw_bytes),
        artifact_relative_path=str(job.get("source_artifact_path") or f"users/{user_id}/{run_id}.json"),
        normalized=normalized,
        item_rows=item_rows,
        topic_rows=topic_rows,
        keyword_rows=keyword_rows,
        created_at=created_at,
    )
    summary = run._cached_summary_dict
    summary["source_available"] = True
    completed_at = summary.get("completed_at")
    _update_cached_run_status(
        user_id=user_id,
        run_id=run_id,
        status="completed",
        completed_at=completed_at,
    )
    _upsert_runs_index_entry(
        user_id=user_id,
        kind=kind,
        row=_history_summary_from_full(summary),
    )
    _ingest_spool_path(run_id).unlink(missing_ok=True)
    redis_client = _local_queue_redis()
    if redis_client is not None:
        try:
            redis_client.hdel(_redis_pending_hash_key(user_id=user_id, kind=kind), run_id)
        except Exception:
            pass


def _next_ingest_job() -> dict[str, Any] | None:
    redis_client = _local_queue_redis()
    if redis_client is not None:
        try:
            raw = redis_client.rpop(_INGEST_REDIS_QUEUE_KEY)
            if raw:
                job = json.loads(raw)
                if isinstance(job, dict) and job.get("run_id"):
                    return job
        except Exception:
            pass
    queue_dir = _ingest_queue_dir()
    if not queue_dir.is_dir():
        return None
    files = sorted(queue_dir.glob("*.json"), key=lambda path: path.stat().st_mtime)
    for spool_file in files:
        try:
            job = json.loads(spool_file.read_text(encoding="utf-8"))
            if isinstance(job, dict) and job.get("run_id"):
                return job
        except (OSError, ValueError, TypeError):
            continue
    return None


def drain_pending_ingest_jobs(*, max_jobs: int = 20) -> int:
    """Drain queued ZSXQ analysis jobs from local Redis / SSD spool to Postgres."""
    from services.runtime_guard import is_retryable_db_error, release_db_session_quietly

    if not _INGEST_DRAIN_LOCK.acquire(blocking=False):
        return 0
    processed = 0
    try:
        for _ in range(max_jobs):
            job = _next_ingest_job()
            if job is None:
                break
            run_id = str(job["run_id"])
            try:
                _persist_one_queued_job(job)
                processed += 1
            except Exception as exc:
                db.session.rollback()
                release_db_session_quietly()
                if is_retryable_db_error(exc):
                    logger.warning(
                        "[ZSXQ_ANALYSIS_INGEST] transient DB error; retaining spool run_id=%s error=%s",
                        run_id,
                        type(exc).__name__,
                    )
                    raise
                logger.exception(
                    "[ZSXQ_ANALYSIS_INGEST] permanent failure persisting run_id=%s",
                    run_id,
                )
                failed_dir = _ingest_failed_dir()
                failed_dir.mkdir(parents=True, exist_ok=True)
                spool_path = _ingest_spool_path(run_id)
                if spool_path.is_file():
                    shutil.move(str(spool_path), str(failed_dir / spool_path.name))
                redis_client = _local_queue_redis()
                if redis_client is not None:
                    try:
                        redis_client.hdel(
                            _redis_pending_hash_key(
                                user_id=int(job["user_id"]),
                                kind=str(job["kind"]),
                            ),
                            run_id,
                        )
                    except Exception:
                        pass
        return processed
    finally:
        _INGEST_DRAIN_LOCK.release()


def _ingest_worker_loop(app) -> None:
    backoff_seconds = 2.0
    while True:
        _INGEST_WAKE_EVENT.clear()
        try:
            with app.app_context():
                drained = drain_pending_ingest_jobs(max_jobs=20)
                if drained:
                    backoff_seconds = 2.0
                    continue
        except Exception:
            _INGEST_WAKE_EVENT.wait(timeout=backoff_seconds)
            backoff_seconds = min(30.0, backoff_seconds * 2.0)
            continue
        _INGEST_WAKE_EVENT.wait(timeout=30.0)


def start_zsxq_analysis_ingest_worker(app) -> bool:
    """Start the background daemon thread that drains local analysis queue into Postgres."""
    global _INGEST_WORKER_PID, _INGEST_WORKER_THREAD, _INGEST_APP_REF
    if app is None or app.config.get("TESTING"):
        return False
    pid = os.getpid()
    with _INGEST_WORKER_LOCK:
        if (
            _INGEST_WORKER_PID == pid
            and _INGEST_WORKER_THREAD is not None
            and _INGEST_WORKER_THREAD.is_alive()
        ):
            return False
        _INGEST_APP_REF = app
        thread = threading.Thread(
            target=_ingest_worker_loop,
            args=(app,),
            name="zsxq-analysis-ingest-worker",
            daemon=True,
        )
        _INGEST_WORKER_PID = pid
        _INGEST_WORKER_THREAD = thread
        thread.start()
    return True


def _validate_kind_filter(kind: str | None) -> str:
    normalized = str(kind).strip().lower()
    if normalized not in SUPPORTED_KINDS:
        raise ZsxqAnalysisValidationError("kind 只能是 pdf、audio 或 audio-pdf")
    return normalized


def _artifact_root() -> Path:
    configured = current_app.config.get("ZSXQ_ANALYSIS_ARTIFACT_ROOT")
    root = Path(configured) if configured else DEFAULT_ARTIFACT_ROOT
    if not root.is_absolute():
        root = PROJECT_ROOT / root
    return root


def _atomic_write_bytes(target: Path, data: bytes, *, prefix: str) -> None:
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


def _write_source_artifact(
    *, user_id: int, run_id: str, source_bytes: bytes
) -> tuple[Path, str]:
    root = _artifact_root().resolve()
    relative = Path("users") / str(int(user_id)) / f"{run_id}.json"
    target = (root / relative).resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    _atomic_write_bytes(target, source_bytes, prefix=f".{run_id}.")
    return target, relative.as_posix()


def _remove_artifact(path: Path) -> None:
    try:
        path.unlink(missing_ok=True)
    except OSError:
        # The DB rollback is the source of truth; cleanup is best effort.
        pass
