# PC / Android SDK 契约差异报告

> 本文记录 Mobibot SDK 的同一套 `Phone` / `AutomationSession` API 在 Windows/PC ADB 后端与 Android 原生后端上的真实行为。Mock、单元测试和 CI 仅证明代码契约，不代表真机行为已经验收。所有未统一的差异必须在调用方可见，不得把某个平台支持误认为两端都支持。

## 1. 后端能力矩阵

| 能力 | Windows/PC（ADB） | Android 原生运行时 | 当前结论 |
|---|---|---|---|
| 点击、滑动、长按、拖动 | ADB `input` 命令 | AccessibilityService 手势 | API 与坐标范围校验已统一；真机行为仍需验收 |
| 按键 | ADB `input keyevent`，转发 Android keycode | 仅 HOME、BACK、RECENTS、NOTIFICATIONS、QUICK_SETTINGS | **平台差异；可通过 `Phone.supported_keycodes()` 查询** |
| 文本输入 | ADB `input text`，按当前光标位置输入 | 对当前焦点输入节点执行 Accessibility `ACTION_SET_TEXT`，替换输入框全文 | **平台差异；焦点和替换语义不同** |
| 截图 | `adb exec-out screencap -p` | MediaProjection，需要用户授权 | 采集路径不同；PNG 校验已统一 |
| 屏幕尺寸 | ADB display/wm 信息 | Android DisplayMetrics | 返回统一逻辑像素尺寸 |
| 应用安装检查 | `pm path` | Android PackageManager | API 相同 |
| 启动应用 | `monkey` launcher intent | Android PackageManager 启动入口 | API 相同 |
| 停止应用 | `am force-stop` | 当前不支持 | **平台差异** |
| 操作录制 | SDK ADB 后端未声明录制能力 | 记录 Mobibot 注入的操作 | **平台差异** |
| OCR | Python/Pillow/Tesseract | Google ML Kit 内置中文模型 | **平台差异** |
| 找色/找图 | Python/Pillow/OpenCV | Android 原生 Bitmap/OpenCV 等价逻辑 | 输入约束和结果契约已统一；算法精度仍需样本评估 |

能力以各后端 `capabilities()` 实际返回值为准。不要仅凭方法存在就推断设备权限或平台支持。

## 2. 已统一的输入与结果约束

| 项目 | 统一约束 | 代码证据 |
|---|---|---|
| 手势时长 | Android 手势 1～10,000 ms；Python `Phone` 的上限由 PR #266 统一并已合并 | Android `MobibotAccessibilityService.swipe()`；PR #266 |
| 找色结果数 | 1～5,000 | PR #261 |
| 找图结果数 | 1～20 | PR #261 |
| OCR 结果数 | 1～500 | PR #263 |
| 视觉/OCR 图片像素数 | 不超过 16,777,216 像素 | PR #260、#264 |
| 找色容差 | channel 模式 0～255；euclidean 模式 0～442 | PR #255/#262 及既有视觉实现 |
| 找图尺度 | 1～15 个有限数值，每个 0.25～4.0 | PR #255/#262 |
| 找图阈值 | 0～1 的有限数值 | Python 与 Android 原生视觉校验 |
| PNG 输入 | 必须包含有效 IHDR、chunk 顺序/CRC、IDAT 和 IEND；仅 PNG 签名或 IHDR 不接受 | PR #265 |
| 原生视觉结果 | 校验状态、结果数量、当前逻辑屏幕尺寸、坐标和 SHA-256 帧指纹 | PR #225、#262 |

这些限制用于避免一端接受、另一端必然失败的请求，并控制大图解码和结果集合内存占用。

## 3. 必须显式处理的平台差异

### 3.1 按键集合

- PC ADB 后端把 keycode 交给 `adb shell input keyevent`，`Phone.supported_keycodes()` 返回 `None`，表示不声明封闭集合。
- Android 原生后端通过 `Phone.supported_keycodes()` 返回五项 canonical keycode：HOME、BACK、RECENTS、NOTIFICATIONS、QUICK_SETTINGS。旧版宿主桥接不支持查询时返回 `None`.
- 其它 keycode 在 Android 原生端会抛出“不支持的系统按键”。

