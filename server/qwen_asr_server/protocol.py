from __future__ import annotations
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field

class Start(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    type: Literal["start"]
    sample_rate: Literal[16000]
    channels: Literal[1]
    encoding: Literal["pcm_s16le"]
    language: None = None
    client_token: str | None = Field(default=None, min_length=32, max_length=128)
    broadcast_id: str | None = Field(default=None, max_length=128)
    publisher_token: str | None = Field(default=None, max_length=128)

class Control(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    type: Literal["stop", "cancel"]

MESSAGES = {
    "busy": "已有一个识别会话正在进行，请先结束它。",
    "not_ready": "模型尚未就绪，请稍后重试或运行环境检查。",
    "invalid_start": "音频会话配置无效，请刷新页面后重试。",
    "invalid_audio": "收到的音频格式无效，识别已停止。",
    "invalid_control": "会话控制消息无效，识别已停止。",
    "backlog_limit": "处理暂时跟不上收音，已停止接收并处理剩余内容。",
    "inference_failed": "本次识别遇到错误，请重新开始；持续出现时请运行环境检查。",
    "origin_denied": "此页面无权连接本机识别服务。",
    "too_many_speakers": "检测到超过两人同时讲话，该片段无法分别转写。",
}

def notice(kind: str, code: str) -> dict:
    return {"type": kind, "code": code, "message": MESSAGES[code]}
