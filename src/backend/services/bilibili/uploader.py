import asyncio
import logging
import os
import time
from typing import Any, Dict, List, Optional
from pathlib import Path

import requests
from bilibili_api import Credential
from bilibili_api.exceptions import NetworkException, ResponseCodeException
from bilibili_api.video_uploader import VideoUploader, VideoUploaderPage, VideoMeta
from .utils import extract_cover

logger = logging.getLogger("bilibili")

DEFAULT_NEUTRAL_MARK = "个人观点，仅供参考"
DEFAULT_CHARGING_PREVIEW_END = 5
BILIBILI_MIN_SCHEDULE_LEAD_SECONDS = 5 * 60
BILIBILI_UPLOAD_BUDGET_SECONDS = 10 * 60
BILIBILI_SCHEDULE_ADMISSION_SECONDS = (
    BILIBILI_MIN_SCHEDULE_LEAD_SECONDS + BILIBILI_UPLOAD_BUDGET_SECONDS
)
CREATION_STATEMENT_IDS = {
    "内容无需标注": -1,
    "含AI生成内容": 1,
    "含虚构演绎内容": 2,
    "内容含营销信息": 3,
    "个人观点，仅供参考": 4,
    "内容为转载": -2,
}


class BilibiliUploadTimeoutError(RuntimeError):
    """The SDK did not finish an upload within the bounded time budget."""


class BilibiliChunkRetryError(RuntimeError):
    """One SDK media chunk exhausted its bounded retry budget."""


class BilibiliStaleChargingTierError(RuntimeError):
    """The selected charging tier is no longer offered by the account."""


class BilibiliScheduledUploadMarginError(RuntimeError):
    """A scheduled publish no longer has enough time to upload safely."""


def _require_scheduled_upload_margin(
    delay_time: Optional[int],
    *,
    minimum_lead_seconds: int,
) -> None:
    if delay_time in (None, "", 0, "0", False):
        return
    remaining_seconds = int(delay_time) - int(time.time())
    if remaining_seconds >= int(minimum_lead_seconds):
        return
    if int(minimum_lead_seconds) > BILIBILI_MIN_SCHEDULE_LEAD_SECONDS:
        raise BilibiliScheduledUploadMarginError(
            "B站定时发布时间至少保留 15 分钟（5 分钟平台要求 + 10 分钟上传预算），"
            "请重新选择发布时间"
        )
    raise BilibiliScheduledUploadMarginError(
        "B站定时发布时间已不足 5 分钟，请重新选择发布时间"
    )


def _positive_int_env(name: str, default: int, minimum: int = 1) -> int:
    try:
        value = int(os.environ.get(name, default))
    except (TypeError, ValueError):
        value = default
    return max(minimum, value)


class BoundedVideoUploader(VideoUploader):
    """Add a retry ceiling to SDK chunks that otherwise retry forever."""

    def __init__(self, *args, max_chunk_attempts: int = 4, **kwargs):
        super().__init__(*args, **kwargs)
        self._max_chunk_attempts = max(1, int(max_chunk_attempts))
        self._chunk_attempts = {}

    async def _upload_chunk(
        self,
        page: VideoUploaderPage,
        offset: int,
        chunk_number: int,
        total_chunk_count: int,
        preupload: dict,
    ) -> dict:
        result = await super()._upload_chunk(
            page,
            offset,
            chunk_number,
            total_chunk_count,
            preupload,
        )
        key = (str(page.path), int(chunk_number))
        if result.get("ok"):
            self._chunk_attempts.pop(key, None)
            return result

        attempt = int(self._chunk_attempts.get(key) or 0) + 1
        self._chunk_attempts[key] = attempt
        logger.warning(
            "Bilibili chunk upload failed: chunk=%s/%s attempt=%s/%s",
            int(chunk_number) + 1,
            total_chunk_count,
            attempt,
            self._max_chunk_attempts,
        )
        if attempt >= self._max_chunk_attempts:
            raise BilibiliChunkRetryError(
                "B站视频分片上传连续失败，已停止无限重试："
                f"分片 {int(chunk_number) + 1}/{total_chunk_count}，"
                f"尝试 {attempt} 次"
            )
        return result

    async def _submit(self, videos: list, cover_url: str = "") -> dict:
        if isinstance(self.meta, dict):
            delay_time = self.meta.get("dtime")
        else:
            delay_time = getattr(self.meta, "delay_time", None)
        _require_scheduled_upload_margin(
            delay_time,
            minimum_lead_seconds=BILIBILI_MIN_SCHEDULE_LEAD_SECONDS,
        )
        return await super()._submit(videos, cover_url)

