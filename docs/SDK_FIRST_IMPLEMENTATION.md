# 第一阶段开发记录：Python SDK 与 ADB 核心

## 目标

建立按键精灵手机助手复刻项目的第一段真实执行链：Windows/PC 端 Python 调用统一 SDK，通过 ADB 控制 Android 手机。

## 本次实现

- ADB 设备发现及在线、离线、未授权状态解析。
- 手机会话及设备可用性检查。
- 点击、滑动、按键、文本输入。
- PNG 截图采集和文件签名校验。
- ADB 命令统一使用参数数组，不通过本地 Shell 拼接执行。
- 超时、命令失败和设备不可用的结构化异常。
- 单元测试和 GitHub Actions 工作流。

## 暂未实现

- 实时投屏窗口和画面交互。
- 抓抓工具（坐标拾取、放大镜、取色、找图、找色）。
- 脚本录制器。
- PySide6 桌面 IDE。
- Android 本地 Python 运行端。
- OCR、AI 脚本生成和插件系统。

## 本地验证

在仓库根目录执行：

```bash
python -m pip install -e ".[dev]"
ruff check .
mypy packages/mobibot-sdk/src/mobibot
pytest --cov=mobibot --cov-report=term-missing
```

真机验收需在安装 Android Platform Tools、开启开发者选项并完成 USB 调试授权的 Android 设备上进行。没有真实设备证据前，不标记真机验收完成。
