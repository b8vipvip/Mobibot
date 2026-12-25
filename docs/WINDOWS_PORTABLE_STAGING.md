# Windows 升级与回滚隔离暂存（不安装）

在已独立确认来源的正式 CI 报告和实际下载的旧、新便携 ZIP/安装器齐备后，可使用以下工具。两个预期版本、提交 SHA 和两个发布签名证书 SHA-256 均须由维护者独立提供；无正式签名证据时应失败，不应绕过。

`scripts/stage_windows_portable_update.py` 使用升级/回滚配对预检，核对旧、新产物，预估两套 ZIP、安装器和解压树所需磁盘空间，将验证过的**实际副本**安全解压到全新的隔离工作区。该目录必须不存在、父目录必须是普通既有目录；不要指向当前安装目录或用户数据目录。不会覆盖既存路径，不会运行任何 EXE、启动应用、安装、升级或回滚，也不会改用户数据。任何失败都不能被当作暂存完成。

```powershell
python scripts/stage_windows_portable_update.py --destination D:/Mobibot-staging/0.1.1 `
  --old-report old/windows-distribution-report.json --old-commit OLD_40_HEX --old-version 0.1.0 `
  --old-artifact old/Mobibot-Windows-x64.zip --old-artifact old/Mobibot-Setup-x64.exe `
  --new-report new/windows-distribution-report.json --new-commit NEW_40_HEX --new-version 0.1.1 `
  --new-artifact new/Mobibot-Windows-x64.zip --new-artifact new/Mobibot-Setup-x64.exe `
  --windows-portable-signer EXPECTED_64_HEX --windows-installer-signer EXPECTED_64_HEX
```

成功后仅生成 `verified/rollback`、`verified/candidate`、`verified/stage-manifest.json`。两套版本各含 `artifacts`（已验证原始副本）、`tree`（解压树）与 `files.jsonl`（逐文件 SHA-256/大小）。

实际使用前重新核验，不把暂存清单本身当作可信来源：

```powershell
python scripts/verify_staged_windows_update.py --destination D:/Mobibot-staging/0.1.1 `
  --old-report old/windows-distribution-report.json --old-commit OLD_40_HEX --old-version 0.1.0 `
  --new-report new/windows-distribution-report.json --new-commit NEW_40_HEX --new-version 0.1.1 `
  --windows-portable-signer EXPECTED_64_HEX --windows-installer-signer EXPECTED_64_HEX
```

重验从原可信报告重新校验两套暂存 ZIP/安装器，再按 ZIP 实际条目核对解压树中的每个字节、目录边界、逐文件清单，拒绝额外路径、缺失、替换或符号链接。它只证明检查时的文件一致，不能阻止其他进程事后修改，亦不保证断电后耐久性。

升级前还必须独立验证实际 Authenticode 签名与证书身份，确认当前安装与用户数据备份、停止设备任务、真实 Windows 验收及升级/回滚兼容性。当前未发布正式签名版本，不应执行生产升级。无真实设备或系统签名验收证据。
