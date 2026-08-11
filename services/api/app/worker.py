"""Redis consumer for isolated medical-analysis skill runs."""

from __future__ import annotations

import json
import os
from pathlib import Path

import yaml

from sqlalchemy import select

from app.database import DatasetRecord, PlanRecord, RunRecord, SessionLocal, utc_now
from app.queueing import QUEUE_KEY, client
from app.skill_adapter import artifacts, execute, inspect, recommend


storage_root = Path(os.getenv("STORAGE_ROOT", "/tmp/medstatforge"))


def _import_verified_results(output_dir: Path) -> dict[str, object]:
    """Import only the skill's unified result object; never recompute statistics."""
    result_file = output_dir / "analysis_results.json"
    if not result_file.is_file():
        return {}
    if result_file.stat().st_size > 5_000_000:
        raise RuntimeError("统一结果对象超过安全导入上限")
    payload = json.loads(result_file.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise RuntimeError("统一结果对象格式无效")
    return payload


def _mark(run_id: str, *, status: str, message: str, output_path: Path | None = None, results: dict[str, object] | None = None, finished: bool = False) -> None:
    with SessionLocal.begin() as session:
        run = session.get(RunRecord, run_id)
        if run is None:
            return
        run.status = status
        run.message = message[-4000:]
        if output_path:
            run.output_path = str(output_path)
            run.artifacts_json = json.dumps(artifacts(output_path), ensure_ascii=False)
        if results is not None:
            run.results_json = json.dumps(results, ensure_ascii=False)
        if finished:
            run.finished_at = utc_now()


def process_run(run_id: str) -> None:
    with SessionLocal.begin() as session:
        run = session.get(RunRecord, run_id)
        if run is None or run.status != "queued":
            return
        plan = session.get(PlanRecord, run.plan_id)
        if plan is None:
            run.status, run.message, run.finished_at = "failed", "关联分析方案不存在", utc_now()
            return
        run.status, run.message, run.started_at = "running", "医学统计 skill 正在执行", utc_now()
        run_type, project_id, question, dataset_id = run.job_type, plan.project_id, plan.research_question, plan.dataset_id
        config = json.loads(plan.config_json)
        dataset = session.get(DatasetRecord, dataset_id) if dataset_id else None

    output_dir = storage_root / "projects" / project_id / "runs" / run_id
    try:
        if run_type == "recommend":
            if dataset is None:
                raise RuntimeError("推荐任务缺少持久化数据集")
            inventory = inspect(Path(dataset.storage_path), output_dir)
            recommendation = recommend(Path(inventory["profile"]), output_dir, question)
            # A local workbench must be reproducible and must not silently alter
            # its runtime during a later confirmed execution.
            skill_config = recommendation["skill_config"]
            runtime = skill_config.setdefault("runtime", {})
            runtime["auto_install_missing_python_packages"] = False
            runtime["auto_install_missing_packages"] = False
            plan_path = Path(str(recommendation["plan_path"]))
            plan_path.write_text(yaml.safe_dump(skill_config, allow_unicode=True, sort_keys=False), encoding="utf-8")
            with SessionLocal.begin() as session:
                plan = session.get(PlanRecord, run.plan_id)
                if plan is None:
                    raise RuntimeError("推荐完成后分析方案已不存在")
                stored = json.loads(plan.config_json)
                stored.update({"skill_plan_path": recommendation["plan_path"], "skill_config": skill_config, "inspect_profile_path": inventory["profile"]})
                plan.config_json = json.dumps(stored, ensure_ascii=False)
            _mark(run_id, status="completed", message="已完成只读数据盘点与统计建议，等待研究者编辑并确认方案", output_path=output_dir, finished=True)
            return
        if run_type == "execute":
            plan_path = Path(str(config.get("skill_plan_path", "")))
            if not plan_path.is_file():
                raise RuntimeError("尚无已确认的 skill 分析方案；请先完成数据盘点、建议和表单审阅")
            execute(plan_path)
            imported = _import_verified_results(plan_path.parent)
            imported_methods = "、".join(imported) if imported else "统一结果对象"
            artifact_count = len(artifacts(plan_path.parent))
            _mark(run_id, status="completed",
                  message=f"医学统计执行完成；已导入 {imported_methods}，生成 {artifact_count} 个可审计产物",
                  output_path=plan_path.parent, results=imported, finished=True)
            return
        raise RuntimeError(f"未知任务类型：{run_type}")
    except Exception as exc:
        _mark(run_id, status="failed", message=f"{type(exc).__name__}: {exc}", output_path=output_dir if output_dir.exists() else None, finished=True)


def main() -> None:
    queue = client()
    while True:
        item = queue.blpop(QUEUE_KEY, timeout=5)
        if item is None:
            continue
        _, run_id = item
        process_run(run_id)


if __name__ == "__main__":
    main()
