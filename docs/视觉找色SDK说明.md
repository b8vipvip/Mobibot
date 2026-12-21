# 视觉找色 SDK 说明

## 安装

视觉模块采用可选依赖，不把 Pillow 强制加入基础 ADB SDK：

```bash
pip install "mobibot[vision]"
```

## API

```python
from mobibot.vision import find_color

matches = find_color(
    phone.screenshot(),
    (255, 80, 20),
    tolerance=12,
    region=(100, 200, 500, 600),
    max_results=50,
)
for item in matches:
    print(item.x, item.y, item.rgb)
```

- 输入支持 PNG bytes 或 SDK ScreenFrame。
- 颜色使用 RGB 三元组，通道范围 0～255。
- tolerance 是逐通道最大绝对误差。
- region 使用原始截图像素坐标，格式为 x、y、宽、高。
- 结果按从上到下、从左到右返回；max_results 限制结果数量。
- 当前实现是基础像素扫描，不包含连通区域聚类、颜色聚类、抗锯齿语义和实时视频帧调度。
