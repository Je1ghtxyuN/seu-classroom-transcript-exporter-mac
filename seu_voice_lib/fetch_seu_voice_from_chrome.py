from __future__ import annotations
import re
import urllib.parse
from dataclasses import dataclass
from datetime import datetime
from typing import Any
BASE_URL = "https://cvs.seu.edu.cn/jy-application-resourcemanage"
COURSE_PAGE_URL = "https://cvs.seu.edu.cn/jy-application-resourcemanage-ui/#/play-center"
TIME_KEYS = {
    "courBeginTime",
    "courEndTime",
    "courseStarttime",
    "courseEndtime",
    "startTime",
    "beginTime",
    "endTime",
    "liveStartTime",
    "liveEndTime",
}


class ApiError(RuntimeError):
    def __init__(self, message: str, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status


@dataclass(frozen=True)
class CourseConfig:
    source_url: str
    tecl_id: str
    tecl_code: str = ""
    subj_id: str = ""


def first(data: dict[str, Any], *keys: str) -> Any:
    for key in keys:
        value = data.get(key)
        if value not in (None, ""):
            return value
    return ""


def clean(value: Any) -> str:
    return re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", str(value or "")).strip()


def format_datetime_value(value: Any) -> Any:
    if isinstance(value, (int, float)):
        number = float(value)
    else:
        text = clean(value)
        if not re.fullmatch(r"\d{10,13}", text):
            return value
        number = float(text)
    if number > 10_000_000_000:
        number /= 1000
    try:
        return datetime.fromtimestamp(number).strftime("%Y-%m-%d %H:%M:%S")
    except (OverflowError, OSError, ValueError):
        return value


def normalize_time_fields(data: dict[str, Any]) -> dict[str, Any]:
    normalized = dict(data)
    for key in TIME_KEYS:
        if key in normalized:
            normalized[key] = format_datetime_value(normalized[key])
    return normalized


def records_from(payload: Any) -> list[dict[str, Any]]:
    if not isinstance(payload, dict):
        return []
    nested = payload.get("data")
    for key in ("records", "list", "rows"):
        for source in (nested, payload):
            if isinstance(source, dict) and isinstance(source.get(key), list):
                return [item for item in source[key] if isinstance(item, dict)]
    return []


def data_part(payload: Any) -> Any:
    if isinstance(payload, dict) and "data" in payload:
        return payload["data"]
    return payload


def course_id_of(course: dict[str, Any]) -> str:
    return clean(first(course, "courseId", "id", "courId", "courseVodId"))


def course_time(course: dict[str, Any]) -> str:
    return clean(first(course, "courBeginTime", "courseStarttime", "startTime", "beginTime"))


def week_key_of(course: dict[str, Any]) -> str:
    return clean(first(course, "weekNo", "week", "schoolWeek", "weekNumber")) or course_time(course)[:10]


def week_number_from_key(key: str, fallback: int) -> int:
    return int(key) if clean(key).isdigit() else fallback


def normalize_segments(segments: Any, course_id: str) -> list[dict[str, Any]]:
    if not isinstance(segments, list):
        return []
    normalized: list[dict[str, Any]] = []
    for segment in segments:
        if isinstance(segment, dict):
            text = clean(
                segment.get("res")
                or segment.get("zh")
                or segment.get("text")
                or segment.get("content")
                or segment.get("caption")
            )
            if text:
                item = dict(segment)
                item["courseId"] = item.get("courseId") or course_id
                item["res"] = text
                normalized.append(item)
        else:
            text = clean(segment)
            if text:
                normalized.append({"courseId": course_id, "res": text})
    return normalized


def fetch_courses(api: SeuApi, config: CourseConfig) -> list[dict[str, Any]]:
    payload = api.request(
        "/v1/subject_vod_list_new",
        params={
            "page.pageIndex": 1,
            "page.pageSize": 1000,
            "teclIds": config.tecl_id,
            "page.orders[0].asc": "false",
            "page.orders[0].field": "courBeginTime",
        },
    )
    courses = records_from(payload)
    courses.sort(key=lambda item: (course_time(item), clean(first(item, "letiNumber", "lessonNumber", "section"))))
    return [normalize_time_fields(course) for course in courses]


def preview_course(courses: list[dict[str, Any]], config: CourseConfig) -> dict[str, Any]:
    with_transcript = 0
    weeks: dict[str, int] = {}
    for course in courses:
        key = week_key_of(course)
        if key:
            weeks[key] = weeks.get(key, 0) + 1
        if course.get("courTransferFlag") or course.get("coureseTransferFlag"):
            with_transcript += 1
    subject = clean(first(courses[0], "subjName", "courName", "subjectName")) if courses else ""
    return {
        "subject": subject,
        "teclId": config.tecl_id,
        "teclCode": config.tecl_code,
        "subjId": config.subj_id,
        "courseCount": len(courses),
        "possiblyReadyCount": with_transcript,
        "weeks": [
            {"week": key, "count": weeks[key]}
            for key in sorted(weeks, key=lambda x: (0, int(x)) if x.isdigit() else (1, x))
        ],
        "firstTime": course_time(courses[0]) if courses else "",
        "lastTime": course_time(courses[-1]) if courses else "",
    }


def fetch_replay_urls(api: SeuApi, course_id: str) -> list[str]:
    """Resolve the signed media URLs returned by the authenticated replay API."""
    data = data_part(api.request("/v1/course_vod_urls_new", params={"courseId": course_id}))
    views = data.get("courseVodViewList") if isinstance(data, dict) else None
    if not isinstance(views, list):
        return []

    urls: dict[str, int] = {}
    audio_priority = {"5": 0, "3": 1, "1": 3}
    for view in views:
        if not isinstance(view, dict):
            continue
        url = clean(view.get("url"))
        if url.startswith("//"):
            url = "https:" + url
        try:
            parsed = urllib.parse.urlsplit(url)
        except ValueError:
            continue
        if parsed.scheme not in {"http", "https"} or not (parsed.hostname or "").endswith(".seu.edu.cn"):
            continue
        if parsed.username is not None or parsed.password is not None:
            continue
        rank = audio_priority.get(str(view.get("viewNum")), 2)
        urls[url] = min(urls.get(url, rank), rank)
    return sorted(urls, key=urls.__getitem__)


def fetch_caption_segments(api: SeuApi, course_id: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]], str]:
    try:
        caption_payload = api.request(f"/v1/course/ai/translate/{urllib.parse.quote(course_id)}")
        caption_data = data_part(caption_payload)
    except ApiError:
        caption_data = {}

    if isinstance(caption_data, list):
        raw_source = caption_data
        merged_source: list[Any] = []
        source = "caption-list"
    elif isinstance(caption_data, dict):
        raw_source = (
            caption_data.get("beforeAssemblyList")
            or caption_data.get("rawSegments")
            or caption_data.get("list")
            or caption_data.get("records")
            or caption_data.get("afterAssemblyList")
            or []
        )
        merged_source = caption_data.get("afterAssemblyList") or []
        source = "caption-translate"
    else:
        raw_source = []
        merged_source = []
        source = ""

    raw_segments = normalize_segments(raw_source, course_id)
    merged_segments = normalize_segments(merged_source, course_id)
    if raw_segments:
        return raw_segments, merged_segments, source

    try:
        subtitle_payload = api.request("/v1/course_vod_subtitle_with_keyword", params={"courseId": course_id})
        subtitle_data = data_part(subtitle_payload)
        if isinstance(subtitle_data, dict):
            raw_segments = normalize_segments(subtitle_data.get("courseTransferEsDtoList") or [], course_id)
        elif isinstance(subtitle_data, list):
            raw_segments = normalize_segments(subtitle_data, course_id)
        if raw_segments:
            return raw_segments, [], "subtitle-search"
    except ApiError:
        pass

    try:
        original_payload = api.request("/v1/course_vod_subtitle", params={"courseId": course_id})
        original_segments = normalize_segments(data_part(original_payload), course_id)
        if original_segments:
            return original_segments, [], "subtitle-original"
    except ApiError:
        pass

    try:
        aftertime_payload = api.request(f"/v1/aftertime/captions/{urllib.parse.quote(course_id)}", method="POST")
        aftertime_data = data_part(aftertime_payload)
        if isinstance(aftertime_data, dict):
            raw_segments = normalize_segments(
                aftertime_data.get("courseTransferEsDtoList")
                or aftertime_data.get("captionList")
                or aftertime_data.get("captions")
                or aftertime_data.get("list")
                or [],
                course_id,
            )
        elif isinstance(aftertime_data, list):
            raw_segments = normalize_segments(aftertime_data, course_id)
        if raw_segments:
            return raw_segments, [], "aftertime"
    except ApiError:
        pass

    return [], [], "none"


