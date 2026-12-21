# GPTAuto 集成说明

## 集成定位

Mobibot 集成 GPTAuto 作为**仓库级工程任务控制面**，不把 GPTAuto 的 GitHub 生命周期引擎误装成 Android 手机上的运行时依赖。

GPTAuto 负责：
- 持久化工程目标、DoD、Gate、任务状态与证据。
- 观察 Mobibot PR / CI 事件。
- 在失败时协调有界重试、自动修复和人工接续。
- 在 PR CI、合并后 main CI 和需要的 Release 证据满足后才结束任务。
- 通过 canonical GPTAuto 版本同步保持控制面一致。

Mobibot 产品运行时仍由自己的 Python SDK、ADB、桌面工作台和 Android 执行端负责。后续若需要在 Mobibot 应用内提供用户可见的 AI Agent，再通过明确的 Python API/进程边界复用 GPTAuto 的任务状态协议；不直接把 GitHub Actions 凭据或仓库写权限下放给手机端。

## 首次安装

1. 在 Mobibot 仓库 Settings → Secrets and variables → Actions 中配置：
   - `GPTAUTO_GITHUB_TOKEN`：推荐的 fine-grained PAT，授予本仓库 Contents、Pull requests、Workflows、Actions 的 Read and write，以及 Checks: Read。
   - `GPTAUTO_COPILOT_TOKEN`：可选，仅在启用 Copilot CLI 自动修复层时需要。
2. 合并本 PR 后，进入 Actions → **GPTAuto Consumer Sync**。
3. 选择 `operation=sync`、`version=latest`，手动运行。
4. 工作流会从 canonical `b8vipvip/GPTAuto` 的最新正式 Release 拉取受管理文件，生成独立同步分支/PR，并等待 Mobibot 当前 HEAD 的 PR CI 精确 SHA 全部通过后，才尝试受保护合并。
5. 首次同步后检查 `.github/gptauto/VERSION`、GPTAuto Observer/Executor/Repair/Reconcile 工作流以及任务状态/审计产物。

## 安全边界

- GPTAuto 自动化只使用 Actions Secrets；不得把 Token 写入仓库文件、日志、Issue 或任务证据。
- 任何任务的 DONE 必须由 canonical task state 和最终证据决定；单次 Actions 成功、PR 创建或代码合并都不是自动完成的充分条件。
- GPTAuto 同步通过 PR 进入 Mobibot；产品 CI 是安全门禁。
- GPTAuto 的同步工作流对 exact HEAD SHA 验证产品 PR CI；缺失、失败、过期或无法读取的 CI 证据均 fail closed。
- 手机端执行环境不持有 GitHub PAT，也不直接执行仓库管理动作。

## 版本升级

GPTAuto 正式发布后会向已登记消费者发送 `repository_dispatch`；也可以在 Actions 页面手动运行 Consumer Sync。每次同步都使用 canonical Release tag，不能跟踪浮动 main 分支。

## 当前集成状态

本 PR 先安装安全的 Consumer Sync 引导工作流。Observer、Executor、Repair、Reconcile、任务状态引擎及智能更新运行文件由该工作流按 canonical Release 一次性同步，避免手工复制产生版本漂移。
