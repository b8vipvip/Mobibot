# Mobibot Windows 桌面工作台

本目录是 Mobibot 桌面端独立应用，界面默认简体中文。当前 PR 建立 PySide6 主窗口、设备列表和工作区布局；实时视频流、反向触控和抓抓工具将在后续独立 PR 接入。

## Windows 便携版

GitHub Actions 的 Windows 桌面端工作流会在桌面端测试通过后构建：
- `Mobibot-Windows-x64.zip`：解压后运行 `Mobibot/Mobibot.exe`。
- `Mobibot-Setup-x64.exe`：Windows 安装程序，支持开始菜单/可选桌面快捷方式和正常卸载。

两种方式均不需要用户另行安装 Python；CI 会对便携版和安装后的程序分别执行启动/关闭冒烟测试，并对安装程序执行安装/卸载测试。当前安装程序尚未代码签名，Windows SmartScreen 可能显示未知发布者提示。

设备连接和投屏仍依赖 Android Platform Tools（`adb`）与官方 `scrcpy`；当前便携包不捆绑这两个外部工具。请先安装并加入系统 PATH，再连接 Android 设备。无设备或未授权时，桌面端会显示中文状态，不会伪造连接成功。

CI 构建产物附带 `BUILD_INFO.txt`，记录应用版本与 Git 提交。`--smoke-test` 仅供自动化构建验证窗口创建和关闭，不进入普通启动流程。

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


## Windows 安装版 Python 脚本运行环境

Windows 便携版和安装版在 `runtime/python.exe` 中附带独立 CPython 运行时，以及 Mobibot SDK 的视觉/OCR Python 依赖。脚本编辑器在打包版中使用该解释器启动用户脚本，不依赖用户另外安装 Python，也不会错误地再次启动 Mobibot GUI 主程序。开发环境仍使用当前 Python 解释器；断点调试在桌面进程内执行，使用现有断点和单步调试器。

该运行时与桌面 GUI 的 PyInstaller 环境隔离；用户脚本仍以当前 Windows 用户权限执行。运行前会显示执行确认，只有可信脚本才应运行。Tesseract OCR 引擎和 Android ADB 等外部系统程序仍需按对应功能单独安装/配置。


## Windows 正式版 Authenticode 签名

Windows 正式发行的便携版主程序和安装程序必须分别完成 Authenticode 签名，并在分发报告中核对两者的预期证书 SHA-256。签名辅助脚本为 `scripts/sign_windows_release.ps1`，通过受保护环境变量读取 PFX 路径、PFX 密码、独立预期证书 SHA-256 和可选 RFC 3161 时间戳 URL：

- `MOBIBOT_WINDOWS_SIGNING_CERTIFICATE_PATH`
- `MOBIBOT_WINDOWS_SIGNING_CERTIFICATE_PASSWORD`
- `MOBIBOT_WINDOWS_EXPECTED_CERTIFICATE_SHA256`
- `MOBIBOT_WINDOWS_TIMESTAMP_URL`

正式发行必须使用受保护 GitHub Environment Secrets，并调用 `-RequireSignature -RequireTimestamp`；时间戳 URL 必须是 HTTPS。签名脚本会核对 PFX 内证书的私钥、有效期与 Code Signing EKU（OID `1.3.6.1.5.5.7.3.3`），再核对 signtool 签名结果、系统 Authenticode `Valid` 状态及实际签名证书指纹。signtool 的签名与验证子进程均设有 120 秒超时并保留标准输出/错误输出，防止发布门禁无限等待。常规 CI 每次生成临时自签名证书并信任于当前 runner，仅验证签名链路和报告门禁；临时证书和 CI 产物不得用于正式分发。真实受信任发布证书、时间戳服务和目标 Windows 主机升级/回滚仍需单独配置与验收。
