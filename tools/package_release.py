#!/usr/bin/env python3
"""Build the deterministic release archive and its SHA-256 checksum."""

import argparse
import hashlib
import os
import re
import zipfile
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "skills" / "pebble"


def package(output, tag=None):
    version = (SKILL / "VERSION").read_text(encoding="utf-8").strip()
    if not re.fullmatch(r"(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)", version):
        raise ValueError("The release version must be stable SemVer.")
    if tag is not None and tag != f"v{version}":
        raise ValueError(f"Release tag {tag!r} does not match v{version}.")
    changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    if f"## [{version}]" not in changelog:
        raise ValueError("Add a CHANGELOG entry for this version.")
    output.mkdir(parents=True, exist_ok=True)
    archive = output / f"pebble-v{version}.zip"
    paths = [ROOT / name for name in (
        "install.py", "README.md", "LICENSE", "CHANGELOG.md", "BENCHMARK.md", "banner.png", "requirements-browser.txt",
    )]
    paths.extend(path for path in SKILL.rglob("*") if path.is_file() and "__pycache__" not in path.parts)
    paths.extend(path for path in (ROOT / "examples").iterdir() if path.suffix in (".py", ".json"))
    with zipfile.ZipFile(archive, "w") as zipped:
        for path in sorted(paths):
            if path.is_symlink():
                raise ValueError("Release files must be regular files.")
            name = path.relative_to(ROOT).as_posix()
            entry = zipfile.ZipInfo(name)
            entry.create_system = 3
            entry.external_attr = 0o100644 << 16
            zipped.writestr(entry, path.read_bytes(), compress_type=zipfile.ZIP_DEFLATED)
    payload = archive.read_bytes()
    checksum = output / "SHA256SUMS"
    checksum.write_bytes(f"{hashlib.sha256(payload).hexdigest()}  {archive.name}\n".encode("ascii"))
    return archive, checksum


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=ROOT / "dist")
    parser.add_argument("--tag", default=os.getenv("PEBBLE_RELEASE_TAG"))
    args = parser.parse_args()
    for path in package(args.out, args.tag):
        print(path)


if __name__ == "__main__":
    main()
