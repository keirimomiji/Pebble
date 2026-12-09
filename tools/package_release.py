#!/usr/bin/env python3
"""Build Pebble's managed, plugin and skill archives and SHA-256 checksums."""

import argparse
import hashlib
import json
import os
import re
import zipfile
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "skills" / "pebble"
PLUGIN_MANIFESTS = ("plugin.json", ".codex-plugin/plugin.json", ".claude-plugin/plugin.json")


def write_archive(destination, entries):
    with zipfile.ZipFile(destination, "w") as zipped:
        for name, path in sorted(entries.items()):
            if path.is_symlink():
                raise ValueError("Release files must be regular files.")
            entry = zipfile.ZipInfo(name)
            entry.create_system = 3
            entry.external_attr = 0o100644 << 16
            zipped.writestr(entry, path.read_bytes(), compress_type=zipfile.ZIP_DEFLATED)


def checksums(destination, archives):
    lines = [f"{hashlib.sha256(path.read_bytes()).hexdigest()}  {path.name}\n" for path in archives]
    destination.write_bytes("".join(lines).encode("ascii"))


def package(output, tag=None):
    version = (SKILL / "VERSION").read_text(encoding="utf-8").strip()
    if not re.fullmatch(r"(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)", version):
        raise ValueError("The release version must be stable SemVer.")
    if tag is not None and tag != f"v{version}":
        raise ValueError(f"Release tag {tag!r} does not match v{version}.")
    changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    if f"## [{version}]" not in changelog:
        raise ValueError("Add a CHANGELOG entry for this version.")
    for path in PLUGIN_MANIFESTS:
        manifest = json.loads((ROOT / path).read_text(encoding="utf-8"))
        if manifest.get("name") != SKILL.name or manifest.get("version") != version:
            raise ValueError(f"{path} must match the skill name and release version.")
    if (SKILL / "LICENSE").read_bytes() != (ROOT / "LICENSE").read_bytes():
        raise ValueError("Keep the standalone skill's licence notice identical to the project's.")
    output.mkdir(parents=True, exist_ok=True)
    archive = output / f"pebble-v{version}.zip"
    plugin = output / f"pebble-plugin-v{version}.zip"
    portable = output / f"pebble-skill-v{version}.zip"
    checksum = output / "SHA256SUMS"
    imports = output / "SHA256SUMS-imports"
    skill_files = [
        path for path in SKILL.rglob("*")
        if path.is_file() and "__pycache__" not in path.parts and path.suffix != ".pyc"
    ]
    bundled_skill = {path.relative_to(ROOT).as_posix(): path for path in skill_files}
    plugin_paths = {**bundled_skill, **{name: ROOT / name for name in (*PLUGIN_MANIFESTS, "LICENSE")}}
    managed_paths = {**bundled_skill, **{name: ROOT / name for name in (
        "install.py", "README.md", "LICENSE", "CHANGELOG.md", "BENCHMARK.md", "banner.png", "requirements-browser.txt",
    )}}
    managed_paths.update(
        (path.relative_to(ROOT).as_posix(), path)
        for path in (ROOT / "examples").iterdir() if path.suffix in (".py", ".json")
    )
    write_archive(archive, managed_paths)
    write_archive(plugin, plugin_paths)
    write_archive(portable, {path.relative_to(SKILL.parent).as_posix(): path for path in skill_files})
    checksums(checksum, [archive])
    checksums(imports, [plugin, portable])
    return archive, checksum, plugin, portable, imports


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=ROOT / "dist")
    parser.add_argument("--tag", default=os.getenv("PEBBLE_RELEASE_TAG"))
    args = parser.parse_args()
    for path in package(args.out, args.tag):
        print(path)


if __name__ == "__main__":
    main()
