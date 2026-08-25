"""Explicit, resumable local visual-model prewarm task.

This is deliberately separate from the upload path: a user can run it in a
maintenance window without making a private document wait for model downloads.
The resulting model weights remain in the Docker-owned ``vision_model_cache``
volume and are consumed by the regular local-only vision service.
"""

from __future__ import annotations

import os
import sys

from vision_server import _load_captioner, _load_classifier


def main() -> int:
    if os.getenv("VISION_ALLOW_MODEL_DOWNLOAD", "false").lower() != "true":
        print("Set VISION_ALLOW_MODEL_DOWNLOAD=true to run the local model prewarm task.")
        return 2

    captioner = _load_captioner()
    classifier = _load_classifier()
    missing = [name for name, value in (("caption", captioner), ("classifier", classifier)) if value is None]
    if missing:
        print(f"Local vision prewarm incomplete: {', '.join(missing)}", file=sys.stderr)
        return 1
    print("Local visual caption and CLIP classification models are ready in vision_model_cache.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
