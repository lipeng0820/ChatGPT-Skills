# 新增与更新技能

每个技能独立存放在 `skills/<name>/`，复制整个目录后即可使用。目录名使用小写英文、数字和连字符，与 `SKILL.md` 的 `name` 一致。

## 新增

1. 在个人技能目录中完成验证，再复制需要发布的说明、脚本和资源。先检查目标目录是否已存在，已有技能请按文件比较更新。
2. 在 `SKILL.md` 里写明适用场景、依赖、输入输出、验证方法和边界。下例可作为起点。
3. 在仓库根目录运行索引脚本和测试，检查差异后只提交本次变更。

```markdown
---
name: example-skill
description: 用一句话说明技能做什么，以及何时使用。
---

# 技能名称

说明所需环境、示例、产物位置和检查方法。
```

可按需增加 `agents/openai.yaml`、`scripts/`、`assets/`、`references/` 和依赖清单。运行时依赖放在技能自己的目录。仓库根目录的脚本只服务于合集维护。

## 更新索引

```bash
python3 -m pip install PyYAML
python3 scripts/index.py
python3 scripts/index.py --check
python3 -B -m unittest discover -s tests -v
git diff --check
git status --short
```

索引优先采用 `agents/openai.yaml` 中的 `display_name` 和 `short_description`，缺少时回退到技能名称和描述。脚本只改动 README 中两个索引标记之间的内容，不遍历个人技能目录，也不会自动提交或推送。运行测试前安装被测试技能的依赖。

## 发布前检查

- 在独立工作目录运行示例，确保没有依赖开发者电脑上的绝对路径、临时脚本或外部私有文件。
- 检查脚本、二进制资源和暂存清单，排除原片、成片、缓存、日志、个人账号数据和密钥。
- 写清哪些步骤由程序自动完成，哪些需要人为选择或复核。使用合成数据或获准公开的最小示例验证关键行为。
- 用 `git add -- <具体路径>` 暂存文件，再运行 `git diff --cached --check` 和 `git diff --cached --stat`。
