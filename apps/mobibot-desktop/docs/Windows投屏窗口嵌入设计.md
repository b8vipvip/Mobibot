# Windows scrcpy 窗口嵌入设计

## 目的

把官方 scrcpy SDL 窗口托管到 PySide6 手机工作区，保留 scrcpy 自己的解码和输入处理，不解析其内部视频/控制 socket。

## 当前实现

`Win32WindowHost` 仅在 Windows 工作：

1. 通过唯一窗口标题查找 scrcpy SDL 顶层窗口。
2. 允许 SDL 窗口晚于 QProcess.started 创建，最多轮询 10 秒。
3. 使用 Win32 `SetParent` 将窗口挂入指定 QWidget 容器。
4. 将窗口样式调整为子窗口并同步容器尺寸。
5. 在进程退出或 UI 关闭时 detach，避免残留错误父窗口关系。
6. 找不到窗口或 Win32 调用失败时明确报错。

## 已知限制

- 这是 Windows 特定的窗口托管技术，不是跨平台 API。
- 不同 Windows 缩放比例、SDL 窗口边框、最大化/最小化、显示器 DPI 变化需要实机验收。
- scrcpy 原生窗口仍由 SDL 处理鼠标和键盘事件；本阶段不会把 Qt 鼠标事件转换为 Android 控制协议。
- 当前窗口标题必须唯一；多设备并发时每台设备应使用独立标题。
- 若 scrcpy 版本或窗口创建行为变化，必须在 Windows CI/实机回归中发现，不得静默吞掉错误。

## 后续

在 Windows 10/11 上测试窗口嵌入、resize、横竖屏旋转、断开重连、关闭清理和多设备并行；再实现 Qt 外层抓抓覆盖层及事件转发。
