"""Authenticate interactive verification clients against the local HTTP endpoint."""

from getpass import getpass
import httpx


def session_headers():
    origin = "http://127.0.0.1:5173"
    with httpx.Client(base_url=origin, trust_env=False) as client:
        response = client.post(
            "/api/v1/family/login",
            headers={"Origin": origin, "X-SaySync": "1"},
            json={"login": input("本机测试账号 "), "password": getpass("密码 ")},
        )
        response.raise_for_status()
        token = client.cookies["saysync_local"]
        return {"Cookie": "saysync_local=" + token}
