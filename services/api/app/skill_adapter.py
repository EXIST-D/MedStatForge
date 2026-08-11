"""Subprocess adapter for the independently developed medical-analysis skill.

The adapter intentionally exposes all five phases.  Only inspect/recommend run
without a confirmed plan; execute calls the upstream pipeline exactly as-is.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import yaml


def skill_root() -> Path:
    return Path(os.getenv("MEDICAL_SKILL_ROOT", "/opt/medical-skill"))


def _script(name: str) -> str:
    path = skill_root() / "scripts" / name
    if not path.is_file():
        raise RuntimeError(f"医学统计 skill 脚本不可用：{path}")
    return str(path)


def _invoke(arguments: list[str], cwd: Path) -> str:
    completed = subprocess.run(arguments, cwd=cwd, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=3600, check=False)
    if completed.returncode != 0:
        raise RuntimeError(completed.stdout[-4000:] or f"skill command exited {completed.returncode}")
    return completed.stdout


def inspect(dataset_path: Path, output_dir: Path) -> dict[str, Any]:
    output_dir.mkdir(parents=True, exist_ok=True)
    output = _invoke([sys.executable, _script("inspect_data.py"), str(dataset_path), "--output", str(output_dir)], output_dir)
    return {"stdout": output, "profile": str(output_dir / "data_profile.json")}


def recommend(profile_path: Path, output_dir: Path, question: str) -> dict[str, Any]:
    plan_path = output_dir / "analysis_plan.yml"
    output = _invoke([sys.executable, _script("recommend_analysis.py"), "--profile", str(profile_path), "--output", str(plan_path), "--research-question", question], output_dir)
    return {"stdout": output, "plan_path": str(plan_path), "skill_config": yaml.safe_load(plan_path.read_text(encoding="utf-8"))}


def confirm(plan_path: Path, confirmed_by: str) -> dict[str, Any]:
    output = _invoke([sys.executable, _script("confirm_plan.py"), str(plan_path), "--confirmed-by", confirmed_by], plan_path.parent)
    return {"stdout": output, "skill_config": yaml.safe_load(plan_path.read_text(encoding="utf-8"))}


def execute(plan_path: Path) -> str:
    return _invoke([sys.executable, _script("run_pipeline.py"), "--config", str(plan_path)], plan_path.parent)


def artifacts(output_dir: Path) -> list[dict[str, object]]:
    return [{"path": str(path.relative_to(output_dir)), "bytes": path.stat().st_size} for path in sorted(output_dir.rglob("*")) if path.is_file()]
