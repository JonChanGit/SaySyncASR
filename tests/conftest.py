"""Tests must not read a developer's ignored deployment configuration."""
from pathlib import Path
import shutil
import pytest
from qwen_asr_server import config

SOURCE_ROOT=Path(__file__).resolve().parents[1]

@pytest.fixture(autouse=True)
def isolated_project_settings(tmp_path,monkeypatch):
    project=tmp_path/'project'
    (project/'config').mkdir(parents=True)
    text=(SOURCE_ROOT/'config/default.toml').read_text()
    # An explicit, test-only broadcast address; production defaults stay unconfigured.
    text=text.replace('broadcast_public_url = ""','broadcast_public_url = "http://captions.example:5173"')
    (project/'config/default.toml').write_text(text)
    shutil.copyfile(SOURCE_ROOT/'config/models.toml',project/'config/models.toml')
    monkeypatch.setattr(config,'ROOT',project)
