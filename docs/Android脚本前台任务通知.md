# Android 脚本前台任务通知

## 行为

- 用户在 Mobibot 前台点击“运行当前 Python 脚本”后，启动 `PythonTaskForegroundService`。
- Android 通知栏显示 Mobibot 脚本正在运行，并在进度回调时更新简短状态。
- 脚本正常完成或失败时移除通知；用户关闭 Activity 时取消当前任务并停止服务。
- 服务类型为 `dataSync`，仅在用户主动启动脚本后运行；不会在开机或后台自行启动。

## Android 版本兼容

- Android 8.0 及以上使用前台服务启动方式和通知渠道。
- Android 10 及以上声明 `dataSync` 前台服务类型。
- Android 14 及以上声明 `FOREGROUND_SERVICE_DATA_SYNC` 权限。
- 若 Android 13+ 用户关闭通知权限，系统仍要求前台服务通知对象，但通知抽屉展示可能受系统权限策略影响；可在系统任务管理器查看前台服务。

## 当前边界

当前前台服务负责维持任务期间的前台服务状态与通知；PythonTaskCoordinator 仍由 MainActivity 持有。Activity 销毁时会取消脚本并停止服务，因此本改造不代表脚本已支持进程死亡恢复、应用重启续跑或 Activity 销毁后继续执行。后续如需这些能力，必须将任务执行状态、Python runtime 生命周期和取消/恢复协议迁移到服务所有权下，并补充持久化与恢复测试。

## 验收

自动化构建通过后，需在 Android 13、14、15 实机分别验证：前台启动、切换到其他应用、通知状态更新、脚本完成/失败/取消后通知清理、通知权限关闭时系统表现，以及前台服务类型限制。