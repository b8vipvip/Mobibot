# 视觉自动化会话 SDK 说明

## 目标

将 SDK 的找图/找色结果安全地连接到手机触控动作，避免脚本作者手动拼接截图坐标和点击逻辑。

## 示例

\`\`\`python
from mobibot import AdbClient, Phone
from mobibot.automation import AutomationSession

phone = Phone(AdbClient(), "设备序列号")
automation = AutomationSession(phone)

# 等待登录按钮出现
match = automation.wait_for_image(
    open("登录按钮.png", "rb").read(),
    timeout=15,
    interval=0.5,
    threshold=0.92,
    scales=(0.8, 1.0, 1.2),
)

if match:
    # 点击匹配框中心
    automation.tap_image(
        open("登录按钮.png", "rb").read(),
        threshold=0.92,
        scales=(0.8, 1.0, 1.2),
    )
\`\`\`

## API

- find_image / find_color：获取当前截图的视觉匹配结果。
- wait_for_image / wait_for_color：按间隔轮询，直到出现目标或超时；超时返回 None。
- tap_image：默认点击首个匹配模板的中心点；可传入 `match_bounds=(x, y, width, height)`，只点击重新找到的指定框，不匹配就返回 None。
- tap_color：默认点击第一个匹配像素；可传入 `match_xy=(x, y)` 限定已选像素，不回退到其他位置。
- tap_text：默认要求唯一目标文字，支持显式 `min_confidence`（Android 原生 OCR 只支持 0，不伪造置信度）。
- 找图的 `scales` 支持 1～15 个 0.25～4.0 的比例，默认 `(1.0,)`；Android 原生后端与桌面 OpenCV 后端都执行多尺度搜索。
- 找色的 `mode="channel"` 保持逐通道容差；`mode="euclidean"` 使用 RGB 三维欧氏距离，容差范围为 0～442。
- timeout 和 interval 必须是有限正数。

## 安全约束

- 执行点击前检查 PNG 图像头和尺寸。
- PC 和 Android 找色/找图在派发前均重新采集并核对截图内容（PC 比对实际字节，Android 原生比对源帧 SHA-256），内容已变化时拒绝使用旧坐标；动态页面可能需要等待稳定后重试。
- 截图宽高必须与 Android 逻辑屏幕尺寸一致，否则拒绝点击。
- 抓抓生成的找图代码还绑定当次模板的 SHA-256 与字节数；文件被修改时要求重新选择，不执行旧脚本。重新检查帧只是一道保护，不等同于原子屏幕读取/触控或业务成功。
- 坐标必须在截图边界内。
- 本 API 只负责单次定位与点击，不提供绕过应用安全机制、验证码识别或账号风控的能力。
- 真机测试必须确认目标模板唯一性和点击位置；模板匹配分数不是概率。
