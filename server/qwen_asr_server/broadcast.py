"""Ephemeral subtitle fan-out. No replay, audio, model calls or content logging."""
from __future__ import annotations
import asyncio
import anyio
import json
import ipaddress
import re
import secrets
import time
from dataclasses import dataclass, field
from urllib.parse import urlsplit
from fastapi import WebSocket, WebSocketDisconnect


def public_url(value: str) -> str:
    if isinstance(value, str) and not value.strip():
        raise ValueError('请在 config/local.toml 设置移动设备可访问的 broadcast_public_url，再开启字幕广播。')
    try:
        p = urlsplit(value)
        if (p.scheme not in {'http', 'https'} or not p.hostname or p.username is not None
                or p.password is not None or p.path not in {'', '/'} or p.query or p.fragment
                or '?' in value or '#' in value or any(c.isspace() for c in value)
                or p.port == 0):
            raise ValueError
        host = p.hostname.encode('idna').decode('ascii').lower()
        try:
            address = ipaddress.ip_address(host)
            host = f'[{host}]' if address.version == 6 else host
        except ValueError:
            if len(host) > 253 or not all(re.fullmatch(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?', part) for part in host.split('.')):
                raise ValueError
        port = f':{p.port}' if p.port is not None else ''
        return f'{p.scheme}://{host}{port}/'
    except (ValueError, TypeError, AttributeError):
        raise ValueError('broadcast_public_url 必须是完整的 HTTP/HTTPS 根地址，可包含端口。') from None


class Peer:
    def __init__(self, ws: WebSocket, max_events=64, max_bytes=1024*1024):
        self.ws = ws
        self.guest = True
        self.allowed = lambda: True
        self.queue = asyncio.Queue(maxsize=max_events)
        self.max_bytes, self.bytes = max_bytes, 0
        self.closed = False
        self.last_seen = time.monotonic()

    def finish(self, event, code=1000):
        if self.closed:
            return
        self.closed = True
        while not self.queue.empty():
            self.queue.get_nowait()
        self.bytes = 0
        self.queue.put_nowait((json.dumps(event, ensure_ascii=False), code))

    def offer(self, event):
        if self.closed:
            return False
        if not self.allowed():
            self.finish(dict(type="error",code="login_required",message="请重新登录"),1008)
            return False
        if self.guest and "nickname" in event:
            event = {k:v for k,v in event.items() if k != "nickname"}
        data = json.dumps(event, ensure_ascii=False)
        size = len(data.encode('utf-8'))
        if self.queue.full() or self.bytes + size > self.max_bytes:
            self.finish({'type': 'error', 'code': 'slow_viewer', 'message': '连接跟不上字幕，请重新加入；中断期间字幕不会补发。'}, 1013)
            return False
        self.bytes += size
        self.queue.put_nowait((data, None))
        return True

    async def sender(self):
        while True:
            data, close = await self.queue.get()
            if close is None:
                self.bytes -= len(data.encode('utf-8'))
            await asyncio.wait_for(self.ws.send_text(data), 10)
            if close is not None:
                await self.ws.close(code=close)
                return

    async def heartbeat(self):
        while not self.closed:
            await asyncio.sleep(10)
            if time.monotonic()-self.last_seen >= 30:
                self.finish({'type': 'error', 'code': 'heartbeat_timeout', 'message': '连接超时。'}, 1001)
                return
            self.offer({'type': 'ping'})

    async def serve(self, command):
        async def receiver():
            while True:
                message = await self.ws.receive_json()
                if not isinstance(message, dict):
                    raise ValueError
                # Only valid pongs keep the connection alive.
                if message == {'type': 'pong'}:
                    self.last_seen = time.monotonic()
                else:
                    await command(message)
        tasks = [asyncio.create_task(self.sender()), asyncio.create_task(receiver()), asyncio.create_task(self.heartbeat())]
        try:
            done, _ = await asyncio.wait(tasks[:2], return_when=asyncio.FIRST_COMPLETED)
            for task in done:
                task.result()
        except (asyncio.CancelledError, WebSocketDisconnect, RuntimeError, OSError, ValueError, KeyError, TypeError, asyncio.TimeoutError):
            pass
        finally:
            self.closed = True
            for task in tasks:
                task.cancel()
            with anyio.CancelScope(shield=True):
                await asyncio.gather(*tasks, return_exceptions=True)
                while not self.queue.empty():
                    self.queue.get_nowait()
                self.bytes = 0
                try:
                    await asyncio.wait_for(self.ws.close(), 1)
                except (RuntimeError, OSError, asyncio.TimeoutError):
                    pass


@dataclass
class Room:
    id: str
    owner_token: str
    publisher_token: str
    owner: Peer
    source: str | None = None
    phase: str = 'waiting'
    sequence: int = 0
    locked: bool = False
    viewers: set = field(default_factory=set)


class Broadcasts:
    def __init__(self, configured_url):
        self.room: Room | None = None
        try:
            self.url, self.config_error = public_url(configured_url), None
        except ValueError as exc:
            self.url, self.config_error = None, str(exc)

    def status(self):
        r = self.room
        return {'active': r is not None, 'broadcast_id': r.id if r else None,
                'locked': r.locked if r else False, 'state': r.phase if r else 'ended', 'viewers': len(r.viewers) if r else 0,
                'configuration_error': self.config_error}

    def create(self, peer, owner_token, current):
        if self.config_error:
            raise ValueError(self.config_error)
        if self.room is not None or (current is not None and current.owner_token != owner_token):
            raise ValueError('已有广播或其他页面正在收音，请稍后重试。')
        r = Room(secrets.token_urlsafe(24), owner_token, secrets.token_urlsafe(32), peer)
        if current is not None:
            r.source = current.id
            r.phase = 'draining' if current.draining else 'recording'
        self.room = r
        peer.offer({'type': 'broadcast_created', 'broadcast_id': r.id, 'publisher_token': r.publisher_token,
                    'watch_url': f'{self.url}?watch={r.id}', 'state': r.phase, 'viewers': 0})
        return r

    def can_start(self, start):
        r = self.room
        return r is None or (start.client_token == r.owner_token and start.broadcast_id == r.id
                             and secrets.compare_digest(start.publisher_token or '', r.publisher_token))

    def bind(self, sid, start):
        if self.room is not None and self.can_start(start):
            self.room.source = sid
            self.set_phase(sid, 'recording')

    def set_phase(self, sid, phase):
        r = self.room
        if r and r.source == sid:
            r.phase = phase
            self.state_changed()

    def source_done(self, sid):
        r = self.room
        if r and r.source == sid:
            r.source, r.phase, r.locked = None, 'waiting', False
            self.state_changed()

    def state_changed(self):
        r = self.room
        if r:
            event = {'type': 'broadcast_state', **self.status()}
            r.owner.offer(event)
            for viewer in tuple(r.viewers):
                viewer.offer(event)

    def publish(self, sid, event):
        r = self.room
        if r and r.source == sid and event.get("type") in ("ready","mode"):
            r.locked=event.get("locked",False)
            self.state_changed()
            return
        if not r or r.source != sid or event.get('type') not in {'partial', 'final', 'speaker_update', 'warning', 'error'}:
            return
        r.sequence += 1
        data = {**event, 'broadcast_id': r.id, 'sequence': r.sequence}
        for viewer in tuple(r.viewers):
            viewer.offer(data)

    def join(self, peer, bid):
        r = self.room
        if not r or r.id != bid:
            peer.finish({'type': 'broadcast_ended', 'broadcast_id': bid, 'reason': 'not_found'})
            return None
        if len(r.viewers) >= 32:
            peer.finish({'type': 'error', 'code': 'viewer_limit', 'message': '观看人数已满，请稍后重试。'}, 1013)
            return None
        # No await between the acceptance boundary and registration: never replay old events.
        peer.offer({'type': 'watch_ready', 'broadcast_id': r.id, 'sequence': r.sequence, 'state': r.phase})
        r.viewers.add(peer)
        self.state_changed()
        return r

    def leave(self, peer, room):
        room.viewers.discard(peer)
        if self.room is room:
            self.state_changed()

    def end(self, room, reason='ended'):
        if self.room is not room:
            return
        self.room = None
        event = {'type': 'broadcast_ended', 'broadcast_id': room.id, 'reason': reason}
        room.owner.finish(event)
        for viewer in tuple(room.viewers):
            viewer.finish(event)
        room.viewers.clear()
        room.owner_token = room.publisher_token = ''
