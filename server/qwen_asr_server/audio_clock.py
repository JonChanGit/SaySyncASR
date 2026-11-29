"""Map sample-relative ranges to the server's wall clock, once per capture."""
from __future__ import annotations
from datetime import datetime
import math


class AudioClock:
    def __init__(self):
        self.origin: float | None = None

    def observe(self, samples: int, received_at: float):
        if self.origin is None and samples > 0:
            self.origin = received_at - samples / 16000

    def stamp(self, event: dict) -> dict:
        if self.origin is None or event.get('type') not in {'partial', 'final'}:
            return event
        offsets = [event.get('start'), event.get('end')]
        if not all(isinstance(n, (int, float)) and not isinstance(n, bool) and math.isfinite(n) and n >= 0 for n in offsets):
            return event
        if offsets[1] < offsets[0]:
            return event
        return {**event, **{field: datetime.fromtimestamp(self.origin + offset).astimezone().isoformat(timespec='milliseconds')
                           for field, offset in zip(('start_at', 'end_at'), offsets)}}
