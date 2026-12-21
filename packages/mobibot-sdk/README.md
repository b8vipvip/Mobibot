# Mobibot Python SDK

Mobibot Python SDK 是按键精灵手机助手复刻项目的核心自动化接口层。

当前首批能力：
- ADB 设备发现与连接状态读取
- 单设备会话
- 点击、滑动、按键和文本输入
- 截图字节流获取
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
phone.tap(540, 960)
phone.swipe(540, 1500, 540, 500, duration=0.4)
phone.press("KEYCODE_BACK")
image_bytes = phone.screenshot()
with open("手机截图.png", "wb") as image_file:
    image_file.write(image_bytes)
```

更多接口约束见仓库中文文档。此阶段不包含抓抓 UI、录制器或 Android 本地运行端。
