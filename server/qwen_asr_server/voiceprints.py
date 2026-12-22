"""Registered reference vectors are immutable during a capture."""

import re
import unicodedata
import numpy as np
from .speakers import unit

RATE = 16000
MODEL = "ecapa-voxceleb-0f99f2d0-192"


def phrase(value):
    text = unicodedata.normalize("NFKC", value).casefold()
    return re.sub(r"[\s，,。.!！、]+", "", text)


def enroll(embedder, raw):
    if not raw or len(raw) % 2 or len(raw) > RATE * 2 * 90:
        raise ValueError("请提供不超过 90 秒的单人语音。")
    x = np.frombuffer(raw, "<i2").astype(np.float32) / 32768
    if np.mean(abs(x) > 0.998) > 0.035:
        raise ValueError("声音失真，请远离麦克风。")
    import webrtcvad

    vad = webrtcvad.Vad(2)
    frames = x[: len(x) // 320 * 320].reshape(-1, 320)
    speech = [
        f
        for f in frames
        if vad.is_speech((f * 32767).astype("<i2").tobytes(), RATE)
        and np.mean(f * f) > 0.000009
    ]
    if len(speech) < 400:
        raise ValueError("有效讲话不足 8 秒，请在安静环境自然朗读约 30 秒。")
    voiced = np.concatenate(speech[:1500])
    vectors = np.array(
        [
            unit(embedder.embed(part))
            for part in np.array_split(voiced, len(voiced) // (2 * RATE))
        ]
    )
    center = unit(vectors.mean(axis=0))
    # Include natural pauses in a second reference to match live windows.
    reference = x[: 30 * RATE]
    natural = [
        unit(embedder.embed(chunk))
        for chunk in np.array_split(reference, max(1, len(reference) // (3 * RATE)))
        if np.mean(chunk * chunk) > 0.000009
    ]
    if natural:
        center = unit(center + unit(np.mean(natural, axis=0)))
    if center.shape != (192,) or np.min(vectors @ center) < 0.55:
        raise ValueError("各段声纹不一致，请单独讲话并重新登记。")
    return center.astype("<f4").tobytes()


def active_span(samples):
    """Remove edge silence from verification only, leaving the ASR timeline intact."""
    n = len(samples) // 320
    frames = samples[: n * 320].reshape(n, 320)
    if not n:
        return samples
    rms = np.sqrt(np.mean(frames**2, axis=1))
    indices = np.flatnonzero(rms > max(0.001, rms.max() * 0.035))
    if not len(indices):
        return samples[:0]
    return samples[max(0, indices[0] - 2) * 320 : (indices[-1] + 3) * 320]


class VoiceLock:
    def __init__(self, settings, users, threshold=0.65, margin=0.10):
        self.enabled = self.locked = settings["locked"]
        self.commands = (phrase(settings["open"]), phrase(settings["restore"]))
        self.users = users
        self.threshold, self.margin = threshold, margin
        self.labels = {}
        if self.enabled and not any(u["listen"] for u in users):
            raise ValueError("没有有效的转写声纹，请管理员检查名单。")

    def match(self, vector):
        if vector is None or not self.users:
            return None
        scores = sorted(
            ((float(unit(vector) @ u["vector"]), i) for i, u in enumerate(self.users)),
            reverse=True,
        )
        score, index = scores[0]
        if score < self.threshold or (
            len(scores) > 1 and score - scores[1][0] < self.margin
        ):
            return None
        return index

    def verify(self, wave, vector, embedder):
        index = self.match(vector)
        if index is None:
            return None
        # Check local windows too, including the tail of each revisable preview.
        width = int(2.8 * RATE)
        if len(wave) > width:
            for end in [*range(width, len(wave), RATE), len(wave)]:
                if self.match(embedder.embed(wave[end - width : end])) != index:
                    return None
        return index

    def evaluate(self, waves, vectors, embedder):
        matches = [self.verify(w, v, embedder) for w, v in zip(waves, vectors)]
        if len(matches) == 2 and matches[0] == matches[1]:
            return [None, None]
        return matches

    def switch(self, text):
        command = phrase(text)
        if command not in self.commands:
            return False
        self.locked = command == self.commands[1]
        return True
