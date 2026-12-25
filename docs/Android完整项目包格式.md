# Android 完整项目包格式（v1）

Mobibot Android 项目包采用 ZIP 容器，包含主脚本、模板/图片资源和清单文件。

## 文件结构

```text
project.zip
├── manifest.json
├── scripts/<脚本名称>.json
└── assets/<资源名称>.<png|jpg|jpeg|bmp|webp>
```

`manifest.json` 记录格式标识、版本、主脚本名称/路径，以及每项资源的名称、扩展名、路径、大小和 SHA-256。新导出的 v1 项目还包含 `scriptSizeBytes` 和 `scriptSha256`，用来校验主脚本内容；旧 v1 项目缺少两项字段时仍可导入，但只有 ZIP CRC 和原有边界检查。若任一字段存在则必须同时提供并验证两项。哈希不是数字签名，不证明来源或授权。

## 导入安全边界

- 仅允许 `manifest.json`、`scripts/` 和 `assets/` 下符合命名规则的文件。
- 拒绝绝对路径、反斜杠、`..` 路径穿越、目录条目、重复条目和未在清单声明的文件。
- 主脚本最大 1 MiB；单项资源最大 5 MiB；资源最多 100 项；解压后总大小最大 20 MiB。
- 导入时校验 UTF-8、文件大小、主脚本完整性字段（如存在）和每项资源 SHA-256；ZIP 条目逐个流式读取并执行大小限制，防止 ZIP 炸弹。
- v1 仅支持 PNG、JPG/JPEG、BMP、WEBP 图片资源。

## 在脚本中引用项目图片资源

完整项目打开后，运行当前项目脚本时，Android 宿主会将资源清单以受限 Base64 载荷传入 Python SDK。脚本的视觉步骤可使用资源文件名引用项目图片，例如：

```json
{
  "action": "tap_image",
  "params": {
    "template": "登录按钮.png",
    "threshold": 0.9
  }
}
```

也兼容 `assets/登录按钮.png` 写法。资源加载器只允许项目清单中的文件名，不接受绝对路径或路径穿越；未导入完整项目或当前脚本切换到其他项目时，不会串用旧项目资源。资源在运行时由 ScriptRunner 的 `asset_loader` 提供，找图步骤直接使用原始图片字节。

## 当前范围

本版本提供 Android 端项目 ZIP 编解码与校验核心及自动化测试。它尚未接入 Android 主界面的项目导入/导出按钮，也尚未把项目资源持久化到项目目录；这两项属于后续集成任务。