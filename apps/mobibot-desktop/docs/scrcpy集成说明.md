# scrcpy 集成说明

## 当前实现

桌面端通过官方 scrcpy 可执行程序提供 Android 实时投屏，不复制或解析 scrcpy 私有 socket 协议。

当前代码已实现：

- 在 PATH 或显式路径中发现 `scrcpy.exe`，读取版本并显示可诊断错误。
- 按指定 ADB 序列号启动独立 scrcpy 进程，参数使用数组传递，不经过 shell。
- 使用 Qt `QProcess` 异步管理启动、输出、停止、超时强制结束和退出回调。
- Windows 通过 Win32 `FindWindowW/SetParent/SetWindowPos` 将 scrcpy SDL 窗口嵌入工作区。
- 容器大小变化时使用 Win32 客户区物理像素调整原生窗口；Qt 触控层继续使用 Qt 逻辑像素，二者按客户区比例对齐。
- 触控覆盖层按设备屏幕宽高比计算居中有效视口；点击、长按、拖动均通过统一的 `ViewportTransform` 映射回设备原始像素。
- 有效视口以外的 letterbox 黑边不允许触发设备输入。
- 容器尺寸、设备分辨率/方向、屏幕/DPI 变化时取消跨坐标系的在途手势并同步视口。
- 设备旋转或分辨率变化后，先禁用触控、停止旧 scrcpy 会话；旧进程退出后以最新选中设备状态重启。只有新窗口嵌入成功且设备仍匹配时才重新开放触控。
- 设备切换、离线、窗口嵌入失败和过期嵌入回调均执行安全清理；失败不会继续触发旋转自动重启循环。

## 坐标与黑边规则

1. Android 设备原始屏幕像素是目标坐标系。
2. Qt 覆盖层的逻辑尺寸是鼠标事件坐标系。
3. `ViewportTransform` 根据设备宽高比和覆盖层逻辑宽高计算等比缩放后的有效画面区域，并在两侧或上下居中留黑边。
4. 鼠标点只有落在有效画面区域内才会映射；黑边点击、长按和拖动均拒绝。
5. Win32 原生 scrcpy 子窗口通过 `GetClientRect` 读取宿主客户区物理尺寸，并以该尺寸调整窗口。Qt 覆盖层保持在同一宿主 QWidget 内，不能再额外对鼠标坐标乘以 Windows DPI 比例，否则会重复缩放。
6. 显示器/DPI 或设备方向切换期间，旧手势一律取消；旋转重建完成前触控保持禁用。

## Windows 安装与检查

推荐使用官方 Windows 发布包，解压后将包含 `scrcpy.exe` 的目录加入 PATH。也可使用官方 WinGet 安装方式：

```powershell
winget install --exact Genymobile.scrcpy
```

安装后检查：

```powershell
scrcpy --version
scrcpy --help
adb devices
```

确保手机已开启 USB 调试并在设备端确认授权。无线调试设备需先完成 ADB 配对/连接，并在 Mobibot 设备列表中显示为已连接。

## 自动化测试覆盖

桌面端 Qt 单元测试覆盖：

- scrcpy 参数构造、进程停止幂等及旧停止计时器保护。
- 窗口嵌入失败后的进程清理。
- 设备切换、设备离线、同设备方向变化与旋转重建。
- 旋转重建期间切换设备时采用最新选择设备。
- 旋转/DPI 变化期间取消手势，窗口变化后同步覆盖层。
- 竖屏/横屏映射、有效视口、黑边拒绝、点击/长按/拖动。
- scrcpy 失败、过期窗口嵌入回调不得重新开放触控。

自动化测试和 Windows CI 只验证可重复的软件逻辑，不等于真实手机与显示器验收。

## 尚需真实设备验收

至少使用两台 Android 手机完成并记录：

- USB 与 Wi-Fi ADB 连接、设备切换及断线恢复。
- 横屏/竖屏连续切换，确认视频画面、有效视口与触控坐标一致。
- 桌面窗口反复缩放，确认点击、长按、拖动准确。
- 不同 DPI 显示器之间拖动窗口，确认没有偏移或重复缩放。
- 在黑边位置点击、长按和拖动，确认手机没有收到输入。
- 旋转、断连、scrcpy 崩溃、窗口嵌入失败期间，确认不会向旧设备或旧坐标发送输入。
- 长时间运行并观察进程、线程、窗口句柄和内存是否稳定。

未完成上述实测前，不得将 Issue #56 标记为全部验收完成，也不得以 CI 通过代替实机结论。

## 官方资料

- https://github.com/Genymobile/scrcpy
- https://github.com/Genymobile/scrcpy/blob/master/doc/windows.md
- https://github.com/Genymobile/scrcpy/blob/master/doc/connection.md
- https://github.com/Genymobile/scrcpy/blob/master/doc/video.md
