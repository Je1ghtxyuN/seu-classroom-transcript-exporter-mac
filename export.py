import argparse
import json
import os
import re
import subprocess
import sys
from http.client import HTTPException
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from playwright.sync_api import Error, sync_playwright

from audio_local import AudioError, load_engine, transcribe
from seu_voice_lib import fetch_seu_voice_from_chrome as seu
from seu_voice_lib.captions import fetch_captions
from seu_voice_lib.make_voice_docs import generate_docs, session_title
from seu_voice_lib.quality import better, issue, minutes, summary, write_report
from seu_voice_lib.simplified_chinese import simplified

ROOT = Path(__file__).resolve().parent
HOME = "https://cvs.seu.edu.cn/jy-application-resourcemanage-ui/"
PROFILE = Path.home() / "Library/Application Support/SEU Transcript/Chrome"
MODEL = ROOT / ".model"


class Stop(Exception):
    pass


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


class Api:
    def __init__(self, token):
        self.opener = build_opener(ProxyHandler({}), NoRedirect())
        self.headers = {
            "jwt-token": token,
            "Referer": HOME,
            "Origin": "https://cvs.seu.edu.cn",
            "Accept": "application/json, text/plain, */*",
            "User-Agent": "Mozilla/5.0",
            "Content-Type": "application/json;charset=UTF-8",
        }

    def request(self, path, params=None, method="GET"):
        url = seu.BASE_URL + path + ("?" + urlencode(params) if params else "")
        try:
            with self.opener.open(Request(url, headers=self.headers, method=method), timeout=45) as r:
                data = json.loads(r.read().decode("utf-8-sig"))
            body = data.get("result", data) if isinstance(data, dict) else data
            code = next(
                (
                    obj["status"]
                    for obj in (data, body)
                    if isinstance(obj, dict) and "status" in obj and str(obj["status"]) != "200"
                ),
                200,
            )
            if str(code) == "200":
                return body
            status = int(code) if re.fullmatch(r"[0-9]{3,5}", str(code)) else None
            kind = f"业务状态 {status}" if status else "未识别业务状态"
        except HTTPError as e:
            status = e.code
            kind = f"HTTP {status}"
        except (URLError, OSError, HTTPException):
            status, kind = None, "网络请求失败"
        except ValueError:
            status, kind = None, "非 JSON 或编码异常"
        if status in (401, 10013, 302):
            raise Stop("登录已失效，请在专用窗口重新登录后再导出。")
        raise seu.ApiError("云课堂接口返回 " + kind, status, kind=kind)


def identify(url, headers, page):
    if not url.startswith(seu.BASE_URL + "/v1/") or not page.startswith("https://cvs.seu.edu.cn/"):
        return
    location = urlsplit(page)
    route, _, query = location.fragment.partition("?")
    if route.rstrip("/") != "/play-center" and not location.path.rstrip("/").endswith("/play-center"):
        return
    parts = urlsplit(url)
    values = parse_qs(query or location.query).get("teclId", [])
    if not values and parts.path.endswith("/subject_vod_list_new"):
        values = parse_qs(parts.query).get("teclIds", [])
    if len(values) == 1 and re.fullmatch(r"[\w.-]{1,128}", values[0]) and headers.get("jwt-token"):
        return values[0], headers["jwt-token"]


def save(folder, data):
    tmp = folder / ".pending"
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(folder / "seu_voice_raw.json")


