# Mobibot Windows 桌面工作台

本目录是 Mobibot 桌面端独立应用，界面默认简体中文。当前 PR 建立 PySide6 主窗口、设备列表和工作区布局；实时视频流、反向触控和抓抓工具将在后续独立 PR 接入。

## 开发环境

- Windows 10/11 x64
- Python 3.10+
- Android Platform Tools（adb）并加入 PATH

在仓库根目录执行：

```powershell
python -m pip install -e .\packages\mobibot-sdk
python -m pip install -e .\apps\mobibot-desktop
mobibot-desktop
```

也可以使用 `python -m mobibot_desktop` 启动。

## 当前功能边界

- 定时刷新 ADB 设备列表，展示序列号、型号、连接状态、Android 版本和分辨率。
- 选择设备后展示设备详情。
- 预留手机投屏工作区，当前明确显示视频流尚未接入。
- ADB 缺失、设备未授权和离线状态均以中文显示，不伪造连接成功。

此版本是桌面工作台骨架，不代表已完成投屏或真实设备触控验收。
