"""Single-process household accounts. No audio, transcripts or raw tokens in SQLite."""

import asyncio
import hashlib
import json
import re
import secrets
import sqlite3
import time
from urllib.parse import urlsplit
import numpy as np
from fastapi import Request, HTTPException
from fastapi.responses import JSONResponse
from . import config
from .network import origin_allowed
from .voiceprints import enroll, VoiceLock, MODEL, phrase

DEFAULT = dict(
    locked=False, guests=False, open="随声，开放转写", restore="随声，恢复锁定"
)
LOCAL = {"localhost", "127.0.0.1", "::1"}


def require(ok, message="无权操作", code=403):
    if not ok:
        raise HTTPException(code, message)


def string(data, key, low=1, high=32):
    value = data.get(key)
    require(
        isinstance(value, str)
        and low <= len(value.strip()) <= high
        and value.isprintable(),
        f"请检查输入，长度应为 {low} 至 {high} 个字符。",
        400,
    )
    if key in ("password", "current"):
        require(len(value) <= high, "密码过长", 400)
        return value
    return value.strip()


def password(value, salt=None):
    salt = salt or secrets.token_hex(16)
    return (
        salt
        + ":"
        + hashlib.pbkdf2_hmac(
            "sha256", value.encode(), bytes.fromhex(salt), 600000
        ).hex()
    )


def transport(req):
    # Vite overwrites this field on both HTTP and WS. Never trust a remote peer.
    peer = req.client.host if req.client else ""
    marker = req.headers.get("x-saysync-transport", "")
    local = (
        peer in LOCAL
        and req.url.hostname in LOCAL
        and marker in ("", "local", "local-tls")
    )
    tls = req.url.scheme in ("https", "wss") or (
        peer in LOCAL and marker in ("tls", "local-tls")
    )
    return local, tls


def cookie(req):
    return "__Host-saysync" if transport(req)[1] else "saysync_local"


