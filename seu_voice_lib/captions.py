"""Probe caption endpoints without persisting responses, URLs or server messages."""

from urllib.parse import quote

from .fetch_seu_voice_from_chrome import ApiError, data_part, normalize_segments
from .quality import better, warning

LISTS = (
    "beforeAssemblyList",
    "rawSegments",
    "courseTransferEsDtoList",
    "list",
    "records",
    "captionList",
    "captions",
    "afterAssemblyList",
)


def inspect_payload(body, cid, duration):
    if body is None or body == [] or body == {} or body == "":
        return [], "空响应"
    if isinstance(body, list):
        lists = [body]
    elif isinstance(body, dict):
        lists = [body[k] for k in LISTS if k in body]
    else:
        lists = []
    if not lists:
        return [], "未识别响应结构"
    best, rejected = [], 0
    for rows in lists:
        if rows is None or rows == []:
            continue
        if not isinstance(rows, list):
            rejected += 1
            continue
        segments = normalize_segments(rows, cid)
        rejected += len(rows) - len(segments)
        if better(segments, best, duration):
            best = segments
        if best and not warning(best, duration):
            break
    if not best:
        return [], "有数据但未解析出文本" if rejected else "空列表"
    note = f"{len(best)} 条"
    if rejected:
        note += f"（另有 {rejected} 项无法解析）"
    if warning(best, duration):
        note += "，疑似不全"
    return best, note


def fetch_captions(api, cid, duration):
    encoded = quote(cid, safe="")
    params = {"courseId": cid}
    checks = []
    best, source = [], "未取得字幕"
    for name, path, query, method in (
        ("caption-translate", f"/v1/course/ai/translate/{encoded}", None, "GET"),
        ("subtitle-search", "/v1/course_vod_subtitle_with_keyword", params, "GET"),
        ("subtitle-original", "/v1/course_vod_subtitle", params, "GET"),
        ("aftertime", f"/v1/aftertime/captions/{encoded}", None, "POST"),
    ):
        try:
            body = data_part(api.request(path, params=query, method=method))
        except ApiError as exc:
            # ApiError.kind and status are locally defined, never include exception text.
            checks.append({"endpoint": name, "result": exc.kind})
            continue
        segments, note = inspect_payload(body, cid, duration)
        checks.append({"endpoint": name, "result": note})
        if better(segments, best, duration):
            best = segments
            source = "caption-list" if name == "caption-translate" and isinstance(body, list) else name
        if best and not warning(best, duration):
            break
    return best, source, checks
