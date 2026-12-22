"""Exercise the actual account boundary, not the pre-authenticated transport fixture."""

import asyncio
import json
import numpy as np
import pytest
from fastapi.testclient import TestClient
from qwen_asr_server.app import create_app
from qwen_asr_server.family import DEFAULT, Family
from qwen_asr_server.voiceprints import VoiceLock, MODEL
from qwen_asr_server.broadcast import Peer
from qwen_asr_server.pipeline import Pipeline
from qwen_asr_server.config import settings
from fakes import Models, VAD
from test_api import FakeEngine, START

URL = "http://127.0.0.1:5173"
HEAD = {"origin": URL, "x-saysync": "1"}
ROOT = "/api/v1/family"
USER = dict(login="owner", nick="管理员", password="test only 1234")


def test_access_and_invitation():
    app = create_app(FakeEngine)
    with TestClient(app, base_url=URL, client=("127.0.0.1", 4321)) as c:

        def post(path, **data):
            return c.post(ROOT + "/" + path, json=data, headers=HEAD)

        with c.websocket_connect(
            "ws://127.0.0.1:5173/api/v1/realtime", headers=HEAD
        ) as ws:
            assert ws.receive_json()["code"] == "login_required"
        assert (
            c.post(
                ROOT + "/setup",
                json=USER,
                headers={**HEAD, "x-saysync-transport": "lan"},
            ).status_code
            == 403
        )
        assert post("setup", **USER).is_success
        assert post("setup", **USER).status_code == 403
        assert (
            post("settings", **{**DEFAULT, "locked": True}, members=[]).status_code
            == 400
        )
        assert post("settings", **{**DEFAULT, "guests": True}, members=[]).is_success
        assert post("create", **{**USER, "login": "user2"}).is_success
        key = post("invite").json()["invite"]
        assert key not in c.get(ROOT).text
        assert post("logout").is_success
        with c.websocket_connect(
            "ws://127.0.0.1:5173/api/v1/broadcast/watch", headers=HEAD
        ) as ws:
            ws.send_json(dict(type="join", broadcast_id="gone"))
            assert ws.receive_json()["type"] == "broadcast_ended"
        assert post("register", invite=key, **{**USER, "login": "new"}).is_success
        assert (
            post("register", invite=key, **{**USER, "login": "other"}).status_code
            == 403
        )
        assert "members" not in c.get(ROOT).json()
        for action in ["create", "invite", "settings", "reset", "toggle", "revoke"]:
            assert post(action).status_code == 403
        assert post("logout").is_success
        assert post("login", **USER).is_success
        assert post("toggle", id=2).is_success
        assert post("login", **{**USER, "login": "user2"}).status_code == 401
        assert (
            post(
                "settings", **{**DEFAULT, "open": DEFAULT["restore"]}, members=[]
            ).status_code
            == 400
        )
        assert c.get(ROOT).json()["guests"]
        assert not c.post(
            ROOT + "/voice", headers=HEAD, content=bytes(32000)
        ).is_success
        assert post("delete_voice").is_success
        assert post("logout").is_success


def test_template_reopen_delete_and_fail_closed(tmp_path):
    db = tmp_path / "a.db"
    f = Family(db)
    vec = np.eye(192, dtype="<f4")[0].tobytes()
    with f.db:
        f.db.execute(
            "INSERT INTO users(nick,model,vector,listen) VALUES(?,?,?,1)",
            ("甲", MODEL, vec),
        )
        f.change_settings(
            dict(DEFAULT, locked=True, members=[dict(id=1, listen=True, control=False)])
        )
    f.db.close()
    g = Family(db)
    assert g.policy().match(np.eye(192)[0]) == 0
    g.db.execute("UPDATE users SET vector=NULL")
    with pytest.raises(ValueError):
        g.policy()
    g.db.close()


def test_guests_receive_no_nickname_in_any_revision():
    for kind in ("partial", "final", "speaker_update"):
        event = dict(type=kind, nickname="私有昵称", speaker_id=1)
        for guest in (True, False):
            peer = Peer(None)
            peer.guest = guest
            peer.offer(event)
            payload = json.loads(peer.queue.get_nowait()[0])
            assert ("nickname" in payload) == (not guest)
            assert payload["speaker_id"] == 1


