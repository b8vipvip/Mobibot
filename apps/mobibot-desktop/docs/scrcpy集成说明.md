# scrcpy 集成说明

## 当前实现边界

本适配层调用官方 scrcpy 可执行程序，负责：

- 在 PATH 或用户指定路径中发现 `scrcpy.exe`。
- 读取客户端版本并明确报告检测失败。
- 为指定 ADB 序列号构造独立参数数组，不经过 shell。
- 配置最大画面尺寸、帧率、视频码率、窗口标题和音频开关。
- 使用 Qt `QProcess` 异步启动、读取输出、停止及强制结束进程。
- 将进程启动、输出、错误和退出事件转成 Qt 信号。

本阶段不会解析 scrcpy 私有 socket 协议，也不会声称已把 SDL 窗口嵌入 Qt。视频显示窗口集成、输入事件接管和坐标反向映射仍属于后续独立任务。

## Windows 安装

推荐使用官方 Windows 发布包，解压后将包含 `scrcpy.exe` 的目录加入 PATH。官方 Windows 指南也提供 WinGet 安装方式：

```powershell
winget install --exact Genymobile.scrcpy
```

安装后验证：

```powershell
scrcpy --version
scrcpy --help
```

## 后续接入步骤

1. 在桌面 UI 中选择一个状态为“已连接”的 ADB 设备。
2. 使用设备序列号创建 `ScrcpyConfig`，启动独立 scrcpy 进程。
3. 收集进程日志、退出码和退出状态，显示给用户。
4. 下一阶段再实现 Windows 原生窗口句柄接管或官方支持的无窗口帧输出方案，并单独测试鼠标/键盘输入映射。
5. 实测 USB/Wi-Fi、多设备并发、旋转、断连恢复和资源占用。

## 官方资料

- https://github.com/Genymobile/scrcpy
- https://github.com/Genymobile/scrcpy/blob/master/doc/windows.md
- https://github.com/Genymobile/scrcpy/blob/master/doc/connection.md
- https://github.com/Genymobile/scrcpy/blob/master/doc/video.md
