#!/bin/bash
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd -P)"
printf '%s\n' '两人现场验证（阶段一）：正文只显示在本终端，不写入文件。' '模型预热后输入 START 并回车才开始；A、B按屏幕提示依次讲话、同时讲话、再轮流讲话。' '请核对：A/B返回时编号是否一致；重叠时是否出现两份不同且正确的文字。' '这个探针不是最终网页，短重叠和不足4秒尾部尚不处理。'
"$SCRIPT_DIR/live-probe.sh" --seconds 48 --device mps --show-text --ready-prompt --guided-two
printf '%s\n' '测试结束。请向 Codex 反馈：编号是否稳定、重叠内容是否正确。此后可关闭终端窗口。'
read -r -p '按回车退出。' _
