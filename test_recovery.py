"""Regression tests for lossless recovery and private diagnostics. No real network."""

import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from urllib.error import HTTPError

import export
from seu_voice_lib.captions import fetch_captions
from seu_voice_lib.quality import issue, summary, warning

LESSON = {
    "courseId": "1",
    "weekNo": 8,
    "subjName": "测试",
    "courBeginTime": "2025-01-01 10:00:00",
    "courEndTime": "2025-01-01 10:45:00",
}
SHORT = [{"res": "字" * 541}]
FULL = [{"res": "English 课堂。" * 300, "startMs": 1000, "endMs": 2450000, "language": "zh"}]


class Checks(unittest.TestCase):
    def test_short_and_missing(self):
        self.assertEqual(warning([], 45), "缺字幕")
        self.assertTrue(warning(SHORT, 45))
        self.assertTrue(warning([dict(FULL[0], endMs=350000)], 45))
        self.assertFalse(warning(FULL, 45))
        self.assertFalse(warning(SHORT, 5))
        self.assertFalse(warning(SHORT, None))
        self.assertFalse(warning([{"res": "英" * 3000}], 45))

    def test_fall_through_to_richer_endpoint(self):
        api = Mock()
        api.request.side_effect = [
            {"data": {"beforeAssemblyList": SHORT}},
            {"data": {"courseTransferEsDtoList": FULL}},
        ]
        parts, source, checks = fetch_captions(api, "1", 45)
        self.assertEqual(source, "subtitle-search")
        self.assertEqual(parts[0]["res"], FULL[0]["res"])
        self.assertIn("疑似", checks[0]["result"])
        self.assertEqual(len(checks), 2)

    def test_unknown_payload_and_failures_are_distinct_and_sanitized(self):
        api = export.Api("secret")
        api.opener = Mock()
        api.opener.open.side_effect = [
            io.BytesIO(b'{"data":{"fields":"secret"}}'),
            HTTPError("https://example.invalid/secret", 403, "secret", {}, None),
            io.BytesIO(b'{"data":{"records":[{"raw":"secret"}]}}'),
            io.BytesIO(b'{"data":[]}'),
        ]
        parts, _source, checks = fetch_captions(api, "1", 45)
        self.assertEqual(parts, [])
        self.assertEqual(
            [c["result"] for c in checks],
            ["未识别响应结构", "HTTP 403", "有数据但未解析出文本", "空响应"],
        )
        self.assertNotIn("secret", json.dumps(checks))
        api.opener.open.side_effect = [io.BytesIO(b'{"result":{"status":10013}}')]
        with self.assertRaises(export.Stop):
            fetch_captions(api, "1", 45)

    def test_recover_partial_and_preserve_on_rerun(self):
        def response(path, params=None, method="GET"):
            if path.endswith("/translate/1"):
                return {"data": SHORT}
            if path.endswith("/translate/2"):
                return {"data": FULL}
            if path.endswith("course_vod_urls_new"):
                return {"data": {"courseVodViewList": [{"url": "https://cvs.seu.edu.cn/secret"}]}}
            return {"data": []}

        api = Mock()
        api.request.side_effect = response
        courses = [LESSON, dict(LESSON, courseId="2"), dict(LESSON, courseId="3")]
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch("export.load_engine") as load,
            patch("export.transcribe") as transcribe,
        ):
            load.return_value.source = "mlx-whisper"
            load.return_value.name = "large-v3-turbo"
            transcribe.side_effect = [FULL, RuntimeError("secret")]
            root = Path(tmp)
            folder = export.export(api, "abc", courses, True, root)
            file = folder / "seu_voice_raw.json"
            initial = json.loads(file.read_text())
            first, second, third = initial["weeks"]
            self.assertEqual(transcribe.call_count, 2)
            self.assertEqual(first["originalCaption"]["rawSegments"], SHORT)
            self.assertEqual(first["captionSource"], "mlx-whisper")
            self.assertEqual(second["captionSource"], "caption-list")
            self.assertEqual(third["rawSegments"], [])
            self.assertIn("转写失败", third["localStatus"])
            self.assertFalse(issue(first))
            self.assertNotIn("secret", file.read_text())
            self.assertNotIn("secret", (folder / "字幕诊断.md").read_text())
            self.assertIn("缺字幕 1", summary(initial))
            export.export(api, "abc", courses, False, root)
            saved = json.loads(file.read_text())["weeks"][0]
            self.assertEqual(saved["rawSegments"], FULL)
            self.assertEqual(saved["originalCaption"], first["originalCaption"])

    def test_keep_original_on_shorter_recovery(self):
        session = dict(LESSON, rawSegments=SHORT)
        self.assertFalse(export.apply_caption(session, [{"res": "short"}], "mlx-whisper"))
        self.assertEqual(session["rawSegments"], SHORT)


if __name__ == "__main__":
    unittest.main()
