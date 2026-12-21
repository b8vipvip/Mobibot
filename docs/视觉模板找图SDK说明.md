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
)
for item in matches:
    print(item.x, item.y, item.width, item.height, item.score)
\`\`\`

- 截图支持 PNG bytes 或 SDK ScreenFrame；模板支持 OpenCV 可解码的图片字节。
- 使用 TM_CCOEFF_NORMED 计算匹配分数，阈值范围 0～1。
- 搜索区域与结果坐标均使用原始截图像素。
- 返回匹配框和分数，按分数从高到低排列。
- 每次命中后对模板周围区域进行邻域抑制，避免同一目标重复报告。
- 当前是固定尺寸模板匹配；不自动缩放模板、不处理旋转/透视变化。不同 DPI 或图标尺寸需要提供对应模板。
- 模板匹配结果需要在真机上核对；分数不是概率，也不能保证语义识别正确。
