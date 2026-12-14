# MedStatForge 研究工作台

参考[部署说明](../../README.md#快速开始)启动服务，默认在 [本机工作台](http://127.0.0.1:5173) 访问。前端通过同源 `/api` 访问 FastAPI。单独运行 Vite 时，可用 `VITE_API_BASE_URL` 指定允许跨域访问的 API 地址。模型密钥由服务端加载，请勿写入 Vue 代码或任何 `VITE_*` 变量。

[查看工作台截图](../../README.md#工作台预览) · [深色模式](../../assets/screenshots/assistant-dark.png) · [手机布局](../../assets/screenshots/mobile.png)

## 研究路径

| 要做的事 | 入口 | 交互 |
| --- | --- | --- |
| 切换或新建项目 | 顶栏项目名 | 按名称搜索，重新打开工作台时记住上次项目 |
| 提问 | 研究助手 | 模板只填充输入框。发送后显示流式回答，可展开引用并跳到资料详情 |
| 继续之前的对话 | 历史会话 | 仅显示当前项目的会话，按标题筛选 |
| 发起研究流程 | 输入框的模式菜单，或研究审阅的概览 | 核对问题、数据集和最多 12 份资料，点击「开始研究」才会提交 |
| 查看证据 | 知识库 | 上传、搜索和查看资料。索引版本、图片隐私审阅和方法证据按需打开 |
| 整理数据 | 数据盘点 | 在数据集里上传和分组。在数据包与组合里声明关联、审计并确认多文件范围 |
| 配置统计方法 | 统计方案 | 创建草案后核对数据集和研究问题。全局变量、缺失值和多重检验可展开，模块字段由服务端目录提供 |
| 确认统计执行 | 运行与审阅 | 分别核对数据、方法与风险。正式确认绑定审阅包哈希，确认后提交执行任务 |
| 解释与交付 | 结果与交付 | 选定已完成的运行。生成解读、撰写报告、导出交付包均需明确操作 |
| 管理研究经验 | 记忆库 | 可从完成的运行创建草稿。审阅批准后可复用，来源和撤销操作保留 |
| 恢复与清除 | 回收站 | 永久清除必须输入确认文字，连带清理默认不选 |

研究流程中的人工决定仅影响研究流程。正式运行仍需单独审阅。上传研究数据后，界面展示汇总盘点。切换页面前请保存正在编辑的方案或数据包。对话输入在同一项目切页期间保留，切换项目或开启新对话时重置。

| 快捷键 | 功能 |
| --- | --- |
| Ctrl / ⌘ K | 打开项目选择器 |
| Alt N | 新建对话 |
| Enter / Shift Enter | 发送或进入流程配置 / 输入换行 |
| Esc | 收起菜单、弹窗或侧栏。搜索框有内容时浏览器可能先清空搜索 |

## 前端结构

- `src/App.vue` 管理页面外壳、项目切换、外观、键盘操作和按需面板。`src/utils/navigation.ts` 统一页面名、图标和分组。研究助手保持挂载，其他页面按项目和视图切换。
- `src/stores/workspace.ts` 并行读取资料、数据集、文件夹、方案和运行。仅最新请求可整体发布列表。刷新当前项目不会覆盖正在切换的新项目。
- `src/stores/chat.ts` 负责对话、SSE 和历史恢复。`researchReview.ts` 将会话状态、事件和工作流投影到阶段、待审阅项与产物版本。`knowledge.ts` 管理文件传输及服务端任务轮询。
- `src/components/SheetDialog.vue` 基于原生 dialog，统一焦点、键盘取消和忙碌状态。研究审阅与历史会话共用侧面板。
- `src/styles.css` 依次引入 `base`、`shell`、`assistant`、`library`、`analysis`、`review`。颜色、焦点和按钮在基础层定义。页面依据可用内容宽度调整，避免侧栏打开后挤压表单。
- 图标通过 `src/utils/icons.ts` 和 `AppIcon.vue` 使用 [Lucide](https://github.com/lucide-icons/lucide)，按需本地打包，附带[许可](public/lucide-license.txt)。首页波形和站点标识为本项目绘制。

## 设计依据

参考 Apple Human Interface Guidelines 的 [布局](https://developer.apple.com/design/human-interface-guidelines/layout)、[侧栏](https://developer.apple.com/design/human-interface-guidelines/sidebars) 和 [工具栏](https://developer.apple.com/design/human-interface-guidelines/toolbars)。顶栏保留跨页面操作，页面标题附近放当前任务操作，次要信息逐层展开。宽度不超过 1160 px 时右侧面板覆盖内容，不超过 860 px 时左侧导航改为抽屉。

依据 [颜色](https://developer.apple.com/design/human-interface-guidelines/color)、[排版](https://developer.apple.com/design/human-interface-guidelines/typography) 和 [辅助功能](https://developer.apple.com/design/human-interface-guidelines/accessibility) 选用系统字体、浅深色语义色和可见键盘焦点。状态同时使用文本和图标。系统开启减少动态效果时关闭界面动画。

## 验证

本地开发使用 Node.js 22 和 npm。在仓库根目录安装依赖并验证前端。

```bash
npm --prefix apps/web ci
npm --prefix apps/web test
npm --prefix apps/web run build
apps/web/node_modules/.bin/vue-tsc --noEmit --noUnusedLocals --noUnusedParameters -p apps/web/tsconfig.json
```

浏览器回归检查应覆盖空项目与含数据项目、桌面与窄屏、浅色与深色。用合成数据和拦截请求验证写操作。重点检查切换项目时列表不串用、旧会话响应不覆盖新对话、上传完成后刷新、引用定位、指定运行跳转、审阅条件和永久清除确认。
