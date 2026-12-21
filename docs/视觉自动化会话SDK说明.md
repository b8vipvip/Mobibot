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
)

if match:
    # 点击匹配框中心
    automation.tap_image(
        open("登录按钮.png", "rb").read(),
        threshold=0.92,
    )
\`\`\`

## API

- find_image / find_color：获取当前截图的视觉匹配结果。
- wait_for_image / wait_for_color：按间隔轮询，直到出现目标或超时；超时返回 None。
- tap_image：点击首个匹配模板的中心点。
- tap_color：点击第一个匹配像素。
- timeout 和 interval 必须是有限正数。

## 安全约束

- 执行点击前检查 PNG 图像头和尺寸。
- 截图宽高必须与 Android 逻辑屏幕尺寸一致，否则拒绝点击。
- 坐标必须在截图边界内。
- 本 API 只负责单次定位与点击，不提供绕过应用安全机制、验证码识别或账号风控的能力。
- 真机测试必须确认目标模板唯一性和点击位置；模板匹配分数不是概率。
