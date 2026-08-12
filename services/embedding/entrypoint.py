"""Prepare the local BGE-M3 cache once, then start the private API."""
from __future__ import annotations

import os
import subprocess
import sys

from modelscope import snapshot_download


def main() -> None:
    model = os.getenv("EMBEDDING_MODEL", "BAAI/bge-m3")
    cache = os.getenv("MODELSCOPE_CACHE", "/models/modelscope")
    # SentenceTransformers needs the PyTorch model, tokenizer and the pooling
    # config. Avoid downloading ONNX and demo image assets into the local MVP.
    snapshot_download(
        model,
        cache_dir=cache,
        allow_patterns=[
            "config.json", "config_sentence_transformers.json", "modules.json",
            "pytorch_model.bin", "sentence_bert_config.json", "tokenizer.json",
            "tokenizer_config.json", "special_tokens_map.json", "sentencepiece.bpe.model",
            "1_Pooling/config.json", "*.txt",
        ],
        # ModelScope's public endpoint is more reliable on a single connection
        # in WSL/Docker networks; retries can resume its ``.incomplete`` file.
        max_workers=1,
    )
    os.execvp("uvicorn", ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8080"])


if __name__ == "__main__":
    main()