调用方需要先按平台能力选择按键；不能假设 ENTER、方向键、音量键等在 Android AccessibilityService 中可用。

### 3.2 文本输入焦点

- PC ADB 使用系统输入命令：输入为可打印 ASCII；将空格转换成系统 `%s` 转义并对远端单个文本参数安全引用，不使用 URL 百分号编码。含非 ASCII、控制字符或字面 `%s` 的输入在发送前明确拒绝；不能声称 ADB 直接支持中文 IME。Android 原生授权文本路径不受此限制。源码依据：[AOSP InputShellCommand](https://android.googlesource.com/platform/frameworks/base/+/master/services/core/java/com/android/server/input/InputShellCommand.java) 与 [ADB 官方参数引用说明](https://developer.android.com/tools/adb)。真实输入仍需设备验收。
- Android 原生端必须存在可访问的焦点输入节点；没有焦点控件或控件拒绝 `ACTION_SET_TEXT` 时会明确失败。
- `Phone.text_input_semantics()` 明确返回 `insert_at_cursor` 或 `replace_focused_text`；旧版后端返回 `None`，不推断行为。
- Android `ACTION_SET_TEXT` 会替换焦点输入框的全部文本，不等同于 ADB 在当前光标位置输入字符；密码框和安全输入控件也可能拒绝设置。
- 不应把“PC 可以输入任意文本”解释为 Android 一定可以在任意窗口输入，也不能假设两端的光标/选区语义一致。

### 3.3 坐标边界

- Android AccessibilityService 在执行 tap/swipe 前校验坐标必须落在当前逻辑屏幕范围内，滑动两端使用同一尺寸快照。
- Android `dispatchGesture` 返回 true 仅表示提交，脚本手势步骤须等待系统的 `onCompleted`；`onCancelled`、超时或授权变化不应计为完成。在未知结果仍缺少系统回执时不覆盖发送下一手势，不自动重放；即使手势完成也不等同于业务动作成功。依据：[Android AccessibilityService 手势 API](https://developer.android.com/reference/android/accessibilityservice/AccessibilityService#dispatchGesture(android.accessibilityservice.GestureDescription,%20android.accessibilityservice.AccessibilityService.GestureResultCallback,%20android.os.Handler))、[GestureResultCallback](https://developer.android.com/reference/android/accessibilityservice/AccessibilityService.GestureResultCallback)。仍须真实设备验收。
- Python `Phone._validate_points()` 已在 PR #268 合并：每次手势读取一次当前逻辑屏幕尺寸，swipe/drag 的起点和终点共享同一尺寸快照。
- 不使用长期缓存；屏幕旋转或显示模式变化后下一次手势立即使用新尺寸。仍需真实设备验证外接显示器和折叠形态变化。

### 3.4 OCR

- Android ML Kit 当前支持 `zh`、`zh-CN`、`chi_sim`、`chi_sim+eng`、`eng`；不支持的语言会显式拒绝。
- Android ML Kit 不提供与 Tesseract 等价的置信度值，因此 Android 原生识别要求 `min_confidence=0`；返回项的 confidence 不可伪造。
- PC 使用本机安装的 Tesseract 语言包，支持范围取决于本机环境。跨平台 `AutomationSession.find_text()` / 等待 / 点击默认的 `zh`（或 `zh-CN`）在 PC 映射为 `chi_sim+eng`，Android 保留原语言参数；显式 `eng`、`chi_sim` 等保持原样。缺少所请求语言包时明确失败，不降级为仅英文。
- 两端统一 max_results 上限为 500，但识别模型、语言覆盖和结果置信度仍不同。

### 3.5 应用控制与录制

- PC ADB 支持 `stop_app`；Android 原生后端的 `stop_app` capability 为 false。
- Android 录制能力只记录 Mobibot 注入的操作及已接入的语义观察事件，不代表系统级全局原始触摸监听，也不能据此承诺记录所有第三方应用手势。
- Android 原生语义事件进入缓冲区前，必须校验 action 白名单（`view_clicked`、`view_scrolled`、`touch_interaction_start`、`touch_interaction_end`）、应用包名、单调时间戳和屏幕身份；Python SDK 接收端再次独立执行相同 action 白名单校验，不能仅信任手机端；无效控件边界降级为 semantic-only，不伪造坐标；SDK 不接受的负滚动偏移作为缺失可选字段处理。
- 语义观察事件不可回放；任务中断记录也不代表脚本可安全续跑。

### 3.6 截图与投屏

- PC 截图通过 ADB screencap 轮询。
- Android 截图通过 MediaProjection，必须先获得用户授权。
- ADB 连续截图轮询不等于 H.264 视频流；真正低延迟投屏仍依赖 scrcpy 集成及真机测量。
- PNG 结构校验、视觉/OCR 像素上限已经在 SDK 边界执行，但这不等于真机截图帧率、延迟或内存表现已验收。

### 3.7 Android 中断日志的动作重放策略独立校验
- 中断恢复也必须重新校验历史日志中的动作/策略绑定；旧版或外部修改产生的不匹配记录一律要求人工复核，不能因为字段值看似合法就当作可信完成边界。

- Python SDK 会为纯等待/观察、变量和控制流动作标记 `safe`，为设备写入动作标记 `confirm`。
- Android 任务日志不再仅接受枚举值；它在持久化边界独立维护动作白名单，并验证 action 与 replay_policy 必须匹配。未知动作和策略不匹配的事件会被拒绝，且不得覆盖最后一个已确认步骤边界。
- 该校验用于防止 Python 运行时、桥接协议或未来版本错误地将 tap/text/swipe 等设备副作用动作报告为 safe。
- 单步 safe 仍不代表整段脚本可以自动续跑；进程中断后必须人工复核。CI 只证明动作/策略契约测试，不证明真实设备动作可幂等重放。

## 4. 当前未完成项

1. 真实设备验证 tap/swipe/long_press/drag 的坐标边界在旋转、外接显示器和折叠形态变化下的行为。
2. [x] 桌面工作台和脚本执行统一通过 `Phone.press()` 查询 `Phone.supported_keycodes()`；有限 allowlist 会在调用后端前拒绝不支持的 keycode，并列出当前可用项；ADB/旧版后端返回 `None` 时保持系统级透传，不误报所有按键均受支持。
3. 已通过 PR #271 增加 `Phone.text_input_semantics()` 明确区分 PC 光标插入与 Android 全文替换；若要统一实际输入行为，需另行设计不读取/泄露已有敏感文本的方案。
4. 建立 PC Tesseract 与 Android ML Kit 的代表性截图样本集，评估 OCR 准确率、召回率、耗时和语言覆盖。
5. 建立找色/找图跨平台截图回归集，评估阈值、尺度、颜色模式、旋转和设备密度下的结果一致性。
6. 真实 Android 设备验收仍统一安排在首个正式版发布后；Mock/CI 不能代替设备实测。

## 5. 变更记录

- PR #225：原生视觉结果帧尺寸与数量契约。
- PR #255：Android 录制编辑器与 Python SDK 动作参数一致性。
- PR #260：Python 视觉图片像素上限与 Android 对齐。
- PR #261：PC/Android 找色、找图结果数量上限一致。
- PR #262：Android Python 入口与 Kotlin 原生视觉桥接参数和结果校验一致。
- PR #263：PC/Android OCR 结果数量上限一致。
- PR #264：Python OCR 图片像素上限与 Android 对齐。
- PR #265：PNG 完整性校验贯穿 ADB、Android 后端和 Python 入口。
- PR #266：PC/Android 手势时长上限一致。
- PR #268：PC/Android 手势坐标上界按当前逻辑屏幕尺寸统一。
- PR #270：新增 Android 原生按键能力发现 API及 `Phone.supported_keycodes()` 查询接口。
- PR #271：新增 `Phone.text_input_semantics()`，显式披露光标插入与焦点全文替换语义。


## 按键能力执行时校验（2026-12-24）
- Python SDK 的 `Phone.press()` 在后端声明有限按键集合时，先校验 canonical keycode；支持 `BACK` 与 `KEYCODE_BACK` 等 Android 原生别名。
- 不支持的按键在触发设备副作用前失败，并列出后端声明的可用按键。
- ADB 和旧版自定义后端的 `supported_keycodes() == None` 仍保持兼容透传；None 不表示所有 keycode 一定可用。
- 桌面 Python API 帮助与脚本步骤参数编辑器明确提示按键能力查询/校验语义。


## 脚本异常诊断产物

结构化脚本运行发生未处理异常时，桌面端会在脚本目录保存完整 traceback 文本报告，并尝试保存当前 Mobibot 脚本工作区 PNG 截图。截图仅覆盖 Mobibot 自身面板，不截取桌面其它应用；若截图生成失败，仍保留完整异常报告。用户可将 TXT 与同时间戳 PNG 一并用于问题排查。


## 2026-12-24 自动化契约守卫

`tests/test_backend_contract_matrix.py` 将本报告中的关键接口差异锁定为自动化契约：
- PC ADB 与 Android 原生后端都必须实现 `DeviceBackend` 的全部必需方法。
- Android Python 后端调用的桥接方法必须声明在 `AndroidDeviceBridge` Protocol 中；`supported_keycodes` 是显式可选扩展，旧宿主缺少该方法时按 `None` 兼容。
- CI 精确核对两端 capability 矩阵，以及 `insert_at_cursor` / `replace_focused_text` 文本输入语义。
- `Phone.capabilities()` 返回后端能力清单的防御性副本，调用方修改返回字典不会污染后端真实能力。

该测试只验证静态接口和模拟桥接契约，不替代 Android/Windows 真机输入、权限及视觉识别验收。


## 2026-12-26 原生尺寸绑定桥接契约

- Android 新宿主通过 `supports_screen_bound_gestures(serial)` 明确声明原生尺寸绑定；Python 只接受精确布尔 `True`，再调用 `tap_at_screen_size(serial, x, y, width, height)` 或 `swipe_at_screen_size(serial, x1, y1, x2, y2, duration_ms, width, height)`。
- Native 返回 `False` 仅表示已确定在提交前检测到尺寸变化，不可将未知结果或运行异常转化为成功，也不可据此自动重放。旧宿主没有该能力时保留前置再测尺寸检查，这不是原子原生尺寸绑定。
- SDK AST 契约守卫登记全部直接及动态桥接名称；Android JVM 单测核对真实编译桥接类的公开方法、参数类型和布尔/字节/列表等返回类型，防止 Python 拼写或 Kotlin ABI 漂移。CI 不证明真机手势、厂商行为或授权变化已验收。


## 2026-12-26 Android 原生语义事件归一化

- 原生事件缓冲前按 Python SDK 的观察事件契约验证 action、package name（ASCII 包名规则及 255 字符上限）、非负单调时间戳、设备序列号和当前屏幕尺寸/方向。
- 缺失或非法包名、未知 action、负时间戳事件直接丢弃；越界或倒置的控件边界降级为无坐标语义事件，不向 SDK 发送无效像素坐标。
- Android 自定义容器可能报告负滚动偏移；不符合 SDK 非负整数约束的可选滚动字段被省略，其它有效语义信息保留。
- Kotlin 单测覆盖合法身份绑定、包名边界、action/时间戳、越界边界、滚动元数据和设备/显示身份拒绝。以上是代码与模拟测试证据，不替代真实设备验收。


## 2026-12-26 Python 语义接收端 action 白名单复核

- Python SDK 不信任已授权 ADB 通道中的 action 字段仅因其来自 Android；接收端再次只允许 `view_clicked`、`view_scrolled`、`touch_interaction_start`、`touch_interaction_end` 四种语义事件。
- 未知 action、大小写变体、非字符串和非标量 action 均拒绝整页，且不写入事件、不推进游标、不提交来源时间基准。
- 该校验与 Android 原生 normalizer 保持一致，防止错误或未来扩展事件被误解释为有效语义动作。
