# ChatGPT Skills

我在 ChatGPT 和 Codex 中实际使用并持续维护的技能合集。每个技能都有独立的说明、源代码和下载包。

**[下载完整合集 ZIP](https://github.com/lipeng0820/ChatGPT-Skills/releases/latest/download/ChatGPT-Skills.zip)**　·　[查看所有版本](https://github.com/lipeng0820/ChatGPT-Skills/releases)　·　[浏览源码](skills/)

## 技能目录

<!-- skills:start -->

| 技能与说明 | 用途 | 独立安装包 |
| --- | --- | --- |
| **[微博视频去水印](skills/weibo-watermark-removal/)** | 批量修复微博视频右上角的图标和账号水印，保留原画幅、字幕和声音 | [下载 ZIP](https://github.com/lipeng0820/ChatGPT-Skills/releases/latest/download/weibo-watermark-removal.zip) |

<!-- skills:end -->

## 安装方式

**单个技能**　点击对应的「下载 ZIP」，解压后把含有 `SKILL.md` 的技能文件夹放入 `~/.codex/skills/`。点击技能名称可查看依赖、使用示例和实现原理。

**完整合集**　解压合集 ZIP，进入 `ChatGPT-Skills` 目录。使用 Python 3 列出技能，按需安装或一次安装全部。

```bash
python3 install.py --list
python3 install.py weibo-watermark-removal
python3 install.py --all
```

安装器只复制技能文件，已有同名目录会跳过。每个技能的运行依赖请按各自说明安装。设置过 `CODEX_HOME` 的用户，默认安装位置为 `$CODEX_HOME/skills/`。

---

[如何添加新技能](https://github.com/lipeng0820/ChatGPT-Skills/blob/main/.github/CONTRIBUTING.md)　·　[WorkBuddy Skills 合集](https://github.com/lipeng0820/workbuddy-skills)
