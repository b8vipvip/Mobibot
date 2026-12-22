# Mobibot Android Runtime 原型

本目录是 Android 本机运行 Python 的最小原型，使用 Kotlin 原生 Activity + Chaquopy 嵌入式 Python。

## 环境

- JDK 17
- Python 3.13（与 Chaquopy 运行时主次版本一致）
- Android SDK Platform 35 / Build Tools 35.0.0
- Gradle 8.13
- Chaquopy 17.2.0

## 构建

在仓库根目录执行：

```bash
gradle -p apps/mobibot-android assembleDevelopmentDebug
gradle -p apps/mobibot-android assembleProductionRelease
```

- Development：arm64-v8a + x86_64，供真机和模拟器开发。
- Production：arm64-v8a。
- APK 输出位于 `apps/mobibot-android/app/build/outputs/apk/`。

## 原型验证

安装开发版后：
1. 点击“检测 Python 运行时”，验证 Chaquopy 初始化和共享 `mobibot-sdk` 导入。
2. 点击“运行 10 步任务”，观察 Python 进度事件回传。
3. 点击“取消任务”，验证 Python 在下一个安全检查点协作式取消。

Python 调用使用单线程执行器，不在 Android UI 主线程运行。

## 当前限制

此原型尚未接入 AccessibilityService、MediaProjection、AndroidRuntimeBackend 或实际手机触控/截图。它只验证嵌入式 Python、SDK sourceSet、Kotlin/Python 调用、进度和取消桥接。不能将此 APK 描述为完整手机自动化工具，也不能把模拟器构建通过视为真机验收。

真实设备测试必须记录 APK 大小、Python 冷启动时间、运行内存、CPU、任务取消延迟和设备型号/API Level。