class BiliUploader:
    """Bilibili video uploader service."""

    def __init__(self, sessdata: str = None, bili_jct: str = None, 
                 buvid3: str = None, dedeuserid: str = None):
        """
        Initialize the uploader with credentials.
        """
        self.sessdata = sessdata
        self.bili_jct = bili_jct
        self.buvid3 = buvid3
        self.dedeuserid = dedeuserid
        self.credential = Credential(
            sessdata=sessdata,
            bili_jct=bili_jct,
            buvid3=buvid3,
            dedeuserid=dedeuserid
        )

    @staticmethod
    def _truthy(value: Any) -> bool:
        if isinstance(value, str):
            return value.strip().lower() in {"1", "true", "yes", "on"}
        return bool(value)

    @staticmethod
    def _is_auth_upload_error(error: Exception) -> bool:
        if isinstance(error, ResponseCodeException) and int(error.code or 0) in {-101, -111}:
            return True
        text = str(error or "").lower()
        return any(hint in text for hint in (
            "账号未登录",
            "未登录",
            "csrf",
            "sessdata",
            "cookie",
            "credential",
            "unauthorized",
            "forbidden",
        ))

    @classmethod
    def _is_non_retryable_upload_error(cls, error: Exception) -> bool:
        if isinstance(
            error,
            (
                BilibiliUploadTimeoutError,
                BilibiliChunkRetryError,
                BilibiliScheduledUploadMarginError,
            ),
        ):
            return True
        if cls._is_auth_upload_error(error):
            return True
        if isinstance(error, ResponseCodeException):
            return True
        text = str(error or "")
        return "接口返回错误代码" in text

    @staticmethod
    def _friendly_upload_error(error: Exception) -> Exception:
        if isinstance(error, NetworkException) and int(getattr(error, "status", 0) or 0) == 403:
            return RuntimeError(
                "B站上传被拒绝（HTTP 403）。通常是账号登录态失效、B站风控，"
                "或该账号无权使用当前合集/充电配置；请重新登录账号，或去掉合集/充电后重试。"
                f"原始错误：{error}"
            )
        return error

    @staticmethod
    def _base_meta_dict(
        *,
        title: str,
        desc: str,
        tid: int,
        tags: List[str],
        copyright: int,
        no_reprint: int,
        dynamic: str,
        neutral_mark: Optional[str],
        delay_time: Optional[int] = None,
        season_id: Optional[int] = None,
        is_only_self: int = 0,
        space_hidden: Optional[int] = None,
        creation_statement_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        meta = {
            "title": title,
            "copyright": copyright,
            "tid": tid,
            "tag": ",".join(tags),
            "desc_format_id": 9999,
            "desc": desc,
            "recreate": -1,
            "dynamic": dynamic or "",
            "interactive": 0,
            "act_reserve_create": 0,
            "no_disturbance": 0,
            "porder": None,
            "adorder_type": 9,
            "no_reprint": 1 if int(no_reprint or 0) else 0,
            "subtitle": {"open": 0, "lan": ""},
            "neutral_mark": None if creation_statement_id is not None else (neutral_mark or None),
            "dolby": 0,
            "lossless_music": 0,
            "up_selection_reply": False,
            "up_close_reply": False,
            "up_close_danmu": False,
            "web_os": 1,
            "source": None,
            "watermark": {"state": 0},
            "is_only_self": 1 if int(is_only_self or 0) else 0,
        }
        if creation_statement_id is not None:
            meta["creation_statement"] = {"id": int(creation_statement_id)}
        if space_hidden is not None:
            meta["space_hidden"] = int(space_hidden)
        if delay_time:
            meta["dtime"] = int(delay_time)
        if season_id:
            meta["season_id"] = int(season_id)
            meta["no_disturbance"] = 0
        return {key: value for key, value in meta.items() if value is not None}

    def _fetch_charging_pay_info(self) -> Dict[str, Any]:
        cookies = {
            "SESSDATA": self.sessdata,
            "bili_jct": self.bili_jct,
            "buvid3": self.buvid3,
            "DedeUserID": self.dedeuserid,
        }
        cookies = {key: value for key, value in cookies.items() if value}
        response = requests.get(
            "https://member.bilibili.com/x/vupre/web/archive/pre",
            params={"lang": "cn"},
            cookies=cookies,
            headers={
                "user-agent": (
                    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
                ),
                "referer": "https://member.bilibili.com/platform/upload/video/frame",
            },
            timeout=30,
        )
        response.raise_for_status()
        body = response.json()
        if body.get("code") != 0:
            raise RuntimeError(f"Bilibili archive/pre failed: {body.get('message') or body.get('code')}")

        info = ((body.get("data") or {}).get("charging_pay_info") or {})
        if not self._truthy(info.get("upower_auth")):
            raise RuntimeError("当前账号未开放充电专属视频权限")
        return info

    def charging_pay_options(self) -> Dict[str, Any]:
        info = self._fetch_charging_pay_info()
        levels = [item for item in (info.get("upower_level_list") or info.get("levels") or []) if item]
        if not levels and isinstance(info.get("upower_level"), dict):
            levels = [info.get("upower_level")]
        if not levels and isinstance(info.get("default_upower_level"), dict):
            levels = [info.get("default_upower_level")]
        output = []
        for level in levels:
            if not isinstance(level, dict):
                continue
            publish_info = level.get("publish_info") or level.get("publishInfo") or {}
            level_id = (
                level.get("id")
                or level.get("level_id")
                or level.get("upower_level_id")
                or publish_info.get("id")
                or publish_info.get("level_id")
                or publish_info.get("upower_level_id")
            )
            if not level_id:
                continue
            label = (
                publish_info.get("level_title_str")
                or publish_info.get("level_title")
                or publish_info.get("title")
                or level.get("level_title_str")
                or level.get("level_title")
                or level.get("name")
                or level.get("title")
                or f"充电档位 {level_id}"
            )
            unit_price = (
                level.get("upower_unit_price")
                or level.get("unit_price")
                or level.get("price")
                or publish_info.get("upower_unit_price")
                or publish_info.get("unit_price")
                or publish_info.get("price")
                or 0
            )
            output.append({
                "id": str(level_id),
                "label": str(label),
                "upower_unit_price": int(unit_price or 0),
                "raw": {
                    "publish_info": publish_info,
                },
            })
        if not output:
            raise RuntimeError("当前账号没有可用的充电档位")
        return {
            "upower_auth": True,
            "levels": output,
            "default_level_id": str(
                info.get("upower_level_id")
                or info.get("default_upower_level_id")
                or output[0]["id"]
            ),
        }

    def validate_charging_pay_selection(self, charging_pay: Optional[Dict[str, Any]]) -> None:
        """Reject a retired durable selection before any media bytes are uploaded."""
        if not charging_pay or not self._truthy(
            charging_pay.get("enabled", charging_pay.get("charging_pay"))
        ):
            return
        selected_level_id = str(charging_pay.get("upower_level_id") or "").strip()
        if not selected_level_id:
            return

        options = self.charging_pay_options()
        active_level_ids = {
            str(level.get("id") or "").strip()
            for level in (options.get("levels") or [])
            if isinstance(level, dict) and level.get("id")
        }
        if selected_level_id not in active_level_ids:
            raise BilibiliStaleChargingTierError(
                "选择的 B站充电档位已失效，请重新选择后再投稿"
            )

    def creator_seasons(self) -> List[Dict[str, Any]]:
        """Return seasons selectable in Bilibili's creator upload form.

        The public space API only exposes seasons which already contain public
        archives.  Newly-created empty seasons are nevertheless valid upload
        targets, so the publishing UI must use the creator-center endpoint.
        """
        cookies = {
            "SESSDATA": self.sessdata,
            "bili_jct": self.bili_jct,
            "buvid3": self.buvid3,
            "DedeUserID": self.dedeuserid,
        }
        cookies = {key: value for key, value in cookies.items() if value}
        headers = {
            "user-agent": (
                "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
            ),
            "referer": "https://member.bilibili.com/platform/upload/video/frame",
        }
        page = 1
        page_size = 30
        seasons: List[Dict[str, Any]] = []
        while True:
            response = requests.get(
                "https://member.bilibili.com/x2/creative/web/seasons",
                params={
                    "pn": page,
                    "ps": page_size,
                    "order": "desc",
                    "sort": "mtime",
                    "filter": 1,
                },
                cookies=cookies,
                headers=headers,
                timeout=30,
            )
            response.raise_for_status()
            body = response.json()
            if int(body.get("code") or 0) != 0:
                raise RuntimeError(
                    "Bilibili creator seasons failed: "
                    f"{body.get('message') or body.get('code')}"
                )
            data = body.get("data") or {}
            batch = data.get("seasons") or []
            if not isinstance(batch, list):
                raise RuntimeError("Bilibili creator seasons returned an invalid list")
            seasons.extend(item for item in batch if isinstance(item, dict))

            total = int(data.get("total") or len(seasons))
            if not batch or len(seasons) >= total:
                break
            page += 1
        return seasons

    def _resolve_season_section_id(self, season_id: int) -> int:
        """Resolve the creator-center section required for season association.

        Bilibili's upload form stores both seasonId and sectionId. The upload
        endpoint accepts season_id in the archive metadata, but a normal
        collection is actually linked by a second section/episodes request.
        """
        normalized_season_id = self._normalize_season_id(season_id)
        for item in self.creator_seasons():
            season = item.get("season") if isinstance(item.get("season"), dict) else item
            item_season_id = season.get("id") or season.get("season_id")
            if str(item_season_id or "") != str(normalized_season_id):
                continue
            sections_payload = item.get("sections") or {}
            sections = (
                sections_payload.get("sections")
                if isinstance(sections_payload, dict)
                else sections_payload
            )
            valid_sections = [
                section
                for section in (sections or [])
                if isinstance(section, dict) and (section.get("id") or section.get("section_id"))
            ]
            if not valid_sections:
                raise RuntimeError(f"B站合集 {normalized_season_id} 没有可用分节，无法加入合集")
            # Match the creator-center form: it selects the last available
            # section returned by /x2/creative/web/seasons.
            section = valid_sections[-1]
            return int(section.get("id") or section.get("section_id"))
        raise RuntimeError(f"当前 B站账号找不到合集 {normalized_season_id}，无法加入合集")

    def _add_uploaded_video_to_season(
        self,
        *,
        season_id: int,
        section_id: int,
        title: str,
        aid: int,
        bvid: str,
        charging_pay: bool = False,
    ) -> Dict[str, Any]:
        """Run the creator-center's required post-upload season association."""
        cookies = {
            "SESSDATA": self.sessdata,
            "bili_jct": self.bili_jct,
            "buvid3": self.buvid3,
            "DedeUserID": self.dedeuserid,
        }
        cookies = {key: value for key, value in cookies.items() if value}
        headers = {
            "user-agent": (
                "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
            ),
            "referer": "https://member.bilibili.com/platform/upload/video/frame",
        }
        archive_response = requests.get(
            "https://member.bilibili.com/x/vupre/web/archive/view",
            params={"topic_grey": 1, "bvid": str(bvid)},
            cookies=cookies,
            headers=headers,
            timeout=30,
        )
        archive_response.raise_for_status()
        archive_body = archive_response.json()
        if int(archive_body.get("code") or 0) != 0:
            raise RuntimeError(
                "B站投稿已成功，但读取稿件 CID 失败："
                f"{archive_body.get('message') or archive_body.get('code')}"
            )
        archive_data = archive_body.get("data") or {}
        videos = archive_data.get("videos") or []
        cid = next(
            (
                video.get("cid")
                for video in videos
                if isinstance(video, dict) and video.get("cid")
            ),
            None,
        )
        if not cid:
            raise RuntimeError("B站投稿已成功，但稿件详情没有返回 CID，无法加入合集")

        payload = {
            "sectionId": int(section_id),
            "episodes": [{
                "title": str(title),
                "cid": int(cid),
                "aid": int(aid),
                "charging_pay": 1 if charging_pay else 0,
            }],
        }
        season_response = requests.post(
            "https://member.bilibili.com/x2/creative/web/season/section/episodes/add",
            params={"csrf": self.bili_jct},
            json=payload,
            cookies=cookies,
            headers=headers,
            timeout=30,
        )
        season_response.raise_for_status()
        season_body = season_response.json()
        if int(season_body.get("code") or 0) != 0:
            raise RuntimeError(
                f"B站投稿已成功，但加入合集 {season_id} 失败："
                f"{season_body.get('message') or season_body.get('code')}"
            )
        return {
            "season_id": int(season_id),
            "section_id": int(section_id),
            "cid": int(cid),
            "response": season_body.get("data"),
        }

    def _fetch_default_upower_level_id(self) -> str:
        options = self.charging_pay_options()
        level = (options.get("levels") or [{}])[0]
        level_id = level.get("id") if isinstance(level, dict) else None
        if not level_id:
            raise RuntimeError("当前账号没有可用的充电档位")

        logger.info(
            "Using Bilibili charging level: %s (%s)",
            level.get("label") or "default",
            level_id,
        )
        return str(level_id)

    def _charging_pay_fields(self, charging_pay: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
        if not charging_pay or not self._truthy(charging_pay.get("enabled", charging_pay.get("charging_pay"))):
            return None

        preview = charging_pay.get("preview") or {}
        qa = charging_pay.get("qa") or {}
        member_first = charging_pay.get("member_first") or {}
        limited_free = charging_pay.get("limited_free") or {}
        upower_mode = int(charging_pay.get("upower_mode") or 0)
        upower_level_id = charging_pay.get("upower_level_id") or self._fetch_default_upower_level_id()

        return {
            "charging_pay": 1,
            "upower_level_id": str(upower_level_id),
            "upower_mode": upower_mode,
            "upower_unit_price": int(charging_pay.get("upower_unit_price") or 0),
            "preview": {
                "need_preview": 1 if self._truthy(preview.get("need_preview", True)) else 0,
                "start_time": int(preview.get("start_time") or 0),
                "end_time": int(
                    preview.get("end_time")
                    or charging_pay.get("preview_end_time")
                    or DEFAULT_CHARGING_PREVIEW_END
                ),
            },
            "qa": {
                "qa_enabled": 1 if self._truthy(qa.get("qa_enabled") or qa.get("enabled")) else 0,
                "qa_id": qa.get("qa_id"),
            },
            "member_first": {
                "enabled": 1 if self._truthy(member_first.get("enabled")) else 0,
                "exp_time": int(member_first.get("exp_time") or 0),
            },
            "limited_free": {
                "enabled": True,
                "start_time": int(limited_free["start_time"]),
                "end_time": int(limited_free["end_time"]),
            } if self._truthy(limited_free.get("enabled")) else None,
        }

    @staticmethod
    def _normalize_delay_time(value: Any) -> Optional[int]:
        if value in (None, "", 0, "0", False):
            return None
        try:
            return int(float(value))
        except (TypeError, ValueError):
            raise ValueError("Bilibili delay_time must be a Unix timestamp in seconds")

    @classmethod
    def validate_scheduled_upload_margin(cls, value: Any) -> Optional[int]:
        delay_time = cls._normalize_delay_time(value)
        _require_scheduled_upload_margin(
            delay_time,
            minimum_lead_seconds=BILIBILI_SCHEDULE_ADMISSION_SECONDS,
        )
        return delay_time

    @staticmethod
    def _normalize_season_id(value: Any) -> Optional[int]:
        if value in (None, "", 0, "0", False):
            return None
        try:
            return int(value)
        except (TypeError, ValueError):
            raise ValueError("Bilibili season_id must be an integer")

    @staticmethod
    def _normalize_creation_statement_id(value: Any, neutral_mark: Optional[str]) -> Optional[int]:
        if value not in (None, ""):
            try:
                return int(value)
            except (TypeError, ValueError):
                raise ValueError("Bilibili creation_statement_id must be an integer")
        if isinstance(neutral_mark, str):
            return CREATION_STATEMENT_IDS.get(neutral_mark.strip())
        return None

    async def upload_single(
        self,
        video_path: str,
        title: str,
        desc: str = "",
        tid: int = 207,  # 207 = 知识 / 财经商业
        tags: List[str] = None,
        cover_path: Optional[str] = None,
        copyright: int = 1,
        no_reprint: int = 1, # Default allow reprint? No, usually 1 means NO reprint (forbidden). Let's check logic.
        dynamic: str = "",
        neutral_mark: Optional[str] = DEFAULT_NEUTRAL_MARK,
        charging_pay: Optional[Dict[str, Any]] = None,
        delay_time: Optional[int] = None,
        season_id: Optional[int] = None,
        is_only_self: int = 0,
        space_hidden: Optional[int] = None,
        creation_statement_id: Optional[int] = None,
    ):
        """
        Uploads a single video file to Bilibili.
        """
        if tags is None:
            tags = ["BiliFlow"]
            
        path_obj = Path(video_path)
        if not path_obj.exists():
            logger.error(f"Video file not found: {video_path}")
            raise FileNotFoundError(f"Video file not found: {video_path}")
            
        logger.info(f"Preparing Bilibili upload for: {title}")

        # Bilibili title limit is 80 characters
        if len(title) > 80:
            logger.warning(f"Title too long ({len(title)} chars), truncating for Bilibili.")
            title = title[:77] + "..."

        # Bilibili description limit is 2000 characters
        if desc and len(desc) > 2000:
            logger.warning(f"Description too long ({len(desc)} chars), truncating for Bilibili.")
            desc = desc[:1997] + "..."

        # Map copyright (1=Original, 2=Reprint) to VideoMeta 'original' (bool)
        is_original = (copyright == 1)
        neutral_mark = neutral_mark.strip() if isinstance(neutral_mark, str) else None
        creation_statement_id = self._normalize_creation_statement_id(
            creation_statement_id,
            neutral_mark,
        )
        charging_pay_fields = self._charging_pay_fields(charging_pay)
        delay_time = self.validate_scheduled_upload_margin(delay_time)
        season_id = self._normalize_season_id(season_id)
        season_section_id = self._resolve_season_section_id(season_id) if season_id else None
        is_only_self = 1 if int(is_only_self or 0) else 0
        space_hidden = int(space_hidden) if space_hidden not in (None, "") else None
        if charging_pay_fields and not is_original:
            raise ValueError("Bilibili charging pay videos must be original")

        # Fallback for cover: if not provided, extract from video
        # This avoids 'NoneType' or 'missing argument' errors in bilibili_api
        actual_cover = cover_path
        temp_cover_created = False
        if not actual_cover:
            try:
                logger.info("No custom cover provided, extracting frame from video...")
                actual_cover = await extract_cover(path_obj)
                temp_cover_created = True
            except Exception as e:
                logger.warning(f"Failed to extract cover: {e}. Trying to continue without cover (may fail).")

        if (
            charging_pay_fields
            or season_id
            or is_only_self
            or space_hidden is not None
            or creation_statement_id is not None
        ):
            meta = self._base_meta_dict(
                title=title,
                desc=desc,
                tid=tid,
                tags=tags,
                copyright=copyright,
                no_reprint=no_reprint,
                dynamic=dynamic,
                neutral_mark=neutral_mark,
                delay_time=delay_time,
                season_id=season_id,
                is_only_self=is_only_self,
                space_hidden=space_hidden,
                creation_statement_id=creation_statement_id,
            )
            if charging_pay_fields:
                meta.update(charging_pay_fields)
        else:
            # Construct Meta
            meta = VideoMeta(
                title=title,
                desc=desc,
                tid=tid,
                tags=tags,
                cover=actual_cover or "", # Ensure it's never None
                original=is_original,
                dynamic=dynamic,
                no_reprint=bool(int(no_reprint)) if no_reprint is not None else False,
                neutral_mark=neutral_mark or None,
                delay_time=delay_time
            )
        
        # Construct Page
        page = VideoUploaderPage(
            path=str(path_obj),
            title=title
        )
        
        # Initialize Uploader
        uploader = BoundedVideoUploader(
            pages=[page],
            meta=meta,
            credential=self.credential,
            cover=actual_cover or "",
            max_chunk_attempts=_positive_int_env(
                "BILIBILI_UPLOAD_MAX_CHUNK_ATTEMPTS",
                4,
            ),
        )
        
        # Add event listeners for logging
        @uploader.on("UPLOAD_MSG")
        async def on_upload_msg(data):
            logger.debug(f"Bilibili Upload MSG: {data}")
            
        logger.info(f"Starting Bilibili upload for {title}...")
        
        # Retry logic for network stability
        max_retries = 3
        upload_timeout_seconds = _positive_int_env(
            "BILIBILI_UPLOAD_TIMEOUT_SECONDS",
            600,
        )
        result = None
        for attempt in range(max_retries):
            try:
                # A retry can consume most of the upload budget. Re-admit every
                # media attempt so we never start another external upload that
                # cannot still leave Bilibili's five-minute submit margin.
                self.validate_scheduled_upload_margin(delay_time)
                try:
                    result = await asyncio.wait_for(
                        uploader.start(),
                        timeout=upload_timeout_seconds,
                    )
                except asyncio.TimeoutError as exc:
                    raise BilibiliUploadTimeoutError(
                        "B站视频上传超过总时限，已停止任务以释放上传队列："
                        f"{upload_timeout_seconds} 秒"
                    ) from exc
                break
            except Exception as e:
                error = self._friendly_upload_error(e)
                if self._is_non_retryable_upload_error(e):
                    logger.error(
                        "Bilibili upload failed for %s with non-retryable error: %s",
                        title,
                        error,
                    )
                    raise error
                if attempt < max_retries - 1:
                    wait_time = 5
                    logger.warning(f"Upload attempt {attempt + 1}/{max_retries} failed: {error}. Retrying in {wait_time}s...")
                    await asyncio.sleep(wait_time)
                else:
                    logger.error(f"Bilibili upload failed for {title} after {max_retries} attempts: {error}")
                    raise error

        # Collection association is a separate creator-center request. Keep it
        # outside the media-upload retry loop: retrying uploader.start() after
        # this point could create duplicate Bilibili submissions.
        if season_id:
            aid = (result or {}).get("aid")
            bvid = (result or {}).get("bvid")
            if not aid or not bvid:
                raise RuntimeError("B站投稿返回缺少 aid/bvid，无法继续加入合集")
            season_result = self._add_uploaded_video_to_season(
                season_id=season_id,
                section_id=season_section_id,
                title=title,
                aid=aid,
                bvid=bvid,
                charging_pay=bool(charging_pay_fields),
            )
            result = {
                **result,
                "season_id": season_id,
                "section_id": season_section_id,
                "season_result": season_result,
            }
        logger.info(f"Bilibili upload successful for {title}! Result: {result}")
        return result
