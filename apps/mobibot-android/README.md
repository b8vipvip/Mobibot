# Mobibot Android Runtime

本目录提供 Android 本机运行 Python 自动化脚本的原型，使用 Kotlin 原生 Activity、Chaquopy 嵌入式 Python，以及共享的 `mobibot-sdk`。

## 环境要求

- JDK 17
- Python 3.13（与 Chaquopy 运行时主次版本一致）
- Android SDK Platform 35 / Build Tools 35.0.0
- Gradle 8.13
- Chaquopy 17.2.0

## 构建

在仓库根目录执行：

```bash
gradle -p apps/mobibot-android testDevelopmentDebugUnitTest
gradle -p apps/mobibot-android assembleDevelopmentDebug
gradle -p apps/mobibot-android assembleProductionRelease
```

- Development：arm64-v8a + x86_64，供真机和模拟器开发。
- Production：arm64-v8a。
- APK 输出位于 `apps/mobibot-android/app/build/outputs/apk/`。
- GitHub Actions 构建产物同时包含 APK 体积/ABI/SHA-256 的 Markdown 与 JSON 报告；本地可执行：
  `python scripts/android_apk_report.py <APK路径...> --markdown artifacts/android-apk-report.md --json artifacts/android-apk-report.json`。
- GitHub Actions 还会导出生产运行时 Maven 坐标，并从 Gradle 缓存 POM 生成许可证元数据 Markdown/JSON 清单；未声明许可证的依赖会明确列出，不会推断或伪造许可证。
- 报告区分 APK 实际分发大小与 ZIP 条目解压后大小，不将各分类简单相加作为 APK 大小。

## 当前已接入能力

1. **嵌入式 Python**：初始化 Chaquopy，导入共享 SDK；Python 任务在单线程执行器运行，支持进度回传和协作式取消。
2. **原生设备桥接**：`PythonRuntimeHost` 将 Kotlin `AndroidNativeDeviceBridge` 注入 Python；通过公开 `mobibot.Phone` API 读取设备屏幕尺寸。
3. **无障碍控制**：用户必须在 Android 系统设置中主动启用 Mobibot 无障碍服务。当前桥接包含点击、滑动、系统导航按键、输入焦点文本、应用安装检查和启动；坐标会按当前屏幕尺寸校验。
4. **屏幕采集**：用户点击“申请屏幕采集授权”，并在 Android 系统投屏确认界面同意后，启动 MediaProjection 前台服务。ImageReader 捕获屏幕帧并转换为 PNG，Python 可通过 `Phone.screenshot()` 读取。
5. **屏幕方向变化**：显示尺寸变化时重建 ImageReader 和 VirtualDisplay surface。
6. **停止采集**：可通过应用内“停止屏幕采集”按钮停止服务并释放采集资源，也可通过 Android 系统投屏控件停止。
7. **实时预览**：应用可通过 JPEG 帧按需采集并在本地 ImageView 预览；Python 任务支持协作式停止，预览帧率限制为 1～5 FPS，默认 3 FPS，JPEG 质量默认 65，并在显示端缩小解码尺寸以降低内存占用。
8. **设备端 OCR**：集成 ML Kit 中文识别模型（同时识别拉丁文字），直接对 MediaProjection 授权截图执行本地文字识别，返回文字内容和原始屏幕像素坐标框；不依赖 Tesseract 可执行文件，不上传截图。
9. **原生找色**：通过 Android Bitmap API 在授权截图中逐像素扫描 RGB 颜色，支持逐通道容差与结果数量限制，返回原始屏幕坐标；不依赖 Pillow/OpenCV。
10. **原生模板找图（实验性）**：在授权截图中使用采样像素模板匹配，支持相似度阈值和多目标结果；不依赖 OpenCV。当前使用固定像素容差和 2 像素扫描步长，不支持缩放/旋转/主题变化，需真机验证准确率和耗时。
11. **区域找色/找图**：两种原生视觉能力都支持 `(x, y, width, height)` 屏幕像素区域，执行前校验区域范围；未指定区域时搜索全屏。
12. **Python SDK 视觉桥接**：AndroidRuntimeBackend 与 AutomationSession 可直接调用原生找色/找图及等待条件；视觉点击前核对来源截图 SHA-256，画面变化时拒绝点击。Android 本地视觉不需要 Pillow/OpenCV/Tesseract。

## 首次真机验收步骤

