# DeviceBackend 跨平台设备后端

## 目的

`Phone` 是 Python 脚本层的统一手机 API，但不能让它永久绑定桌面电脑上的 ADB subprocess。Android APK 内没有可假设存在的 adb 可执行程序或 adb server，因此 Android 原生运行时需要自己的设备控制实现。

## 当前抽象

- `DeviceBackend`：定义 Phone 所需的设备能力协议。
- `AdbBackend`：把现有 `AdbClient` 包装为 DeviceBackend，保持桌面端现有 ADB 行为。
- `Phone.from_backend(backend)`：允许 Android Kotlin/Python 桥接后端在不创建 AdbClient 的情况下复用 Phone 高层 API。
- `Phone(adb, serial)`：原构造方式保持兼容，内部自动创建 AdbBackend。

协议当前覆盖：就绪检查、点击、滑动/长按、按键、按键能力查询、文本输入语义查询、文本输入、截图、屏幕尺寸、应用安装检查、启动和停止。内置后端提供 capabilities()，明确报告平台能力；早期第三方后端若尚未实现该可选方法，Phone 会保守回退到基础 DeviceBackend 能力并将扩展能力标记为不支持。

## 当前能力差异

| 能力 | 桌面 ADB | Android APK 原生桥接 |
|---|---:|---:|
| 点击/滑动/按键/文本 | 支持 | 支持 |
| 截图/屏幕尺寸 | 支持 | 支持（需系统授权） |
| 应用安装检查/启动 | 支持 | 支持 |
| 强制停止其他应用 | 支持 | 不支持（Android 普通应用权限边界） |
| 操作录制 | 不支持该后端原生录制 | 支持 |
| 原生 OCR/找色/找图 | 不支持（可由 SDK 本地能力处理） | 支持 |

脚本可通过 `Phone.capabilities()` 查询当前后端明确声明的能力，并通过 `Phone.supported_keycodes()` 查询按键范围、通过 `Phone.text_input_semantics()` 查询文本输入语义。返回有限集合表示后端有封闭支持列表；返回 `None` 表示后端不声明封闭列表，具体按键仍由设备/系统校验，不代表所有 keycode 都必然可用。Android 原生后端只公开 `KEYCODE_HOME`、`KEYCODE_BACK`、`KEYCODE_RECENTS`、`KEYCODE_NOTIFICATIONS`、`KEYCODE_QUICK_SETTINGS` 五种系统按键；ADB 后端返回 `None`。该清单表示后端实现能力，不代表设备权限已授予；实际操作仍必须执行权限/就绪检查。Android 的 `stop_app` 会在 Python API 层明确抛出 `NotImplementedError`，不会把 Kotlin 桥接的 UnsupportedOperationException 当作一般运行故障。

## Android 原生实现

Android APK 已使用 `AndroidRuntimeBackend`，由 Kotlin 宿主注入 `AndroidNativeDeviceBridge`。Python SDK 只依赖 DeviceBackend 协议，不直接导入 Android SDK，也不在 Android 端执行 adb subprocess。

Kotlin 服务负责系统权限和原生 API：
- 用户授权后的无障碍服务/手势执行。
- MediaProjection 屏幕采集与会话授权。
- 屏幕尺寸、旋转和设备状态。
- 应用包安装检查与启动；强制停止其他应用受 Android 权限边界限制，当前明确不支持。
- 通过结构化请求/响应把操作结果传回 Python。

## 兼容性要求

1. 原有 `Phone(AdbClient(), serial)` 用法保持不变。
2. 现有 Desktop ADB 单元测试必须继续通过。
3. 新后端不要求持有 AdbClient，`Phone.adb` 为 `None`。
4. 坐标和时长校验仍由 Phone 统一执行，后端只负责平台操作。
5. 后续 AndroidRuntimeBackend 不能绕过用户授权或系统隐私控制。


## 按键能力查询

`Phone.supported_keycodes()` 返回规范化的大写按键名称集合，或 `None`：

- Android 原生后端：从 Kotlin 桥接读取无障碍服务实际实现的五种系统全局动作。
- PC ADB 后端：返回 `None`，表示不声明封闭 allowlist，具体按键由 Android 系统/设备固件决定。
- 旧版第三方后端或旧版 Android 桥接未实现该可选方法时也返回 `None`，保持向后兼容。

调用方应先查询该接口，再按当前平台能力构造脚本；最终执行仍可能因系统状态或设备策略而失败。


## 文本输入语义查询

`Phone.text_input_semantics()` 不读取输入框现有内容，也不访问系统剪贴板，只返回后端声明的操作语义：

- `insert_at_cursor`：ADB `input text` 在当前光标/选区位置发送字符。
- `replace_focused_text`：Android Accessibility `ACTION_SET_TEXT` 替换当前焦点输入节点的全部文本；没有可访问焦点或控件拒绝设置时，操作明确失败。
- `None`：旧版或自定义后端未声明语义；调用方不得推断其行为。

该查询是静态能力描述，不代表当前屏幕一定存在可输入控件。Android 密码框及安全输入控件可能拒绝 `ACTION_SET_TEXT`。


## 桌面投屏断连自动重连

- 只有当前正在投屏的设备断连/变为离线时，桌面工作台才为该设备序列号建立一次性 reconnect target；普通设备扫描丢失仍保持原有“用户重新选择”行为。
- 设备列表暂时移除目标设备时保留该序列号；同一设备重新授权并恢复在线后自动重新选中。
- 若旧 scrcpy 进程仍在退出，等待其 finished 回调后再启动；若设备先恢复，则等待旧进程退出；只有序列号仍匹配且设备 ready 时才重新启动。
- 用户主动选择另一台设备、窗口关闭或 scrcpy 嵌入/启动失败都会清除 reconnect target，避免启动到错误设备或无限重试。
- 自动重连只恢复投屏，不会自动重放正在执行或中断的手机操作/脚本；脚本恢复仍需单独的检查点、幂等策略和设备状态核验。


## Windows 投屏物理键盘透传

Windows 投屏触控覆盖层只接管鼠标点击/长按/拖动，并显式保持 `Qt.NoFocus`。用户点击手机画面时，覆盖层请求宿主通过 `Win32WindowHost.focus_child()` 将键盘焦点转交给 scrcpy 原生子窗口；该方法在跨进程线程间短暂使用 `AttachThreadInput`，设置并验证目标焦点后立即解除关联。脚本运行期间覆盖层不发出焦点转交请求。该路径需要 Windows 真机与真实键盘实测；CI 仅验证 Win32 调用顺序及失败保护。
