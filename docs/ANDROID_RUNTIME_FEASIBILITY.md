# Android 独立运行时技术评估与架构决策

> 状态：技术方案初稿，等待 Android 真机原型验证。
> 评估日期：2026-12-22。
> 目标：Kotlin 原生宿主 + 嵌入式 Python 自动化引擎；Android 设备本机运行，不依赖外部电脑 ADB。

## 1. 决策摘要

**首选方案：Chaquopy 17.2 + Kotlin Android 宿主 + Mobibot Python SDK + 原生 Android 能力适配层。**

不建议将现有桌面端直接移植到 Android，也不建议把桌面端的 `AdbClient` 原样放入 APK。Android 本机应用没有可供其他 App 随意调用的系统级 ADB 服务；现有 SDK 中通过 subprocess 执行 adb 的实现必须抽象成可替换的设备后端。

第一阶段目标是验证 Kotlin 能稳定调用 Python、Python 能执行脚本并回传进度/结果、长任务可协作取消。截图、手势和 UI 树等能力通过 Android 原生服务提供，再桥接给 Python。

## 2. 技术选型

| 方案 | 优点 | 局限 | 结论 |
|---|---|---|---|
| Chaquopy | 直接集成 Android Gradle；Kotlin/Java 与 Python 双向调用；支持常见 Python 包；适合保留现有 SDK | Python 与 Kotlin 同进程；native wheel/ABI 需要逐项验证；包体增加 | **首选** |
| BeeWare Briefcase | 面向 Python 应用打包，可生成 Android 应用 | 更偏 Python 主导应用的打包流程；对既有 Kotlin 原生宿主和系统服务桥接并非最直接路径 | 保留为备选 |
| 原生 CPython embedding | 控制权最高，可按需定制解释器、构建和 ABI | 需要自行维护 CPython 构建、JNI/NDK、stdlib、依赖 wheel 和升级链路，工程成本最高 | 仅在 Chaquopy 出现硬限制时考虑 |

### Chaquopy 版本与平台边界

根据官方当前文档，Chaquopy 17.2 支持 Python 3.10～3.15、Android Gradle Plugin 7.3～9.5，最低 Android API 为 24。Python 3.12 及以上只支持 64 位 ABI；32 位 ABI 只适用于 Python 3.11 及更早版本。每增加一个 ABI，APK 会增加数 MB，且 native Python 包会继续增加体积。官方预编译运行库无需项目自行安装 NDK。

Chaquopy 从 12.0.1 起已开源，官方许可页说明当前版本不再有旧版许可限制。

**建议首轮固定：**
- Chaquopy：17.2.0。
- Python：3.13（优先兼容性，不追最新版本号；Python 3.14/3.15 的 Android wheel 覆盖需逐包验证）。
- Release ABI：`arm64-v8a`。
- Debug ABI：`arm64-v8a` + `x86_64`。
- minSdk：24。
- Android Gradle Plugin：在 Chaquopy 17.2 已验证范围内选择仓库实际兼容版本。

以上是工程基线，不代表已经测得 APK 增量。必须在原型阶段记录 APK/AAB 实际大小、冷启动时间、内存和 CPU。

## 3. 推荐分层架构

```text
Android App (Kotlin / Jetpack Compose)
  ├─ UI：设备状态、脚本编辑/运行、权限引导、日志
  ├─ PermissionCoordinator
  │    ├─ AccessibilityService 用户启用状态
  │    └─ MediaProjection 每次会话授权
  ├─ AndroidAutomationService
  │    ├─ 屏幕采集与尺寸/旋转事件
  │    ├─ 手势与按键执行
  │    ├─ UI 节点/窗口信息
  │    └─ 前台任务生命周期
  ├─ PythonRuntimeHost (Chaquopy)
  │    ├─ 单次初始化
  │    ├─ 后台执行器
  │    ├─ 任务取消令牌
  │    └─ 进度/日志/结果回调
  └─ Python SDK
       ├─ AutomationScript / ScriptRunner
       ├─ OperationRecorder
       ├─ OCR / 找色 / 找图
       └─ DeviceBackend Protocol
            ├─ AdbBackend (Desktop)
            └─ AndroidRuntimeBackend (Android bridge)
```

