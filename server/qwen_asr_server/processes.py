from __future__ import annotations
import fcntl
import http.client
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import time
import uuid
from contextlib import contextmanager
import psutil
from .config import ROOT, settings

RUNTIME=ROOT/'runtime'
REGISTRY=RUNTIME/'processes.json'

@contextmanager
def locked():
    RUNTIME.mkdir(exist_ok=True)
    with (RUNTIME/'processes.lock').open('a') as file:
        fcntl.flock(file,fcntl.LOCK_EX)
        try:yield
        finally:fcntl.flock(file,fcntl.LOCK_UN)

def read():
    try:return json.loads(REGISTRY.read_text())
    except (OSError,ValueError):return {}

def write(value):
    temp=REGISTRY.with_suffix('.tmp')
    temp.write_text(json.dumps(value,indent=2)+'\n');temp.replace(REGISTRY)

def owned(record,component):
    try:
        proc=psutil.Process(record['pid'])
        if abs(proc.create_time()-record['created'])>.001:return None
        args=proc.cmdline()
        valid=('qwen_asr_server.cli' in args and 'serve' in args) if component=='server' else any(str(ROOT/'clients/web/node_modules/vite/bin/vite.js')==arg for arg in args)
        return proc if valid and proc.status()!=psutil.STATUS_ZOMBIE else None
    except (psutil.Error,KeyError,ValueError):return None

def health(port):
    connection=http.client.HTTPConnection('127.0.0.1',port,timeout=2)
    try:
        connection.request('GET','/api/v1/health');response=connection.getresponse()
        return json.loads(response.read())
    finally:connection.close()

def available(port,host="0.0.0.0"):
    import ipaddress
    from .network import server_hosts
    addresses={host}
    if host=="0.0.0.0":
        for address in server_hosts():
            try:
                if ipaddress.ip_address(address).version==4:addresses.add(address)
            except ValueError:pass
    # BSD permits wildcard/specific reuse; check the actual interfaces too.
    for address in addresses:
        with socket.socket() as sock:
            sock.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)
            try:sock.bind((address,port));sock.listen(1)
            except OSError as exc:raise RuntimeError(f'端口 {port} 已被其他进程使用；不会自动换端口或停止该进程。') from exc

def terminate(record,component):
    proc=owned(record,component)
    if proc is None:return
    proc.terminate()
    try:proc.wait(timeout=10)
    except psutil.TimeoutExpired:
        if owned(record,component):proc.kill();proc.wait(timeout=5)

def start(component='all'):
    config=settings()
    web=['web','web_https'] if config['web_tls_enabled'] else ['web']
    wanted=['server',*web] if component=='all' else web if component=='web' else [component]
    ports={'server':config['port'],'web':config['web_port'],'web_https':config['web_tls_port']}
    with locked():
        records=read()
        needed=[name for name in wanted if not owned(records.get(name,{}),name)]
        for name in needed:available(ports[name],config['host'])
        if 'server' in needed:
            from .model_store import verify
            if not all(row['ok'] for row in verify()):raise RuntimeError('模型校验未通过，请运行 scripts/doctor.sh。')
        if any(name in needed for name in ['web','web_https']):
            if not (ROOT/'clients/web/dist/index.html').is_file() or not (ROOT/'clients/web/node_modules/vite/bin/vite.js').is_file():
                raise RuntimeError('网页尚未构建，请先运行 scripts/setup.sh。')
            if not shutil.which('node'):raise RuntimeError('未找到 Node.js。')
        if 'web_https' in needed:
            from .lan_tls import DIRECTORY
            if not (DIRECTORY/'server.crt').is_file() or not (DIRECTORY/'server.key').is_file():
                raise RuntimeError('HTTPS证书缺失，请先运行 scripts/setup-lan-tls.sh。')
        started=[]
        try:
            for name in needed:
                token=uuid.uuid4().hex
                env=os.environ.copy();env['PYTORCH_ENABLE_MPS_FALLBACK']='0'
                env['QWEN_ASR_INSTANCE_ID']=token
                env['QWEN_ASR_BACKEND_PORT']=str(config['port']);env['QWEN_ASR_WEB_PORT']=str(ports[name])
                env['QWEN_ASR_BIND_HOST']=config['host']
                from .network import server_hosts
                env['QWEN_ASR_ALLOWED_HOSTS']=','.join(sorted(server_hosts()))
                env['QWEN_ASR_HTTPS']='1' if name=='web_https' else '0'
                env['QWEN_ASR_TLS_CERT']=str(ROOT/'runtime/tls/server.crt')
                env['QWEN_ASR_TLS_KEY']=str(ROOT/'runtime/tls/server.key')
                if name=='server':
                    args=[sys.executable,'-m','qwen_asr_server.cli','serve']
                    cwd=ROOT
                else:
                    args=[shutil.which('node'),str(ROOT/'clients/web/node_modules/vite/bin/vite.js'),'preview','--host',config['host'],'--port',str(ports[name]),'--strictPort','--bypass-lock']
                    cwd=ROOT/'clients/web'
                with (RUNTIME/f'{name}.log').open('a') as log:
                    child=subprocess.Popen(args,cwd=cwd,env=env,stdout=log,stderr=subprocess.STDOUT,start_new_session=True)
                record={'pid':child.pid,'created':psutil.Process(child.pid).create_time(),'instance_id':token}
                records[name]=record;started.append(name);write(records)
                deadline=time.monotonic()+180
                while True:
                    if child.poll() is not None:raise RuntimeError(f'{name} 启动失败，请查看 runtime/{name}.log 或运行 doctor。')
                    try:
                        if name=='server':
                            state=health(config['port'])
                            if state.get('instance_id')==token:
                                if state['status']=='failed':raise RuntimeError('模型加载失败，请运行 doctor 并检查 runtime/server.log。')
                                if state['status']=='ready':break
                        else:
                            with socket.create_connection(('127.0.0.1',ports[name]),timeout=.5):break
                    except (OSError,ValueError,http.client.HTTPException):pass
                    if time.monotonic()>deadline:raise RuntimeError(f'{name} 启动超时。')
                    time.sleep(.25)
        except BaseException:
            for name in reversed(started):
                terminate(records[name],name);records.pop(name,None)
            write(records);raise
        if 'server' in wanted:print(f"服务端已就绪：http://127.0.0.1:{config['port']}")
        from .network import lan_addresses
        if 'web' in wanted:print(f"HTTP网页：http://127.0.0.1:{config['web_port']}")
        if 'web_https' in wanted:print(f"HTTPS网页：https://127.0.0.1:{config['web_tls_port']}")
        for address in lan_addresses():
            print(f"局域网：http://{address}:{config['web_port']}")
            if config['web_tls_enabled']:print(f"iPhone收音：https://{address}:{config['web_tls_port']}")

def stop():
    with locked():
        records=read()
        for name in ['web_https','web','server']:
            if name in records:terminate(records[name],name);records.pop(name,None)
        write(records)
    print('本项目管理的服务已停止。')

def status():
    records=read()
    result={name:bool(owned(records.get(name,{}),name)) for name in ['server','web','web_https']}
    if result['server']:
        try:result['health']=health(settings()['port'])
        except (OSError,ValueError,http.client.HTTPException):result['health']={'status':'unreachable'}
    print(json.dumps(result,ensure_ascii=False,indent=2))
