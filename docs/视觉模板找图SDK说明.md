# 视觉模板找图 SDK 说明

## 安装

\`\`\`bash
pip install "mobibot[vision]"
\`\`\`

视觉 extra 包含 Pillow 与 OpenCV headless，不依赖桌面 GUI 组件。

## API

\`\`\`python
from mobibot.vision import find_image

matches = find_image(
    phone.screenshot(),
    open("登录按钮.png", "rb").read(),
    threshold=0.92,
    region=(0, 100, 1080, 1600),
    max_results=10,
    scales=(0.8, 0.9, 1.0, 1.1, 1.2),
)
for item in matches:
    print(item.x, item.y, item.width, item.height, item.score)
\`\`\`

- 截图支持 PNG bytes 或 SDK ScreenFrame；模板支持 OpenCV 可解码的图片字节。
- 使用 TM_CCOEFF_NORMED 计算匹配分数，阈值范围 0～1。
- 搜索区域与结果坐标均使用原始截图像素。
- 返回匹配框和分数，按分数从高到低排列。
- 每个尺度内先执行邻域抑制，再跨尺度按重叠率去重，避免同一目标重复报告。
- `scales` 是可选的相对尺寸列表，必须是 1～15 个 0.25～4.0 之间的有限数值元组；默认 `(1.0,)` 保持旧版固定尺寸行为。
- 多尺度仅处理尺寸变化，不处理旋转、透视、主题颜色变化；建议按实际设备 DPI 选择少量尺度，避免无谓增加计算量。
- 模板匹配结果需要在真机上核对；分数不是概率，也不能保证语义识别正确。
