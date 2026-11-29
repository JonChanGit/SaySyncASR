#!/bin/bash
source "$(dirname "$0")/_common.sh"
exec uv run --frozen --no-sync qwen-asr start --component server "$@"
