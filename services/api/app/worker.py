"""Redis consumer for isolated medical-analysis skill runs."""

from __future__ import annotations

import json
import os
import csv
from pathlib import Path
from collections.abc import Mapping

import yaml

from sqlalchemy import select

from app.contracts.adapters import dataset_profile_from_legacy
from app.contracts import DataBundleLink, DataBundleMember, VariableConcept
from app.data_bundles import DataBundleError, audit_data_bundle
from app.database import (
    BundleValidationReportRecord, CompositeAnalysisPlanRecord, CompositePlanItemRecord,
    CompositeRunItemRecord, CompositeRunRecord, DataBundleLinkRecord, DataBundleMemberRecord,
    DataBundleRecord, DatasetRecord, PlanRecord, RunRecord, SessionLocal, VariableConceptRecord,
    init_database, utc_now,
)
from app.plan_validation import plan_contract_from_record, plan_hash, validate_plan
from app.queueing import COMPOSITE_PREFIX, QUEUE_KEY, client
from app.skill_adapter import artifacts, execute, inspect, recommend
from app.artifact_versions import record_artifact_version
from app.state_service import persist_project_state
from app.memory_graph import process_memory_graph_syncs
from app.memory_index import process_memory_index_syncs
from app.multimodal_document import process_image_evidence_index_syncs, process_multimodal_outbox
from app.trash_service import process_trash_operations, queue_expired_purges


storage_root = Path(os.getenv("STORAGE_ROOT", "/tmp/medstatforge"))


def _id() -> str:
    from uuid import uuid4
    return str(uuid4())


def _read_result_table(output_dir: Path, relative_path: object) -> list[dict[str, str]]:
    """Read a small, declared result table without touching source data files."""
    if not isinstance(relative_path, str) or not relative_path.lower().endswith(".csv"):
        return []
    root = output_dir.resolve()
    target = (root / relative_path).resolve()
    if root not in target.parents or not target.is_file() or target.stat().st_size > 2_000_000:
        return []
    try:
        with target.open("r", encoding="utf-8-sig", newline="") as handle:
            return [dict(row) for _, row in zip(range(2_000), csv.DictReader(handle))]
    except (OSError, UnicodeError, csv.Error):
        return []