def render(folder, data):
    generate_docs(data, folder)
    lines = ["# " + data["subject"]]
    for s in data["weeks"]:
        lines.extend(
            [
                "",
                f"## 第{s['weekNumber']}周 · {session_title(s)}",
                "",
                " · ".join(filter(None, [s["captionSource"], issue(s)])),
                "",
                s["transcriptText"].replace("\n", "  \n") or "尚无字幕",
            ]
        )
    (folder / "全部课堂字幕.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def apply_caption(session, segments, source, model_name=None):
    """Keep a recoverable copy of the first replaced text, including any original timestamps."""
    old = session.get("rawSegments", [])
    if old and not better(segments, old, minutes(session)):
        return False
    if not segments:
        return False
    if old:
        session.setdefault(
            "originalCaption",
            {
                key: session[key]
                for key in ("rawSegments", "transcriptText", "captionSource", "asrModel")
                if key in session
            },
        )
    session.update(
        rawSegments=segments,
        captionSource=source,
        transcriptText=simplified("\n".join(item["res"] for item in segments)),
    )
    if model_name:
        session["asrModel"] = model_name
    else:
        session.pop("asrModel", None)
        session.pop("localStatus", None)
    return True


def query_session(api, course, cid, days, old):
    if not seu.first(course, "weekNo", "week", "schoolWeek", "weekNumber") or not seu.course_time(
        course
    ):
        try:
            detail = seu.data_part(api.request("/v1/course_vod_videoinfos", params={"courseId": cid}))
            if isinstance(detail, dict):
                course = {**course, **seu.normalize_time_fields(detail)}
        except seu.ApiError:
            pass
    week = seu.week_key_of(course)
    number = seu.week_number_from_key(week, days.setdefault(week, len(days) + 1))
    session = dict(old)
    session.update(
        {
            k: course[k]
            for k in seu.TIME_KEYS | {"letiNumber", "lessonNumber", "section"}
            if k in course and course[k] is not None
        }
    )
    session.update(courseId=cid, weekNumber=number)
    raw, source, checks = fetch_captions(api, cid, minutes(session))
    session["captionChecks"] = checks
    segments = [
        {
            k: v
            for k, v in seg.items()
            if k == "res"
            or (
                k
                in {
                    "startMs",
                    "endMs",
                    "startTime",
                    "endTime",
                    "beginTime",
                    "offset",
                    "start",
                    "end",
                    "duration",
                    "begin",
                    "time",
                    "timeStart",
                    "timeEnd",
                }
                and isinstance(v, (str, float, int))
                and re.fullmatch(r"[0-9:., +T-]+", str(v))
            )
        }
        for seg in raw
    ]
    if not apply_caption(session, segments, source) and not session.get("rawSegments"):
        session.update(rawSegments=[], transcriptText="", captionSource="未取得字幕")
    return session


def fill_missing(api, sessions, data, folder, engine, language, batch_size):
    todo = [s for s in sessions if issue(s)]
    if not todo:
        return
    print(f"准备补转写 {len(todo)} 节，语言模式 {language or '分段自动检测'}。")
    try:
        model = load_engine(MODEL, engine, language, batch_size)
    except RuntimeError as exc:
        raise Stop(f"平台字幕已保存。{exc}") from exc
    for i, s in enumerate(todo, 1):
        print(f"补转写 {i}/{len(todo)} 第{s['weekNumber']}周 {session_title(s)} · {issue(s)}")
        try:
            parts = transcribe(model, seu.fetch_replay_urls(api, s["courseId"]))
            if not parts:
                status = "未检测到可识别语音，保留原结果"
            elif apply_caption(s, parts, model.source, model.name):
                languages = ", ".join(sorted({p["language"] for p in parts}))
                status = f"{model.source} {model.name} · {len(parts)} 条 · {languages}"
            else:
                status = "新结果未改善，保留原字幕"
        except Stop:
            raise
        except seu.ApiError as e:
            status = "回放接口 " + e.kind
        except AudioError as e:
            status = str(e)
        except Exception as e:  # noqa: BLE001 — isolate per-lesson decoder and media errors
            status = f"转写失败（{type(e).__name__}），保留原结果"
        print("  " + status)
        s["localStatus"] = status
        save(folder, data)
        write_report(folder, data)
        render(folder, data)


def export(api, key, courses, local, base, *, engine="auto", language=None, batch_size=4):
    name = seu.preview_course(courses, seu.CourseConfig("", key))["subject"] or "云课堂"
    folder = base / (re.sub(r"[/\\:\x00-\x1f]", "_", name)[:48].strip(". ") + "_" + key)
    folder.mkdir(parents=True, exist_ok=True)
    file = folder / "seu_voice_raw.json"
    data = (
        json.loads(file.read_text()) if file.exists() else {"subject": name, "teclId": key, "weeks": []}
    )
    if data["teclId"] != key:
        raise Stop("目录中已有其他班级的数据，请检查输出目录。")
    sessions = {s["courseId"]: s for s in data["weeks"]}
    current = {}
    days = {}
    for n, course in enumerate(courses, 1):
        cid = seu.course_id_of(course)
        if not cid:
            print("未识别课次编号，跳过", n)
            continue
        if cid in current:
            continue
        s = query_session(api, course, cid, days, sessions.get(cid, {}))
        s["subjName"] = name
        sessions[cid] = current[cid] = s
        print(
            f"{n}/{len(courses)} 第{s['weekNumber']}周  {len(s['rawSegments'])} 条  "
            f"{s['captionSource']} {issue(s)}"
        )
        if issue(s):
            print("  " + "；".join(f"{r['endpoint']} {r['result']}" for r in s["captionChecks"]))
        data["weeks"] = sorted(sessions.values(), key=seu.course_time)
        save(folder, data)
        write_report(folder, data)
    if not current:
        raise Stop("未识别课次，请检查课程列表格式。")
    render(folder, data)
    print(summary(data))
    if local:
        fill_missing(api, current.values(), data, folder, engine, language, batch_size)
        print(summary(data))
    print("诊断报告", folder / "字幕诊断.md")
    return folder


def diagnose(base):
    files = sorted(base.glob("*/seu_voice_raw.json"))
    if not files:
        raise Stop("还没有可检查的导出记录。")
    for file in files:
        data = json.loads(file.read_text(encoding="utf-8"))
        print(data["subject"], summary(data))
        print(write_report(file.parent, data))


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description="东大云课堂 · macOS 字幕导出")
    parser.add_argument("--local", action="store_true", help="本地补转写缺失或疑似不全的课次")
    parser.add_argument("--diagnose", action="store_true", help="离线检查已有导出并更新诊断报告")
    parser.add_argument("--engine", choices=["auto", "mlx", "cpu"], default="auto")
    parser.add_argument("--language", choices=["auto", "zh", "en"], default="auto")
    parser.add_argument("--batch-size", type=int, default=4)
    args = parser.parse_args()
    if args.batch_size < 1:
        parser.error("--batch-size 需要正整数")
    if args.diagnose:
        diagnose(ROOT / "导出结果")
        return
    with sync_playwright() as p:
        ctx = p.chromium.launch_persistent_context(
            PROFILE, channel="chrome", headless=False, args=["--no-proxy-server"], no_viewport=True
        )
        try:
            found = []

            def observe(req):
                if req.url.startswith(seu.BASE_URL + "/v1/"):
                    try:
                        hit = identify(req.url, req.headers, req.frame.url)
                        if hit:
                            found.append(hit)
                    except Error:
                        pass

            ctx.on("request", observe)
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            print("请在新 Chrome 窗口登录，打开目标课的点播播放页。若已打开，请刷新。")
            print("若首页无法访问，可在这个窗口手动打开平时使用的云课堂入口。")
            try:
                page.goto(HOME, wait_until="commit", timeout=18000)
            except Error:
                print("直连失败，请确认校园网或 VPN，并关闭冲突的代理后刷新。")
            count = 0
            while not found:
                count += 1
                if count == 150:
                    print(
                        "尚未识别课程。请在专用窗口点开某一节回放，确认网址含 play-center，并刷新页面。按 Ctrl+C 可退出。"
                    )
                if not ctx.pages:
                    raise Stop("已关闭窗口。")
                ctx.pages[-1].wait_for_timeout(400)
            key, token = found[-1]
            api = Api(token)
            config = seu.CourseConfig("", key)
            courses = seu.fetch_courses(api, config)
            if not courses:
                raise Stop("没有查到回放，请检查登录和课程。")
            ctx.remove_listener("request", observe)
            print("识别到", seu.preview_course(courses, config)["subject"], len(courses), "课次")
            folder = export(
                api,
                key,
                courses,
                args.local,
                ROOT / "导出结果",
                engine=args.engine,
                batch_size=args.batch_size,
                language=None if args.language == "auto" else args.language,
            )
            print(folder)
            subprocess.run(["/usr/bin/open", str(folder)], check=False)
        finally:
            ctx.close()


if __name__ == "__main__":
    try:
        main()
    except (Stop, seu.ApiError) as e:
        sys.exit(str(e))
    except KeyboardInterrupt:
        sys.exit("已停止，已写入的课次保留。")
    except Exception as e:  # noqa: BLE001 — never print signed URLs or credentials
        sys.exit(f"运行失败 {type(e).__name__}。请确认专用 Chrome 已关闭、网络正常、目录可写。")
