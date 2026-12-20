"""Local quality checks. A warning is a reason to investigate, not proof of lost audio."""

from datetime import datetime
from pathlib import Path

from .fetch_seu_voice_from_chrome import course_time, first
from .make_voice_docs import session_title


def minutes(session):
    try:
        start = datetime.fromisoformat(course_time(session))
        end = datetime.fromisoformat(str(first(session, "courEndTime", "courseEndtime", "endTime")))
        duration = (end - start).total_seconds() / 60
        return duration if duration > 0 else None
    except (TypeError, ValueError):
        return None


def chars(segments):
    return sum(len("".join(s["res"].split())) for s in segments)


def warning(segments, duration):
    n = chars(segments)
    if not n:
        return "缺字幕"
    if duration is None or duration < 10:
        return ""
    if n < 40 * duration:
        return f"疑似不全（{duration:g} 分钟仅 {n} 个非空白字符）"
    # Do not guess whether vendor-specific fields are seconds or milliseconds.
    ends = [s.get("endMs") for s in segments]
    if all(isinstance(x, (int, float)) and x >= 0 for x in ends):
        last = max(ends) / 60000
        if 0 < last < duration * 0.5:
            return f"疑似不全（末条结束于 {last:.1f} / {duration:g} 分钟）"
    return ""


def issue(s):
    return warning(s["rawSegments"], minutes(s))


def better(candidate, previous, duration):
    """Never replace a good transcript with a sparse one, or a sparse one with less text."""
    if not candidate:
        return False
    if not previous:
        return True
    before = warning(previous, duration)
    after = warning(candidate, duration)
    if bool(before) != bool(after):
        return not after
    return chars(candidate) > chars(previous)


def summary(data):
    sessions = data["weeks"]
    missing = sum(not s["rawSegments"] for s in sessions)
    sparse = sum(bool(s["rawSegments"] and issue(s)) for s in sessions)
    return f"共 {len(sessions)} 课次，缺字幕 {missing}，疑似不全 {sparse}，其余 {len(sessions) - missing - sparse}"


def write_report(folder: Path, data):
    lines = [
        "# 字幕诊断",
        "",
        summary(data),
        "",
        "疑似不全仅为提示。讨论、考试、长时间静音也可能造成字幕偏少。",
        "接口列只列本轮实际尝试的查询。空响应不能证明服务器从未生成过字幕。",
        "",
        "| 周次 | 课次 | 检查 | 当前来源 | 字符数 | 平台查询 | 本地识别 |",
        "| --- | --- | --- | --- | ---: | --- | --- |",
    ]
    for s in data["weeks"]:
        log = s.get("captionChecks", [])
        endpoints = (
            "；".join(f"{entry['endpoint']} {entry['result']}" for entry in log)
            or "旧记录，未保存响应状态"
        )
        source = s["captionSource"] if s["rawSegments"] else "无"
        label = issue(s) or ("未发现明显异常" if (minutes(s) or 0) >= 10 else "未做时长检查")
        lines.append(
            f"| {s['weekNumber']} | {session_title(s)} | {label} | {source} | "
            f"{chars(s['rawSegments'])} | {endpoints} | {s.get('localStatus', '—')} |"
        )
    report = folder / "字幕诊断.md"
    tmp = report.with_suffix(".md.tmp")
    tmp.write_text("\n".join(lines) + "\n", encoding="utf-8")
    tmp.replace(report)
    return report
