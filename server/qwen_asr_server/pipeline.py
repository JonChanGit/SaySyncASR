from __future__ import annotations
from collections import OrderedDict
from dataclasses import dataclass
import itertools
import numpy as np
from .protocol import notice
from .speakers import SpeakerRegistry, unit

RATE = 16000
FRAME = 320  # 20 ms, accepted by WebRTC VAD


def align_sources(reference: np.ndarray, current: np.ndarray, prefix=True) -> np.ndarray:
    """Match source permutations by shared waveform, independent of output channel."""
    n = min(reference.shape[1], current.shape[1])
    if n < 160:
        return current
    a = reference[:, :n] if prefix else reference[:, -n:]
    b = current[:, :n]
    a = a - a.mean(axis=1, keepdims=True)
    b = b - b.mean(axis=1, keepdims=True)
    scores = a @ b.T / (np.linalg.norm(a, axis=1)[:, None] * np.linalg.norm(b, axis=1)[None, :] + 1e-10)
    order = max(itertools.permutations(range(2)), key=lambda q: sum(scores[i, q[i]] for i in range(2)))
    return current[list(order)]

@dataclass
class PendingIdentity:
    ids: list[str]
    embeddings: list[np.ndarray]
    revisions: list[int]
    start: float
    end: float
    group: str | None

