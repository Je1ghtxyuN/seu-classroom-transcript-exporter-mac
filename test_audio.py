"""Offline end-to-end speech smoke test on macOS, including a local replay URL."""

import http.server
import itertools
import subprocess
import tempfile
import threading
import wave
from functools import partial
from pathlib import Path

import av

from audio_local import RATE, load_engine, transcribe, write_pcm_audio


def mixed_audio(folder):
    phrases = [
        ("Tingting", "同学们好，今天我们学习数据库原理。"),
        ("Samantha", "A primary key uniquely identifies each row in a database table."),
        ("Tingting", "接下来，我们讨论关系数据库的查询方法。"),
        (
            "Tingting",
            "下面介绍数据库中的 primary key。这个 SQL 查询会用到 select 和 where 这两个关键字。",
        ),
    ]
    with wave.open(str(folder / "lecture.wav"), "wb") as out:
        out.setparams((1, 2, RATE, 0, "NONE", ""))
        for voice, sentence in phrases:
            subprocess.run(["say", "-v", voice, "-o", folder / "sample.aiff", sentence], check=True)
            with av.open(str(folder / "sample.aiff")) as src:
                write_pcm_audio(src, folder / "part.wav")
            with wave.open(str(folder / "part.wav"), "rb") as src:
                out.writeframes(src.readframes(src.getnframes()))
            out.writeframes(bytes(2 * RATE * 2))


def test_audio(engine="auto"):
    model = load_engine(Path(__file__).parent / ".model", engine)
    with tempfile.TemporaryDirectory() as d:
        mixed_audio(Path(d))
        handler = partial(http.server.SimpleHTTPRequestHandler, directory=d)
        with http.server.HTTPServer(("127.0.0.1", 0), handler) as server:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                result = transcribe(model, [f"http://127.0.0.1:{server.server_port}/lecture.wav"])
            finally:
                server.shutdown()
                thread.join()
    print(result)
    assert "数据库" in "".join(s["res"] for s in result)
    assert "primary key" in " ".join(s["res"] for s in result).lower()
    assert {s["language"] for s in result} >= {"zh", "en"}
    assert all(s["startMs"] < s["endMs"] for s in result)
    assert all(a["endMs"] <= b["startMs"] for a, b in itertools.pairwise(result))
    if model.source == "mlx-whisper":
        import mlx.core as mx

        assert any("数据库" in s["res"] and "primary key" in s["res"].lower() for s in result)
        assert "sql" in "".join(s["res"] for s in result).lower()
        assert mx.default_device() == mx.gpu
        print("Metal GPU", mx.device_info()["device_name"], "peak MB", mx.get_peak_memory() // 10**6)


if __name__ == "__main__":
    import sys

    test_audio(*sys.argv[1:])
