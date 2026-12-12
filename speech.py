import hashlib
import shutil
import subprocess
from functools import lru_cache
from pathlib import Path

import requests


CACHE = Path(__file__).resolve().parent / ".cache" / "sensevoice"
SAMPLE_RATE = 16000
BASE = (
    "https://huggingface.co/csukuangfj/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17/"
    "resolve/2365baeacb507f821a0c8120fcee3d484dba7a07/"
)
FILES = {
    "tokens.txt": (BASE + "tokens.txt", "f449eb28dc567533d7fa59be34e2abca8784f771850c78a47fb731a31429a1dc"),
    "model.int8.onnx": (BASE + "model.int8.onnx", "c71f0ce00bec95b07744e116345e33d8cbbe08cef896382cf907bf4b51a2cd51"),
    "silero_vad.onnx": (
        "https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/silero_vad.onnx",
        "9e2449e1087496d8d4caba907f23e0bd3f78d91fa552479bb9c23ac09cbb1fd6",
    ),
}


def prepare():
    CACHE.mkdir(parents=True, exist_ok=True)
    for name, (url, expected) in FILES.items():
        path = CACHE / name
        digest = hashlib.sha256()
        if path.exists():
            with path.open("rb") as local:
                for chunk in iter(lambda: local.read(1024 * 1024), b""):
                    digest.update(chunk)
            if digest.hexdigest() == expected:
                continue
            raise ValueError(f"模型校验失败，请移走损坏文件后重试：{path}")
        print(f"下载本地识别模型：{name}", flush=True)
        temp = path.with_name(name + ".part")
        with requests.get(url, stream=True, timeout=(15, 90)) as response:
            response.raise_for_status()
            with temp.open("wb") as output:
                for chunk in response.iter_content(256 * 1024):
                    output.write(chunk)
                    digest.update(chunk)
        if digest.hexdigest() != expected:
            raise ValueError(f"{name} 下载校验失败")
        temp.replace(path)


@lru_cache(maxsize=1)
def models(threads):
    import sherpa_onnx

    prepare()
    recognizer = sherpa_onnx.OfflineRecognizer.from_sense_voice(
        model=str(CACHE / "model.int8.onnx"), tokens=str(CACHE / "tokens.txt"),
        language="zh", use_itn=True, num_threads=threads,
    )
    config = sherpa_onnx.VadModelConfig()
    config.silero_vad.model = str(CACHE / "silero_vad.onnx")
    config.silero_vad.min_silence_duration = 0.32
    config.silero_vad.max_speech_duration = 12.0
    config.sample_rate = SAMPLE_RATE
    return recognizer, config


def transcribe(audio, threads=4):
    import numpy as np
    import sherpa_onnx

    if not shutil.which("ffmpeg"):
        raise RuntimeError("音频识别需要先安装 ffmpeg，并加入 PATH。")
    recognizer, config = models(threads)
    detector = sherpa_onnx.VoiceActivityDetector(config, buffer_size_in_seconds=180)
    window = config.silero_vad.window_size
    command = [
        "ffmpeg", "-nostdin", "-v", "error", "-xerror", "-i", str(audio),
        "-map", "0:a:0", "-ac", "1", "-ar", str(SAMPLE_RATE), "-f", "f32le", "pipe:1",
    ]
    segments = []
    with subprocess.Popen(command, stdout=subprocess.PIPE) as process:
        try:
            while True:
                chunk = process.stdout.read(window * 4)
                if chunk:
                    detector.accept_waveform(np.frombuffer(chunk, dtype=np.float32))
                else:
                    detector.flush()
                while not detector.empty():
                    speech = detector.front
                    stream = recognizer.create_stream()
                    stream.accept_waveform(SAMPLE_RATE, speech.samples)
                    recognizer.decode_stream(stream)
                    text = stream.result.text.strip()
                    if text:
                        segments.append({
                            "start": round(speech.start / SAMPLE_RATE, 3),
                            "end": round((speech.start + len(speech.samples)) / SAMPLE_RATE, 3),
                            "text": text,
                        })
                    detector.pop()
                if not chunk:
                    break
        except BaseException:
            process.kill()
            raise
    if process.returncode:
        raise RuntimeError(f"FFmpeg 解码失败：{audio.name}")
    if not segments:
        raise ValueError(f"未识别到有效语音：{audio.name}，请人工检查。")
    return segments
