#!/usr/bin/env python3
"""Run actual HTTP/WS + browser broadcast checks against isolated fake models."""
import os
import math
import struct
import wave
from pathlib import Path
import socket
import subprocess
import sys
import time
import urllib.request

ROOT=Path(__file__).resolve().parents[1]

def main():
    for port in (18180,18173):
        with socket.socket() as sock:
            sock.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)
            try:sock.bind(('127.0.0.1',port));sock.listen(1)
            except OSError:raise SystemExit(f'测试端口 {port} 已占用；未停止其他进程。')
    audio=ROOT/'.cache/broadcast-test-tone.wav'
    audio.parent.mkdir(exist_ok=True)
    with wave.open(str(audio),'wb') as wav:
        wav.setnchannels(1);wav.setsampwidth(2);wav.setframerate(16000)
        wav.writeframes(b''.join(struct.pack('<h',int(9000*math.sin(2*math.pi*440*i/16000))) for i in range(16000*30)))
    env={**os.environ,'PYTHONPATH':os.pathsep.join([str(ROOT/'server'),str(ROOT/'tests')]),
         'QWEN_ASR_BACKEND_PORT':'18180','QWEN_ASR_WEB_PORT':'18173','QWEN_ASR_BIND_HOST':'127.0.0.1',
         'QWEN_ASR_ALLOWED_HOSTS':'localhost,127.0.0.1,captions.example',
         'QWEN_ASR_TEST_BASE_URL':'http://127.0.0.1:18173','QWEN_ASR_TEST_PUBLIC_URL':'http://captions.example:18173','QWEN_ASR_TEST_AUDIO':str(audio),
         'PLAYWRIGHT_BROWSERS_PATH':str(ROOT/'.cache/playwright')}
    processes=[]
    try:
        for args in ([sys.executable,str(ROOT/'tests/browser_server.py')],
                     ['node',str(ROOT/'clients/web/node_modules/vite/bin/vite.js'),'preview','--strictPort','--outDir',os.environ.get('SAYSYNC_TEST_DIST','dist')]):
            processes.append(subprocess.Popen(args,cwd=ROOT if args[0]==sys.executable else ROOT/'clients/web',env=env,
                                              stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL))
        deadline=time.monotonic()+30
        for url in ('http://127.0.0.1:18180/api/v1/health','http://127.0.0.1:18173/'):
            while True:
                if any(p.poll() is not None for p in processes):raise RuntimeError('隔离测试服务启动失败。')
                try:
                    with urllib.request.urlopen(url,timeout=1) as response:
                        if response.status==200:break
                except OSError:pass
                if time.monotonic()>deadline:raise RuntimeError('隔离测试服务启动超时。')
                time.sleep(.1)
        return subprocess.call(['npm','run','test:browser','--',*(sys.argv[1:] or ['broadcast.spec.ts'])],cwd=ROOT/'clients/web',env=env)
    finally:
        audio.unlink(missing_ok=True)
        for p in reversed(processes):
            if p.poll() is None:
                p.terminate()
                try:p.wait(timeout=5)
                except subprocess.TimeoutExpired:p.kill();p.wait()

if __name__=='__main__':raise SystemExit(main())
