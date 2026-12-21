# Mobibot 技术架构设计

## 1. 总体架构

Mobibot 采用统一 Python SDK、多平台执行适配器的架构。Windows 桌面端通过 ADB 执行电脑辅助自动化；Android 运行端通过 Kotlin 宿主和原生能力桥接执行手机本地自动化。视觉与 OCR 模块处理经过授权的截图和界面信息。AI 负责规划、生成和分析，但不直接成为可信执行核心。云端控制平面作为后续扩展。

    AI 规划 / 代码生成 / 审查 / 修复
                  |
            安全策略与人工批准
                  |
             项目及任务协议
             /          \
       Windows 工作台   Android 运行端
       PySide6 + SDK    Kotlin + Python
            |               |
         ADB 适配器       原生能力桥
            |               |
            +--- Android 手机 ---+
                     |
                截图 / 界面 / 应用状态
                     |
                 视觉与 OCR

## 2. 架构原则

1. **统一公开 SDK**：不同平台的执行适配器实现同一套契约。
2. **能力感知**：设备必须报告能力是否支持、是否不可用、是否需要权限。
3. **Android 原生层负责权限**：Python 通过类型化接口请求能力，Kotlin 负责授权和生命周期。
4. **AI 与可信执行核心隔离**：AI 生成的计划和代码必须经过验证及批准。
5. **全过程可观测**：每次运行和每个步骤都有追踪编号及结构化结果。
6. **本地优先**：核心本地自动化不依赖云端连接。
7. **协议版本化**：SDK、桥接层、运行端和云端协议分别管理兼容性。

## 3. 建议仓库目录

    Mobibot/
    ├── apps/
    │   ├── desktop/                 # PySide6 Windows 桌面工作台
    │   ├── android/                 # Kotlin Android 运行端
    │   └── web-console/              # 可选云端管理界面
    ├── packages/
    │   ├── mobibot-sdk/              # Python 公共接口和数据模型
    │   ├── mobibot-protocol/         # 桥接及事件协议
    │   ├── mobibot-adapter-adb/      # PC 端 ADB 适配器
    │   ├── mobibot-adapter-android/  # Android 桥接客户端
    │   ├── mobibot-vision/           # OpenCV 找图和找色
    │   ├── mobibot-ocr/              # OCR 抽象及引擎
    │   ├── mobibot-runner/           # 运行生命周期管理
    │   ├── mobibot-debugger/         # 断点和调试
    │   ├── mobibot-ai/               # 规划、生成、审查和修复
    │   └── mobibot-project/          # 项目清单和依赖管理
    ├── android/
    │   ├── app/
    │   ├── bridge/
    │   ├── accessibility/
    │   ├── projection/
    │   ├── foreground/
    │   └── python-runtime/
    ├── server/
    │   ├── api/ worker/ scheduler/ migrations/
    ├── tests/
    │   ├── unit/ contract/ integration/
    │   ├── android-instrumented/ device-matrix/
    │   ├── performance/ security/
    ├── examples/ templates/ docs/ scripts/
    └── .github/workflows/

## 4. 技术选型及验证门槛

| 组件 | 候选方案 | 定型前必须验证 |
|---|---|---|
| 开发语言 | Python 3.12+ | SDK 基线和支持版本 |
| 桌面界面 | PySide6 | 许可证、打包和分发 |
| 代码编辑器 | QScintilla 或内嵌 Monaco | 补全、输入法、诊断和许可证 |
| PC 设备连接 | ADB | USB、无线连接、重连和截图性能 |
| Android 宿主 | Kotlin + Android SDK | 系统版本矩阵和后台限制 |
| 手机端 Python | 嵌入式 CPython、Chaquopy 或自定义构建 | ABI、原生依赖、许可证、应用体积和调试能力 |
| 视觉识别 | OpenCV | 目标手机 CPU 和内存表现 |
| OCR | ML Kit、Tesseract、PaddleOCR 适配层 | 语言、离线能力、体积、隐私和许可证 |
| 目标检测 | ONNX Runtime、TFLite | 推理延迟、模型大小和许可证 |
| 云端 API | FastAPI | 后续云端阶段采用 |
| 数据库 | PostgreSQL | 云端元数据及审计 |
| 队列与缓存 | Redis | 任务分发、设备状态和限流 |
| 文件存储 | S3 兼容对象存储 | 加密、保留期限和访问控制 |
| 持续集成 | GitHub Actions | Python、Windows、Android 构建测试 |

Android 端 Python 方案在技术验证和许可证审查完成前不得定型。

## 5. SDK 设计

建议公开导入方式：

    from mobibot import device, vision, ocr, app, runtime

示例调用（仅用于说明目标 API，并非已实现功能）：

    phone = device.connect(serial="DEVICE_SERIAL")
    caps = phone.capabilities()
    phone.tap(420, 860)
    phone.swipe((400, 1200), (400, 350), duration=0.45)

    shot = phone.screenshot()
    match = vision.find_image(
        shot, "assets/continue.png", threshold=0.88
    )

SDK 契约要求：