def _normalise_result_modules(payload: dict[str, object], output_dir: Path) -> dict[str, object]:
    """Create the Phase 5 result envelope from skill-generated audit artifacts.

    This is an import adapter, not a statistical computation: values are copied
    only from the skill's verified `analysis_results.json` and declared result
    CSVs. Source data folders are never read.
    """
    sample_modules: dict[str, object] = {}
    model_results: list[dict[str, object]] = []
    effects: list[dict[str, object]] = []
    network_findings: list[dict[str, object]] = []
    diagnostics: list[dict[str, object]] = []
    sensitivity: list[dict[str, object]] = []
    tables: list[str] = []
    figures: list[str] = []
    warnings: list[str] = []
    sample_n: int | None = None
    for module_id, value in payload.items():
        if not isinstance(value, Mapping):
            continue
        module = dict(value)
        sample = module.get("sample")
        if isinstance(sample, Mapping):
            sample_modules[str(module_id)] = dict(sample)
            if sample_n is None:
                for key in ("n_complete", "n_input", "n"):
                    try:
                        sample_n = int(sample[key])
                        break
                    except (KeyError, TypeError, ValueError):
                        continue
        model_results.append({
            "model_id": str(module.get("module_id") or module_id),
            "method": str(module.get("method_id") or module_id),
            "status": str(module.get("status") or "unknown"),
        })
        for item in module.get("diagnostics") or []:
            if isinstance(item, Mapping):
                diagnostics.append({"model_id": str(module_id), **dict(item)})
        for item in module.get("sensitivity_results") or []:
            if isinstance(item, Mapping):
                sensitivity.append({"model_id": str(module_id), **dict(item)})
        warnings.extend(str(item) for item in (module.get("warnings") or []) if item)
        warnings.extend(str(item) for item in (module.get("limitations") or []) if item)
        for table in module.get("tables") or []:
            if not isinstance(table, Mapping):
                continue
            table_id = str(table.get("table_id") or table.get("title") or "result-table")
            tables.append(table_id)
            rows = _read_result_table(output_dir, table.get("csv_path"))
            # Network centrality is a result-level aggregate rather than a
            # regression effect. Preserve it in its own Contract field so the
            # EvidenceMap and Scientific Writing Agent can cite it without
            # mislabelling it as an OR/HR or reading an adjacency/source table.
            if (
                str(module.get("module_id") or module_id) == "network"
                and {"node", "strength"}.issubset(set(table.get("columns") or []))
            ):
                for row in rows:
                    node = str(row.get("node") or "").strip()
                    if not node:
                        continue
                    try:
                        strength = float(row["strength"])
                    except (KeyError, TypeError, ValueError):
                        continue
                    try:
                        bridge_strength = float(row["bridge_strength"])
                    except (KeyError, TypeError, ValueError):
                        bridge_strength = None
                    network_findings.append({
                        "node": node,
                        "strength": strength,
                        "bridge_strength": bridge_strength,
                        "source_table": table_id,
                    })
            for row in rows:
                term = row.get("term") or row.get("variable")
                if not term:
                    continue
                estimate = row.get("odds_ratio") or row.get("hazard_ratio") or row.get("risk_ratio") or row.get("estimate")
                if estimate in (None, ""):
                    continue
                effect_type = "OR" if row.get("odds_ratio") not in (None, "") else "HR" if row.get("hazard_ratio") not in (None, "") else "RR" if row.get("risk_ratio") not in (None, "") else "estimate"
                effects.append({
                    "model_id": str(module.get("module_id") or module_id), "term": str(term), "estimate": estimate,
                    "ci_low": row.get("or_conf_low") or row.get("hr_conf_low") or row.get("rr_conf_low") or row.get("conf_low"),
                    "ci_high": row.get("or_conf_high") or row.get("hr_conf_high") or row.get("rr_conf_high") or row.get("conf_high"),
                    "p_value": row.get("p_value") or row.get("p"), "effect_type": effect_type,
                    "source_table": table_id,
                })
        for figure in module.get("figures") or []:
            if isinstance(figure, Mapping):
                figures.append(str(figure.get("figure_id") or figure.get("title") or "result-figure"))
    sample_summary: dict[str, object] = {"modules": sample_modules}
    if sample_n is not None:
        sample_summary["n"] = sample_n
    return {
        "sample_summary": sample_summary,
        "model_results": model_results,
        "effect_estimates": effects,
        "network_findings": network_findings,
        "diagnostics": diagnostics,
        "sensitivity_results": sensitivity,
        "tables": tables,
        "figures": figures,
        "warnings": warnings,
        "runtime_manifest": "runtime/environment_manifest.json",
    }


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
    # Retain the complete skill payload for existing results pages, while the
    # canonical sub-object gives Agents one stable, result-only Contract.
    payload["_medstatforge_result_bundle"] = _normalise_result_modules(payload, output_dir)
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
        plan = session.get(PlanRecord, run.plan_id)
        if plan is not None:
            record_artifact_version(
                session, project_id=plan.project_id, artifact_type="analysis_run", artifact_id=run.id,
                payload={
                    "run_id": run.id, "plan_id": run.plan_id, "job_type": run.job_type, "status": run.status,
                    "has_output_path": bool(run.output_path), "artifact_count": len(json.loads(run.artifacts_json or "[]")),
                    "has_imported_result_bundle": bool(results),
                },
                metadata={"finished": finished}, reason=f"analysis_run_{status}",
            )
            persist_project_state(session, plan.project_id, reason=f"analysis_run_{status}")


