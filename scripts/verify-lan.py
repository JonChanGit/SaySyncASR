"""Verify LAN listeners, public profile and the project CA without changing trust."""
import http.client,ssl,json,plistlib,stat
from qwen_asr_server.network import lan_addresses
from qwen_asr_server.lan_tls import DIRECTORY
context=ssl.create_default_context(cafile=str(DIRECTORY/'ca.crt'))
profile=plistlib.loads((DIRECTORY/'qwen-asr.mobileconfig').read_bytes())
assert len(profile['PayloadContent'])==1 and profile['PayloadContent'][0]['PayloadType']=='com.apple.security.root'
assert profile['PayloadContent'][0]['PayloadContent']==(DIRECTORY/'ca.cer').read_bytes()
assert stat.S_IMODE((DIRECTORY/'ca.key').stat().st_mode)==0o600
assert stat.S_IMODE((DIRECTORY/'server.key').stat().st_mode)==0o600
for address in lan_addresses():
 for port in [5173,5174]:
  c=http.client.HTTPSConnection(address,port,context=context,timeout=5) if port==5174 else http.client.HTTPConnection(address,port,timeout=5)
  c.request('GET','/api/v1/health');r=c.getresponse();d=json.loads(r.read());assert r.status==200 and d['status']=='ready';c.close()
  print(address,port,'TLS chain and IP SAN verified' if port==5174 else 'HTTP ready')
print('iPhone profile contains only public CA; private keys remain project-local with mode 600')
