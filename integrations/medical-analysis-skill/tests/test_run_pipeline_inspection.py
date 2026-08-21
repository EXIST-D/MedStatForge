"""Regression coverage for the standalone execution pipeline's inspection handoff."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from unittest.mock import patch


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "run_pipeline.py"
SPEC = importlib.util.spec_from_file_location("run_pipeline_under_test", SCRIPT)
assert SPEC and SPEC.loader
PIPELINE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(PIPELINE)


def test_execution_bootstraps_inspection_artifacts_in_its_own_run_directory() -> None:
    """The API starts confirmed runs directly from a Skill config, rather than
    from an earlier CLI `inspect` command.  The pipeline must therefore create
    its profile/inventory artifacts before planning figures or final validation.
    """

    input_path = Path("/study/input/analysis.csv")
    run_dir = Path("/study/runs/network-run")

    with patch.object(PIPELINE, "run") as run:
        PIPELINE.ensure_inspection_artifacts(input_path, run_dir)

    run.assert_called_once_with(
        [
            str(PIPELINE.sys.executable),
            str(PIPELINE.SCRIPT_DIR / "inspect_data.py"),
            str(input_path),
            "--output",
            str(run_dir),
        ]
    )