def process_run(run_id: str) -> None:
    with SessionLocal.begin() as session:
        run = session.get(RunRecord, run_id)
        if run is None or run.status != "queued":
            return
        plan = session.get(PlanRecord, run.plan_id)
        if plan is None:
            run.status, run.message, run.finished_at = "failed", "关联分析方案不存在", utc_now()
            return
        if run.job_type == "execute":
            contract = plan_contract_from_record(
                plan_id=plan.id,
                project_id=plan.project_id,
                research_question=plan.research_question,
                dataset_id=plan.dataset_id,
                status=plan.status,
                config_json=plan.config_json,
            )
            dataset = session.get(DatasetRecord, plan.dataset_id) if plan.dataset_id else None
            dataset_profile = None
            if dataset is not None and dataset.project_id == plan.project_id:
                dataset_profile = dataset_profile_from_legacy(
                    json.loads(dataset.profile_json), dataset_id=dataset.id, sha256=dataset.content_sha256,
                )
            validation = validate_plan(contract, dataset_profile)
            current_hash = plan_hash(contract)
            try:
                approval = json.loads(plan.approval_json or "{}")
            except json.JSONDecodeError:
                approval = {}
            review_hash = approval.get("review_packet_hash")
            formal_review = (
                approval.get("schema_version") == "researcher-review/v1"
                and isinstance(review_hash, str)
                and len(review_hash) == 64
                and all(character in "0123456789abcdef" for character in review_hash)
                and {"data_scope", "methods", "risks"}.issubset(set(approval.get("acknowledged_sections") or []))
                and bool(str(approval.get("reviewed_by") or "").strip())
            )
            if (
                plan.status != "confirmed"
                or not validation.valid
                or not plan.approved_hash
                or plan.approved_hash != current_hash
                or plan.plan_hash != current_hash
                or not formal_review
            ):
                run.status = "failed"
                run.message = "执行被安全门拒绝：方案未确认、未通过校验、未完成正式研究者审阅或审批哈希已失效"
                run.finished_at = utc_now()
                # Even a refused execution is a material research decision.
                # Index only the safe status/plan reference, never validation
                # inputs, source rows or skill configuration.
                record_artifact_version(
                    session, project_id=plan.project_id, artifact_type="analysis_run", artifact_id=run.id,
                    payload={
                        "run_id": run.id, "plan_id": run.plan_id, "job_type": run.job_type,
                        "status": run.status, "security_gate": "rejected",
                    },
                    metadata={"finished": True}, reason="analysis_run_security_rejected",
                )
                persist_project_state(session, plan.project_id, reason="analysis_run_security_rejected")
                return
        run.status, run.message, run.started_at = "running", "医学统计 skill 正在执行", utc_now()
        run_type, project_id, question, dataset_id = run.job_type, plan.project_id, plan.research_question, plan.dataset_id
        config = json.loads(plan.config_json)
        dataset = session.get(DatasetRecord, dataset_id) if dataset_id else None
        record_artifact_version(
            session, project_id=project_id, artifact_type="analysis_run", artifact_id=run.id,
            payload={"run_id": run.id, "plan_id": run.plan_id, "job_type": run.job_type, "status": run.status},
            metadata={"worker": "redis"}, reason="analysis_run_started",
        )
        persist_project_state(session, project_id, reason="analysis_run_started")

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
                record_artifact_version(
                    session, project_id=plan.project_id, artifact_type="analysis_plan", artifact_id=plan.id,
                    payload={"plan_id": plan.id, "status": plan.status, "dataset_id": plan.dataset_id,
                             "research_question": plan.research_question, "config": stored},
                    metadata={"source": "worker_recommend"}, reason="plan_recommendation_imported",
                )
                persist_project_state(session, plan.project_id, reason="plan_recommendation_imported")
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


def _worker_bundle_contract(session, bundle: DataBundleRecord) -> tuple[list[DataBundleMember], list[DataBundleLink], list[VariableConcept], dict[str, object], dict[str, Path]]:
    """Rehydrate reviewed metadata and safely repeat the aggregate join audit."""
    member_rows = list(session.scalars(
        select(DataBundleMemberRecord).where(DataBundleMemberRecord.data_bundle_id == bundle.id)
        .order_by(DataBundleMemberRecord.ordinal)
    ))
    members = [DataBundleMember(dataset_id=row.dataset_id, role=row.role, label=row.label, ordinal=row.ordinal) for row in member_rows]
    links = [DataBundleLink(
        link_id=row.id, left_dataset_id=row.left_dataset_id, right_dataset_id=row.right_dataset_id,
        left_key=row.left_key, right_key=row.right_key, cardinality=row.cardinality,
        join_type=row.join_type, time_alignment=row.time_alignment, notes=row.notes,
    ) for row in session.scalars(select(DataBundleLinkRecord).where(DataBundleLinkRecord.data_bundle_id == bundle.id))]
    concepts = [VariableConcept(
        concept_id=row.id, name=row.name, description=row.description,
        bindings=json.loads(row.bindings_json or "[]"),
    ) for row in session.scalars(select(VariableConceptRecord).where(VariableConceptRecord.data_bundle_id == bundle.id))]
    profiles: dict[str, object] = {}
    paths: dict[str, Path] = {}
    for member in members:
        dataset = session.get(DatasetRecord, member.dataset_id)
        if dataset is None or dataset.project_id != bundle.project_id:
            raise DataBundleError("数据包成员已被删除或不属于当前项目")
        profiles[dataset.id] = dataset_profile_from_legacy(
            json.loads(dataset.profile_json or "{}"), dataset_id=dataset.id, sha256=dataset.content_sha256,
        )
        paths[dataset.id] = Path(dataset.storage_path)
    return members, links, concepts, profiles, paths


