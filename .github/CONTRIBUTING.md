# 维护 ChatGPT Skills

[合集首页](../README.md) · [技能目录](../skills/)

## 添加一个技能

在 `skills/` 下新建以技能名命名的文件夹。名称使用小写英文、数字和连字符，与 `SKILL.md` 的 `name` 一致。每个技能的说明、依赖、资源和测试都放在自己的文件夹内。

```text
skills/<skill-name>/
├── README.md           给使用者看的安装步骤、案例与原理
├── SKILL.md            给 Codex 的技能入口
├── agents/openai.yaml  可选的名称与一句话说明
├── scripts/            运行脚本
├── assets/             运行所需的资源
├── tests/              该技能的测试
└── requirements.txt    如有 Python 依赖
```

只有前两项为合集要求的文件。单个 ZIP 解压后只包含本技能目录，文档和脚本使用相对于该目录的路径。避免引用其他技能、本机临时文件或仓库维护工具。

## 更新首页

在仓库根目录执行。首页表格按文件夹名排序，优先读取 `agents/openai.yaml` 中的 `display_name` 和 `short_description`，否则使用技能名和描述。脚本只更新首页的索引区域。

```bash
python3 -m pip install PyYAML
python3 .github/catalog.py
python3 .github/catalog.py --check
git status --short
```

按技能 README 运行各自的测试。例如，安装视频技能依赖后可运行下面的命令。

```bash
python3 -B -m unittest discover -s skills/weibo-watermark-removal/tests -v
```

核对脚本、资源和暂存清单，排除私人素材、账号数据、缓存与密钥。用 `git add -- <具体路径>` 暂存，运行 `git diff --cached --check` 和 `git diff --cached --stat`，检查后提交。

## 构建发布包

```bash
python3 .github/package.py
OUT="dist/$(git rev-parse HEAD | cut -c1-12)"
ls -lh "$OUT"
```

构建脚本只读取已提交的内容，从每个技能文件夹生成独立 ZIP，再生成包含全部技能、首页说明和安装器的 `ChatGPT-Skills.zip`，同时写入 `SHA256SUMS.txt`。文件保留在本机 `dist/` 下，脚本不会自行发布。

## 发布到 GitHub

解压检查合集和独立包，在临时目录试装。确认远端主分支已包含该提交后，选择一个未使用的版本号，创建正式 Release。下面的版本号仅作示例。

```bash
VERSION=v1.1.0
gh release create "$VERSION" "$OUT"/*.zip "$OUT/SHA256SUMS.txt" \
  --target "$(git rev-parse HEAD)" --latest \
  --title "ChatGPT Skills $VERSION" --generate-notes
```

首页下载链接指向最新正式版中的同名资源。每次发布都应上传完整合集及所有独立包，最后从 GitHub 复核下载链接和校验值。新增技能第一次发布前，指向它的独立包链接需等对应版本发布后才可用。
