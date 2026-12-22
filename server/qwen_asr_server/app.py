from __future__ import annotations
from contextlib import asynccontextmanager
import asyncio
import os
import uuid
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import JSONResponse, FileResponse
from .lan_tls import DIRECTORY
from .network import server_hosts, origin_allowed
from starlette.middleware.trustedhost import TrustedHostMiddleware
from .config import settings
from .engine import Engine
from .protocol import notice, Start
from .broadcast import Broadcasts, Peer
from .family import Family, routes
from .session import Session, Sessions


def create_app(engine_factory=Engine, *, family=None):
    family = family or Family()
    manager = Sessions()
    instance_id = os.environ.get("QWEN_ASR_INSTANCE_ID", uuid.uuid4().hex)
    engine = engine_factory()
    config = settings()
    hosts = server_hosts()
    broadcasts = Broadcasts(config.get('broadcast_public_url', ''))

    @asynccontextmanager
    async def lifespan(app):
        await engine.load()
        yield
        if broadcasts.room:
            broadcasts.end(broadcasts.room, 'server_stopped')
        await engine.close()
        family.db.close()

    app = FastAPI(title="Qwen ASR Local", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=sorted(hosts))
    app.state.engine, app.state.sessions = engine, manager
    app.state.broadcasts = broadcasts
    app.state.family = family
    routes(app,family,config,hosts,manager,engine,broadcasts)

    async def permitted(ws, watch=False):
        if family.user(ws) or (watch and family.options()["guests"]):
            return True
        await ws.send_json(dict(type="error",code="login_required",message="请登录后继续"))
        await ws.close(code=1008)
        return False

    @app.get("/api/v1/health")
    async def health():
        ready = engine.status == "ready"
        return JSONResponse({"status": engine.status, "instance_id": instance_id,
            "models": {name: ready for name in ("asr", "diarization", "separation", "embedding")},
            "busy": manager.active is not None,
            "https_port": config["web_tls_port"] if config["web_tls_enabled"] else None,
            "backlog_seconds": round(max(0, manager.current.received-manager.current.processed)/16000,3) if manager.current is not None else 0,
            "capabilities": {"asr_precision": "BF16", "max_speakers": 4, "max_overlap_speakers": 2,
                             "stores_content": False}}, status_code=200 if ready else 503,
            headers={"Cache-Control": "no-store"})

    @app.get("/api/v1/lan-ca.mobileconfig")
    async def lan_profile():
        path = DIRECTORY/"qwen-asr.mobileconfig"
        if not path.is_file():return JSONResponse({"error":"certificate_not_configured"},status_code=404)
        return FileResponse(path,media_type="application/x-apple-aspen-config",filename="qwen-asr.mobileconfig",headers={"Cache-Control":"no-store"})

    @app.get("/api/v1/lan-ca.cer")
    async def lan_ca():
        path = DIRECTORY/"ca.cer"
        if not path.is_file():return JSONResponse({"error":"certificate_not_configured"},status_code=404)
        return FileResponse(path,media_type="application/x-x509-ca-cert",filename="qwen-asr-lan-ca.cer",headers={"Cache-Control":"no-store"})

    @app.websocket("/api/v1/realtime")
    async def realtime(ws: WebSocket):
        await ws.accept()
        if not origin_allowed(ws.headers.get("origin"),config,hosts):
            await ws.send_json(notice("error", "origin_denied"))
            await ws.close(code=1008)
            return
        if not await permitted(ws):
            return
        if engine.status != "ready":
            await ws.send_json(notice("error", "not_ready"))
            await ws.close(code=1013)
            return
        if manager.active is not None:
            await ws.send_json(notice('error', 'busy'))
            await ws.close(code=1013)
            return
        try:
            initial = Start.model_validate(await asyncio.wait_for(ws.receive_json(), 10))
        except (ValueError, asyncio.TimeoutError):
            await ws.send_json(notice('error', 'invalid_start'))
            await ws.close(code=1008)
            return
        except Exception:
            return
        sid = await manager.claim(lambda: broadcasts.can_start(initial))
        if sid is None:
            await ws.send_json(notice("error", "busy"))
            await ws.close(code=1013)
            return
        current = None
        try:
            current = Session(ws, engine, sid, int(config["max_backlog_seconds"]*16000), initial, broadcasts)
            current.authorized=lambda: bool(family.user(ws))
            if not current.authorized():
                return
            try:
                current.policy=family.policy()
            except ValueError as exc:
                await ws.send_json(dict(type="error",code="voice_unavailable",message=str(exc)))
                return
            manager.current = current
            broadcasts.bind(sid, initial)
            await current.run()
        finally:
            broadcasts.source_done(sid)
            manager.current = None
            await manager.release(sid)
            if current is not None and current.connected:
                if current.completion is not None:
                    await current.send(current.completion)
                try:
                    await ws.close()
                except (RuntimeError, OSError):
                    pass

    @app.get('/api/v1/broadcast')
    async def broadcast_status():
        return JSONResponse({**broadcasts.status(),'guests':family.options()['guests']}, headers={'Cache-Control': 'no-store'})

    async def accept_broadcast(ws):
        await ws.accept()
        if not origin_allowed(ws.headers.get('origin'), config, hosts):
            await ws.send_json(notice('error', 'origin_denied'))
            await ws.close(code=1008)
            return False
        return True

    @app.websocket('/api/v1/broadcast/control')
    async def broadcast_control(ws: WebSocket):
        if not await accept_broadcast(ws):
            return
        if not await permitted(ws):
            return
        peer, room = Peer(ws), None
        peer.allowed=lambda: bool(family.user(ws))
        async def command(data):
            nonlocal room
            if room is None and data.get('type') == 'create' and set(data) == {'type', 'client_token'}:
                token = data['client_token']
                if not isinstance(token, str) or not 32 <= len(token) <= 128:
                    raise ValueError
                async with manager.lock:
                    if manager.active is not None and manager.current is None:
                        raise ValueError
                    try:
                        if not peer.allowed():
                            raise ValueError("请重新登录")
                        room = broadcasts.create(peer, token, manager.current)
                        if manager.current and manager.current.policy:
                            room.locked=manager.current.policy.locked
                    except ValueError as exc:
                        peer.finish({'type': 'error', 'code': 'broadcast_unavailable', 'message': str(exc)}, 1008)
            elif room is not None and data == {'type': 'end'}:
                broadcasts.end(room)
            else:
                raise ValueError
        # A control socket must create its room promptly; never keep anonymous sockets indefinitely.
        try:
            data = await asyncio.wait_for(ws.receive_json(), 10)
            if not isinstance(data, dict):
                raise ValueError
            await command(data)
            await peer.serve(command)
        except (ValueError, KeyError, TypeError, WebSocketDisconnect, asyncio.TimeoutError, RuntimeError):
            try:
                await ws.close(code=1008)
            except RuntimeError:
                pass
        finally:
            if room is not None:
                broadcasts.end(room, 'owner_disconnected')

    @app.websocket('/api/v1/broadcast/watch')
    async def broadcast_watch(ws: WebSocket):
        if not await accept_broadcast(ws):
            return
        if not await permitted(ws, True):
            return
        peer, room = Peer(ws), None
        peer.guest=not bool(family.user(ws))
        peer.allowed=lambda: family.options()["guests"] if peer.guest else bool(family.user(ws))
        try:
            data = await asyncio.wait_for(ws.receive_json(), 10)
            if not isinstance(data, dict) or set(data) != {'type', 'broadcast_id'} or data['type'] != 'join' or not isinstance(data['broadcast_id'], str) or len(data['broadcast_id']) > 128:
                raise ValueError
            room = broadcasts.join(peer, data['broadcast_id'])
            async def readonly(_):
                raise ValueError
            await peer.serve(readonly)
        except (ValueError, KeyError, TypeError, WebSocketDisconnect, asyncio.TimeoutError, RuntimeError):
            try:
                await ws.close(code=1008)
            except RuntimeError:
                pass
        finally:
            if room is not None:
                broadcasts.leave(peer, room)

    return app
