from qwen_asr_server.network import origin_allowed
from qwen_asr_server.config import settings

def test_origin_must_match_an_actual_server_address_scheme_and_port():
    config=settings();hosts={'localhost','192.0.2.10'}
    assert origin_allowed('http://192.0.2.10:5173',config,hosts)
    assert origin_allowed('https://192.0.2.10:5174',config,hosts)
    for value in [None,'null','http://other.example:5173','http://192.0.2.10:9999',
                  'http://192.0.2.10:5173/','http://user@192.0.2.10:5173',
                  'http://192.0.2.10:5173?x=1','http://192.0.2.10.evil:5173',
                  'http://192.0.2.10:bad']:
        assert not origin_allowed(value,config,hosts)
