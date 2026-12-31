#!/usr/bin/env python3
"""Build one collection ZIP and one ZIP per skill from a clean Git commit."""
import hashlib
import io
from pathlib import Path
import stat
import subprocess
import sys
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = "ChatGPT-Skills"


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT)


def write_zip(path, entries):
    with ZipFile(path, "w") as archive:
        for name, (data, mode) in sorted(entries.items()):
            entry = ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            entry.create_system = 3
            entry.external_attr = (stat.S_IFREG | (0o755 if mode & 0o111 else 0o644)) << 16
            archive.writestr(entry, data, compress_type=ZIP_DEFLATED, compresslevel=9)
    with ZipFile(path) as archive:
        if archive.testzip() is not None or set(archive.namelist()) != set(entries):
            raise ValueError(f"Invalid archive: {path}")
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    if git("status", "--porcelain", "--untracked-files=all"):
        sys.exit("Commit or set aside pending changes before packaging.")
    subprocess.run([sys.executable, "-B", str(ROOT / ".github/catalog.py"), "--check"], check=True)
    sha = git("rev-parse", "HEAD").decode().strip()
    out = ROOT / "dist" / sha[:12]
    out.mkdir(parents=True, exist_ok=True)
    source = git("archive", "--format=zip", sha, "--", "README.md", ".github/install.py", "skills")
    collection = {}
    singles = {}
    with ZipFile(io.BytesIO(source)) as archive:
        for entry in archive.infolist():
            if entry.is_dir():
                continue
            name = entry.filename
            mode = entry.external_attr >> 16
            if stat.S_ISLNK(mode) or any(p in ("..", ".git", ".env", "__pycache__") for p in name.split("/")):
                sys.exit(f"Unexpected archive entry: {name}")
            data = archive.read(entry)
            if name == ".github/install.py":
                name = "install.py"
            elif name.startswith("skills/"):
                _, skill, relative = name.split("/", 2)
                if skill.startswith(".") or skill.lower() == PACKAGE.lower():
                    sys.exit(f"Reserved skill name: {skill}")
                singles.setdefault(skill, {})[f"{skill}/{relative}"] = data, mode
            collection[f"{PACKAGE}/{name}"] = data, mode
    if not singles or f"{PACKAGE}/install.py" not in collection:
        sys.exit("Expected at least one skill and an installer.")
    for skill, entries in singles.items():
        for required in ("README.md", "SKILL.md"):
            if f"{skill}/{required}" not in entries:
                sys.exit(f"Missing {skill}/{required}")
    sums = []
    for name, files in [(PACKAGE, collection), *sorted(singles.items())]:
        path = out / f"{name}.zip"
        sums.append(f"{write_zip(path, files)}  {path.name}")
    (out / "SHA256SUMS.txt").write_text("\n".join(sums) + "\n", encoding="utf-8")
    print(f"{len(singles)} individual package(s) + 1 collection in {out}")


if __name__ == "__main__":
    main()
