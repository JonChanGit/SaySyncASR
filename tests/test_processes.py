import os,socket
import psutil
import pytest
from qwen_asr_server import processes
from qwen_asr_server.config import settings

def test_pid_reuse_and_unrelated_process_are_not_owned():
    own=psutil.Process()
    assert processes.owned({'pid':os.getpid(),'created':own.create_time()-1},'server') is None
    assert processes.owned({'pid':os.getpid(),'created':own.create_time()},'server') is None
    processes.terminate({'pid':os.getpid(),'created':own.create_time()},'server')
    assert own.is_running()

def test_occupied_port_does_not_launch_or_stop_other_processes(tmp_path,monkeypatch):
    with socket.socket() as listener:
        listener.bind(('127.0.0.1',0));listener.listen()
        config=settings();config['port']=listener.getsockname()[1]
        monkeypatch.setattr(processes,'RUNTIME',tmp_path)
        monkeypatch.setattr(processes,'REGISTRY',tmp_path/'processes.json')
        monkeypatch.setattr(processes,'settings',lambda:config)
        monkeypatch.setattr(processes.subprocess,'Popen',lambda *a,**k:pytest.fail('must not spawn on occupied port'))
        with pytest.raises(RuntimeError,match='已被其他进程使用'):processes.start('server')
