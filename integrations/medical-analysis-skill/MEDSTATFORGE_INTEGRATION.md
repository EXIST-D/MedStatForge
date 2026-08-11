# MedStatForge 内置医学统计 Skill 快照

此目录是 `01medical-analysis-orchestrator` 的项目内快照，用于 Docker Worker。

- Worker Dockerfile 将该目录复制至 `/opt/medical-skill`。
- 容器运行时不访问宿主机的 skill 路径、Python 虚拟环境或 R library。
- 更新时应从上游 skill 做受控同步，运行其测试，并重新构建 Worker 镜像。
- `.r-library` 作为项目级 R 包快照保留；执行镜像仍必须提供兼容的 R 4.3+ 二进制。