### 必须新增的设备后端抽象

当前桌面 SDK 的 `Phone` 依赖 `AdbClient`，而 `AdbClient` 通过本机 adb 可执行程序与外部设备通信。Android APK 内不能假设存在 adb 可执行程序或 adb server。

建议拆分为：
- `DeviceBackend`：截图、屏幕信息、点击、长按、滑动、按键、文本输入、应用/窗口信息的统一协议。
- `AdbBackend`：保留桌面端现有 ADB 实现。
- `AndroidRuntimeBackend`：调用 Kotlin 暴露的 Android 服务接口。
- `Phone`：只依赖 `DeviceBackend`，不直接依赖 subprocess/ADB。

这样脚本模型和大部分 Python 业务逻辑可跨 Desktop/Android 复用；设备控制实现按平台替换。

## 4. Android 原生能力与权限边界

### AccessibilityService

Android 官方 API 支持在声明 `canPerformGestures` 能力后通过 `dispatchGesture` 派发手势；服务必须由用户在系统设置中主动启用。它还可按声明能力读取当前窗口的可访问性节点。

**重要分发政策风险：** Google Play 对 Accessibility API 有明确限制。普通自动化工具不能把它包装成无障碍工具；自动规划和自主执行动作存在禁止边界，静态、由用户定义的确定性脚本与 AI 自主决策不是同一类别。若计划上架 Google Play，必须按目标功能完成 Play Console 声明、显著披露和用户明确同意，并严格遵守自动化限制。不得通过设置 `isAccessibilityTool=true` 规避政策。

因此产品必须区分：
1. 用户录制/编辑并明确启动的确定性脚本；
2. 需要自主规划、判断并执行的 AI Agent。

第二类不能默认假设可以通过 Accessibility API 在 Google Play 版本中实现。发布渠道和产品能力边界必须先明确，不能先写代码后补政策。

### MediaProjection

截图/屏幕采集建议使用 MediaProjection。Android 14+ 需要声明 `FOREGROUND_SERVICE_MEDIA_PROJECTION` 和对应前台服务类型；用户必须在每次 MediaProjection 会话前授权，授权 token 不能无限复用。屏幕尺寸变化要重新同步采集与坐标映射。

### 前台任务与取消

- 长任务在后台执行时按 Android 版本和场景使用合规的前台服务/WorkManager。
- Kotlin UI 不得直接等待 Python 同步执行。
- Python 长任务必须定期检查取消令牌；取消后释放截图、图像、线程与设备资源。
- 用户可见通知应说明正在执行的脚本和停止入口。
- 应用进程被系统杀死时，必须持久化运行状态并提供明确恢复/失败状态，不能伪装成任务仍在运行。

## 5. Kotlin ↔ Python 桥接协议

首版使用 JSON 作为跨语言边界，避免直接传递复杂 Python 对象或暴露 JNI 实现细节。

请求：
```json
{
  "request_id": "uuid",
  "operation": "run_script",
  "script_id": "script-id",
  "payload": {},
  "deadline_ms": 30000
}
```

事件：
```json
{
  "request_id": "uuid",
  "event": "progress",
  "sequence": 4,
  "payload": {"step": 3, "total": 10, "message": "正在执行"}
}
```

终态：
```json
{
  "request_id": "uuid",
  "event": "completed",
  "payload": {"success": true, "result": {}}
}
```

协议要求：
- 每个 request_id 唯一；同一任务的事件序号单调递增。
- 终态只能出现一次：completed / failed / cancelled。
- 错误需保留 Python 异常类型、消息和可诊断 traceback。
- 取消是协作式取消，不承诺强制终止 Python 线程。
- 截图通过受控文件/字节缓冲区传递；避免 Base64 大图在 JSON 中反复复制。
- Kotlin 和 Python 均不得在 UI 主线程执行长耗时任务。

