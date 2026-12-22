from __future__ import annotations
import asyncio
import json
import logging
import uuid
from time import time as wall_time
from fastapi import WebSocket, WebSocketDisconnect
from .audio import pcm16
from .audio_clock import AudioClock
from .protocol import Start, Control, notice

log = logging.getLogger(__name__)

class Sessions:
    def __init__(self):
        self.active = None
        self.current = None
        self.lock = asyncio.Lock()

    async def claim(self, allowed=lambda: True):
        async with self.lock:
            if self.active is not None or not allowed():
                return None
            self.active = uuid.uuid4().hex
            return self.active

    async def release(self, sid):
        async with self.lock:
            if self.active == sid:
                self.active = None

class Session:
    def __init__(self, ws: WebSocket, engine, session_id: str, limit_samples: int, initial=None, broadcasts=None):
        self.ws, self.engine, self.id = ws, engine, session_id
        self.initial, self.broadcasts = initial, broadcasts
        self.owner_token = initial.client_token if initial is not None else None
        self.draining = False
        self.clock = AudioClock()
        self.queue = asyncio.Queue()
        self.received = self.processed = 0
        self.limit = limit_samples
        self.cancelled = False
        self.connected = True
        self.reason = "stopped"
        self.pipeline = None
        self.policy = None
        self.authorized = lambda: True
        self.completion = None

    async def send(self, data):
        if not self.authorized():
            self.cancelled = True
            return
        if not self.connected:
            return
        data = self.clock.stamp(data)
        if self.broadcasts is not None:
            self.broadcasts.publish(self.id, data)
        try:
            await self.ws.send_json(data)
        except (WebSocketDisconnect, RuntimeError, OSError):
            self.connected = False
            self.cancelled = True

    async def receive_message(self):
        message = await self.ws.receive()
        return message, wall_time()

    async def worker(self):
        while True:
            item = await self.queue.get()
            if self.cancelled:
                return
            if item is None:
                events = await self.engine.call(self.pipeline.finish)
                if not self.cancelled:
                    for event in events:
                        await self.send(event)
                return
            events = await self.engine.call(self.pipeline.feed, item)
            self.processed += len(item)
            if not self.cancelled:
                for event in events:
                    await self.send(event)

    async def run(self):
        task = None
        try:
            initial = self.initial or Start.model_validate(await asyncio.wait_for(self.ws.receive_json(), 10))
            self.owner_token = initial.client_token
            self.pipeline = await self.engine.pipeline(self.id)
            if self.policy:
                self.pipeline.policy = self.policy
            await self.send({"type": "ready", "locked": bool(self.policy and self.policy.locked), "session_id": self.id,
                "sample_rate": 16000, "channels": 1, "encoding": "pcm_s16le"})
            task = asyncio.create_task(self.worker())
            while self.connected and not task.done() and self.authorized() and not self.cancelled:
                # Wake if inference fails even when the client sends no more audio.
                receive = asyncio.create_task(self.receive_message())
                done, _ = await asyncio.wait({receive, task}, return_when=asyncio.FIRST_COMPLETED)
                if task in done:
                    receive.cancel()
                    await asyncio.gather(receive, return_exceptions=True)
                    await task
                    break
                message, received_at = receive.result()
                if message["type"] == "websocket.disconnect":
                    self.connected, self.cancelled = False, True
                    break
                if message.get("bytes") is not None:
                    try:
                        audio = pcm16(message["bytes"])
                    except ValueError:
                        await self.send(notice("error", "invalid_audio"))
                        self.cancelled = True
                        self.reason = "cancelled"
                        break
                    if self.received + len(audio) - self.processed > self.limit:
                        self.reason = "backlog_limit"
                        await self.send(notice("warning", "backlog_limit"))
                        break
                    self.clock.observe(len(audio), received_at)
                    self.received += len(audio)
                    self.queue.put_nowait(audio)
                elif message.get("text") is not None:
                    try:
                        command = Control.model_validate_json(message["text"])
                    except ValueError:
                        await self.send(notice("error", "invalid_control"))
                        self.cancelled = True
                        self.reason = "cancelled"
                        break
                    if command.type == "cancel":
                        self.cancelled = True
                        self.reason = "cancelled"
                    break
                else:
                    await self.send(notice("error", "invalid_audio"))
                    self.cancelled = True
                    self.reason = "cancelled"
                    break
            self.draining = True
            if self.broadcasts is not None:
                self.broadcasts.set_phase(self.id, 'draining')
            self.queue.put_nowait(None)
            if task is not None:
                await task
            if self.connected:
                self.completion = {"type": "completed", "session_id": self.id, "reason": self.reason}
        except WebSocketDisconnect:
            self.connected, self.cancelled = False, True
        except (ValueError, asyncio.TimeoutError):
            await self.send(notice("error", "invalid_start"))
            self.cancelled = True
        except asyncio.CancelledError:
            self.cancelled = True
            raise
        except Exception as exc:
            self.cancelled = True
            log.error("Session failed (%s)", type(exc).__name__)
            await self.send(notice("error", "inference_failed"))
        finally:
            self.cancelled = True
            self.queue.put_nowait(None)
            if task is not None:
                # Do not release the single-session lease while a model call is still running.
                await asyncio.shield(asyncio.gather(task, return_exceptions=True))
            if self.pipeline is not None:
                await asyncio.shield(self.engine.call(self.pipeline.close))
            while not self.queue.empty():
                self.queue.get_nowait()
