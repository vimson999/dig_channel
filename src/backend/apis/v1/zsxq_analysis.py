"""User-scoped API for independent ZSXQ PDF/audio list analyses."""

from datetime import datetime
import logging

from flask import Blueprint, request, send_file

from services.zsxq_analysis_service import (
    MAX_SOURCE_BYTES,
    SUPPORTED_KINDS,
    SUPPORTED_STATUSES,
    ZsxqAnalysisValidationError,
    build_analysis_run_detail,
    create_analysis_run,
    filter_and_paginate_cached_items,
    get_analysis_run,
    get_cached_analysis_run_detail,
    list_analysis_items,
    list_analysis_runs,
    resolve_source_artifact,
    resolve_user_source_artifact,
)
from services.runtime_guard import is_retryable_db_error, release_db_session_quietly
from utils.api_utils import handle_api_error, success_response
from utils.auth_utils import require_login


logger = logging.getLogger(__name__)
bp = Blueprint(
    "zsxq_analysis",
    __name__,
    url_prefix="/api/v1/zsxq-analysis",
)


def _page_args():
    try:
        page = int(request.args.get("page", 1))
        per_page = int(request.args.get("per_page", 20))
    except (TypeError, ValueError):
        raise ZsxqAnalysisValidationError("分页参数必须是整数")
    if page < 1:
        raise ZsxqAnalysisValidationError("页码必须大于 0")
    if per_page < 1 or per_page > 100:
        raise ZsxqAnalysisValidationError("每页数量必须在 1-100 之间")
    return page, per_page


def _pagination(page, per_page, total):
    return {
        "page": page,
        "per_page": per_page,
        "total": total,
        "pages": (total + per_page - 1) // per_page,
        "has_next": page * per_page < total,
        "has_prev": page > 1,
    }


@bp.post("/runs")
@require_login
def create_run(current_user):
    user_id = current_user.id
    release_db_session_quietly()
    upload = request.files.get("file")
    if upload is None:
        return handle_api_error(400, "请选择一个 JSON 文件")

    # Read at most one byte over the service limit so oversized uploads are
    # rejected without ever becoming an unbounded in-memory object.
    source_bytes = upload.stream.read(MAX_SOURCE_BYTES + 1)
    expected_kind = request.form.get("kind") or None
    if expected_kind and expected_kind.strip().lower() not in SUPPORTED_KINDS:
        return handle_api_error(400, "kind 只能是 pdf、audio 或 audio-pdf")
    try:
        run = create_analysis_run(
            user_id=user_id,
            source_bytes=source_bytes,
            source_filename=upload.filename,
            expected_kind=expected_kind,
        )
        detail = build_analysis_run_detail(run)
        return success_response(detail, message="分析完成", status_code=201)
    except ZsxqAnalysisValidationError as exc:
        return handle_api_error(400, str(exc))
    except Exception:
        logger.exception("知识星球清单分析保存失败")
        return handle_api_error(500, "分析结果保存失败，请稍后重试")


def _resolve_push_actor():
    from models import User
    from utils.auth_utils import get_current_user
    from utils.zsxq_history_auth import (
        ANALYSIS_PUSH_ENDPOINT_PATH,
        ANALYSIS_WRITE_SCOPE,
        authenticated_service_client,
    )

    current_user = get_current_user()
    if current_user is not None:
        return int(current_user.id), None, None

    service_client = authenticated_service_client(
        required_scope=ANALYSIS_WRITE_SCOPE,
        expected_path=ANALYSIS_PUSH_ENDPOINT_PATH,
    )
    if service_client is None:
        return None, None, handle_api_error(401, "请先登录")

    user_id = service_client.created_by_user_id
    if user_id is not None:
        owner = User.query.filter_by(id=int(user_id), is_active=True).first()
        if owner is None:
            user_id = None
    if user_id is None:
        admin_user = (
            User.query.filter_by(is_admin=True, is_active=True)
            .order_by(User.id.asc())
            .first()
        )
        if admin_user is None:
            return None, None, handle_api_error(403, "未找到可用的接收用户")
        user_id = admin_user.id
    return int(user_id), service_client, None