class Pipeline:
    """Session-local bounded audio, revisable text and sample-based time ownership."""
    def __init__(self, models, session_id: str, config: dict, vad=None):
        if models is None:
            raise RuntimeError("Models unavailable")
        if vad is None:
            import webrtcvad
            vad = webrtcvad.Vad(2)
        self.models, self.session_id, self.config, self.vad = models, session_id, config, vad
        self.registry = SpeakerRegistry(config["speaker_similarity_threshold"], config["speaker_similarity_margin"])
        self.slot_labels = {}
        self.unresolved = OrderedDict()
        self.input_buffer = np.empty(0, dtype=np.float32)
        self.received = self.analysed = 0
        self.sequence = 0
        self.active = None
        self.parts = []
        self.start = self.last_voice = 0
        self.preview_at = 0
        self.candidate = None
        self.candidate_start = 0
        self.pre_roll = np.empty(0, dtype=np.float32)
        self.preview_sources = None
        self.context_audio = np.empty(0, dtype=np.float32)
        self.context_sources = None
        self.context_signature = None
        self.context_end = -1
        self.revisions = {}
        self.events = []
        self.closed = False
        self.policy = None
        self.models.diarizer.reset()

    def _new(self, signature, start, data):
        self.sequence += 1
        self.active, self.start = signature, start
        self.parts = [data] if len(data) else []
        self.preview_at = start
        self.preview_sources = None
        self.candidate = None
        if len(signature) > 2:
            self.events.append(notice("warning", "too_many_speakers"))

    def _audio(self):
        return np.concatenate(self.parts) if self.parts else np.empty(0, dtype=np.float32)

    def _revision(self, segment_id):
        self.revisions[segment_id] = self.revisions.get(segment_id, 0) + 1
        return self.revisions[segment_id]

    def _identity(self, slot, embedding):
        if embedding is None:
            return self.slot_labels.get(slot)
        known = self.registry.assign([embedding])[0]
        if known is not None:
            if slot:
                self.slot_labels[slot] = known
            old = self.registry.prototypes[known]
            if float(old @ unit(embedding)) > .75:
                self.registry.register(known, old * .85 + unit(embedding) * .15)
            return known
        if slot and slot not in self.slot_labels:
            free = next((i for i in range(1, 5) if i not in self.registry.prototypes), None)
            if free is not None:
                self.registry.register(free, embedding)
                self.slot_labels[slot] = free
                return free
        return None

    def _resolve(self):
        for key, pending in list(self.unresolved.items()):
            assigned = self.registry.assign(pending.embeddings)
            if any(i is None for i in assigned):
                continue
            for sid, speaker in zip(pending.ids, assigned):
                self.events.append({"type": "speaker_update", "session_id": self.session_id,
                    "segment_id": sid, "revision": self._revision(sid), "speaker_id": speaker,
                    "speaker_status": "confirmed"})
                self.revisions.pop(sid, None)
            del self.unresolved[key]

    def _separate(self, audio, signature, final):
        contiguous = self.context_signature == signature and self.context_end == self.start
        prefix = self.context_audio if contiguous else np.empty(0, dtype=np.float32)
        combined = np.concatenate([prefix, audio])
        padded = np.pad(combined, (0, max(0, 1600-len(combined))))
        sources = self.models.separator.separate(padded)[:, :len(combined)]
        if len(prefix) and self.context_sources is not None:
            sources = align_sources(self.context_sources, sources, prefix=False)
        current = sources[:, len(prefix):]
        if self.preview_sources is not None:
            current = align_sources(self.preview_sources, current)
        self.preview_sources = current.copy()
        if final:
            n = min(len(audio), RATE // 2)
            self.context_audio = audio[-n:].copy()
            self.context_sources = current[:, -n:].copy()
            self.context_signature = signature
            self.context_end = self.start + len(audio)
        return current

    def _render(self, audio, final):
        signature = self.active
        if signature is None or not len(audio):
            return
        if len(signature) > 2:
            return
        overlap = len(signature) == 2
        waveforms = list(self._separate(audio, signature, final)) if overlap else [audio]
        if self.policy and self.policy.users:
            self._family_render(audio, waveforms, final)
            return
        embeddings = [self.models.embedder.embed(w) if len(w) >= RATE else None for w in waveforms]
        if overlap:
            # Global matching tolerates a Sortformer slot change; never trust channel numbers.
            speakers = self.registry.assign(embeddings) if all(e is not None for e in embeddings) else [None, None]
        else:
            clean = embeddings[0] if len(audio) >= int(1.5*RATE) else None
            speakers = [self._identity(signature[0], clean)]
            self._resolve()
        ids = [f"{self.sequence}:{i}" for i in range(len(waveforms))]
        group = f"overlap:{self.sequence}" if overlap else None
        for sid, wave, speaker in zip(ids, waveforms, speakers):
            text = self.models.asr.transcribe(np.pad(wave, (0, max(0, 4000-len(wave)))))
            self.events.append({"type": "final" if final else "partial", "session_id": self.session_id,
                "segment_id": sid, "revision": self._revision(sid), "start": self.start/RATE,
                "end": (self.start+len(audio))/RATE, "text": text.strip(), "speaker_id": speaker,
                "speaker_status": "confirmed" if speaker is not None else "provisional",
                "overlap_group_id": group})
        if final:
            if any(s is None for s in speakers) and all(e is not None for e in embeddings):
                self.unresolved[self.sequence] = PendingIdentity(ids, embeddings,
                    [self.revisions[i] for i in ids], self.start/RATE, (self.start+len(audio))/RATE, group)
                while len(self.unresolved) > 128:
                    _, old = self.unresolved.popitem(last=False)
                    for sid in old.ids:
                        self.revisions.pop(sid, None)
            else:
                for sid in ids:
                    self.revisions.pop(sid, None)

    def _family_render(self, audio, waves, final):
        from .voiceprints import phrase
        policy = self.policy
        overlap = len(waves) == 2
        from .voiceprints import active_span
        samples = [active_span(w) for w in waves]
        embeddings = [self.models.embedder.embed(w) if len(w)>=RATE else None for w in samples]
        matches = policy.evaluate(samples, embeddings, self.models.embedder)
        if overlap:
            # Do not infer a person's identity from the separator output index.
            anonymous = self.registry.assign(embeddings) if all(e is not None for e in embeddings) else [None,None]
        else:
            anonymous = [self._identity(self.active[0], embeddings[0])]
        for i, (wave, index) in enumerate(zip(waves, matches)):
            user = policy.users[index] if index is not None else None
            permitted = not policy.locked or (user and user["listen"])
            controller = bool(policy.enabled and user and user["control"] and not overlap)
            sid = f"{self.sequence}:{i}"
            text = ""
            if permitted or (controller and final):
                text = self.models.asr.transcribe(np.pad(wave, (0, max(0, 4000-len(wave))))).strip()
                # Never dispatch a partial command. Hold ambiguous prefixes until final.
                if policy.enabled and not overlap and not final and any(
                        cmd.startswith(phrase(text)) or phrase(text).startswith(cmd)
                        for cmd in policy.commands):
                    continue
                if controller and final and policy.switch(text):
                    text = ""
                    self.events.append(dict(type="mode",locked=policy.locked,session_id=self.session_id))
                if not permitted:
                    text = ""
            # Empty final retracts an earlier incomplete preview.
            if text or (final and sid in self.revisions):
                key = ("member",index) if user else ("anonymous",anonymous[i])
                if key not in policy.labels and len(policy.labels)<4 and (user or anonymous[i] is not None):
                    policy.labels[key] = len(policy.labels)+1
                event = dict(type="final" if final else "partial",session_id=self.session_id,
                    segment_id=sid,revision=self._revision(sid),start=self.start/RATE,
                    end=(self.start+len(audio))/RATE,text=text,speaker_id=policy.labels.get(key),
                    speaker_status="confirmed" if user else "provisional",
                    overlap_group_id=f"overlap:{self.sequence}" if overlap else None)
                if user and text:
                    event["nickname"]=user["nick"]
                self.events.append(event)
            if final:
                self.revisions.pop(sid,None)

    def _finish(self, trim=True):
        if self.active is None:
            return
        audio = self._audio()
        if trim:
            audio = audio[:max(0, min(len(audio), self.last_voice-self.start+1600))]
        if self.last_voice > self.start:
            self._render(audio, True)
        self.active, self.parts, self.preview_sources = None, [], None
        self.candidate = None

    def _consume(self, frame, absolute, signature):
        voice = bool(signature)
        if self.active is None:
            if voice:
                self._new(signature, absolute-len(self.pre_roll), np.concatenate([self.pre_roll, frame]))
                self.last_voice = absolute+len(frame)
        else:
            self.parts.append(frame)
            if voice:
                self.last_voice = absolute+len(frame)
                if self.active == (0,) and len(signature) == 1 and signature != (0,):
                    # Resolve an unknown onset without chopping off its first syllables.
                    self.active = signature
                    self.candidate = None
                elif signature != self.active:
                    if self.candidate != signature:
                        self.candidate, self.candidate_start = signature, absolute
                    elif absolute+len(frame)-self.candidate_start >= int(.24*RATE):
                        audio = self._audio()
                        cut = max(0, self.candidate_start-self.start)
                        new_start, new_signature = self.candidate_start, signature
                        self._render(audio[:cut], True)
                        self._new(new_signature, new_start, audio[cut:])
                else:
                    self.candidate = None
            else:
                self.candidate = None
                pause = self.config["silence_seconds"]
                if (self.policy and self.policy.locked and len(self.active)==1 and self.active!=(0,)
                        and self.last_voice-self.start < RATE):
                    pause = max(pause,1.6)
                if absolute+len(frame)-self.last_voice >= int(pause*RATE):
                    self._finish()
            if self.active is not None:
                end = absolute+len(frame)
                limit = self.config["separation_window_seconds"] if len(self.active)==2 else self.config["max_segment_seconds"]
                if end-self.start >= int(limit*RATE):
                    signature = self.active
                    self._finish(trim=False)
                    self._new(signature, end, np.empty(0,dtype=np.float32))
        self.pre_roll = np.concatenate([self.pre_roll, frame])[-4800:]

    def _analyse(self, audio):
        # Upstream frames include padding. Map every frame back to actual sample ownership.
        padded = np.pad(audio, (0, max(0, 3200-len(audio))))
        result = self.models.diarizer.feed(padded)
        probs = np.asarray(result.speaker_probs)
        if probs.ndim == 3 and probs.shape[0] == 1:
            probs = probs[0]
        if probs.ndim != 2 or probs.shape[1] != 4 or not len(probs):
            raise RuntimeError("Unexpected diarization probability shape")
        for offset in range(0, len(audio), FRAME):
            frame = audio[offset:offset+FRAME]
            vad_frame = np.pad(frame, (0, FRAME-len(frame)))
            payload = (np.clip(vad_frame, -1, 1)*32767).astype("<i2").tobytes()
            speech = self.vad.is_speech(payload, RATE)
            row = probs[min(len(probs)-1, int((offset+len(frame)/2)/len(audio)*len(probs)))]
            signature = tuple(int(i)+1 for i in np.flatnonzero(row>=.5)) if speech else ()
            if speech and not signature:
                # A low-confidence frame is not evidence of a different speaker.
                signature = self.active if self.active is not None else (0,)
            self._consume(frame, self.analysed+offset, signature)
        self.analysed += len(audio)
        if self.active is not None and self.analysed-self.preview_at >= int(self.config["preview_seconds"]*RATE):
            audio = self._audio()
            if len(audio) >= RATE and (not self.policy or not self.policy.users or (not self.candidate and self.last_voice-self.start >= RATE)):
                self._render(audio, False)
                self.preview_at = self.analysed

    def feed(self, audio):
        if self.closed:
            raise RuntimeError("Session closed")
        audio = np.asarray(audio,dtype=np.float32)
        if audio.ndim != 1 or not np.isfinite(audio).all():
            raise ValueError("Invalid audio")
        self.received += len(audio)
        self.input_buffer = np.concatenate([self.input_buffer,audio])
        while len(self.input_buffer) >= RATE:
            block, self.input_buffer = self.input_buffer[:RATE], self.input_buffer[RATE:]
            self._analyse(block)
        result, self.events = self.events, []
        return result

    def finish(self):
        if len(self.input_buffer):
            audio, self.input_buffer = self.input_buffer, np.empty(0,dtype=np.float32)
            self._analyse(audio)
        self._finish()
        result, self.events = self.events, []
        return result

    def close(self):
        self.closed = True
        self.input_buffer = self.pre_roll = self.context_audio = np.empty(0,dtype=np.float32)
        self.parts.clear()
        self.events.clear()
        self.policy = None
        self.registry.clear()
        self.slot_labels.clear()
        self.unresolved.clear()
        self.revisions.clear()
        self.preview_sources = self.context_sources = None
        self.models.diarizer.reset()
