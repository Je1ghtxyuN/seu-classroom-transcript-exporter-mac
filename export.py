import json, os, re, sys, subprocess
from pathlib import Path
from urllib.parse import urlsplit, parse_qs, urlencode
from urllib.request import Request, build_opener, ProxyHandler, HTTPRedirectHandler
from urllib.error import HTTPError, URLError
from playwright.sync_api import sync_playwright, Error
from seu_voice_lib import fetch_seu_voice_from_chrome as seu
from seu_voice_lib.make_voice_docs import generate_docs, session_title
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
        self.headers = {"jwt-token":token, "Referer":HOME, "Origin":"https://cvs.seu.edu.cn",
                        "Accept":"application/json, text/plain, */*", "User-Agent":"Mozilla/5.0",
                        "Content-Type":"application/json;charset=UTF-8"}
        self.errors = []

    def request(self, path, params=None, method="GET"):
        url = seu.BASE_URL + path + ("?" + urlencode(params) if params else "")
        try:
            with self.opener.open(Request(url, headers=self.headers, method=method), timeout=45) as r:
                data = json.loads(r.read().decode("utf-8-sig"))
            body = data.get("result", data) if isinstance(data, dict) else data
            status = str(body.get("status",200)) if isinstance(body,dict) else "200"
            if status == "200":
                return body
        except HTTPError as e:
            status = str(e.code)
        except (URLError, OSError, ValueError):
            status = "网络或响应异常"
        if status in ("401","10013","302"):
            raise Stop("登录已失效，请在专用窗口重新登录后再导出。")
        self.errors.append(status)
        raise seu.ApiError("云课堂接口返回 " + status)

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
    if len(values)==1 and re.fullmatch(r"[\w.-]{1,128}",values[0]) and headers.get("jwt-token"):
        return values[0], headers["jwt-token"]

def save(folder, data):
    tmp = folder / ".pending"
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(folder / "seu_voice_raw.json")

def render(folder, data):
    generate_docs(data, folder)
    lines = ["# " + data["subject"]]
    for s in data["weeks"]:
        lines.extend(["", f'## 第{s["weekNumber"]}周 · {session_title(s)}', "",
                      s["captionSource"], "", s["transcriptText"].replace("\n","  \n") or "尚无字幕"])
    (folder/"全部课堂字幕.md").write_text("\n".join(lines)+"\n", encoding="utf-8")

