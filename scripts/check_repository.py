#!/usr/bin/env python3
"""Check tracked content using only Git and the Python standard library.

Findings report locations and rule names, never matched private values.
Optional private_literals JSON belongs in an ignored local directory.
"""
from __future__ import annotations
import argparse
import ipaddress
import json
from pathlib import Path, PurePosixPath
import re
import subprocess
import sys
from urllib.parse import urlsplit

TEXT_RULES = {
    'personal-absolute-path': re.compile(r'/(?:Users|Volumes|home)/[^\s`"<>]+'),
    'personal-windows-path': re.compile(r'[A-Za-z]:[\\/](?:Users|Documents and Settings)[\\/][^\s`"<>]+'),
    'device-domain': re.compile(r'\b[a-z0-9][a-z0-9.-]*\.(?:home\.arpa|local)\b', re.I),
    'private-key-block': re.compile(r'-----BEGIN (?:RSA |EC |OPENSSH |DSA |ENCRYPTED )?PRIVATE KEY-----'),
    'access-token': re.compile(r'\b(?:hf_[A-Za-z0-9]{20,}|(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|sk-[A-Za-z0-9_-]{20,}|AKIA[0-9A-Z]{16})\b'),
}
IPV4 = re.compile(r'(?<![\w.])(?:\d{1,3}\.){3}\d{1,3}(?![\w.])')
DOCUMENTATION = tuple(ipaddress.ip_network(n) for n in ('192.0.2.0/24','198.51.100.0/24','203.0.113.0/24'))
PRIVATE_SUFFIXES = {'.key','.pem','.p12','.pfx','.safetensors','.pt','.pth','.ckpt','.onnx','.bin','.wav','.mp3','.m4a','.flac','.ogg','.opus','.log','.bundle','.sqlite','.sqlite3','.db','.npy','.npz'}


def protected_path(name: str) -> bool:
    path=PurePosixPath(name)
    if name=='runtime/.gitkeep':return False
    if name=='config/local.toml':return True
    if any(part in {'.venv','.cache','node_modules','__pycache__','.pytest_cache'} for part in path.parts):return True
    if path.parts and path.parts[0]=='runtime':return True
    if name.startswith('clients/web/dist/'):return True
    if (path.name=='.env' or path.name.startswith('.env.')) and path.name!='.env.example':return True
    return path.suffix.lower() in PRIVATE_SUFFIXES


def dependency_version(text, match):
    """Four-part package versions are not host addresses; never exempt URL hosts."""
    line=text[text.rfind('\n',0,match.start())+1:text.find('\n',match.end()) if '\n' in text[match.end():] else len(text)]
    if re.fullmatch(r'\s*"?version"?\s*[:=]\s*"[^"]+",?\s*',line):return True
    for url in re.finditer(r'https?://[^\s"<>]+',text):
        if url.start()<=match.start()<url.end():
            parsed=urlsplit(url.group())
            # Only artifact paths from public package registries; not hostname/credentials/query.
            path_start=url.start()+len(parsed.scheme)+3+len(parsed.netloc)
            return parsed.hostname in {'files.pythonhosted.org','registry.npmjs.org'} and path_start<=match.start()<path_start+len(parsed.path)
    return False


def findings(text: str, private_literals: list[str], lockfile=False) -> set[str]:
    result={rule for rule,pattern in TEXT_RULES.items() if pattern.search(text)}
    for match in IPV4.finditer(text):
        if lockfile and dependency_version(text,match):continue
        try:address=ipaddress.ip_address(match.group())
        except ValueError:continue
        if not (address.is_loopback or address.is_unspecified or any(address in network for network in DOCUMENTATION)):
            result.add('non-example-ip-address')
    if any(value and value in text for value in private_literals):result.add('private-local-value')
    return result


def git(root: Path, *args: str) -> bytes:
    return subprocess.check_output(['git',*args],cwd=root,stderr=subprocess.PIPE)


def inspect(name: str, content: bytes, literals: list[str]) -> list[tuple[str,str]]:
    result=[(name,'protected-file')] if protected_path(name) else []
    if b'\0' not in content:
        text=content.decode('utf-8',errors='replace')
        result.extend((name,rule) for rule in sorted(findings(text,literals,name in {'uv.lock','clients/web/package-lock.json','package-lock.json'})))
    return result


def audit(root: Path, staged=False, history=False, ref='--all', literals=None):
    literals=literals or []
    problems=[]
    names=git(root,'ls-files','-z').decode().split('\0')
    for name in filter(None,names):
        path=root/name
        if staged:
            data=git(root,'show',f':{name}')
        elif path.is_symlink():
            problems.append((name,'tracked-symlink'));continue
        elif path.is_file():data=path.read_bytes()
        else:continue
        problems.extend(inspect(name,data,literals))
    if history:
        commits=git(root,'rev-list',ref).decode().splitlines()
        visited=set()
        for commit in commits:
            metadata=git(root,'show','-s','--format=%an%n%ae%n%cn%n%ce%n%B',commit).decode(errors='replace')
            problems.extend(('commit-metadata',rule) for rule in sorted(findings(metadata,literals)))
            for entry in filter(None,git(root,'ls-tree','-r','-z',commit).split(b'\0')):
                meta,name=entry.split(b'\t',1);mode,kind,oid=meta.decode().split()
                name=name.decode()
                if mode in {'120000','160000'}:
                    problems.append((name,'tracked-link-or-submodule'));continue
                if protected_path(name):problems.append((name,'protected-history-file'))
                if oid not in visited and kind=='blob':
                    visited.add(oid)
                    problems.extend(inspect(name,git(root,'cat-file','blob',oid),literals))
    return sorted(set(problems))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root',type=Path,default=Path(__file__).resolve().parents[1])
    parser.add_argument('--staged',action='store_true',help='Read the index, not working-copy content.')
    parser.add_argument('--history',action='store_true',help='Also inspect reachable commits and blobs.')
    parser.add_argument('--ref',default='--all',help='History ref to inspect (default: all refs).')
    parser.add_argument('--private-patterns',type=Path,help='Ignored JSON containing private_literals; values are never printed.')
    args=parser.parse_args()
    try:
        literals=[]
        if args.private_patterns:
            literals=json.loads(args.private_patterns.read_text())['private_literals']
            if not isinstance(literals,list) or not all(isinstance(v,str) for v in literals):raise ValueError('Invalid private rule format.')
        problems=audit(args.root.resolve(),args.staged,args.history,args.ref,literals)
    except (OSError,ValueError,KeyError,subprocess.CalledProcessError):
        print('Repository check could not complete. Check Git state and local rule format.',file=sys.stderr)
        return 2
    for name,rule in problems:print(f'{name}: {rule}')
    if problems:
        print(f'Repository check failed: {len(problems)} finding(s). Matched values are not printed.')
        return 1
    print('Repository check passed: no protected files or local/private information detected in inspected content.')
    return 0

if __name__=='__main__':raise SystemExit(main())
