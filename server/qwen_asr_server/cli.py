from __future__ import annotations
import argparse
import json
import platform
import sys
from .config import ROOT

def main():
    parser = argparse.ArgumentParser(prog="qwen-asr", description="Local microphone ASR, web service and verification tools")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("download-models")
    commands.add_parser("serve")
    commands.add_parser("lan-tls")
    launcher=commands.add_parser("start")
    launcher.add_argument("--component",choices=["all","server","web"],default="all")
    commands.add_parser("stop")
    commands.add_parser("status")
    doctor = commands.add_parser("doctor")
    doctor.add_argument("--deep", action="store_true", help="Verify weight SHA256 hashes")
    bench = commands.add_parser("benchmark")
    bench.add_argument("--source",choices=["public","microphone"],default="public")
    bench.add_argument("--seconds",type=float,default=4)
    bench.add_argument("--repeat",type=int,default=3)
    bench.add_argument("--device",choices=["cpu","mps"],default="cpu")
    bench.add_argument("--threads",type=int,default=4)
    bench.add_argument("--report")
    bench.add_argument("--separation-only", action="store_true", help="Measure separation before other weights finish downloading")
    commands.add_parser("devices")
    live = commands.add_parser("live-probe", help="Stage-one microphone console probe, not final service")
    live.add_argument("--seconds",type=float,default=60)
    live.add_argument("--device",choices=["cpu","mps"],default="mps")
    live.add_argument("--ready-prompt",action="store_true")
    live.add_argument("--guided-two",action="store_true")
    live.add_argument("--show-text",action="store_true",help="Display text only in console; do not redirect output")
    args = parser.parse_args()
    if args.command == "lan-tls":
        from .lan_tls import generate
        generate()
    elif args.command == "serve":
        from .config import settings, runtime_environment
        runtime_environment()
        from .app import create_app
        import uvicorn
        config=settings()
        uvicorn.run(create_app(),proxy_headers=False,host=config["host"],port=config["port"],access_log=False,
                    log_level="warning",ws_max_size=65536,timeout_graceful_shutdown=5)
    elif args.command in ("start","stop","status"):
        from . import processes
        try:
            if args.command == "start":processes.start(args.component)
            elif args.command == "stop":processes.stop()
            else:processes.status()
        except (RuntimeError,OSError) as exc:
            print(str(exc),file=sys.stderr)
            sys.exit(1)
    elif args.command == "download-models":
        from .model_store import download
        download()
    elif args.command == "doctor":
        from .model_store import verify
        import mlx.core as mx
        import torch
        import sounddevice as sd
        results = verify(args.deep)
        print(json.dumps({"python":platform.python_version(), "arch":platform.machine(),
              "metal":mx.metal.is_available(), "mps":torch.backends.mps.is_available(),
              "input_devices":[d["name"] for d in sd.query_devices() if d["max_input_channels"]>0],
              "models":results, "stage":"engineering", "service_available":True},ensure_ascii=False,indent=2))
        if not all(r["ok"] for r in results):
            sys.exit(1)
    elif args.command == "live-probe":
        if not 4 <= args.seconds <= 300:
            parser.error("live-probe seconds must be 4..300")
        from .live_probe import run
        run(args.seconds,args.device,args.show_text,args.ready_prompt,args.guided_two)
    elif args.command == "devices":
        import sounddevice as sd
        print(sd.query_devices())
    elif args.command == "benchmark":
        if not 1 <= args.seconds <= 15 or not 1 <= args.repeat <= 100 or not 1 <= args.threads <= 14:
            parser.error("seconds must be 1..15; repeat 1..100; threads 1..14")
        from .benchmark import run
        result=run(args.source,args.seconds,args.repeat,args.device,args.threads,args.report,args.separation_only)
        print(json.dumps(result,ensure_ascii=False,indent=2))
        if result["gate"].startswith("failed"):

            sys.exit(2)

if __name__ == "__main__":
    main()
