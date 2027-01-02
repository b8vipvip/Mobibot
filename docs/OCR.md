# OCR 文字识别与坐标定位

## 安装

Mobibot 将 OCR 作为可选能力，不会让基础 ADB/脚本功能强制依赖 OCR：

```powershell
pip install "mobibot[ocr]"
```

此外还必须单独安装 **Tesseract OCR** 可执行程序，并安装对应的语言数据包。默认语言为 `chi_sim+eng`，需要简体中文和英文 traineddata。仅安装 Python 的 pytesseract 包不代表 Tesseract 引擎或语言包已经安装。

安装后检查：

```powershell
tesseract --version
tesseract --list-langs
```

若命令不可用，请将 Tesseract 安装目录加入 PATH；若缺少 `chi_sim`，请安装对应中文语言数据包。

## SDK 用法

```python
from mobibot import AdbClient, Phone, find_text

phone = Phone(AdbClient(), "设备序列号")
matches = find_text(
    phone.screenshot(),
    language="chi_sim+eng",
    min_confidence=55,
    timeout=10,
)

for item in matches:
    print(
        item.text, item.x, item.y, item.width, item.height,
        item.confidence, item.frame_sha256, item.frame_sequence, item.captured_at,
    )
```

也可以传入 `ScreenFrame`。SDK 会校验 ScreenFrame 声明的宽高与 PNG 实际尺寸一致；不一致时拒绝输出可能错位的坐标。搜索区域使用原始截图像素的 `(x, y, width, height)`；返回的坐标始终加上区域偏移，仍处于整张截图的原始设备像素空间。每个结果附带输入 PNG 的 SHA-256（`frame_sha256`），用于确认坐标对应的原始帧。输入 `ScreenFrame` 时还会保留 `frame_sequence` 和 `captured_at`；直接传 PNG bytes 时这两个采集元数据字段为 `None`。

## 参数与错误

- `language`：Tesseract 语言代码，默认 `chi_sim+eng`。
- `region`：可选搜索区域，必须完全位于截图范围内。
- `min_confidence`：最低置信度，0～100。
- `max_results`：最多返回的文字块数量。
- `timeout`：单次识别超时秒数；超时会终止并抛出 `TimeoutError`。

缺少 Pillow/pytesseract、Tesseract 可执行程序或语言包时会给出明确错误。识别结果为空不代表引擎故障，也不代表文字一定不存在。

## 准确率边界

SDK 自动化测试使用假 OCR 引擎结果，只验证参数、坐标偏移、结果过滤和错误处理，不证明真实识别准确率。真实验收必须使用不同分辨率、字体、深浅主题、中文/英文混合、模糊与缩放截图，统计文字识别准确率、召回率、坐标框偏差和耗时。桌面抓抓工具已提供 OCR 语言和置信度设置、异步文字识别、结果列表、截图文字框叠加，以及将选中文字转换为可编辑 Python 定位代码并插入编辑器。代码插入不会自动执行。UI 自动化测试只验证状态、结果呈现和坐标/代码传递；真实 OCR 准确率仍须使用真实中文/英文截图单独评估。



## Android 本机 OCR

Android Runtime 已内置 ML Kit 中文/拉丁文字识别，不需要在手机 APK 内安装
Tesseract、Pillow 或 OpenCV。通过 AndroidRuntimeBackend 创建 Phone 后，可使用统一自动化会话：

```python
from mobibot import AutomationSession, Phone, AndroidRuntimeBackend

phone = Phone.from_backend(AndroidRuntimeBackend(android_bridge))
automation = AutomationSession(phone)

# Android ML Kit 当前支持 zh / zh-CN / chi_sim / chi_sim+eng / eng。
matches = automation.find_text("登录", language="zh")
match = automation.wait_for_text("登录", timeout=10, exact=True)
if match is not None:
    automation.tap_text("登录", exact=True)
```

`find_text` 可传入原始屏幕像素区域 `(x, y, width, height)`。Android ML Kit 桥接目前
不提供逐行置信度，原生 TextMatch.confidence 为 None；原生 OCR 会返回 Android `uptimeMillis`
换算的单调时钟秒数 `captured_at`（毫秒精度，排除深度睡眠），与 Android 运行时的 uptime 时间线一致；不会伪造帧序号
（`frame_sequence` 为 None）。旧版桥接未提供时间戳时兼容返回 None。Android 原生后端只接受
`min_confidence=0`，不会伪造置信度。tap_text 只在唯一匹配时点击，并在点击前重新截图
核对 SHA-256；画面变化、缺失指纹、重复目标或截图尺寸变化均会阻止点击。
真机仍需验证不同字体、语言、低分辨率、复杂背景及区域坐标准确率。

### 脚本动作

JSON 自动化脚本也支持 OCR 动作：

```json
{
  "action": "wait_text",
  "params": {"target": "登录", "exact": true, "timeout": 15, "interval": 0.5}
}
```

`tap_text` 仅在目标文字唯一时点击；`wait_text` 等待唯一匹配并支持脚本取消。
脚本参数支持 `language` 和 `region`。若目标不存在、出现多个匹配项或等待超时，
脚本会以明确步骤错误结束，不会猜测点击位置。

### 混合语言与区域边界

先运行 `tesseract --list-langs`。默认组合需要同时列出 `chi_sim` 和 `eng`。
缺少任一语言时 SDK 报告缺项并停止识别。仅处理英文时可显式传入 `language="eng"`。
识别框必须完整位于原图或指定搜索区域内，允许恰好贴边。越界框和超出
0～100 的置信度会被丢弃，不占用返回数量上限。
