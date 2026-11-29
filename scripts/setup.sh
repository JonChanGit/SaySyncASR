#!/bin/bash
source "$(dirname "$0")/_common.sh"
command -v uv >/dev/null || { echo "请先安装 uv。" >&2; exit 1; }
command -v npm >/dev/null || { echo "请先安装 Node.js 与 npm。" >&2; exit 1; }
uv --native-tls sync --frozen
uv run --frozen --no-sync qwen-asr lan-tls
npm ci --prefix clients/web --no-audit --no-fund --cache "$PROJECT_ROOT/.cache/npm"
npm run build --prefix clients/web
printf '%s\n' '依赖与网页已准备好。首次使用请运行 scripts/download-models.sh，再运行 scripts/start.sh。'