class Family:
    def __init__(self, path=None):
        if path is None:
            folder = config.ROOT / "runtime" / "family"
            folder.mkdir(mode=0o700, parents=True, exist_ok=True)
            path = folder / "accounts.sqlite3"
            path.touch(mode=0o600, exist_ok=True)
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
        PRAGMA secure_delete=ON;
        CREATE TABLE IF NOT EXISTS users(
          id INTEGER PRIMARY KEY, login TEXT UNIQUE, nick TEXT, pwd TEXT, admin INTEGER,
          active INTEGER DEFAULT 1, vector BLOB, model TEXT,
          listen INTEGER DEFAULT 0, control INTEGER DEFAULT 0);
        CREATE TABLE IF NOT EXISTS settings(id INTEGER PRIMARY KEY, data TEXT);
        CREATE TABLE IF NOT EXISTS invites(id INTEGER PRIMARY KEY, digest TEXT UNIQUE, expires INTEGER);
        """)
        self.sessions = {}
        self.attempts = {}
        self.lock = asyncio.Lock()

    def one(self, sql, *params):
        return self.db.execute(sql, params).fetchone()

    def options(self):
        row = self.one("SELECT data FROM settings WHERE id=1")
        return json.loads(row[0]) if row else DEFAULT.copy()

    def policy(self):
        users = []
        for row in self.db.execute(
            "SELECT * FROM users WHERE active AND model=? ORDER BY id", (MODEL,)
        ):
            try:
                v = np.frombuffer(row["vector"], "<f4")
                if v.shape == (192,) and abs(np.linalg.norm(v) - 1) < 0.002:
                    users.append(
                        dict(
                            vector=v,
                            nick=row["nick"],
                            listen=row["listen"],
                            control=row["control"],
                        )
                    )
            except (ValueError, TypeError):
                continue
        return VoiceLock(self.options(), users)

    def user(self, req):
        if not any(transport(req)):
            return None
        token = req.cookies.get(cookie(req))
        session = self.sessions.get(token)
        if session and session[1] > time.time():
            return self.one("SELECT * FROM users WHERE id=? AND active", session[0])

    def revoke(self, uid):
        self.sessions = {k: v for k, v in self.sessions.items() if v[0] != uid}

    def info(self, req):
        row = self.user(req)
        local, tls = transport(req)
        data = dict(
            setup=not self.one("SELECT id FROM users"),
            local=local,
            secure=local or tls,
            guests=self.options()["guests"],
            user=None,
        )
        if row:
            data["user"] = self.public(row)
            data["locked"] = self.options()["locked"]
            if row["admin"]:
                data["settings"] = self.options()
                data["members"] = [
                    self.public(u) for u in self.db.execute("SELECT * FROM users")
                ]
                data["invites"] = [
                    dict(x)
                    for x in self.db.execute(
                        "SELECT id,expires FROM invites WHERE expires>?", (time.time(),)
                    )
                ]
        return data

    @staticmethod
    def public(row):
        return dict(
            id=row["id"],
            login=row["login"],
            nick=row["nick"],
            admin=bool(row["admin"]),
            active=bool(row["active"]),
            registered=row["model"] == MODEL and row["vector"] is not None,
            listen=bool(row["listen"]),
            control=bool(row["control"]),
        )

    def change_settings(self, data):
        opts = {k: data.get(k) for k in DEFAULT}
        require(
            all(type(opts[k]) is bool for k in ("locked", "guests")), "开关无效", 400
        )
        for k in ("open", "restore"):
            opts[k] = string(data, k, 4, 40)
            require(len(phrase(opts[k])) >= 4, "口令至少四个有效字符", 400)
        require(
            phrase(opts["open"]) != phrase(opts["restore"]), "两条口令不能相同", 400
        )
        members = data.get("members")
        require(isinstance(members, list), "请检查名单", 400)
        self.db.execute("UPDATE users SET listen=0,control=0")
        for item in members:
            require(
                isinstance(item, dict)
                and type(item.get("id")) is int
                and all(type(item.get(k)) is bool for k in ("listen", "control")),
                "名单无效",
                400,
            )
            if item["listen"] or item["control"]:
                cur = self.db.execute(
                    "UPDATE users SET listen=?,control=? WHERE id=? AND active AND model=?",
                    (item["listen"], item["control"], item["id"], MODEL),
                )
                require(cur.rowcount, "请先登记有效声纹", 400)
        self.db.execute(
            "INSERT OR REPLACE INTO settings VALUES(1,?)", (json.dumps(opts),)
        )
        self.policy()

    async def action(self, req, action, data, engine, manager):
        user = self.user(req)
        admin = bool(user and user["admin"])
        uid = user["id"] if user else None
        token = req.cookies.get(cookie(req))
        result = {}
        login_id = None
        if action in ("setup", "register", "login", "create"):
            if action == "create":
                require(admin)
            if action == "setup":
                require(
                    transport(req)[0] and not self.one("SELECT id FROM users"),
                    "请在服务端本机初始化",
                )
            login = string(data, "login", 2, 32).lower()
            require(
                re.fullmatch(r"[a-z0-9_.-]{2,32}", login),
                "账号请使用英文字母、数字、点、下划线或短横线",
                400,
            )
            now = time.time()
            self.attempts = {k: v for k, v in self.attempts.items() if now - v[0] < 60}
            count = self.attempts.get(login, (now, 0))
            require(
                count[1] < 8 and len(self.attempts) < 100, "尝试过多，请稍后再试", 429
            )
            self.attempts[login] = (count[0], count[1] + 1)
            pwd = string(data, "password", 8, 128)
            if action == "login":
                row = self.one("SELECT * FROM users WHERE login=? AND active", login)
                stored = row["pwd"] if row else "00" * 16 + ":"
                check = await asyncio.to_thread(password, pwd, stored.split(":")[0])
                require(
                    row and secrets.compare_digest(check, stored), "账号或密码错误", 401
                )
                login_id = row["id"]
            else:
                if action == "register":
                    digest = hashlib.sha256(
                        string(data, "invite", 20, 100).encode()
                    ).hexdigest()
                    cur = self.db.execute(
                        "DELETE FROM invites WHERE digest=? AND expires>?",
                        (digest, time.time()),
                    )
                    require(cur.rowcount, "邀请已失效或已使用")
                nick = string(data, "nick", 1, 20)
                hashed = await asyncio.to_thread(password, pwd)
                cur = self.db.execute(
                    "INSERT INTO users(login,nick,pwd,admin) VALUES(?,?,?,?)",
                    (login, nick, hashed, action == "setup"),
                )
                if action != "create":
                    login_id = cur.lastrowid
            self.attempts.pop(login, None)
        else:
            require(user, "请重新登录", 401)
            if action == "logout":
                self.sessions.pop(token, None)
            elif action == "profile":
                self.db.execute(
                    "UPDATE users SET nick=? WHERE id=?",
                    (string(data, "nick", 1, 20), uid),
                )
            elif action == "password":
                check = await asyncio.to_thread(
                    password, string(data, "current", 8, 128), user["pwd"].split(":")[0]
                )
                require(secrets.compare_digest(check, user["pwd"]), "当前密码错误")
                self.db.execute(
                    "UPDATE users SET pwd=? WHERE id=?",
                    (
                        await asyncio.to_thread(
                            password, string(data, "password", 8, 128)
                        ),
                        uid,
                    ),
                )
                self.revoke(uid)
                login_id = uid
            elif action in ("voice", "delete_voice"):
                require(not manager.active, "请先结束收音再更改声纹", 409)
                vec = None
                if action == "voice":
                    require(engine.status == "ready", "声纹模型未就绪", 503)
                    try:
                        vec = await engine.call(enroll, engine.models.embedder, data)
                    except ValueError as exc:
                        raise HTTPException(400, str(exc)) from None
                    except Exception:
                        raise HTTPException(503, "声纹提取失败，请稍后重试") from None
                require(not manager.active, "正在收音，请稍后重试", 409)
                self.db.execute(
                    "UPDATE users SET vector=?,model=? WHERE id=?",
                    (vec, MODEL if vec else None, uid),
                )
                if not vec:
                    self.db.execute(
                        "UPDATE users SET listen=0,control=0 WHERE id=?", (uid,)
                    )
            else:
                require(admin)
                if action == "invite":
                    key = secrets.token_urlsafe(32)
                    self.db.execute(
                        "DELETE FROM invites WHERE expires<=?", (time.time(),)
                    )
                    self.db.execute(
                        "INSERT INTO invites(digest,expires) VALUES(?,?)",
                        (
                            hashlib.sha256(key.encode()).hexdigest(),
                            int(time.time()) + 1800,
                        ),
                    )
                    result["invite"] = key
                elif action == "revoke":
                    self.db.execute("DELETE FROM invites WHERE id=?", (data.get("id"),))
                elif action == "settings":
                    if manager.active:
                        require(
                            {**self.options(), "guests": data.get("guests")}
                            == {k: data.get(k) for k in DEFAULT}
                            and data.get("members")
                            == [
                                dict(
                                    id=u["id"],
                                    listen=bool(u["listen"]),
                                    control=bool(u["control"]),
                                )
                                for u in self.db.execute("SELECT * FROM users")
                            ],
                            "正在收音，可单独调整访客权限。其他设置请结束收音后保存。",
                            409,
                        )
                    self.change_settings(data)
                elif action in ("reset", "toggle"):
                    target = data.get("id")
                    require(
                        type(target) is int
                        and self.one(
                            "SELECT id FROM users WHERE id=? AND NOT admin", target
                        )
                    )
                    if action == "reset":
                        hashed = await asyncio.to_thread(
                            password, string(data, "password", 8, 128)
                        )
                        self.db.execute(
                            "UPDATE users SET pwd=? WHERE id=?", (hashed, target)
                        )
                    else:
                        require(not manager.active, "请先结束收音再停用成员", 409)
                        self.db.execute(
                            "UPDATE users SET active=1-active,listen=0,control=0 WHERE id=?",
                            (target,),
                        )
                    self.revoke(target)
                else:
                    raise HTTPException(404)
        response = JSONResponse(result, headers={"Cache-Control": "no-store"})
        if login_id is not None:
            self.sessions.pop(token, None)
            self.sessions = {
                k: v for k, v in self.sessions.items() if v[1] > time.time()
            }
            key = secrets.token_urlsafe(32)
            self.sessions[key] = (login_id, time.time() + 86400)
            response.set_cookie(
                cookie(req),
                key,
                httponly=True,
                secure=transport(req)[1],
                samesite="strict",
                max_age=86400,
            )
        elif action == "logout":
            response.delete_cookie(cookie(req), secure=transport(req)[1])
        return response


def routes(app, family, cfg, hosts, manager, engine, broadcasts):
    @app.get("/api/v1/family")
    async def info(req: Request):
        async with family.lock:
            return JSONResponse(
                {
                    **family.info(req),
                    "httpsPort": cfg["web_tls_port"]
                    if cfg["web_tls_enabled"]
                    else None,
                    "publicURL": broadcasts.url,
                },
                headers={"Cache-Control": "no-store"},
            )

    @app.post("/api/v1/family/{action}")
    async def mutate(action: str, req: Request):
        origin = req.headers.get("origin")
        require(
            any(transport(req))
            and origin_allowed(origin, cfg, hosts)
            and urlsplit(origin).netloc == req.headers.get("host")
            and (urlsplit(origin).scheme == "https") == transport(req)[1],
            "请使用本机或 HTTPS 入口",
        )
        require(req.headers.get("x-saysync") == "1")
        raw = bytearray()
        async for chunk in req.stream():
            require(
                len(raw) + len(chunk) <= (2880000 if action == "voice" else 65536),
                "请求过大",
                413,
            )
            raw.extend(chunk)
        async with family.lock:
            try:
                data = raw if action == "voice" else json.loads(raw)
                require(
                    action == "voice" or isinstance(data, dict), "请求格式错误", 400
                )
                with family.db:
                    response = await family.action(req, action, data, engine, manager)
                if (
                    action == "settings"
                    and not family.options()["guests"]
                    and broadcasts.room
                ):
                    for peer in tuple(broadcasts.room.viewers):
                        if peer.guest:
                            peer.finish(
                                dict(
                                    type="error",
                                    code="login_required",
                                    message="请登录后观看",
                                ),
                                1008,
                            )
                return response
            except sqlite3.IntegrityError:
                raise HTTPException(409, "账号已存在") from None
            except (
                ValueError,
                TypeError,
                sqlite3.ProgrammingError,
                OverflowError,
                RecursionError,
            ) as exc:
                raise HTTPException(
                    400,
                    str(exc)
                    if action in ("voice", "settings") and type(exc) == ValueError
                    else "输入格式无效",
                ) from None
