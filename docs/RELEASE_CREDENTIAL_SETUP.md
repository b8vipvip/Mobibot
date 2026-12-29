# 正式发行凭据配置

首版正式版使用 GitHub 仓库 Environment `production`。正式发行证书不得复用 CI 临时证书，也不得将私钥、密码或 Base64 文件内容提交到仓库。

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
