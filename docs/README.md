# MedStatForge 文档导航

根目录只保留 [README.md](../README.md) 作为启动与使用入口；所有说明性 Markdown 统一归档在本目录。本文是文档的稳定入口，不以文件名猜测内容。

## 分类

| 目录 | 读者与职责 | 主要内容 |
|---|---|---|
| [`product/`](product/) | 产品负责人、研究者 | MVP 范围、验收边界与非目标 |
| [`architecture/`](architecture/) | 开发者、维护者 | 当前实现、运行边界、状态治理、差距审查、目标目录演进 |
| [`agent/`](agent/) | Agent/RAG 开发者 | 医学科研 Agent 总方案、方法复现、SSE/评测、前端研究审阅 |
| [`features/`](features/) | 功能开发者、研究者 | 数据导入、动态统计方案、审阅/结果交付等用户可见功能契约 |
| [`development/`](development/) | 项目维护者 | 维护基线、阶段计划、探索发现、按日期的实施与验收记录 |
| [`assets/`](assets/) | 前端维护者、法务审阅 | 第三方图标及素材的来源与许可 |

## 推荐阅读顺序

1. [可持续维护基线](development/MAINTENANCE_BASELINE.md)
2. [当前项目结构与技术栈](architecture/PROJECT_STRUCTURE.md)
3. [当前真实目录索引](architecture/CURRENT_PROJECT_DIRECTORY.md)
4. [目标仓库架构与迁移方案](architecture/TARGET_REPOSITORY_ARCHITECTURE.md)
5. [医学科研 AI Agent 完整架构与实施方案](agent/%E5%8C%BB%E5%AD%A6%E7%A7%91%E7%A0%94%20AI%20Agent%20%E5%AE%8C%E6%95%B4%E6%9E%B6%E6%9E%84%E4%B8%8E%E5%AE%9E%E6%96%BD%E6%96%B9%E6%A1%88.md)
6. [研究审阅、结果与交付闭环](features/REVIEW_RESULT_DELIVERY.md)
7. [论文式结果报告与图形中文化](features/ACADEMIC_RESULT_REPORTING.md)
8. [通用研究管线升级方案（已实施归档）](development/GENERIC_RESEARCH_PIPELINE_UPGRADE_PLAN.md)

## 维护约定

- 新的 Markdown 必须先选择所属分类；若属于可运行功能的行为、输入、输出或安全边界，放入 `features/`。
- `architecture/` 只描述已实现的当前事实，或显式标记为“提议 / 未实施”的目标态；不把规划写成既有能力。
- `development/PROGRESS.md` 是按日期的不可逆实施记录；`TASK_PLAN.md` 记录阶段状态；`FINDINGS.md` 记录可复用的技术决策与发现。
- 维护人员先读 `development/MAINTENANCE_BASELINE.md`；它定义哪些内容可再生、哪些 Docker 数据不得随仓库清理删除。
- 文档链接使用相对路径，并在移动文档时同步更新。文档中不得出现 API 密钥、患者级数据、原始文献正文或 Docker named volume 的私有内容。