def pipeline():
    p = Pipeline(Models(), "family", settings(), VAD())
    p.policy = VoiceLock(
        dict(DEFAULT, locked=True),
        [
            dict(vector=v, listen=i in (0, 1), control=i in (0, 2), nick=str(i))
            for i, v in enumerate(np.eye(4))
        ],
    )
    return p


def test_permissions_previews_commands_and_overlap():
    p = pipeline()

    def render(i, text, final=True, signature=(1,)):
        p.models.asr.transcribe = lambda a: text
        p.active = signature
        p.sequence += 1
        p._render(np.full(32000, 0.1 * (i + 1)), final)
        events, p.events = p.events, []
        return events

    assert not render(3, "陌生人", False)
    assert not render(2, "不应出现")
    assert not render(0, "随声，开放", False)
    assert render(1, DEFAULT["open"])[0]["type"] == "final"
    assert render(0, "不要随声开放转写")[0]["type"] == "final"
    assert p.policy.locked
    assert render(2, "随声开放转写。")[0]["locked"] is False
    assert render(3, "普通话")[0]["text"] == "普通话"
    assert render(0, DEFAULT["restore"])[0]["locked"] is True
    pair = render(1, DEFAULT["open"], signature=(1, 2))
    assert [e["nickname"] for e in pair] == ["0", "1"] and p.policy.locked
    p.policy.users[1]["listen"] = False
    assert len(render(1, "同时", signature=(1, 2))) == 1
    assert not render(1, "其他人")
    p.close()


def test_short_unknown_and_returning_audio():
    p = pipeline()
    audio = np.full(5000, 0.1, dtype=np.float32)
    assert not p.feed(np.r_[audio, np.zeros(11000)])
    result = p.feed(np.full(16000, 0.1, dtype=np.float32)) + p.finish()
    assert result[-1]["nickname"] == "0"
    p.close()
    q = pipeline()
    assert not q.feed(audio) + q.finish()
    q.close()


def test_guest_forced_disconnect_and_remote_access():
    app = create_app(FakeEngine)
    with TestClient(app, base_url=URL, client=("127.0.0.1", 1234)) as c:
        assert c.post(ROOT + "/setup", headers=HEAD, json=USER).is_success
        data = dict(
            DEFAULT, members=[dict(id=1, listen=False, control=False)], guests=True
        )
        assert c.post(ROOT + "/settings", headers=HEAD, json=data).is_success
        with c.websocket_connect(
            "ws://127.0.0.1:5173/api/v1/broadcast/control", headers=HEAD
        ) as owner:
            owner.send_json({"type": "create", "client_token": "y" * 36})
            room = owner.receive_json()["broadcast_id"]
            with c.websocket_connect(
                "ws://127.0.0.1:5173/api/v1/broadcast/watch",
                headers={**HEAD, "cookie": ""},
            ) as guest:
                guest.send_json(dict(type="join", broadcast_id=room))
                assert guest.receive_json()["type"] == "watch_ready"
                assert guest.receive_json()["type"] == "broadcast_state"
                assert c.post(
                    ROOT + "/settings", headers=HEAD, json={**data, "guests": False}
                ).is_success
                assert guest.receive_json()["code"] == "login_required"
        assert (
            c.post(
                ROOT + "/login",
                headers={**HEAD, "origin": "http://invalid.example"},
                json=USER,
            ).status_code
            == 403
        )
        assert (
            c.post(
                ROOT + "/login",
                headers={**HEAD, "x-saysync-transport": "lan"},
                json=USER,
            ).status_code
            == 403
        )


def test_invitation_expiry_and_revocation():
    app = create_app(FakeEngine)
    with TestClient(app, base_url=URL, client=("127.0.0.1", 4321)) as c:

        def post(action, **payload):
            return c.post(ROOT + "/" + action, headers=HEAD, json=payload)

        assert post("setup", **USER).is_success
        key = post("invite").json()["invite"]
        assert post("revoke", id=1).is_success
        new = {**USER, "login": "different"}
        assert post("register", invite=key, **new).status_code == 403
        key = post("invite").json()["invite"]
        with app.state.family.db as db:
            db.execute("UPDATE invites SET expires=0")
        assert post("register", invite=key, **new).status_code == 403