@bp.post("/runs/push")
def push_run():
    user_id, service_client, auth_error = _resolve_push_actor()
    if auth_error is not None:
        return auth_error

    if service_client is not None:
        from services.zsxq_history_api_client_service import touch_history_api_client

        try:
            touch_history_api_client(service_client, request.remote_addr)
        except Exception:
            logger.warning("知识星球分析推送 API 调用方使用时间写入失败", exc_info=True)

    release_db_session_quietly()
    if request.content_length and request.content_length > MAX_SOURCE_BYTES:
        return handle_api_error(400, "JSON 文件不能超过 5 MiB")
    source_bytes = request.get_data(cache=True)
    if len(source_bytes) > MAX_SOURCE_BYTES:
        return handle_api_error(400, "JSON 文件不能超过 5 MiB")

    expected_kind = (
        request.args.get("kind")
        or request.headers.get("X-Analysis-Kind")
        or None
    )
    if expected_kind and expected_kind.strip().lower() not in SUPPORTED_KINDS:
        return handle_api_error(400, "kind 只能是 pdf、audio 或 audio-pdf")

    source_filename = (
        request.args.get("filename")
        or request.headers.get("X-Source-Filename")
        or f"zsxq_{expected_kind or 'export'}_push_{datetime.utcnow().strftime('%Y%m%d_%H%M%S')}.json"
    )
    try:
        run = create_analysis_run(
            user_id=user_id,
            source_bytes=source_bytes,
            source_filename=source_filename,
            expected_kind=expected_kind,
        )
        run_summary = getattr(run, "_cached_summary_dict", None) or run.to_summary_dict()
        detail = {
            "run": run_summary,
            "view_url": f"/zsxq-analysis.html?kind={run_summary['kind']}&run_id={run_summary['id']}",
        }
        return success_response(detail, message="推送并入库成功", status_code=201)
    except ZsxqAnalysisValidationError as exc:
        return handle_api_error(400, str(exc))
    except Exception:
        logger.exception("知识星球清单推送入库失败")
        return handle_api_error(500, "推送数据入库失败，请稍后重试")


@bp.get("/runs")
@require_login
def list_runs(current_user):
    try:
        page, per_page = _page_args()
        kind = request.args.get("kind")
        if not kind or kind.strip().lower() not in SUPPORTED_KINDS:
            raise ZsxqAnalysisValidationError("kind 只能是 pdf、audio 或 audio-pdf")
        normalized_kind = kind.strip().lower()
        items, total = list_analysis_runs(
            user_id=current_user.id,
            kind=normalized_kind,
            page=page,
            per_page=per_page,
            force_refresh=(request.args.get("refresh") == "1"),
        )
        payload = {
            "items": items,
            "pagination": _pagination(page, per_page, total),
        }
        if request.args.get("include_latest") == "1":
            target_id = request.args.get("latest_run_id") or (items[0]["id"] if items else None)
            if target_id:
                matched_row = next((row for row in items if row.get("id") == target_id), None)
                cached_detail = None
                if matched_row and matched_row.get("status") in {"completed", "queued", "persisting"}:
                    cached_detail = get_cached_analysis_run_detail(
                        user_id=current_user.id,
                        run_id=target_id,
                        kind=normalized_kind,
                        analysis_version=matched_row.get("analysis_version"),
                        include_items=True,
                    )
                if cached_detail is not None:
                    payload["latest_detail"] = cached_detail
                else:
                    target_run = get_analysis_run(user_id=current_user.id, run_id=target_id)
                    if target_run is not None and target_run.kind == normalized_kind:
                        payload["latest_detail"] = build_analysis_run_detail(
                            target_run,
                            include_items=True,
                        )
        return success_response(payload)
    except ZsxqAnalysisValidationError as exc:
        return handle_api_error(400, str(exc))
    except Exception:
        logger.exception("知识星球清单分析历史读取失败")
        return handle_api_error(500, "历史读取失败，请稍后重试")


@bp.get("/runs/<run_id>")
@require_login
def get_run_detail(current_user, run_id):
    include_items = request.args.get("include_items") == "1"
    cached = get_cached_analysis_run_detail(
        user_id=current_user.id,
        run_id=run_id,
        include_items=include_items,
    )
    if cached is not None:
        return success_response(cached)

    run = get_analysis_run(user_id=current_user.id, run_id=run_id)
    if run is None:
        return handle_api_error(404, "分析批次不存在")
    try:
        return success_response(build_analysis_run_detail(run, include_items=include_items))
    except Exception:
        logger.exception("知识星球清单分析详情读取失败 run_id=%s", run_id)
        return handle_api_error(500, "分析详情读取失败，请稍后重试")


