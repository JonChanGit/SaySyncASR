from __future__ import annotations
import os
import tomllib
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

@dataclass(frozen=True)
class ModelSpec:
    key: str
    repo: str
    revision: str
    required: tuple[str, ...]
    path: Path

def settings() -> dict:
    with (ROOT / "config/default.toml").open("rb") as f:
        result = tomllib.load(f)
    local = ROOT / "config/local.toml"
    if local.exists():
        with local.open("rb") as f:
            overrides = tomllib.load(f)
        unknown = set(overrides) - set(result)
        if unknown:
            raise ValueError(f"Unknown configuration keys: {sorted(unknown)}")
        result.update(overrides)
    return result

def models() -> dict[str, ModelSpec]:
    with (ROOT / "config/models.toml").open("rb") as f:
        registry = tomllib.load(f)
    root = Path(settings()["model_root"]).expanduser()
    if not root.is_absolute():
        root = ROOT / root
    return {key: ModelSpec(key, val["repo"], val["revision"], tuple(val["required"]), root / val["repo"]) for key, val in registry.items()}

def runtime_environment() -> None:
    # Model download is a separate explicit command. Inference must stay offline.
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["TRANSFORMERS_OFFLINE"] = "1"
    os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"
    os.environ["HF_HOME"] = str(ROOT / ".cache/huggingface")
    os.environ["TOKENIZERS_PARALLELISM"] = "false"
    os.environ["PYTORCH_ENABLE_MPS_FALLBACK"] = "0"

def require_model(spec: ModelSpec) -> Path:
    missing = [name for name in spec.required if not (spec.path / name).is_file() or (spec.path / name).stat().st_size == 0]
    if missing:
        raise FileNotFoundError(f"{spec.key}: missing model files in {spec.path}: {', '.join(missing)}. Run scripts/download-models.sh.")
    return spec.path
