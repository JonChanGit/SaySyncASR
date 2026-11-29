"""Black-box checks of public source auditing; unsafe strings are synthetic."""
import json
from pathlib import Path
import subprocess
import sys

SCRIPT=Path(__file__).resolve().parents[1]/'scripts/check_repository.py'


def run_git(root,*args):
    return subprocess.run(['git',*args],cwd=root,check=True,stdout=subprocess.PIPE,stderr=subprocess.PIPE)


def repo(tmp_path):
    root=tmp_path/'repo';root.mkdir()
    run_git(root,'init','-b','main')
    run_git(root,'config','user.name','Example')
    run_git(root,'config','user.email','example@users.noreply.github.com')
    return root


def check(root,*args):
    return subprocess.run([sys.executable,str(SCRIPT),'--root',str(root),*args],capture_output=True,text=True)


def test_safe_examples_versions_and_runtime_placeholder(tmp_path):
    root=repo(tmp_path)
    (root/'README.md').write_text('http://192.0.2.10:5173 https://captions.example 127.0.0.1 0.0.0.0')
    (root/'runtime').mkdir();(root/'runtime/.gitkeep').touch()
    version='.'.join(['12','8','4','1'])
    (root/'uv.lock').write_text(f'version = "{version}"\nurl = "https://files.pythonhosted.org/packages/tool-{version}.whl"\n')
    run_git(root,'add','README.md','runtime/.gitkeep','uv.lock')
    assert check(root).returncode==0


def test_private_content_and_protected_files_are_rejected_without_echo(tmp_path):
    root=repo(tmp_path)
    secret='hf_'+('a'*32)
    personal='/'+ 'Users'+'/example/project'
    address='192.'+'168.40.20'
    (root/'notes.md').write_text(secret+' '+personal+' '+address)
    (root/'config').mkdir();(root/'config/local.toml').write_text('model_root="custom"')
    run_git(root,'add','notes.md','config/local.toml')
    result=check(root)
    assert result.returncode==1
    assert all(v not in result.stdout for v in [secret,personal,address])
    assert 'protected-file' in result.stdout and 'access-token' in result.stdout


def test_staged_content_history_and_private_rules_are_inspected(tmp_path):
    root=repo(tmp_path);target=root/'README.md'
    target.write_text('private-run-marker');run_git(root,'add','README.md')
    run_git(root,'commit','-m','Initial')
    target.write_text('public text');run_git(root,'add','README.md')
    private=tmp_path/'private.json';private.write_text(json.dumps({'private_literals':['private-run-marker']}))
    assert check(root,'--private-patterns',str(private)).returncode==0
    assert check(root,'--history','--private-patterns',str(private)).returncode==1
    target.write_text('hf_'+('b'*32))
    assert check(root,'--staged').returncode==0
    assert check(root).returncode==1


def test_lockfile_does_not_exempt_private_url_hosts(tmp_path):
    root=repo(tmp_path)
    address='10.'+'20.30.40'
    (root/'uv.lock').write_text('url = "http://'+address+'/tool.whl"\n')
    run_git(root,'add','uv.lock')
    assert check(root).returncode==1
