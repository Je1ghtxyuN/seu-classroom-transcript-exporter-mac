import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from tempfile import TemporaryDirectory

from playwright.sync_api import sync_playwright

from export import HOME, export, identify, seu


class Mock:
    empty = False

    def request(self, path, params=None, method="GET"):
        if path.endswith("subject_vod_list_new"):
            return {
                "data": {
                    "records": [
                        {"courseId": str(i), "weekNo": i, "subjName": "数据库", "url": "SECRET"}
                        for i in range(1, 6)
                    ]
                }
            }
        if self.empty:
            return {}
        seg = [{"text": "資料庫", "startMs": 130, "endMs": 760, "secret": "SECRET"}]
        if path.endswith("translate/1"):
            return {"data": {"beforeAssemblyList": seg}}
        if path.endswith("with_keyword") and params["courseId"] == "2":
            return {"data": seg}
        if path.endswith("vod_subtitle") and params["courseId"] == "3":
            return {"data": seg}
        if path.endswith("captions/4") and method == "POST":
            return {"data": {"captions": seg}}
        return {}


def test_browser_export():
    with TemporaryDirectory() as tmp:
        base = Path(tmp)
        api = Mock()
        courses = seu.fetch_courses(api, seu.CourseConfig("", "abc"))
        folder = export(api, "abc", courses, False, base)
        api.empty = True
        export(api, "abc", courses, False, base)
        assert len(list(folder.glob("*.docx"))) == 4
        for doc in folder.glob("*.docx"):
            ET.fromstring(zipfile.ZipFile(doc).read("word/document.xml"))
        raw = (folder / "seu_voice_raw.json").read_text()
        assert "SECRET" not in raw and "130" in raw
        assert (folder / "全部课堂字幕.md").read_text().count("资料库") == 4
        with sync_playwright() as p:
            ctx = p.chromium.launch_persistent_context(
                base / "test",
                channel="chrome",
                headless=True,
                args=["--no-proxy-server", "--host-resolver-rules=MAP * ~NOTFOUND"],
            )
            ctx.route(
                "**/*", lambda r: r.fulfill(status=200, content_type="text/html", body="<html></html>")
            )
            hits = []
            ctx.on("request", lambda r: hits.append(identify(r.url, r.headers, r.frame.url)))
            page = ctx.new_page()
            page.goto(HOME + "#/play-center?mock")
            page.evaluate(
                "url=>fetch(url,{headers:{'jwt-token':'mock'}}).then(r=>r.text())",
                seu.BASE_URL + "/v1/subject_vod_list_new?teclIds=abc",
            )
            assert ("abc", "mock") in hits
            ctx.close()
    print("PASS")


if __name__ == "__main__":
    test_browser_export()