@bp.get("/runs/<run_id>/items")
@require_login
def get_run_items(current_user, run_id):
    try:
        page, per_page = _page_args()
        status = request.args.get("status")
        if status and status.strip().lower() not in SUPPORTED_STATUSES:
            raise ZsxqAnalysisValidationError("status 参数不受支持")
        raw_min_downloads = request.args.get("min_downloads")
        min_downloads = None
        if raw_min_downloads not in (None, ""):
            try:
                min_downloads = int(raw_min_downloads)
            except (TypeError, ValueError):
                raise ZsxqAnalysisValidationError("min_downloads 必须是整数")
        sort = request.args.get("sort", "downloads")
        q = request.args.get("q")
        date_from = request.args.get("date_from")
        date_to = request.args.get("date_to")

        cached = get_cached_analysis_run_detail(
            user_id=current_user.id,
            run_id=run_id,
            include_items=True,
        )
        if cached is not None and cached["run"].get("status") in {"queued", "persisting"}:
            items, total = filter_and_paginate_cached_items(
                items=cached.get("items") or [],
                page=page,
                per_page=per_page,
                status=status,
                sort=sort,
                q=q,
                min_downloads=min_downloads,
                date_from=date_from,
                date_to=date_to,
            )
            return success_response({"items": items, "pagination": _pagination(page, per_page, total)})

        try:
            run = get_analysis_run(user_id=current_user.id, run_id=run_id)
            if run is None:
                if cached is None:
                    return handle_api_error(404, "分析批次不存在")
                items, total = filter_and_paginate_cached_items(
                    items=cached.get("items") or [],
                    page=page,
                    per_page=per_page,
                    status=status,
                    sort=sort,
                    q=q,
                    min_downloads=min_downloads,
                    date_from=date_from,
                    date_to=date_to,
                )
                return success_response({"items": items, "pagination": _pagination(page, per_page, total)})

            items, total = list_analysis_items(
                user_id=current_user.id,
                run_id=run.id,
                page=page,
                per_page=per_page,
                status=status,
                sort=sort,
                q=q,
                min_downloads=min_downloads,
                date_from=date_from,
                date_to=date_to,
                verified_run=run,
            )
        except Exception as exc:
            if cached is not None and is_retryable_db_error(exc):
                release_db_session_quietly()
                items, total = filter_and_paginate_cached_items(
                    items=cached.get("items") or [],
                    page=page,
                    per_page=per_page,
                    status=status,
                    sort=sort,
                    q=q,
                    min_downloads=min_downloads,
                    date_from=date_from,
                    date_to=date_to,
                )
            else:
                raise
        return success_response(
            {
                "items": items,
                "pagination": _pagination(page, per_page, total),
            }
        )
    except ZsxqAnalysisValidationError as exc:
        return handle_api_error(400, str(exc))
    except Exception:
        logger.exception("知识星球清单分析条目读取失败 run_id=%s", run_id)
        return handle_api_error(500, "分析条目读取失败，请稍后重试")


@bp.get("/runs/<run_id>/source")
@require_login
def download_source(current_user, run_id):
    run = None
    try:
        run = get_analysis_run(user_id=current_user.id, run_id=run_id)
    except Exception as exc:
        if not is_retryable_db_error(exc):
            raise
        release_db_session_quietly()

    download_name = None
    source_path = None
    if run is not None:
        download_name = run.source_filename or "analysis.json"
        try:
            source_path = resolve_source_artifact(run)
        except FileNotFoundError:
            source_path = None
    else:
        cached = get_cached_analysis_run_detail(
            user_id=current_user.id,
            run_id=run_id,
            include_items=False,
        )
        if cached is None:
            return handle_api_error(404, "分析批次不存在")
        download_name = cached["run"].get("source_filename") or "analysis.json"
        source_path = resolve_user_source_artifact(user_id=current_user.id, run_id=run_id)

    if source_path is None or not source_path.is_file():
        return handle_api_error(410, "该批次的原始文件已不可用")
    response = send_file(
        source_path,
        mimetype="application/json",
        as_attachment=True,
        download_name=download_name,
        max_age=0,
    )
    response.headers["Cache-Control"] = "private, no-store"
    return response
