# 研究数据格式导入与安全规范化

## 1. 目的

MedStatForge 将不同研究数据来源统一转换为项目私有卷中的 UTF-8 `analysis.csv`。数据盘点、统计方案、Redis Worker 和医学统计 skill 只接触这一个规范化文件，因此不会因来源格式不同而分出不可审计的执行路径。

原始文件保留在同一数据集目录的 `source.<原后缀>`，以便研究者复核来源；数据库和 Agent 仅保存文件哈希、格式、所选数据表名称、行列数、变量名与缺失汇总，绝不保存患者级行值。

## 2. 已支持格式

| 类别 | 格式 |
|---|---|
| 分隔与记录格式 | `.csv`、`.tsv`、`.tab`、`.txt`、`.dat`、`.psv`、`.json`、`.jsonl`、`.ndjson`；以上文本记录格式可使用 `.gz` 压缩 |
| 电子表格 | `.xlsx`、`.xls`、`.xlsm`、`.xlsb`、`.ods` |
| 列式与交换格式 | `.parquet`、`.pq`、`.feather`、`.arrow`、`.ipc`、`.orc`、`.avro` |
| 统计软件 | SPSS `.sav`、`.zsav`、`.por`；Stata `.dta`；SAS `.sas7bdat`、`.s7bdat`、`.xpt`；R `.rds`、`.rda`、`.rdata`；Weka `.arff` |
| 结构化容器 | `.sqlite`、`.sqlite3`、`.db`、`.html`、`.htm`、`.xml` |

前端的文件选择框是便利提示，后端 `POST /api/projects/{project_id}/datasets/upload` 的格式注册表才是唯一授权边界。`GET /api/dataset-formats` 可供后续客户端动态读取当前目录。

## 3. 多表文件的显式选择

电子表格、RData、SQLite 数据库和 HTML 文件如果含有多个可读取数据表，服务端会拒绝猜测并返回候选名称。研究者在重新上传时通过 multipart 字段 `source_name` 指定工作表或数据表名称；网页的数据盘点页会显示对应输入框。单表格式填写该字段会得到可纠正的 422 错误。

这条规则避免了“导入成功但实际使用错误工作表”的静默研究错误。选择名称会作为非敏感元数据保存到 `DatasetRecord.profile_json` 和 artifact version 中。

## 3.1 项目内数据文件夹

数据盘点页允许研究者新建、重命名和删除项目内的数据文件夹，并将数据集拖放到对应文件夹；触屏或键盘场景可使用数据集详情中的下拉选项。文件夹只是 PostgreSQL 中的项目私有组织元数据：一次归类只更新 `DatasetRecord.folder_id`，不会移动、复制或读取原始文件与规范化 `analysis.csv`。

删除文件夹时，所属数据集会保留在原项目中并回到“未分类”；API 会写入 append-only Artifact Version 与 ProjectState 快照。因此文件夹用于组织多个基线、随访、结局或量表文件，但不替代后续由研究者明确审阅的 DataBundle / CompositeAnalysisPlan 数据关系。

## 4. 隔离、完整性与资源保护

- 所有解析器安装在 API Docker 镜像中：`pandas`、`pyarrow`、`python-calamine`、`pyreadstat`、`pyreadr`、`liac-arff`、`fastavro` 及电子表格后备读取器；不会调用宿主机 Python、R 或 SPSS/Stata/SAS。
- 工作簿只读解析，不执行 VBA/宏；SQLite 以 `mode=ro` 和 `PRAGMA query_only` 打开，且只读取表数据。
- 上传源文件限制为 50MB；GZIP/工作簿解压与规范化输出限制为 250MB；最多 2,000,000 行与 2,000 列。超过限制会返回明确错误而非耗尽容器资源。
- DAT/TXT 需要能可靠检测分隔符且每行字段数一致；无法确定时拒绝，不进行列猜测。
- `.pkl`、`.pickle`、`.joblib`、Python/R 脚本、可执行文件和任意 ZIP 包不导入。它们可能含可执行对象或存在多成员歧义，不是安全的数据交换格式。
- 规范化后再次由现有 `csv_profile()` 仅生成行数、列数、变量名和缺失统计；没有患者行被放入 API response、ProjectState、SessionState、RAG Trace、Artifact metadata 或 LLM tool observation。

## 5. 运行链路

```text
上传原始数据
  -> 后端后缀注册与文件大小检查
  -> 安全、确定性只读解析
  -> （多表时，研究者明确 source_name）
  -> UTF-8 analysis.csv + 聚合 DatasetProfile
  -> 人工审阅统计方案
  -> 确认门
  -> Redis Worker / medical-analysis-orchestrator
```

`DatasetRecord.storage_path` 始终指向 `analysis.csv`。因此已有的 `inspect -> recommend -> validate -> human confirm -> execute` 安全门不需要为格式分支，且计划哈希、Worker 审计产物和结果导入均保持一致。

## 6. 验证

`services/api/tests/test_dataset_upload_formats.py` 覆盖真实 XLSX、DAT、Stata、Parquet、SPSS SAV/POR、SAS XPT、RDS、Feather、Arrow、ORC、Avro、SQLite、ARFF、HTML、XML、GZIP 与多表显式选择，同时确认不接受 Python pickle。SAS7BDAT、旧 XLS 与 XLSB 使用同一容器读取器和格式注册路径；由于这些供应商二进制格式在纯 Python 测试中没有稳定的写入器，回归测试以同一 reader family 的真实交换格式验证，并在运行时加载对应专用 reader。
