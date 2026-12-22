from fakes import signed_app
from pathlib import Path
import shutil
import tomllib
from fastapi.testclient import TestClient
from qwen_asr_server import config, app as app_module
from test_api import FakeEngine, ORIGIN, START, until_complete

SOURCE=Path(__file__).resolve().parents[1]


def public_project(tmp_path,monkeypatch):
    root=tmp_path/'fresh-checkout';(root/'config').mkdir(parents=True)
    for name in ('default.toml','models.toml'):
        shutil.copyfile(SOURCE/'config'/name,root/'config'/name)
    monkeypatch.setattr(config,'ROOT',root)
    return root


def test_fresh_checkout_uses_relative_models_and_optional_broadcast(tmp_path,monkeypatch):
    root=public_project(tmp_path,monkeypatch)
    assert config.settings()['model_root']=='.cache/models'
    assert config.settings()['broadcast_public_url']==''
    assert not (root/'config/local.toml').exists()
    for model in config.models().values():
        assert model.path==root/'.cache/models'/model.repo
    with TestClient(signed_app(FakeEngine),base_url='http://127.0.0.1') as client:
        assert client.get('/api/v1/health').json()['status']=='ready'
        state=client.get('/api/v1/broadcast').json()
        assert not state['active'] and 'config/local.toml' in state['configuration_error']
        with client.websocket_connect('ws://127.0.0.1/api/v1/realtime',headers=ORIGIN) as ws:
            ws.send_json(START);assert ws.receive_json()['type']=='ready'
            ws.send_json({'type':'stop'});assert until_complete(ws)[-1]['type']=='completed'


def test_private_overrides_and_unknown_keys(tmp_path,monkeypatch):
    root=public_project(tmp_path,monkeypatch)
    defaults=tomllib.loads((root/'config/default.toml').read_text())
    local=root/'config/local.toml'
    local.write_text('model_root = "custom-models"\nbroadcast_public_url = "https://captions.example"\n')
    result=config.settings()
    assert result['model_root']=='custom-models' and result['broadcast_public_url']=='https://captions.example'
    assert all(result[k]==v for k,v in defaults.items() if k not in {'model_root','broadcast_public_url'})
    assert all(m.path.is_relative_to(root/'custom-models') for m in config.models().values())
    local.write_text('unknown_setting = true\n')
    import pytest
    with pytest.raises(ValueError,match='Unknown configuration keys'):config.settings()