- 所有操作支持明确的超时和取消机制。
- 返回类型化结果或类型化异常。
- 坐标必须明确所属坐标空间。
- 截图携带尺寸、方向、时间和设备身份。
- 平台操作前检查对应能力和权限。
- 同步与异步接口语义一致。
- 任何平台适配器都不得在系统拒绝操作时返回成功。

## 6. PC 辅助执行

- 桌面端通过 ADB 发现设备。
- 每台设备使用独立会话和运行编号。
- 初期脚本通过受控子进程运行；后续可根据调试能力演进。
- ADB 命令使用参数数组，禁止拼接不可信 Shell 命令。
- 截图流异步处理并设置缓冲上限。
- 设备断开时取消任务或返回明确的连接中断错误。
- 无线 ADB 必须遵循 Android 官方配对和授权流程。

## 7. Android 手机独立运行

Kotlin 负责 Android 生命周期和权限，Python 通过版本化桥接协议调用原生能力。

原生模块：

- RuntimeHost：Python 解释器生命周期、项目加载和关闭。
- AccessibilityAdapter：用户主动启用的无障碍服务，提供受支持的界面语义和操作。
- ProjectionAdapter：MediaProjection 用户授权和屏幕采集。
- ForegroundExecution：符合系统要求的前台服务和通知。
- OverlayController：可选的用户可见暂停/停止控件。
- StorageAdapter：应用私有存储和系统文件选择器。
- AppAdapter：通过允许的 Android API 启动和检查应用。

桥接消息至少包含：

- `protocol_version`：协议版本。
- `request_id`：请求编号。
- `run_id`：运行编号。
- `capability`：请求的能力。
- `operation`：操作名称。
- `arguments`：参数。
- `deadline_ms`：截止时间。
- `result/error`：结构化结果或错误。

桥接调用必须支持超时和取消。大图片优先采用二进制传输或文件描述符，不应无必要地使用 Base64 JSON。

## 8. 视觉识别子系统

- 采集标准化：屏幕方向、密度、裁剪和颜色空间元数据。
- 找图：返回置信度、边界框、搜索区域和多尺度结果。
- 找色：支持颜色空间、容差、连通区域和采样预览。
- OCR：支持可插拔引擎、语言、文字框和置信度。
- 目标检测：返回标签、置信度和模型版本。
- 建立版本化截图样本集，用于回归测试。

## 9. AI 子系统

执行链路：

1. 理解用户意图。
2. 对缺失信息进行中文澄清。
3. 生成结构化任务图。
4. 根据版本化 SDK 文档进行 API 校验。
5. 生成 Python 脚本及解释。
6. 执行 AST、依赖和安全检查。
7. 评估设备能力和权限策略。
8. 等待用户批准。
9. 执行并收集观察结果。
10. 分析故障并生成补丁及回归测试。

AI 只能访问当前任务明确授权的项目和设备信息。模型不得直接调用任意 Shell 命令，也不得为自己授予 Android 权限。敏感操作必须单独确认。

## 10. 云端控制平面（后续阶段）

服务包括用户和工作空间、角色权限、设备登记和撤销、项目及脚本版本、任务调度队列、运行时心跳、能力清单、日志和文件存储、审计及用量统计。

云端任务必须签名、限定权限、具有有效期并支持幂等处理。设备密钥不得明文存储。

## 11. 版本管理

分别管理 Python SDK、桌面应用、Android 运行端、原生桥接协议、项目清单格式和云端 API。破坏性 SDK 变更必须提供迁移说明和弃用周期。

## 12. 主要技术风险

- Android ABI 和 Python 原生依赖兼容性。
- Android 后台执行限制及厂商电池策略。
- 无障碍服务在不同系统和应用中的差异。
- MediaProjection 授权和生命周期。
- OCR/目标检测模型体积及延迟。
- 桌面实时画面和坐标映射。
- AI 生成脚本的安全性和不确定性。

每项风险必须通过技术验证或验收测试形成结论。

## 13. 架构必须服务于手机助手复刻工作流

架构设计的验收目标不是单纯具备 SDK、云端和 AI 模块，而是支撑按键精灵手机助手式的完整开发闭环：

**连接手机 → 实时投屏 → 抓抓/录制 → Python 编辑 → 运行调试 → 手机独立执行。**

因此桌面端必须将以下工作区作为一等模块设计：

- 设备管理与实时投屏工作区。
- 抓抓工作区：坐标、像素放大镜、取色、区域、找图、找色和 OCR。
- 脚本录制工作区：记录操作并生成可编辑 Python 代码。
- Python 编辑器与项目资源管理器。
- 命令/API 浏览器及代码片段插入。
- 运行控制台、日志、断点和变量调试器。

Python SDK 必须优先提供手机脚本常用的高层命令，避免用户为了一个点击或找图操作编写复杂底层代码。录制器和抓抓工具生成的代码必须直接调用同一套公开 SDK，不能产生另一套不兼容的私有脚本语言。

Android 运行端必须能读取同一项目格式和脚本入口。PC 与手机端共享项目清单、SDK 语义和资源引用；底层执行由 ADB 适配器或 Kotlin 原生桥接适配器完成。所有平台差异通过能力清单显式暴露。

云端服务不属于核心执行链的前置依赖。没有云端连接时，PC 辅助开发、抓抓、录制、脚本执行和手机本地运行仍应可用。
