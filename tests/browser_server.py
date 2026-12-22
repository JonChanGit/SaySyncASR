"""Loopback-only browser fixture: real transport with fake, deterministic models."""
from qwen_asr_server import app as module
from qwen_asr_server.config import ROOT
import os
import tomllib
from qwen_asr_server.pipeline import Pipeline
from fakes import VAD
from test_api import FakeEngine

with (ROOT/"config/default.toml").open("rb") as file:
    defaults=tomllib.load(file)

config = {**defaults, 'host':'127.0.0.1', 'port':18180, 'web_port':18173,
          'web_tls_enabled':False, 'broadcast_public_url':os.environ['QWEN_ASR_TEST_PUBLIC_URL']}
module.settings = lambda: config
module.server_hosts = lambda: {'localhost','127.0.0.1','captions.example'}

class BrowserEngine(FakeEngine):
    async def pipeline(self,sid):
        return Pipeline(self.models,sid,config,VAD())

from qwen_asr_server.family import Family
family = Family(':memory:')
if os.environ.get('SAYSYNC_TEST_ACCOUNTS'):
    config['web_tls_enabled']=True
if not os.environ.get('SAYSYNC_TEST_ACCOUNTS'):
    family.db.execute("INSERT INTO users(login,nick,admin) VALUES('demo','演示',1)")
    family.user=lambda req: family.one("SELECT * FROM users")
app = module.create_app(BrowserEngine,family=family)

if __name__ == '__main__':
    import uvicorn
    uvicorn.run(app, host='127.0.0.1', port=18180, access_log=False, log_level='warning')
