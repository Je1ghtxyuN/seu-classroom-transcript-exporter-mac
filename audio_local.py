from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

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


RATE = 16000


def speech_windows(samples):
    """Use pauses for boundaries, keeping original waveform offsets for timestamps."""
    from faster_whisper.vad import get_speech_timestamps

    spans = get_speech_timestamps(
        samples,
        threshold=0.4,
        min_silence_duration_ms=450,
        min_speech_duration_ms=150,
        max_speech_duration_s=22,
        speech_pad_ms=180,
    )
    windows = []
    for span in spans:
        start, end = span["start"], span["end"]
        if windows:
            a, b = windows[-1]
            # Detect a new language after a pause or once a phrase is long enough.
            if end - a <= 22 * RATE and start - b < 0.8 * RATE and b - a < 12 * RATE:
                windows[-1] = (a, end)
                continue
        windows.append((start, end))
    return windows


class MlxWhisper:
    source = "mlx-whisper"
    name = "large-v3-turbo"

    def __init__(self, root, language=None, batch_size=4):
        import mlx.core as mx
        from mlx_whisper.load_models import load_model
        from mlx_whisper.tokenizer import get_tokenizer

        if not mx.metal.is_available():
            raise RuntimeError("Metal unavailable")
        mx.set_default_device(mx.gpu)
        self.model = load_model(str(root / self.name), dtype=mx.float16)
        self.tokenizer = get_tokenizer(True, num_languages=self.model.num_languages)
        self.language = language
        self.batch_size = batch_size
        print(f"MLX Whisper {self.name} · Metal GPU · FP16 · 每批 {batch_size} 段")

    def decode(self, clips):
        import mlx.core as mx
        from mlx_whisper.audio import N_SAMPLES, log_mel_spectrogram
        from mlx_whisper.decoding import DecodingOptions

        mels = mx.stack(
            [
                log_mel_spectrogram(clip, n_mels=self.model.dims.n_mels, padding=N_SAMPLES - len(clip))
                for clip in clips
            ]
        ).astype(mx.float16)
        # decode() detects language per batch item, reusing the same encoder pass.
        options = DecodingOptions(language=self.language, task="transcribe", fp16=True)
        decoded = self.model.decode(mels, options)
        for clip, result in zip(clips, decoded, strict=True):
            yield self.segments(result, len(clip) / RATE)

    def segments(self, result, duration):
        if result.no_speech_prob > 0.6 and result.avg_logprob < -1.0:
            return []
        tokenizer = self.tokenizer
        parts = []
        words = []
        start = 0.0
        # Whisper timestamp tokens are in 20 ms units. The last phrase may lack an end token.
        for token in [*result.tokens, None]:
            if token is not None and token < tokenizer.eot:
                words.append(token)
                continue
            if token is not None and token < tokenizer.timestamp_begin:
                continue
            end = (
                duration if token is None else min(duration, (token - tokenizer.timestamp_begin) * 0.02)
            )
            if words:
                parts.append((start, end, tokenizer.decode(words), result.language))
                words = []
            start = end
        return parts


class CpuWhisper:
    source = "faster-whisper"
    name = "small"
    batch_size = 1

    def __init__(self, root, language=None):
        from faster_whisper import WhisperModel

        self.model = WhisperModel(str(root), device="cpu", compute_type="int8", local_files_only=True)
        self.language = language
        print("faster-whisper small · CPU · int8")

    def decode(self, clips):
        for clip in clips:
            segments, info = self.model.transcribe(
                clip,
                task="transcribe",
                language=self.language,
                condition_on_previous_text=False,
            )
            yield [(part.start, part.end, part.text, info.language) for part in segments]


def load_engine(root, engine="auto", language=None, batch_size=4):
    gpu_dir = root / MlxWhisper.name
    if engine != "cpu":
        if all((gpu_dir / f).is_file() for f in ("config.json", "weights.safetensors")):
            try:
                return MlxWhisper(root, language, batch_size)
            except (ImportError, OSError, RuntimeError, ValueError, KeyError) as exc:
                print(f"MLX 初始化失败（{type(exc).__name__}）。")
        else:
            print("未安装 MLX large-v3-turbo 模型。")
        if engine == "mlx":
            raise RuntimeError("请在 Apple Silicon Mac 上联网运行「准备模型.command」。")
        print("尝试使用已有的 CPU 模型。运行「准备模型.command」可安装 GPU 版。")
    if not (root / "model.bin").is_file():
        raise RuntimeError("本机模型未就绪，请联网运行「准备模型.command」。")
    return CpuWhisper(root, language)


def recognize(model, samples):
    windows = speech_windows(samples)
    print(f"  音频 {len(samples) / RATE / 60:.1f} 分钟，检测到 {len(windows)} 个语音片段")
    result = []
    last = -1
    for i in range(0, len(windows), model.batch_size):
        batch = windows[i : i + model.batch_size]
        clips = [samples[a:b] for a, b in batch]
        for (a, b), phrases in zip(batch, model.decode(clips), strict=True):
            for start, end, text, language in phrases:
                text = simplified(text.strip())
                lo = max(round(a * 1000 / RATE + start * 1000), result[-1]["endMs"] if result else 0)
                hi = min(round(b * 1000 / RATE), round(a * 1000 / RATE + end * 1000))
                if text and hi > lo:
                    result.append({"res": text, "startMs": lo, "endMs": hi, "language": language})
        percent = int(100 * (i + len(batch)) / len(windows))
        if last < 0 or percent - last >= 5 or percent == 100:
            print(f"  本机识别 {percent}%")
            last = percent
    return result


class AudioError(Exception):
    pass


def transcribe(model, urls):
    import wave

    import av
    import numpy as np

    if not urls:
        raise AudioError("没有可用的校内回放地址")
    with TemporaryDirectory() as tmp:
        wav = Path(tmp) / "lesson.wav"
        for url in urls:
            try:
                extract_replay_audio(url, wav)
                break
            except (OSError, ValueError, RuntimeError, av.error.FFmpegError):
                wav.unlink(missing_ok=True)
        else:
            raise AudioError("未能提取完整音轨，请检查网络和回放权限")
        with wave.open(str(wav), "rb") as f:
            samples = (
                np.frombuffer(f.readframes(f.getnframes()), dtype="<i2").astype(np.float32) / 32768
            )
        return recognize(model, samples)
