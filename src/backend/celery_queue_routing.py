"""Zero-dependency helpers for host-scoped Celery queue names.

Used by ``celery_config``, ``apis.v1.celery_monitor``, and ``scripts/dev/run-celery*.sh``
so producers, consumers, and monitors always agree on the exact queue string without
triggering Celery/Redis/Flask imports.
"""

from __future__ import annotations

import os
import re
import socket

FALSY_VALUES = {"0", "false", "no", "off"}


def sanitize_queue_host_tag(raw: str) -> str:
    text = str(raw or "").strip().lower()
    if text.endswith(".local"):
        text = text[:-6]
    text = re.sub(r"[^a-z0-9_-]+", "_", text).strip("_-")
    return text or "default"


def resolve_celery_host_tag() -> str:
    explicit = os.environ.get("CELERY_HOST_TAG")
    if explicit and explicit.strip():
        return sanitize_queue_host_tag(explicit)
    return sanitize_queue_host_tag(socket.gethostname())


def host_scoped_queues_enabled() -> bool:
    raw = str(os.environ.get("CELERY_HOST_SCOPED_QUEUES", "1")).strip().lower()
    return raw not in FALSY_VALUES


def host_scoped_queue_name(base_queue: str, *, explicit_env: str | None = None) -> str:
    if explicit_env:
        override = str(os.environ.get(explicit_env) or "").strip()
        if override:
            return override
    if not host_scoped_queues_enabled():
        return base_queue
    return f"{base_queue}.{resolve_celery_host_tag()}"


def resolve_mp3_video_workflow_queue() -> str:
    return host_scoped_queue_name(
        "mp3_video_workflow",
        explicit_env="MP3_VIDEO_WORKFLOW_QUEUE",
    )


def resolve_mp3_video_render_queue() -> str:
    return host_scoped_queue_name(
        "render",
        explicit_env="MP3_VIDEO_RENDER_QUEUE",
    )
