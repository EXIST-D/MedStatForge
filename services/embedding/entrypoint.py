"""Prepare the local BGE-M3 cache once, then start the private API."""
from __future__ import annotations

import os
import urllib.request
from pathlib import Path

from modelscope import snapshot_download


def _download_main_weight(model_dir: Path) -> None:
    """Resume the only multi-GB file through the reachable HF mirror route."""
    target = model_dir / "pytorch_model.bin"
    partial = model_dir / "pytorch_model.bin.hfpart"
    if target.is_file() and target.stat().st_size > 2_000_000_000:
        return
    offset = partial.stat().st_size if partial.exists() else 0
    request = urllib.request.Request(
        "https://hf-mirror.com/BAAI/bge-m3/resolve/main/pytorch_model.bin?download=true",
        headers={"Range": f"bytes={offset}-"} if offset else {},
    )
    with urllib.request.urlopen(request, timeout=120) as response:
        # A mirror may ignore Range and send HTTP 200.  Appending that response
        # would corrupt a previously resumed partial model file.
        append = offset > 0 and response.status == 206
        if offset and not append:
            offset = 0
        with partial.open("ab" if append else "wb") as output:
            while block := response.read(4 * 1024 * 1024):
                output.write(block)
    partial.replace(target)


def _cached_model_dir(cache: Path, model: str) -> Path | None:
    """Avoid ModelScope network requests on every container restart."""
    candidate = cache / "models" / model.replace("/", "--") / "snapshots" / "master"
    required = ("config.json", "modules.json", "tokenizer.json", "sentencepiece.bpe.model")
    return candidate if all((candidate / item).is_file() for item in required) else None


def main() -> None:
    model = os.getenv("EMBEDDING_MODEL", "BAAI/bge-m3")
    cache = os.getenv("MODELSCOPE_CACHE", "/models/modelscope")
    # SentenceTransformers needs the PyTorch model, tokenizer and the pooling
    # config. Avoid downloading ONNX and demo image assets into the local MVP.
    model_dir = _cached_model_dir(Path(cache), model)
    if model_dir is None:
        model_dir = Path(snapshot_download(
            model,
            cache_dir=cache,
            allow_patterns=[
                "config.json", "config_sentence_transformers.json", "modules.json",
                "sentence_bert_config.json", "tokenizer.json",
                "tokenizer_config.json", "special_tokens_map.json", "sentencepiece.bpe.model",
                "1_Pooling/config.json", "*.txt",
            ],
            max_workers=1,
        ))
    _download_main_weight(model_dir)
    os.execvp("uvicorn", ["uvicorn", "embedding_server:app", "--host", "0.0.0.0", "--port", "8080"])


if __name__ == "__main__":
    main()
