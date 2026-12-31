#!/usr/bin/env python3
"""Refresh the delimited skill table in README.md. Run from any directory."""
import argparse
from pathlib import Path
import re
import sys

import yaml

ROOT = Path(__file__).resolve().parents[1]
BEGIN = "<!-- skills:start -->"
END = "<!-- skills:end -->"
DOWNLOAD = "https://github.com/lipeng0820/ChatGPT-Skills/releases/latest/download"


def cell(text):
    return " ".join(str(text).split()).replace("|", "&#124;")


def table():
    rows = ["| 技能与说明 | 用途 | 独立安装包 |", "| --- | --- | --- |"]
    for folder in sorted((ROOT / "skills").iterdir()):
        if not folder.is_dir() or folder.name.startswith("."):
            continue
        name = folder.name
        if not re.fullmatch("[a-z0-9]+(-[a-z0-9]+)*", name):
            raise ValueError(f"Unexpected directory name: {name}")
        if folder.is_symlink() or not (folder / "README.md").is_file():
            raise ValueError(f"Expected a self-contained folder with README.md: {name}")
        path = folder / "SKILL.md"
        head, sep, rest = path.read_text(encoding="utf-8").partition("---\n")
        front, close, _ = rest.partition("\n---\n")
        if head or not sep or not close:
            raise ValueError(f"Missing YAML front matter: {path}")
        meta = yaml.safe_load(front)
        if meta.get("name") != name or not meta.get("description"):
            raise ValueError(f"Check name and description: {path}")
        ui = folder / "agents" / "openai.yaml"
        info = yaml.safe_load(ui.read_text(encoding="utf-8")).get("interface", {}) if ui.exists() else {}
        title = cell(info.get("display_name") or name)
        desc = cell(info.get("short_description") or meta["description"])
        rows.append(f"| **[{title}](skills/{name}/)** | {desc} | [下载 ZIP]({DOWNLOAD}/{name}.zip) |")
    return "\n".join(rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    check = parser.parse_args().check
    path = ROOT / "README.md"
    old = path.read_text(encoding="utf-8")
    if old.count(BEGIN) != 1 or old.count(END) != 1 or old.index(BEGIN) > old.index(END):
        raise ValueError("Missing or ambiguous skill index markers")
    new = old.split(BEGIN)[0] + BEGIN + "\n\n" + table() + "\n\n" + END + old.split(END)[1]
    if old != new and check:
        sys.exit("Refresh the index with python3 .github/catalog.py")
    if old != new:
        path.write_text(new, encoding="utf-8")
    print("Skill index OK")


if __name__ == "__main__":
    main()
