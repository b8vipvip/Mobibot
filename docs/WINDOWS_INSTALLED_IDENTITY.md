# Windows 当前安装身份核对（升级前只读）

`scripts/verify_windows_installed_identity.py` 将维护者明确选择的安装目录与已独立确认来源的**旧正式回滚包**对照。默认只读取 `Mobibot.exe`、`runtime/python.exe` 和 `BUILD_INFO.txt` 三个核心文件，要求实际字节 SHA 与可信便携 ZIP 一致；`--verify-all-distribution-files` 可选择核对 ZIP 中全部分发文件，额外安装文件和用户数据不被扫描或删除。预期版本、完整提交 SHA、两份分发包和发布证书指纹均必填。任何缺失/替换或路径链接都不能当作匹配证据。

```powershell
python scripts/verify_windows_installed_identity.py --installed-root "C:/Program Files/Mobibot" `
  --rollback-report old/windows-distribution-report.json --rollback-commit OLD_40_HEX `
  --rollback-version 0.1.0 --rollback-portable old/Mobibot-Windows-x64.zip `
  --rollback-installer old/Mobibot-Setup-x64.exe `
  --windows-portable-signer EXPECTED_64_HEX --windows-installer-signer EXPECTED_64_HEX `
  --verify-all-distribution-files
```

只读核对当前安装字节不表示签名真实性、没有未知额外文件、没有正在运行任务或可安全回滚。仍须独立验证目标 Windows 本机签名、备份用户数据、停止任务和真实升级回滚。工具不访问未选安装目录，不执行安装或升级。