## 6. 推荐仓库结构

```text
apps/
  mobibot-desktop/
  mobibot-android/
    app/
      src/main/java/.../
        MainActivity.kt
        runtime/PythonRuntimeHost.kt
        runtime/PythonTaskCoordinator.kt
        automation/AndroidAutomationService.kt
        capture/MediaProjectionController.kt
        permissions/PermissionCoordinator.kt
      src/main/python/
        mobibot_android_entry.py
packages/
  mobibot-sdk/
    src/mobibot/
      backend.py
      adb_backend.py
      android_backend.py
      device.py
```

Android 原生服务仅负责系统 API 与权限；Python 负责脚本解析、步骤编排、重试策略、OCR/找色/找图和用户脚本逻辑。避免把同一套脚本执行状态机分别实现两遍。

## 7. 分阶段实施与验收

### A0：设备后端抽象
- 抽取 DeviceBackend Protocol。
- 让现有 Desktop ADB 测试保持通过。
- Phone 不再直接调用 AdbClient 的 subprocess 实现。

### A1：Android 工程与 Python runtime
- 新建 Kotlin Android app skeleton。
- 接入 Chaquopy 17.2 / Python 3.13。
- arm64-v8a 构建 APK。
- Kotlin 调用 Python 返回版本号、结构化 JSON。
- 记录 APK/AAB 大小与启动耗时。

### A2：任务生命周期
- Python 后台任务执行器。
- 进度、日志、异常和取消令牌回传。
- 反复启动/取消/重启测试；验证不阻塞 UI、不泄漏线程。

### A3：Android 设备后端
- 用户授权流程。
- AccessibilityService/MediaProjection 的政策审查和原生适配。
- 截图、屏幕尺寸/旋转、手势执行。
- 真实 Android 设备端到端测试。

### A4：脚本复用
- 运行已有 Python 脚本。
- 操作录制、暂停、继续、编辑和回放。
- OCR/找色/找图与坐标映射。
- 持久化、日志和异常恢复。

## 8. APK 体积与 ABI 的持续度量

Android Runtime CI 在开发版和生产版 APK 构建后运行 `scripts/android_apk_report.py`，并随构建产物上传 Markdown/JSON 报告。报告记录：

- APK 实际文件大小和 SHA-256。
- APK 内的 native ABI 列表。
- 各 ABI 的 native library 数量与解压后字节数。
- DEX、Assets、ZIP 条目数量及解压后总大小。

这些数值用于比较不同提交、依赖升级和 ABI 组合的体积变化。它们是构建产物静态度量，不等于设备安装后的存储占用、冷启动时间或运行内存；后几项仍需真实设备基准测试。当前不在文档中预填估算值，以 CI 实际产物报告为准。

## 9. 运行时依赖许可证元数据

Android Runtime CI 现在会：

1. 通过 Gradle 解析 `productionReleaseRuntimeClasspath` 并导出 Maven 坐标。
2. 运行 root 与 app 的 `buildEnvironment`，导出 Gradle 构建插件 classpath 依赖树。
3. 使用独立 Gradle `@pom` 依赖解析任务实际下载运行时和构建插件 POM，避免仅依赖 Gradle 可能未缓存的 POM 文件。
4. 从下载的 POM 读取运行时与构建插件依赖的许可证名称、URL 和 distribution 字段。
5. 在当前 POM 没有许可证声明时，尝试读取本地已下载 parent POM 的声明。
6. 对未找到 POM、无法解析 POM、没有许可证声明的依赖分别标记，并上传 Markdown/JSON 清单、未解析坐标和原始 Gradle 依赖树。

**覆盖边界：**构建插件范围以 Gradle `buildEnvironment` 实际输出为准；若输出未包含某些插件解析链，报告会显示未识别坐标并保留原始依赖树供人工核查。报告仍不覆盖 Chaquopy/Python 标准库本身、Python wheel（当前 APK 构建未声明额外 pip 安装项）及仓库中其它第三方代码。缺少 POM 声明不代表没有许可证。正式发布前仍需人工核对各依赖实际许可证文本、NOTICE、Python 包许可证和再分发义务；不能把自动提取报告当成法律合规结论。

