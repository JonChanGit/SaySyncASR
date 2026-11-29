"""Project-local LAN CA and leaf certificate. Never installs trust on any device."""
from __future__ import annotations
import ipaddress
import os
import plistlib
import shutil
import subprocess
import uuid
from .config import ROOT
from .network import server_hosts

DIRECTORY=ROOT/'runtime/tls'

def run(*args):
    subprocess.run([shutil.which('openssl') or 'openssl',*map(str,args)],check=True,
                   stdout=subprocess.DEVNULL,stderr=subprocess.PIPE)

def generate():
    DIRECTORY.mkdir(parents=True,exist_ok=True);DIRECTORY.chmod(0o700)
    ca,key=DIRECTORY/'ca.crt',DIRECTORY/'ca.key'
    if ca.exists()!=key.exists():raise RuntimeError('局域网CA文件不完整，请先检查runtime/tls，避免更换已经信任的CA。')
    if not ca.exists():
        config=DIRECTORY/'ca.cnf'
        config.write_text('[req]\nprompt=no\ndistinguished_name=dn\nx509_extensions=ca_ext\n[dn]\nCN=Qwen ASR LAN Test CA\n[ca_ext]\nbasicConstraints=critical,CA:TRUE,pathlen:0\nkeyUsage=critical,keyCertSign,cRLSign\nsubjectKeyIdentifier=hash\n')
        run('req','-new','-x509','-newkey','rsa:3072','-nodes','-sha256','-days','3650',
            '-keyout',key,'-out',ca,'-config',config)
    key.chmod(0o600)
    run('x509','-in',ca,'-checkend','0','-noout')
    names=[]
    for host in sorted(server_hosts()):
        try:ipaddress.ip_address(host);names.append('IP:'+host)
        except ValueError:names.append('DNS:'+host)
    leaf_config=DIRECTORY/'server.cnf'
    leaf_config.write_text('[req]\nprompt=no\ndistinguished_name=dn\nreq_extensions=server_ext\n[dn]\nCN=Qwen ASR LAN\n[server_ext]\nbasicConstraints=critical,CA:FALSE\nkeyUsage=critical,digitalSignature,keyEncipherment\nextendedKeyUsage=serverAuth\nsubjectAltName='+','.join(names)+'\n')
    leaf_key=DIRECTORY/'server.key'
    run('req','-new','-newkey','rsa:2048','-nodes','-sha256','-keyout',leaf_key,
        '-out',DIRECTORY/'server.csr','-config',leaf_config)
    leaf_key.chmod(0o600)
    run('x509','-req','-in',DIRECTORY/'server.csr','-CA',ca,'-CAkey',key,'-CAcreateserial',
        '-out',DIRECTORY/'server.crt','-days','180','-sha256','-extfile',leaf_config,'-extensions','server_ext')
    run('x509','-in',ca,'-outform','DER','-out',DIRECTORY/'ca.cer')
    root_payload={'PayloadType':'com.apple.security.root','PayloadVersion':1,
                  'PayloadIdentifier':'local.qwen-asr.lan.root','PayloadUUID':str(uuid.uuid4()).upper(),
                  'PayloadDisplayName':'Qwen ASR LAN Test CA','PayloadContent':(DIRECTORY/'ca.cer').read_bytes()}
    profile={'PayloadType':'Configuration','PayloadVersion':1,'PayloadIdentifier':'local.qwen-asr.lan.profile',
             'PayloadUUID':str(uuid.uuid4()).upper(),'PayloadDisplayName':'Qwen ASR 局域网测试证书',
             'PayloadDescription':'用于信任这台Mac上的Qwen ASR局域网HTTPS收音入口。',
             'PayloadOrganization':'Qwen ASR Local','PayloadContent':[root_payload]}
    (DIRECTORY/'qwen-asr.mobileconfig').write_bytes(plistlib.dumps(profile))
    print('局域网测试证书已生成：',DIRECTORY/'server.crt')
    print('iPhone安装配置：通过网页的“下载iPhone测试证书”获取。')