1. 安装 Development Debug APK。
2. 打开应用，点击“开启无障碍服务”，在系统设置中主动启用 Mobibot。
3. 返回应用，点击“连接 Android 原生设备”，检查 Python Phone 是否返回设备标识和屏幕尺寸。
4. 点击“申请屏幕采集授权”，在 Android 系统弹出的投屏授权界面确认。
5. 点击“测试屏幕截图”，确认返回状态为 captured，且 PNG 字节数、宽度和高度有效。
6. 旋转设备，再次截图，检查返回图像宽高是否随方向变化。
7. 点击“开始实时屏幕预览”，确认画面持续刷新；点击“停止实时屏幕预览”，确认 Python 任务退出且画面不再更新。
8. 点击“识别屏幕文字（中文/英文）”，检查返回的文字内容及坐标框是否与屏幕位置一致。
9. 在“识别并点击唯一文字”输入框填写当前画面唯一可见的按钮文字，确认已开启屏幕采集和无障碍授权后执行；目标不存在、重复、截图指纹变化时必须不点击。
10. 调用 Python `find_screen_color`，用已知 RGB 目标颜色验证坐标、容差和结果上限。
8. 点击“停止屏幕采集”，再次测试截图应明确失败；也要验证通过系统投屏控件撤销授权后的失败状态。
11. 分别验证区域搜索与全屏搜索坐标一致性、越界区域拒绝，以及区域外相同目标不应命中。
12. 分别验证拒绝投屏授权、锁屏/熄屏、恢复前台和应用重启场景。

## Activity 重建时恢复编辑草稿

- Android Activity 因屏幕旋转或系统配置变化重建时，会把当前有效脚本和完整项目资源暂存到应用私有目录的 `files/drafts/active.mobiproj`。
- 暂存使用完整项目 ZIP 格式、临时文件写入、同步和原子替换；中断时可从备份恢复。
- Activity 重建后仅在系统保存状态确认存在草稿时恢复，恢复成功后清理暂存文件。
- 同时恢复草稿是否属于完整项目，以及脚本/资源是否存在未保存修改；不会把未保存内容误标为已保存。
- 草稿暂存失败会在界面显示错误，不会宣称已恢复。此机制用于 Activity 重建，不替代用户主动保存完整项目，也不承诺覆盖强制停止、卸载或所有进程崩溃场景。

## 脚本任务中断记录

- 每次本机 Python 脚本启动前，先将任务 ID、脚本名称、脚本 SHA-256 和启动状态原子写入应用私有目录 `files/task-journal/active-task.json`。
- 运行期间最多每秒持久化一次最近进度；成功、失败或用户取消时记录最终状态和摘要。
- 下次启动发现上次任务仍处于 running 时，会标记为“已中断”，显示脚本名称和最后进度。
- **不会自动重放中断脚本**：脚本可能已经执行过点击、提交或支付等设备副作用，盲目重跑可能造成重复操作。
- 该记录提供中断诊断，不代表能够从任意步骤恢复执行；可靠断点续跑仍需要脚本步骤检查点、幂等策略和设备状态核验。
- 脚本执行失败时，任务记录会保留最多 5,000 字符的完整 Kotlin/Python 调用栈（超长时带截断标记），而界面回调继续显示简短错误摘要；诊断内容只写入应用私有目录，不会自动上传。

## Activity 配置变化期间的任务连续性

- 屏幕旋转等 Android 配置变化导致 Activity 重建时，复用原来的 Python 任务协调器，不主动取消正在执行的 Python 脚本；依赖旧 Activity 画面回调的实时预览等短任务会在配置变化时协作式取消，避免脱离界面后继续占用设备。
- 新 Activity 会重新连接任务协调器，显示脚本仍在运行状态，并恢复暂停/继续/单步控制状态，提供停止入口；脚本结束后读取并展示保留的成功结果或错误。
- 用户真正退出应用时仍会请求取消任务并关闭协调器，避免后台留下不可见的执行线程。
- 该机制只覆盖 Activity 配置变化，不代表任务已具备进程死亡后的持久化恢复能力；系统杀进程、强制停止、卸载或设备重启后的任务恢复仍未完成。

## 隐私和安全边界

- 无障碍服务与屏幕采集均需用户在 Android 系统界面主动授权；应用不绕过授权。
- 屏幕采集运行时显示前台通知，用户可主动停止。
- 当前截图仅在设备内存中处理，不上传服务器、不持久化到磁盘。
- 未授权、授权撤销或采集服务停止时，截图接口必须返回明确错误，不能伪造成功。
- 普通应用不能通过无障碍服务强制停止其他应用；该接口明确报告不支持。
- 不能把 CI 构建成功视为真机验收通过。必须在真实 Android 设备上验证不同系统版本、屏幕方向和授权撤销行为。

