# Mobibot Python SDK

Mobibot Python SDK 是按键精灵手机助手复刻项目的核心自动化接口层。

当前首批能力：
- ADB 设备发现与连接状态读取
- 单设备会话
- 点击、滑动、按键和文本输入
- PNG 截图字节流获取
- 应用安装检查、启动和停止（不清除应用数据）
- 显式超时、设备序列号和结构化异常

## 安装开发版

在仓库根目录执行：

```bash
python -m pip install -e ".[dev]"
```

## 示例

```python
from mobibot import AdbClient, Phone

adb = AdbClient()
phones = adb.list_devices()
if not phones:
    raise RuntimeError("没有发现已授权的 Android 手机")

phone = Phone(adb, serial=phones[0].serial)
phone.launch_app("com.example.demo")
phone.tap(540, 960)
phone.swipe(540, 1500, 540, 500, duration=0.4)
phone.press("KEYCODE_BACK")
phone.stop_app("com.example.demo")

image_bytes = phone.screenshot()
with open("手机截图.png", "wb") as image_file:
    image_file.write(image_bytes)
```

应用启动前会先检查包是否安装；停止应用使用 Android `am force-stop`，不会清除用户数据。包名在进入 ADB 命令前进行严格校验。

此阶段不包含抓抓 UI、录制器或 Android 本地运行端。