## 10. 风险与待验证事项

| 风险 | 处理 |
|---|---|
| SDK 当前依赖 ADB subprocess | 先做 DeviceBackend 抽象，禁止直接打包后假设 adb 可用 |
| 第三方 native wheel 不支持 Android | 建立依赖白名单，逐个验证 Python 3.13 / arm64 wheel |
| 多 ABI 增加包体 | Release 先仅 arm64；Debug 再加 x86_64 |
| Accessibility API 上架限制 | 产品能力按静态脚本与 AI 自主决策拆分；先做 Play 政策评估 |
| MediaProjection 每次会话授权 | 设计清晰的重新授权和会话恢复 UX |
| Python 同进程长任务 | 后台执行器、协作取消、资源限额；必要时再评估独立进程 |
| 进程被系统回收 | 持久化任务状态；恢复时明确报告中断，不伪造继续运行 |

## 11. 官方资料

- Python on Android：https://docs.python.org/3/using/android.html
- Chaquopy Android Gradle plugin：https://chaquo.com/chaquopy/doc/current/android.html
- Chaquopy 版本兼容矩阵：https://chaquo.com/chaquopy/doc/current/versions.html
- Chaquopy FAQ / APK size / runtime：https://chaquo.com/chaquopy/doc/current/faq.html
- Chaquopy license：https://chaquo.com/chaquopy/license/
- Android AccessibilityService：https://developer.android.com/reference/android/accessibilityservice/AccessibilityService
- Android MediaProjection：https://developer.android.com/media/grow/media-projection
- Google Play Accessibility API policy：https://support.google.com/googleplay/android-developer/answer/10964491


## 实机升级测试构建的版本配置

普通构建默认保留 Android versionCode 1 与 versionName 0.1.0。需要在授权测试机验证升级或恢复时，可以显式成对指定测试版本：

```bash
gradle -p apps/mobibot-android :app:printMobibotDistributionVersion -PmobibotVersionCode=2 -PmobibotVersionName=0.1.1-test
gradle -p apps/mobibot-android assembleDevelopmentDebug -PmobibotVersionCode=2 -PmobibotVersionName=0.1.1-test
```

版本参数只控制 Android 包版本，不改变 SDK 或桌面端版本、不配置签名、不自动安装、不发布正式版。使用同一签名身份验证安装升级，并先备份测试项目。若签名不同或需要恢复，必须使用经过验证的导出/导入或兼容的递增版本恢复包；不得把降低 versionCode 当作普通覆盖安装。CI 版本配置检查不等于真机安装升级验收。


### APK 版本验收与许可证 POM 预取

自动构建明确传入一组预期 `versionCode/versionName`，并由 `aapt` 读取实际开发版和生产版 APK；两包彼此一致但是与预期版本不一致时也必须失败。报告 `expected_version_verified` 为 true 仅代表版本字段校验，不代表签名或设备升级验收。

许可证预取与报告共享同一实际解析坐标列表，而不是分别解释 Gradle 的 `->` 替换及 FAILED/约束行。本地运行完整审计时，先导出运行时坐标和构建插件依赖树，再导出实际 Maven POM 请求列表：

```bash
mkdir -p artifacts
gradle -p apps/mobibot-android :app:writeProductionRuntimeCoordinates
gradle -p apps/mobibot-android buildEnvironment :app:buildEnvironment --console=plain > artifacts/android-build-environment.txt
python scripts/android_license_report.py \
  --coordinates apps/mobibot-android/app/build/reports/production-runtime-coordinates.txt \
  --plugin-environment artifacts/android-build-environment.txt \
  --export-resolved-coordinates artifacts/android-license-coordinates.txt
gradle -p apps/mobibot-android :app:resolveLicenseAuditPoms
```

原始依赖树和实际预取坐标均作为 CI 证据上传。未解析 POM 和未声明许可证仍保留为待核对项；元数据报告不等于第三方分发许可已验收。
