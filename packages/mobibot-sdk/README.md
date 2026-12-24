# Mobibot Python SDK

Mobibot Python SDK 是按键精灵手机助手复刻项目的核心自动化接口层。

当前首批能力：
- ADB 设备发现、连接状态读取、Android 版本/SDK/屏幕详情及断线重连等待
- 单设备会话
- 点击、双击、长按、滑动、拖动、按键和文本输入
- PNG 截图字节流获取
- 按指定帧率连续采集屏幕帧，附带序号、时间戳和图像尺寸
- 投屏视口等比缩放、居中显示及设备/桌面坐标双向映射
- 读取 Android 当前逻辑屏幕尺寸（优先采用系统覆盖尺寸）
- 屏幕方向判断
- 应用安装检查、启动和停止（不清除应用数据）
- 显式超时、设备序列号和结构化异常
- 设备断线后等待恢复，并再次确认授权状态

## 安装开发版

在仓库根目录执行：

```bash
python -m pip install -e ".[dev]"
```

## 示例

```python
from mobibot import AdbClient, Phone, ScreenSize, ViewportTransform

adb = AdbClient()
phones = adb.list_devices()
if not phones:
    raise RuntimeError("没有发现已授权的 Android 手机")

# USB 线缆重新连接后，等待设备恢复并确认授权状态。
device = adb.wait_for_device(phones[0].serial, timeout=60)
details = adb.get_device_info(device.serial)
print(details.android_version, details.android_api_level, details.screen_size)
phone = Phone(adb, serial=device.serial)
size = phone.screen_size()
print(f"屏幕尺寸：{size.width} × {size.height}")

phone.launch_app("com.example.demo")
phone.tap(size.width // 2, size.height // 2)
phone.double_tap(size.width // 2, size.height // 2, interval=0.1)
phone.long_press(size.width // 2, size.height // 2, duration=1.2)
phone.drag(100, 200, 500, 800, duration=0.6)
phone.swipe(
    size.width // 2, size.height * 3 // 4,
    size.width // 2, size.height // 4,
    duration=0.4,
)

phone.stop_app("com.example.demo")

# 连续采集 5 FPS 屏幕帧；关闭生成器即可停止。
for frame in phone.iter_screenshots(fps=5, max_frames=10):
    print(frame.sequence, frame.width, frame.height, frame.captured_at)
    # frame.png 可交给桌面投屏/抓抓界面进行显示。

# 将手机画面等比居中显示在 1000×800 的桌面区域。
transform = ViewportTransform(
    device_size=ScreenSize(width=frame.width, height=frame.height),
    viewport_width=1000,
    viewport_height=800,
)
# 桌面鼠标坐标反算为手机坐标；黑边区域会抛出 ValueError。
device_x, device_y = transform.to_device(500, 400)

image_bytes = phone.screenshot()
with open("手机截图.png", "wb") as image_file:
    image_file.write(image_bytes)
```

屏幕尺寸来自设备 `wm size`，表示当前逻辑显示区域，不保证等同于物理面板分辨率；系统存在 Override size 时优先采用覆盖尺寸。截图仍以原始 PNG 字节返回，后续由桌面抓抓模块负责图像解码、缩放和坐标映射。

应用启动前会先检查包是否安装；停止应用使用 Android `am force-stop`，不会清除用户数据。包名在进入 ADB 命令前进行严格校验。

连续采集当前使用 ADB screencap 轮询，不是 H.264 视频流；实际帧率受设备、连接方式和主机性能影响。此阶段尚未包含桌面投屏 UI、触控反向映射、录制器或 Android 本地运行端。


## Android 原生视觉后端

当 Phone 由 AndroidRuntimeBackend 创建时，AutomationSession.find_color()、
find_image()、wait_for_color()、wait_for_image() 会优先调用 Android
Kotlin Bitmap 原生视觉桥接，不要求 Android APK 内安装 Pillow、OpenCV 或 Tesseract。
Android 原生匹配结果携带来源截图 SHA-256；tap_color() / tap_image() 在点击前
重新采集屏幕并核对指纹，画面变化或缺少指纹时拒绝使用旧坐标。桌面 ADB 后端仍使用
SDK 可选视觉依赖。模板找图目前为实验性采样匹配，真机准确率与性能仍待验收。


## Android 原生 OCR 自动化

AndroidRuntimeBackend 可将设备内 ML Kit OCR 接入 AutomationSession：
`find_text`、`wait_for_text`、`tap_text` 支持文字定位、等待和唯一目标点击。
识别结果携带来源截图 SHA-256，点击前重新采集并校验，屏幕变化时拒绝使用旧坐标。
ML Kit 当前不提供逐行置信度，Android 原生 TextMatch.confidence 为 None，
因此 Android 原生 OCR 不支持 min_confidence 过滤（必须为 0）。区域筛选使用
原始截图像素坐标。桌面 ADB 后端仍使用可选 Tesseract OCR。