from typing import Any
from pathlib import Path
from tempfile import TemporaryDirectory
from seu_voice_lib.simplified_chinese import simplified

def extract_replay_audio(url: str, destination: Path) -> None:
    import av

    options = {
        "headers": "Referer: https://cvs.seu.edu.cn/\r\n",
        "user_agent": "Mozilla/5.0",
        "tls_verify": "1",
        "protocol_whitelist": "http,https,tcp,tls,crypto",
        "reconnect": "1",
        "reconnect_on_network_error": "1",
        "reconnect_delay_max": "2",
    }
    with av.open(url, timeout=(15, 30), options=options) as source:
        write_pcm_audio(source, destination)


def write_pcm_audio(source: Any, destination: Path) -> None:
    import av

    if not source.streams.audio:
        raise ValueError("音视频文件没有音轨。")
    track = source.streams.audio[0]
    expected = float(track.duration * track.time_base) if track.duration and track.time_base else 0
    sample_count = 0
    with av.open(str(destination), mode="w", format="wav") as output:
        audio = output.add_stream("pcm_s16le", rate=16000)
        audio.layout = "mono"
        resampler = av.AudioResampler(format="s16", layout="mono", rate=16000)
        for frame in source.decode(audio=0):
            frame.pts = None
            for converted in resampler.resample(frame):
                sample_count += converted.samples
                output.mux(audio.encode(converted))
        for converted in resampler.resample(None):
            sample_count += converted.samples
            output.mux(audio.encode(converted))
        output.mux(audio.encode())
    if not sample_count or expected - sample_count / 16000 > max(5, expected * 0.02):
        raise ValueError("音轨为空或音频不完整。")



def transcribe(model, urls):
    with TemporaryDirectory() as tmp:
        wav = Path(tmp) / 'lesson.wav'
        for url in urls:
            try:
                extract_replay_audio(url, wav)
                break
            except Exception:
                wav.unlink(missing_ok=True)
        else:
            return []
        import wave
        import numpy as np
        with wave.open(str(wav), 'rb') as f:
            samples = np.frombuffer(f.readframes(f.getnframes()), dtype="<i2").astype(np.float32) / 32768
        parts, info = model.transcribe(samples, language="zh", vad_filter=True,
                                       condition_on_previous_text=False)
        result = []
        last = -1
        for part in parts:
            if part.text.strip():
                result.append(dict(res=simplified(part.text.strip()),
                                   startMs=round(part.start*1000), endMs=round(part.end*1000)))
            percent = int(part.end*10/max(1, info.duration))
            if percent > last:
                print(f'  本机识别 {percent*10}%')
                last = percent
        return result