def _mark_composite(composite_run_id: str, *, status: str, message: str, results: dict[str, object] | None = None, finished: bool = False) -> None:
    with SessionLocal.begin() as session:
        run = session.get(CompositeRunRecord, composite_run_id)
        if run is None:
            return
        run.status = status
        run.message = message[-4000:]
        if results is not None:
            run.result_json = json.dumps(results, ensure_ascii=False)
        if finished:
            run.finished_at = utc_now()
        record_artifact_version(
            session, project_id=run.project_id, artifact_type="composite_run", artifact_id=run.id,
            payload={
                "composite_run_id": run.id, "composite_plan_id": run.composite_plan_id,
                "status": run.status, "item_statuses": [
                    item.status for item in session.scalars(
                        select(CompositeRunItemRecord).where(CompositeRunItemRecord.composite_run_id == run.id)
                    )
                ],
            }, metadata={"finished": finished}, reason=f"composite_run_{status}",
            schema_version="composite-result-bundle/v1",
        )
        persist_project_state(session, run.project_id, reason=f"composite_run_{status}")


def process_composite_run(composite_run_id: str) -> None:
    """Serial, dependency-aware child-run orchestration inside the Worker.

    It deliberately materializes no cross-file merge.  A child plan executes
    against its own reviewed Dataset snapshot, while the DataBundle audit is
    rerun as a privacy-safe integrity gate immediately before dispatch.
    """
    with SessionLocal.begin() as session:
        parent = session.get(CompositeRunRecord, composite_run_id)
        if parent is None or parent.status != "queued":
            return
        plan = session.get(CompositeAnalysisPlanRecord, parent.composite_plan_id)
        if plan is None or plan.status != "confirmed":
            parent.status, parent.message, parent.finished_at = "failed", "组合方案未确认或不存在", utc_now()
            return
        bundle = session.get(DataBundleRecord, plan.data_bundle_id)
        if bundle is None or bundle.project_id != parent.project_id or bundle.status != "locked":
            parent.status, parent.message, parent.finished_at = "failed", "数据包未锁定；拒绝执行组合方案", utc_now()
            return
        try:
            members, links, concepts, profiles, paths = _worker_bundle_contract(session, bundle)
            audit = audit_data_bundle(
                data_bundle_id=bundle.id, project_id=bundle.project_id, members=members, links=links,
                concepts=concepts, profiles=profiles, paths=paths,
            )
            if audit.input_sha256 != bundle.content_sha256 or any(not item.cardinality_valid for item in audit.links):
                raise DataBundleError("数据包运行前连接审计已失效或基数不符合声明")
        except DataBundleError as exc:
            parent.status, parent.message, parent.finished_at = "failed", f"数据包安全门拒绝：{exc}", utc_now()
            record_artifact_version(
                session, project_id=parent.project_id, artifact_type="composite_run", artifact_id=parent.id,
                payload={"composite_run_id": parent.id, "status": "failed", "security_gate": "bundle_audit_rejected"},
                metadata={}, reason="composite_run_security_rejected", schema_version="composite-result-bundle/v1",
            )
            persist_project_state(session, parent.project_id, reason="composite_run_security_rejected")
            return
        parent.status, parent.message, parent.started_at = "running", "正在复核数据包并按依赖顺序执行子方案", utc_now()
        persist_project_state(session, parent.project_id, reason="composite_run_started")

    with SessionLocal() as session:
        parent = session.get(CompositeRunRecord, composite_run_id)
        if parent is None:
            return
        plan_items = list(session.scalars(
            select(CompositePlanItemRecord).where(CompositePlanItemRecord.composite_plan_id == parent.composite_plan_id)
            .order_by(CompositePlanItemRecord.ordinal, CompositePlanItemRecord.id)
        ))
        run_items = {item.composite_plan_item_id: item.id for item in session.scalars(
            select(CompositeRunItemRecord).where(CompositeRunItemRecord.composite_run_id == composite_run_id)
        )}
    pending = {item.id: item for item in plan_items}
    completed: set[str] = set()
    failed: set[str] = set()
    while pending:
        ready = [item for item in pending.values() if set(json.loads(item.depends_on_json or "[]")).issubset(completed | failed)]
        if not ready:
            # Plan creation rejects cycles; this is a defensive durable-state guard.
            for item_id in list(pending):
                with SessionLocal.begin() as session:
                    row = session.get(CompositeRunItemRecord, run_items[item_id])
                    if row:
                        row.status, row.message = "blocked", "依赖图无法解析"
            break
        for item in sorted(ready, key=lambda value: (value.ordinal, value.id)):
            dependencies = set(json.loads(item.depends_on_json or "[]"))
            if dependencies & failed:
                with SessionLocal.begin() as session:
                    row = session.get(CompositeRunItemRecord, run_items[item.id])
                    if row:
                        row.status, row.message = "blocked", "上游子方案失败，未执行依赖子方案"
                failed.add(item.id); pending.pop(item.id, None)
                continue
            with SessionLocal.begin() as session:
                row = session.get(CompositeRunItemRecord, run_items[item.id])
                child_plan = session.get(PlanRecord, item.analysis_plan_id)
                if row is None or child_plan is None:
                    if row:
                        row.status, row.message = "failed", "子方案已被删除"
                    failed.add(item.id); pending.pop(item.id, None)
                    continue
                child = RunRecord(id=_id(), plan_id=child_plan.id, job_type="execute", status="queued", message="由组合方案 Worker 调度")
                session.add(child); session.flush([child])
                row.analysis_run_id, row.status, row.message = child.id, "queued", "已进入受控子运行"
                record_artifact_version(
                    session, project_id=child_plan.project_id, artifact_type="analysis_run", artifact_id=child.id,
                    payload={"run_id": child.id, "plan_id": child.plan_id, "job_type": child.job_type, "status": child.status,
                             "composite_run_id": composite_run_id}, metadata={"composite_plan_item_id": item.id},
                    reason="composite_child_run_queued",
                )
                child_id = child.id
            process_run(child_id)
            with SessionLocal.begin() as session:
                row = session.get(CompositeRunItemRecord, run_items[item.id])
                child = session.get(RunRecord, child_id)
                if row is None or child is None:
                    failed.add(item.id)
                elif child.status == "completed":
                    row.status, row.message = "completed", child.message
                    completed.add(item.id)
                else:
                    row.status, row.message = "failed", child.message
                    failed.add(item.id)
            pending.pop(item.id, None)

    with SessionLocal() as session:
        items = list(session.scalars(select(CompositeRunItemRecord).where(CompositeRunItemRecord.composite_run_id == composite_run_id)))
        statuses = [item.status for item in items]
    if statuses and all(item == "completed" for item in statuses):
        final_status, message = "completed", "全部子方案已完成；请分别审阅并确认结果可比性"
    elif any(item == "completed" for item in statuses):
        final_status, message = "partial", "部分子方案完成；失败或阻塞结果未被包装为完整综合结论"
    else:
        final_status, message = "failed", "没有可用的子运行结果；请查看每项失败原因"
    _mark_composite(
        composite_run_id, status=final_status, message=message,
        results={
            "schema_version": "composite-result-bundle/v1",
            "comparability_limitations": [
                "子运行使用各自确认的数据集与方案快照；跨文件合并或比较必须由研究者另行审阅。",
                "任一子项失败时，父结果只可视为部分完成。",
            ],
            "warnings": ["组合编排不会将患者级中间表写入结果包或审计制品。"],
        }, finished=True,
    )


