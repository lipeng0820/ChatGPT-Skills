"""List or copy selected skills into a local Codex skills directory. No network or dependency installation."""
import argparse
import os
from pathlib import Path
import shutil
import sys

ROOT = Path(__file__).resolve().parent
if ROOT.name == ".github":
    ROOT = ROOT.parent
SKILLS = ROOT / "skills"
DEFAULT = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex") / "skills"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("names", nargs="*", help="one or more skill names")
    parser.add_argument("--all", action="store_true", help="install all skills in this bundle")
    parser.add_argument("--list", action="store_true", help="print available skills")
    parser.add_argument("--dest", type=Path, default=DEFAULT, help="destination skills directory")
    args = parser.parse_args()
    available = {p.name: p for p in sorted(SKILLS.iterdir())
                 if p.is_dir() and not p.name.startswith(".") and (p / "SKILL.md").is_file()}
    if args.list or not (args.all or args.names):
        print("\n".join(available))
        return
    if args.all and args.names:
        parser.error("Pass --all or list names individually")
    names = list(available) if args.all else list(dict.fromkeys(args.names))
    for name in names:
        if name not in available:
            parser.error(f"Unknown skill: {name}")
        folder = available[name]
        if folder.is_symlink() or any(p.is_symlink() for p in folder.rglob("*")):
            parser.error(f"Symlink inside {name}")
    dest = args.dest.expanduser().resolve()
    if dest == SKILLS or SKILLS in dest.parents:
        sys.exit("Choose a destination outside the bundle's skills directory.")
    dest.mkdir(parents=True, exist_ok=True)
    for name in names:
        target = dest / name
        if target.exists() or target.is_symlink():
            print(f"Skip existing: {name}")
            continue
        shutil.copytree(available[name], target, ignore=shutil.ignore_patterns(
            "__pycache__", "*.pyc", ".DS_Store", ".git", ".venv", ".env"))
        print(f"Installed: {name}")


if __name__ == "__main__":
    main()
