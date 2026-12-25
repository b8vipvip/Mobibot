# Mobibot 升级及回滚前置校验（只读）

正式升级前，必须同时保留上一可信正式版本及候选版本的完整下载产物、可信 CI 构建报告、预期版本/完整提交 SHA，以及独立确认的发布证书 SHA-256。**不能依赖“最新版本”或仅下载候选安装包**；如果回滚产物缺失、已被替换或版本/证书身份不符，校验失败。

`scripts/verify_update_pair.py` 只读取明确提供的文件，不联网、不安装、不给执行或回滚授权，也不会覆盖文件。Windows 同时检查两套便携 ZIP 和安装程序，稳定数字版本必须增加；Android 同时检查两套开发及生产 APK、生产签名证据、版本号增加且候选生产 ABI 不丢失旧支持。两套产物必须使用各自路径，证书指纹由调用方独立获得，不从报告自动信任；证书轮换或 ABI 删除需另行评估，不允许默认放过。

Windows 示例（以实际值替换占位，不使用虚构证书）：

```powershell
python scripts/verify_update_pair.py --kind windows `
  --old-report old/windows-distribution-report.json --old-commit OLD_40_HEX --old-version 0.1.0 `
  --old-artifact old/Mobibot-Windows-x64.zip --old-artifact old/Mobibot-Setup-x64.exe `
  --new-report new/windows-distribution-report.json --new-commit NEW_40_HEX --new-version 0.1.1 `
  --new-artifact new/Mobibot-Windows-x64.zip --new-artifact new/Mobibot-Setup-x64.exe `
  --windows-portable-signer EXPECTED_64_HEX --windows-installer-signer EXPECTED_64_HEX
```

Android 使用 `--kind android`、旧/新各两个 APK、`--old-version-code`、`--new-version-code` 及可重复的 `--android-production-signer` 参数。当前无正式签名产物时，校验应失败而不是跳过证书门槛。

成功仅代表所选文件的字节、版本/提交、报告中的 CI 及预期证书证据一致。仍需在目标系统独立验证 Authenticode/APK 签名、确认当前安装身份、停止任务、备份用户数据，按受控方式实际安装并验证升级与回滚。Android 降级或不可逆的数据迁移不能假定可行；发生异常先保留现有数据和回滚产物，不自动重放脚本。真实 Windows/Android 用户设备和正式发布仍待验收。
