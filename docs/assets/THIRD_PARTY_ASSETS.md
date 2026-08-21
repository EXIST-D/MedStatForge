# 第三方前端素材

## Iconsax Free 图标

- 来源：Iconsax 官方 npm 包 `iconsax@0.1.1`，下载于 Docker 内部 Node 构建环境。
- 上游：<https://iconsax.io/>；包仓库：<https://github.com/iconsax/iconsax-npm>。
- 本项目不在运行时请求 Iconsax 服务，也不加载 Pro 图标或使用任何 Iconsax API Key。
- `apps/web/src/assets/iconsax-free.json` 是从上游包中机械筛选出的 36 个实际使用图标，仅保留 `linear` 与 `bulk` 两种变体；由 `AppIcon.vue` 统一渲染。
- 上游包元数据标注为 MIT；发布前仍应以 [Iconsax 官方许可条款](https://docs.iconsax.io/license-and-terms/license) 为准复核使用范围。

图标不得作为独立素材包重新发布；仅作为 MedStatForge 成品界面的功能性组成部分使用。
