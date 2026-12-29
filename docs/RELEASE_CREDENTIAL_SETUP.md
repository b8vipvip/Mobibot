# 正式发行凭据配置

首版正式版使用 GitHub 仓库 Environment `production`。正式发行证书不得复用 CI 临时证书，也不得将私钥、密码或 Base64 文件内容提交到仓库。


## 正式发行工作流的 Actions 供应链固定

`release-preflight.yml` 与 `release-v1.yml` 的外部 Actions 必须固定到完整 40 位 commit SHA，不能使用可移动的版本标签。以下提交 SHA 对应经 GitHub 仓库 tag/ref 核验的版本：

| Action | 固定版本 | Commit SHA |
|---|---|---|
| actions/checkout | v4.2.2 | 11bd71901bbe5b1630ceea73d27597364c9af683 |
| actions/setup-python | v5.6.0 | a26af69be951a213d495a4c3e4e4022e16d87065 |
| actions/setup-java | v4.7.1 | c5195efecf7bdfc987ee8bae7a71cb8b11521c00 |
| android-actions/setup-android | v3.2.2 | 9fc6c4e9069bf8d3d10b2204b1fb8f6ef7065407 |
| gradle/actions/setup-gradle | v4.4.2 | 017a9effdb900e5b5b2fddfb590a105619dca3c3 |
| actions/upload-artifact | v4.6.2 | ea165f8d65b6e75b540449e92b4886f43607fa02 |
| actions/download-artifact | v4.3.0 | d3f86a106a0bac45b974a628896c90dbdf5c8093 |
| softprops/action-gh-release | v2.2.2 | da05d552573ad5aba039eaac05058a918a7bf631 |

变更 Action 版本时，必须重新核对上游 tag 指向的 commit、检查 release notes 和权限范围，并同步更新工作流合同测试及本表。SHA 固定只解决可移动 tag 风险，不替代对 Action 源码、维护者和供应链的审查。

## 必须先配置的 Environment 保护规则

在仓库 **Settings → Environments → production** 中：

1. 将 **Deployment branches and tags** 设置为 **Selected branches and tags**，只允许 main 分支部署；不要允许任意分支或通配符。
2. 配置至少一名可信任的 Required reviewer（若仓库方案支持），阻止未经审核的正式签名和发布。
3. 不要把 production Secrets 配置为 Repository-level Secrets；只放在该受保护 Environment 中。

两个发行工作流也仅允许 refs/heads/main 执行。Environment 的分支部署规则是防止非 main 分支修改工作流并读取正式凭据的关键安全边界；工作流内的 if 只是第二道防线。

## 必需的 Environment Secrets

| 名称 | 内容 |
|---|---|
| `MOBIBOT_ANDROID_KEYSTORE_BASE64` | Android 正式 JKS/keystore 文件的 Base64 |
| `MOBIBOT_ANDROID_KEYSTORE_PASSWORD` | keystore 密码 |
| `MOBIBOT_ANDROID_KEY_ALIAS` | 正式签名别名 |
| `MOBIBOT_ANDROID_KEY_PASSWORD` | 签名私钥密码 |
| `MOBIBOT_WINDOWS_PFX_BASE64` | Windows Authenticode PFX 文件的 Base64 |
| `MOBIBOT_WINDOWS_PFX_PASSWORD` | PFX 密码 |

## 必需的 Environment Variables

| 名称 | 内容 |
|---|---|
| `MOBIBOT_ANDROID_EXPECTED_CERT_SHA256` | 独立核验的 Android 正式证书 SHA-256 |
| `MOBIBOT_WINDOWS_EXPECTED_CERT_SHA256` | 独立核验的 Windows 正式证书 SHA-256 |
| `MOBIBOT_WINDOWS_TIMESTAMP_URL` | 可信 HTTPS RFC 3161 时间戳服务 URL |

指纹必须来自独立可信证书检查，不能从待签名产物报告自动推导并信任。

## 运行预检

在 GitHub Actions 手动运行 **Release credential preflight**，输入发布版本（首版计划为 `1.0.0`）。工作流固定检查当前 main checkout，不提供任意 ref 输入；只验证必需输入存在、Base64 可解码、指纹格式和 HTTPS 时间戳地址，不会输出密钥或密码。

**预检通过不代表正式发行已就绪。** 发布流水线仍须验证证书有效期、私钥、Code Signing EKU、真实签名、Android/Windows 报告与跨平台同提交清单。首版可按负责人授权先发布，再开展真实设备兼容性、升级和回滚实测；未实测项目必须在发行说明中明确标注。
