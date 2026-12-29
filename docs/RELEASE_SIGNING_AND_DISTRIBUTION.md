# 跨平台首版正式发行门禁

本文定义 Mobibot Windows 桌面版与 Android 版从 CI 候选包到正式发行的共同门槛。CI 生成的临时自签名证书只用于验证构建、签名和报告链路，**绝不能作为正式发行证书或向用户分发的安装包**。

## 1. 版本与提交一致性

- Windows 与 Android 必须来自同一个完整 Git commit SHA。
- 两个平台的发行版本名称必须一致。
- Android 报告必须明确验证 versionCode/versionName，并验证 productionRelease APK 的实际签名证书指纹。
- Windows 报告必须证明便携程序和安装程序的 Authenticode 状态均为 `Valid`，且证书指纹与独立预期值匹配。
- Windows GUI smoke 必须同时包含 built、portable、installed 三阶段回执，且回执绑定同一实际可执行文件摘要。

## 2. 生成跨平台候选清单

取得同一次候选提交的 Android `android-distribution-report.json` 与 Windows `windows-artifact-report.json` 后，运行：

```powershell
python scripts/verify_cross_platform_release.py `
  --android-report artifacts/android-distribution-report.json `
  --windows-report artifacts/windows-artifact-report.json `
  --expected-commit YOUR_40_CHARACTER_GIT_SHA `
  --expected-version YOUR_RELEASE_VERSION `
  --output artifacts/cross-platform-release-manifest.json
```

该脚本严格检查两平台 commit/version、Android productionRelease 包身份/版本/签名摘要、Windows 便携 ZIP/安装程序 SHA-256、Authenticode 状态、预期签名证书核验及 GUI smoke 回执。任何一项缺失、降级或不匹配都会失败关闭。两个平台工作流都运行其单元测试。

## 2.1 CI 临时签名与正式身份的报告边界

- Android CI 可以使用短期临时 keystore 验证 productionRelease APK 的签名链路和证书指纹绑定。
- 该报告必须标记 `ci_test_signer_verified=true`，并保持 `expected_production_signer_verified=false`；不得将 CI 临时证书描述为正式发布证书。
- `--allow-ci-test-signer` 仅用于 CI 临时签名验证。正式发行不得传入此参数，必须通过独立配置的预期正式证书 SHA-256 核对。
- Windows CI 临时证书遵循相同原则：仅报告 CI 测试身份，不得标记 `expected_release_signers_verified=true`。
- 跨平台正式候选清单只接受两个平台的正式预期签名身份均已验证的报告，因此 CI 临时签名产物不能通过正式发布门禁。

## 3. 正式签名凭据

所有正式凭据必须配置在受保护的 GitHub Environment（例如 `production`）中，不得提交到仓库、写入日志或使用 CI 临时密码。

### Android

- `MOBIBOT_ANDROID_KEYSTORE_PATH`
- `MOBIBOT_ANDROID_KEYSTORE_PASSWORD`
- `MOBIBOT_ANDROID_KEY_ALIAS`
- `MOBIBOT_ANDROID_KEY_PASSWORD`
- 另行固定并审核正式发布证书 SHA-256，传给 `android_distribution_report.py --expected-production-cert-sha256`。

### Windows

- `MOBIBOT_WINDOWS_SIGNING_CERTIFICATE_PATH`
- `MOBIBOT_WINDOWS_SIGNING_CERTIFICATE_PASSWORD`
- `MOBIBOT_WINDOWS_EXPECTED_CERTIFICATE_SHA256`
- `MOBIBOT_WINDOWS_TIMESTAMP_URL`（正式发行必须为 HTTPS RFC 3161 时间戳服务）

Windows 证书必须具有私钥、处于有效期内并包含 Code Signing EKU（OID `1.3.6.1.5.5.7.3.3`）。签名时使用 `scripts/sign_windows_release.ps1 -RequireSignature -RequireTimestamp`。便携程序和安装程序均需签名，并分别核对预期证书指纹。

## 4. 发布前最低门槛与发布后实测

首版 v1.0.0 可按项目负责人明确授权，在完成 CI、真实正式证书签名、跨平台同提交清单、许可证材料和 SHA-256 校验后先行发布；不要求把全部真实设备兼容性测试作为首发阻断项。未经实机验证的能力必须在 Release 说明中明确标记“待实测”，不得宣称已通过设备验收。

发布后必须立即开展以下真实环境验收，并将结果写入主线 Issue。发现问题通过补丁版本修复：

1. 在干净 Windows 环境安装，启动 GUI，验证独立 Python SDK/视觉/OCR 运行环境。
2. 验证便携 ZIP 解压与启动；安装程序安装、启动、卸载。
3. 对现有版本执行升级，确认项目、脚本、模板、设备配置等用户数据不被覆盖或丢失。
4. 使用已验证旧包执行回滚，确认应用可启动且用户数据仍完整。
5. Android 在真实设备上安装并启动，检查 ADB/无障碍权限、前台任务通知、脚本执行、视觉与 OCR；验证升级后数据保留及回滚策略。
6. 保存设备型号、系统/API 版本、包版本、提交 SHA、产物 SHA-256、日志和验收结果。

## 5. 发布结论规则

- CI 临时签名：只证明签名链路能工作，不是正式信任身份。
- 真实证书签名和跨平台候选清单：证明版本/提交/签名身份/产物报告一致，不等于真机兼容性验收。
- 按项目负责人对 v1.0.0 的明确授权，首版可以在 CI、真实正式证书签名、跨平台同提交清单、许可证材料和 SHA-256 校验全部通过后先行发布；真机安装、升级、数据保留与回滚验收作为发布后的强制跟进任务，不得误报为已通过。发布说明必须明确列出待实测项目，主线 Issue 持续跟踪至关闭。