def export(api, key, courses, local, base):
    name = seu.preview_course(courses, seu.CourseConfig("",key))["subject"] or "云课堂"
    folder = base / (re.sub(r'[/\\:\x00-\x1f]', '_', name)[:48].strip(". ") + "_" + key)
    folder.mkdir(parents=True, exist_ok=True)
    file = folder/"seu_voice_raw.json"
    data = json.loads(file.read_text()) if file.exists() else dict(subject=name,teclId=key,weeks=[])
    if data["teclId"] != key:
        raise Stop("目录中已有其他班级的数据，请检查输出目录。")
    sessions = {s["courseId"]:s for s in data["weeks"]}
    days = {}
    for n, course in enumerate(courses,1):
        cid = seu.course_id_of(course)
        if not cid:
            print("未识别课次编号，跳过",n)
            continue
        if not seu.first(course, "weekNo","week","schoolWeek","weekNumber") or not seu.course_time(course):
            try:
                detail = seu.data_part(api.request("/v1/course_vod_videoinfos",params={"courseId":cid}))
                if isinstance(detail,dict):
                    course = {**course,**seu.normalize_time_fields(detail)}
            except seu.ApiError:
                pass
        week = seu.week_key_of(course)
        number = seu.week_number_from_key(week, days.setdefault(week,len(days)+1))
        old = sessions.get(cid,{})
        api.errors.clear()
        raw, _, source = seu.fetch_caption_segments(api,cid)
        if not raw and old.get("rawSegments"):
            print(f"{n}/{len(courses)} 复用已存字幕")
            continue
        if not raw:
            source = "接口异常 " + ",".join(api.errors) if api.errors else "平台暂无字幕"
        keep = {k:course[k] for k in seu.TIME_KEYS | {"letiNumber","lessonNumber","section"} if k in course}
        segments = [{k:v for k,v in seg.items() if k=="res" or
                     (re.search("time|start|end|offset|begin|duration",k,re.I) and isinstance(v,(str,float,int)))}
                    for seg in raw]
        sessions[cid] = dict(keep, courseId=cid, subjName=name, weekNumber=number,
                             rawSegments=segments,captionSource=source,
                             transcriptText=simplified("\n".join(x["res"] for x in segments)))
        print(f"{n}/{len(courses)} 第{number}周  {len(raw)} 条  {source}")
        data["weeks"] = sorted(sessions.values(),key=seu.course_time)
        save(folder,data)
    if not sessions:
        raise Stop("未识别课次，请检查课程列表格式。")
    render(folder,data)
    missing = [s for s in sessions.values() if not s["rawSegments"]]
    if local and missing:
        if not (MODEL/"model.bin").exists():
            raise Stop("平台字幕已保存。本地模型未就绪，请联网运行「准备模型.command」。")
        from faster_whisper import WhisperModel
        from audio_local import transcribe
        model = WhisperModel(str(MODEL),device="cpu",compute_type="int8",local_files_only=True)
        for i,s in enumerate(missing,1):
            print(f'补转写 {i}/{len(missing)} {session_title(s)}')
            try:
                parts = transcribe(model,seu.fetch_replay_urls(api,s["courseId"]))
            except Stop:
                raise
            except Exception as e:
                print("转写失败",type(e).__name__)
                continue
            if parts:
                s.update(rawSegments=parts,captionSource="faster-whisper",
                         transcriptText="\n".join(x["res"] for x in parts))
                save(folder,data)
                render(folder,data)
            else:
                print("未取得可用音轨或未识别到语音")
    print("共",len(sessions),"课次，仍缺字幕",sum(not s["rawSegments"] for s in sessions.values()))
    return folder

def main():
    os.umask(0o077)
    with sync_playwright() as p:
        ctx = p.chromium.launch_persistent_context(PROFILE, channel="chrome",headless=False,
                    args=["--no-proxy-server"],no_viewport=True)
        try:
            found = []
            def observe(req):
                if req.url.startswith(seu.BASE_URL+"/v1/"):
                    try:
                        hit = identify(req.url,req.headers,req.frame.url)
                        if hit:
                            found.append(hit)
                    except Error:
                        pass
            ctx.on("request",observe)
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            print("请在新 Chrome 窗口登录，打开目标课的点播播放页。若已打开，请刷新。")
            print("若首页无法访问，可在这个窗口手动打开平时使用的云课堂入口。")
            try:
                page.goto(HOME,wait_until="commit",timeout=18000)
            except Error:
                print("直连失败，请确认校园网或 VPN，并关闭冲突的代理后刷新。")
            count = 0
            while not found:
                count += 1
                if count == 150:
                    print("尚未识别课程。请在专用窗口点开某一节回放，确认网址含 play-center，并刷新页面。按 Ctrl+C 可退出。")
                if not ctx.pages:
                    raise Stop("已关闭窗口。")
                ctx.pages[-1].wait_for_timeout(400)
            key,token = found[-1]
            api = Api(token)
            config = seu.CourseConfig("",key)
            courses = seu.fetch_courses(api,config)
            if not courses:
                raise Stop("没有查到回放，请检查登录和课程。")
            print("识别到",seu.preview_course(courses,config)["subject"],len(courses),"课次")
            folder = export(api,key,courses,"--local" in sys.argv,ROOT/"导出结果")
            print(folder)
            subprocess.run(["/usr/bin/open",str(folder)],check=False)
        finally:
            ctx.close()

if __name__=="__main__":
    try:
        main()
    except (Stop,seu.ApiError) as e:
        sys.exit(str(e))
    except KeyboardInterrupt:
        sys.exit("已停止，已写入的课次保留。")
    except Exception as e:
        sys.exit(f"运行失败 {type(e).__name__}。请确认专用 Chrome 已关闭、网络正常、目录可写。")
