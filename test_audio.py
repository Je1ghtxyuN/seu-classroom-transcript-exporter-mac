import http.server, threading, subprocess, tempfile
from pathlib import Path
from faster_whisper import WhisperModel
from audio_local import transcribe

with tempfile.TemporaryDirectory() as d:
    subprocess.run(["say","-v","Tingting","-o",d+"/sample.aiff","同学们好，今天我们学习数据库原理，关系数据库使用表格来组织数据。"],check=True)
    h=http.server.HTTPServer(('127.0.0.1',0),lambda *a:http.server.SimpleHTTPRequestHandler(*a,directory=d))
    threading.Thread(target=h.serve_forever,daemon=True).start()
    model=WhisperModel(".model",device="cpu",compute_type="int8",local_files_only=True)
    result=transcribe(model,[f'http://127.0.0.1:{h.server_port}/sample.aiff'])
    print(result)
    assert result and result[-1]["endMs"]>0
