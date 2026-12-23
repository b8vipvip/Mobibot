# Android 完整项目包格式（v1）

Mobibot Android 项目包采用 ZIP 容器，包含主脚本、模板/图片资源和清单文件。

## 文件结构

```text
project.zip
├── manifest.json
├── scripts/<脚本名称>.json
└── assets/<资源名称>.<png|jpg|jpeg|bmp|webp>
```

`manifest.json` 记录格式标识、版本、主脚本名称/路径，以及每项资源的名称、扩展名、路径、大小和 SHA-256。

## 导入安全边界

- 仅允许 `manifest.json`、`scripts/` 和 `assets/` 下符合命名规则的文件。
- 拒绝绝对路径、反斜杠、`..` 路径穿越、目录条目、重复条目和未在清单声明的文件。
- 主脚本最大 1 MiB；单项资源最大 5 MiB；资源最多 100 项；解压后总大小最大 20 MiB。
- 导入时校验 UTF-8、文件大小和每项资源 SHA-256；ZIP 条目逐个流式读取并执行大小限制，防止 ZIP 炸弹。
- v1 仅支持 PNG、JPG/JPEG、BMP、WEBP 图片资源。

## 当前范围

本版本提供 Android 端项目 ZIP 编解码与校验核心及自动化测试。它尚未接入 Android 主界面的项目导入/导出按钮，也尚未把项目资源持久化到项目目录；这两项属于后续集成任务。