def main() -> None:
    # API and Worker can start in either order under Compose.  Applying the
    # same forward-only Alembic gate here prevents a queued task from writing
    # an older schema before API startup reaches its own migration boundary.
    init_database()
    queue = client()
    while True:
        item = queue.blpop(QUEUE_KEY, timeout=5)
        if item is None:
            # Projection failures must never block queued statistics. Their
            # own durable Outboxes retry independently while this Worker is
            # otherwise idle.
            process_memory_graph_syncs(limit=12)
            process_memory_index_syncs(limit=12)
            # Local visual evidence has an independent durable outbox. It is
            # intentionally processed here rather than inside the upload HTTP
            # request, so quality/privacy/model work cannot fake progress or
            # block a statistics run.
            process_multimodal_outbox(limit=8)
            process_image_evidence_index_syncs(limit=16)
            # Recycle-bin file cleanup and projection updates are independent
            # of statistics jobs.  PostgreSQL lifecycle state already gates
            # access, so an index outage can only defer projection work.
            with SessionLocal.begin() as session:
                queue_expired_purges(session)
            process_trash_operations(limit=16)
            continue
        _, run_id = item
        if run_id.startswith(COMPOSITE_PREFIX):
            process_composite_run(run_id.removeprefix(COMPOSITE_PREFIX))
        else:
            process_run(run_id)


if __name__ == "__main__":
    main()
