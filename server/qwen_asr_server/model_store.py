from __future__ import annotations
import hashlib
import json
import os
import uuid
from pathlib import Path
from .config import ROOT, models, require_model

MANIFEST = ".qwen-asr-manifest.json"

def digest(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(8 * 1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()

def download(selected: list[str] | None = None) -> None:
    os.environ.setdefault("HF_HOME", str(ROOT / ".cache/huggingface"))
    os.environ.setdefault("HF_XET_CHUNK_CACHE_SIZE_BYTES", "0")
    from huggingface_hub import snapshot_download
    for key, spec in models().items():
        if selected and key not in selected:
            continue
        print(f"Downloading {key}: {spec.repo}@{spec.revision}", flush=True)
        snapshot_download(repo_id=spec.repo, revision=spec.revision, local_dir=spec.path,
                          max_workers=4, ignore_patterns=["example*.wav", "example*.flac"])
        require_model(spec)
        inventory = {str(f.relative_to(spec.path)): {"size": f.stat().st_size, "sha256": digest(f)}
                     for f in spec.path.rglob("*") if f.is_file() and ".cache" not in f.relative_to(spec.path).parts and not f.name.startswith(MANIFEST)}
        temp = spec.path / (MANIFEST + "." + uuid.uuid4().hex + ".tmp")
        temp.write_text(json.dumps({"repo": spec.repo, "revision": spec.revision, "files": inventory}, indent=2) + "\n")
        temp.replace(spec.path / MANIFEST)
        print(f"Verified {key}: {spec.path}", flush=True)

def verify(deep: bool = False) -> list[dict]:
    results = []
    for key, spec in models().items():
        try:
            require_model(spec)
            manifest = json.loads((spec.path / MANIFEST).read_text())
            if manifest["repo"] != spec.repo or manifest["revision"] != spec.revision:
                raise ValueError("model revision differs from registry")
            if not set(spec.required).issubset(manifest["files"]):
                raise ValueError("manifest does not cover all required files")
            for name, info in manifest["files"].items():
                f = spec.path / name
                if f.stat().st_size != info["size"] or (deep and digest(f) != info["sha256"]):
                    raise ValueError(f"integrity check failed: {name}")
            results.append({"model": key, "ok": True})
        except (OSError, ValueError, KeyError) as exc:
            results.append({"model": key, "ok": False, "error": str(exc)})
    return results
