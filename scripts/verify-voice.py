"""Offline macOS smoke test. Only synthetic speech, no account or microphone access."""

import subprocess
import tempfile
import time
from pathlib import Path
import numpy as np
import soundfile as sf
from qwen_asr_server.audio import resample
from qwen_asr_server.engine import Models
from qwen_asr_server.family import DEFAULT
from qwen_asr_server.voiceprints import enroll, VoiceLock, phrase


def say(voice, text):
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "synthetic.aiff"
        subprocess.run(["say", "-v", voice, "-o", str(path), text], check=True)
        x, rate = sf.read(path, dtype="float32")
        return resample(x, rate)


if __name__ == "__main__":
    models = Models()
    reference = "春天来了，院子里的花开了。每天早上我都会去附近的公园走走，路上能看到许多小鸟。周末大家一起去爬山，带上水和水果。"
    people = []
    for name in ["Tingting", "Meijia"]:
        audio = say(name, reference * 2)
        v = enroll(models.embedder, (audio * 32767).astype("<i2").tobytes())
        people.append(
            dict(nick=name, vector=np.frombuffer(v, "<f4"), listen=True, control=True)
        )
    policy = VoiceLock({**DEFAULT, "locked": True}, people)

    def check(x):
        vector = models.embedder.embed(x)
        return [round(float(vector @ u["vector"]), 3) for u in people], policy.verify(
            x, vector, models.embedder
        )

    a = say("Tingting", "今晚我们一起去吃饺子吧。")
    b = say("Meijia", "明天上午我要去图书馆看书。")
    for i, x in enumerate([a, b, say("Sinji", "今天我去了动物园看大熊猫。")]):
        print("single", i, check(x))
    for key in ("open", "restore"):
        x = say("Tingting", DEFAULT[key])
        text = models.asr.transcribe(x)
        print(key, check(x), phrase(text), phrase(text) == phrase(DEFAULT[key]))
    n = min(len(a), len(b))
    start = time.monotonic()
    for x in models.separator.separate((a[:n] + b[:n]) / 2):
        print("separated", check(x), models.asr.transcribe(x))
    print("dual seconds", round(time.monotonic() - start, 2))
    c = say("Tingting", "我打算周末去山上看看日出。")
    d = say("Meijia", "麻烦帮我拿一下那个蓝色的杯子。")
    length = min(len(c), len(d))
    pair = (c[:length] + d[:length]) / 2
    for x in models.separator.separate(pair):
        print("second pair", check(x), models.asr.transcribe(x))
    from qwen_asr_server.config import settings
    from qwen_asr_server.pipeline import Pipeline

    pipeline = Pipeline(models, "synthetic", settings())
    pipeline.policy = policy
    silence = np.zeros(24000, dtype=np.float32)
    stream = np.concatenate(
        [
            a,
            silence,
            b,
            silence,
            say("Sinji", "今天我去了动物园看大熊猫。"),
            silence,
            say("Tingting", DEFAULT["open"]),
            silence,
            say("Tingting", DEFAULT["restore"]),
            silence,
            (a[:n] + b[:n]) / 2,
            silence,
            pair,
            silence,
        ]
    )
    start = time.monotonic()
    for i in range(0, len(stream), 1600):
        for event in pipeline.feed(stream[i : i + 1600]):
            print(
                round(i / 16000, 1),
                event["type"],
                event.get("nickname"),
                event.get("locked"),
                len(event.get("text", "")),
            )
    print(
        "stream",
        round(len(stream) / 16000, 1),
        "processing",
        round(time.monotonic() - start, 2),
    )
    for event in pipeline.finish():
        print("tail", event["type"], event.get("nickname"))
    pipeline.close()