## 当前仍未完成

- 真机触控、长按、输入文本、应用启动的完整回归。
- MediaProjection 不同厂商 ROM、Android 版本、锁屏/熄屏兼容性验收。
- 连续帧流的长期稳定性、不同设备的性能基准、动态帧率/分辨率自适应和远程投屏传输。
- OCR 的不同字体、语言、低分辨率及复杂背景准确率验收；模板找图、操作录制器与回放器的完整 Android 联动。
- 进程重启后可恢复任务中断记录，但尚不能从任意脚本步骤安全续跑；后台任务进程级恢复和设备断连恢复仍未完成。

真实设备测试应记录 APK 版本与 SHA-256、设备型号、Android 版本/API Level、屏幕分辨率、Python 冷启动时间、截图尺寸与耗时、运行内存、CPU、任务取消延迟及授权撤销结果。

13. **统一 SDK 原生 OCR**：AndroidRuntimeBackend 将 ML Kit 识别接入 AutomationSession，支持 find_text、wait_for_text、tap_text；唯一文字点击前校验来源截图 SHA-256，拒绝陈旧坐标。ML Kit 不提供置信度时明确返回 None，不伪造置信度。

## 本机 Python 自动化脚本

Android 首页提供 JSON 脚本编辑框，可直接运行 Mobibot SDK 的脚本文件格式。脚本在设备本机 Chaquopy Python Runtime 中解析并由 `ScriptRunner` 执行，不需要连接电脑或启动 ADB 服务。示例：

```json
{
  "version": 1,
  "name": "我的脚本",
  "steps": [
    {"action": "tap", "params": {"x": 120, "y": 300}},
    {"action": "wait", "params": {"seconds": 0.5}},
    {"action": "text", "params": {"value": "你好"}},
    {"action": "press", "params": {"keycode": "BACK"}}
  ]
}
```

运行前需由用户主动开启 Mobibot 无障碍服务；涉及截图、OCR、找色或找图的步骤还需用户主动授予 MediaProjection 屏幕采集权限。脚本严格使用 SDK JSON 校验，非法脚本不会开始执行。运行进度按步骤回报，取消在脚本安全检查点生效；取消不会回滚已经执行的设备操作。脚本动作失败会停止本次运行并显示错误，不会伪报成功。当前 Android 首页编辑器不提供文件管理/持久保存，离开页面后需自行保存脚本文本。

## Android 本机脚本文件管理

Android 首页现支持将 JSON 脚本保存到应用私有目录 `files/scripts/`，并可打开、覆盖保存和删除脚本：

1. 输入脚本名称（1～40 个字符，仅允许中文、英文、数字、下划线和连字符）。
2. 编辑 JSON 脚本后点击“保存脚本到手机”。同名保存会覆盖原脚本。
3. 点击“打开已保存脚本”可从本机脚本列表选择并载入编辑器。
4. 点击“删除已保存脚本”并二次确认后删除对应文件。
5. 脚本文件最大 1 MiB；名称校验阻止路径穿越；写入先落临时文件并同步，再重命名到目标文件。
6. 脚本仅保存在应用私有存储，不会上传服务器；卸载应用或清除应用数据会删除这些文件。当前版本尚未提供外部文件导入/导出或云端同步。

本地存储测试覆盖保存/读取/列表/删除、同名覆盖、非法名称、空内容和大小限制。自动化测试通过不代表 Android 真机文件系统行为已经完成验收。

## Android 脚本文件导入与导出

Android 首页增加“从文件导入脚本”和“导出当前脚本到文件”：

- 导入通过 Android 系统文件选择器读取 JSON 文件，导入后自动写入应用私有脚本库并载入编辑器。
- 导出通过 Android 系统“创建文档”界面选择保存位置，不要求应用申请广泛存储权限。
- 导入内容按 UTF-8 严格解码；空文件、无效 UTF-8 和超过 1 MiB 的文件会被拒绝。
- 导出同样限制 1 MiB，避免异常大文件占用内存或写出不完整脚本。
- 导入文件名会转换为安全的脚本名称；同名脚本按现有保存规则覆盖。
- 文件导入仅检查传输边界，不代表 JSON 脚本语义有效；运行时仍由 SDK 脚本校验器进行校验，导入不会自动执行。
- 用户通过系统文件选择器自行授权单个文件访问；应用不申请整个共享存储的读写权限。

新增测试覆盖中文 UTF-8 往返、空文件、超限输入、非法 UTF-8 和超限导出。
