from __future__ import annotations

import argparse
import os
import re
import shlex
import shutil
import sys
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

from . import SKILL, VERSION
from .model import PebbleError, read_json, text, write_json


VERSION_PATTERN = re.compile(r"(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)\Z", re.ASCII)

LAUNCHER = r'''import json
import os
import re
import runpy
import sys
from pathlib import Path

sys.dont_write_bytecode = True
root = Path(__file__).resolve().parents[1]
state = root / "installation.json"
try:
    version = json.loads(state.read_text(encoding="utf-8"))["version"]
except (OSError, ValueError, KeyError):
    sys.exit("Pebble installation is missing or unreadable.")
if not isinstance(version, str) or not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version):
    sys.exit("Pebble installation has an invalid version.")
scripts = (root / "versions" / version / "scripts").resolve()
if scripts.parent.parent.parent != root or not (scripts / "pebble.py").is_file():
    sys.exit("Pebble runtime is missing or outside the installation.")
os.environ["PEBBLE_INSTALLATION"] = str(root)
sys.path.insert(0, str(scripts))
runpy.run_path(str(scripts / "pebble.py"), run_name="__main__")
'''

REGISTRATION = '''---
name: pebble
description: Test software workflows through seeded, imperfect user behaviour. Use for behavioural QA, browser and CLI testing, or gameplay testing through available host tools.
---

# Pebble

Run the installed skill's launcher with the Python interpreter, using its path relative to this skill directory.

> python scripts/pebble.py guide

Follow the returned workflow. It includes the current adapter and host-tool instructions. Use this same launcher for all Pebble commands.
'''


def version_tuple(value: str) -> tuple[int, ...]:
    if not isinstance(value, str) or not VERSION_PATTERN.fullmatch(value):
        raise PebbleError("Expected a stable semantic version (MAJOR.MINOR.PATCH).")
    return tuple(int(piece) for piece in value.split("."))


def state_path(root: Path) -> Path:
    return root / "installation.json"


def load_state(root: Path) -> dict:
    state = read_json(state_path(root))
    if not isinstance(state, dict) or state.get("schema") != 1 or not {
        "version", "versions", "registered", "bin", "auto", "previous"
    } <= state.keys():
        raise PebbleError("This directory does not contain a supported Pebble installation.")
    version_tuple(state["version"])
    return state


def active_root() -> Path:
    root = os.environ.get("PEBBLE_INSTALLATION")
    if not root:
        raise PebbleError("Run this command through an installed Pebble launcher. Use install.py first.")
    path = Path(root).resolve()
    load_state(path)
    return path


@contextmanager
def install_lock(root: Path):
    root.parent.mkdir(parents=True, exist_ok=True)
    lock = root.parent / ".pebble-install-lock"
    try:
        lock.mkdir()
    except FileExistsError as exc:
        raise PebbleError("An installation operation is in progress. Retry after it finishes.") from exc
    try:
        yield
    finally:
        lock.rmdir()


def tree_hashes(path: Path) -> dict[str, str]:
    if path.is_symlink() or getattr(path, "is_junction", lambda: False)() or not path.is_dir():
        raise PebbleError("A managed directory is missing or is a link.")
    result = {}
    for item in path.rglob("*"):
        if item.is_symlink() or getattr(item, "is_junction", lambda: False)():
            raise PebbleError("A managed directory contains a linked path.")
        if item.is_dir():
            result[item.relative_to(path).as_posix() + "/"] = ""
        if item.is_file():
            result[item.relative_to(path).as_posix()] = sha256(item.read_bytes()).hexdigest()
    return result


def owned_tree(path: Path, expected: dict) -> bool:
    return tree_hashes(path) == expected


def path_present(path: Path) -> bool:
    return path.exists() or path.is_symlink() or getattr(path, "is_junction", lambda: False)()


def remove_owned_tree(path: Path, expected: dict, *, keep: str | None = None) -> None:
    if not owned_tree(path, expected):
        raise PebbleError(f"Kept a modified Pebble directory: {path}")
    base = path.resolve()
    for relative in expected:
        if relative.endswith("/") or relative == keep:
            continue
        item = path / relative
        if not item.resolve().is_relative_to(base):
            raise PebbleError("A managed file points outside its installation.")
        item.unlink()
    for folder in sorted((path / name for name in expected if name.endswith("/")), key=lambda item: -len(item.parts)):
        folder.rmdir()
    if keep is None:
        path.rmdir()


def stage_version(root: Path, state: dict, source: Path, version: str) -> None:
    version_tuple(version)
    if (source / "VERSION").read_text(encoding="utf-8").strip() != version:
        raise PebbleError("Release payload version does not match its tag.")
    if not (source / "SKILL.md").is_file() or not (source / "scripts" / "pebble.py").is_file():
        raise PebbleError("Release payload does not contain the Pebble skill and runner.")
    versions = root / "versions"
    if versions.is_symlink() or getattr(versions, "is_junction", lambda: False)():
        raise PebbleError("The installation versions directory is a link.")
    versions.mkdir(parents=True, exist_ok=True)
    destination = versions / version
    with TemporaryDirectory(prefix=".stage-", dir=versions) as temporary:
        staged = Path(temporary) / "skill"
        shutil.copytree(source, staged, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        hashes = tree_hashes(staged)
        if path_present(destination):
            if version not in state["versions"] or state["versions"][version] != hashes or not owned_tree(destination, hashes):
                raise PebbleError("A different release already occupies the target version directory.")
        else:
            staged.rename(destination)
        state["versions"][version] = hashes


def launch_files(bin_path: Path) -> None:
    if path_present(bin_path):
        raise PebbleError("The Pebble bin directory already exists.")
    bin_path.mkdir()
    (bin_path / "pebble.py").write_text(LAUNCHER, encoding="utf-8")
    if os.name == "nt":
        exe = sys.executable.replace("%", "%%")
        shim = (
            '@echo off\nsetlocal DisableDelayedExpansion\n'
            'set "PEBBLE_CMD_SHIM=%~f0"\n'
            'for %%P in ("%~dp0..") do set "PEBBLE_CMD_ROOT=%%~fP"\n'
            f'"{exe}" "%~dp0pebble.py" %*\n'
            'if errorlevel 1 exit /b\n'
            'if /i not "%~1"=="uninstall" exit /b 0\n'
            'if exist "%~dp0..\\installation.json" exit /b 0\n'
            # Leave the batch context before removing the launcher it was reading.
            '(goto) 2>nul & del /q "%~f0" & (if exist "%~f0" exit /b 1) & '
            'rd "%~dp0" 2>nul & rd "%PEBBLE_CMD_ROOT%" 2>nul & exit /b 0\n'
        )
        (bin_path / "pebble.cmd").write_text(shim, encoding="utf-8")
    else:
        exe = shlex.quote(sys.executable)
        shim = f'#!/bin/sh\nexec {exe} "$(dirname "$0")/pebble.py" "$@"\n'
        command = bin_path / "pebble"
        command.write_text(shim, encoding="utf-8")
        command.chmod(0o755)


def install_paths(scope: str, project: Path, agent: str, custom: Path | None, home: Path | None = None):
    home = home if home is not None else Path.home()
    base = project.resolve() if scope == "project" else home.resolve()
    if scope == "project" and not base.is_dir():
        raise PebbleError("The project directory does not exist.")
    roots = {"codex": base / ".agents" / "skills", "claude": base / ".claude" / "skills"}
    if agent == "auto":
        selected = [
            key for key, path in roots.items()
            if path.parent.is_dir() or (home / path.parent.name).is_dir()
            or shutil.which("claude" if key == "claude" else "codex")
        ]
    elif agent == "both":
        selected = list(roots)
    elif agent in roots:
        selected = [agent]
    else:
        selected = []
    if agent == "generic":
        if custom is None:
            raise PebbleError("A generic host needs its discovery path via --skills-dir.")
        directories = [custom.resolve() / "pebble"]
    else:
        directories = [roots[key].resolve() / "pebble" for key in selected]
    return base / ".pebble" / "install", directories


def register_skill(directory: Path, root: Path) -> dict:
    directory.mkdir(parents=True, exist_ok=False)
    script_directory = directory / "scripts"
    try:
        script_directory.mkdir()
        (directory / "SKILL.md").write_text(REGISTRATION, encoding="utf-8")
        launch = root / "bin" / "pebble.py"
        shim = (
            "import runpy\nfrom pathlib import Path\n"
            f"launcher = Path({str(launch)!r})\n"
            'if not launcher.is_file():\n    raise SystemExit("The Pebble installation is missing.")\n'
            'runpy.run_path(str(launcher), run_name="__main__")\n'
        )
        (script_directory / "pebble.py").write_text(shim, encoding="utf-8")
        return tree_hashes(directory)
    except OSError:
        (script_directory / "pebble.py").unlink(missing_ok=True)
        (directory / "SKILL.md").unlink(missing_ok=True)
        if script_directory.exists():
            script_directory.rmdir()
        directory.rmdir()
        raise


def install(root: Path, directories: list[Path], source: Path = SKILL, version: str = VERSION) -> dict:
    with install_lock(root):
        if root.is_symlink() or getattr(root, "is_junction", lambda: False)():
            raise PebbleError("Pebble install destination is a link.")
        fresh = not state_path(root).exists()
        if fresh and root.exists() and any(root.iterdir()):
            raise PebbleError("The install directory already contains unrelated files.")
        state = (
            {"schema": 1, "version": version, "previous": None, "versions": {}, "auto": False,
             "registered": {}, "bin": {}, "last_check": 0}
            if fresh else load_state(root)
        )
        for skill in directories:
            if path_present(skill) and (
                str(skill) not in state["registered"] or not owned_tree(skill, state["registered"][str(skill)])
            ):
                raise PebbleError(f"Kept an existing skill directory: {skill}")
        if fresh:
            # Build beside the destination, then publish the complete runtime together.
            with TemporaryDirectory(prefix=".pebble-install-", dir=root.parent) as temporary:
                staging = Path(temporary) / "install"
                staging.mkdir()
                stage_version(staging, state, source, version)
                launch_files(staging / "bin")
                state["bin"] = tree_hashes(staging / "bin")
                write_json(state_path(staging), state)
                if root.exists():
                    root.rmdir()
                staging.rename(root)
        for skill in directories:
            if not path_present(skill):
                state["registered"][str(skill)] = register_skill(skill, root)
                try:
                    write_json(state_path(root), state)
                except OSError:
                    remove_owned_tree(skill, state["registered"][str(skill)])
                    raise
        return state


def uninstall(root: Path) -> None:
    with install_lock(root):
        state = load_state(root)
        trees = {Path(path): hashes for path, hashes in state["registered"].items()}
        for version, hashes in state["versions"].items():
            version_tuple(version)
            trees[root / "versions" / version] = hashes
        trees[root / "bin"] = state["bin"]
        for path, hashes in trees.items():
            if path_present(path) and not owned_tree(path, hashes):
                raise PebbleError(f"Uninstall kept a modified directory: {path}")
        cmd_shim = os.environ.get("PEBBLE_CMD_SHIM", "")
        bin_path = root / "bin"
        windows_wrapper = os.name == "nt" and cmd_shim and Path(cmd_shim).resolve() == bin_path / "pebble.cmd"
        for path, hashes in trees.items():
            if path_present(path):
                remove_owned_tree(path, hashes, keep="pebble.cmd" if windows_wrapper and path == bin_path else None)
        versions = root / "versions"
        if versions.is_dir() and not any(versions.iterdir()):
            versions.rmdir()
        state_path(root).unlink()
        if not any(root.iterdir()):
            root.rmdir()


def install_main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Install Pebble from local source or a verified release.")
    parser.add_argument("--scope", choices=("project", "global"), default="project")
    parser.add_argument("--project", type=Path, default=Path.cwd())
    parser.add_argument("--agent", choices=("auto", "codex", "claude", "both", "generic", "none"), default="auto")
    parser.add_argument("--skills-dir", type=Path)
    args = parser.parse_args(argv)
    try:
        root, directories = install_paths(args.scope, args.project, args.agent, args.skills_dir)
        state = install(root, directories)
        command = "pebble.cmd" if os.name == "nt" else "pebble"
        print(f"Pebble {state['version']} is installed. Run: {root / 'bin' / command}")
        for directory in directories:
            print(f"Skill available at {directory}")
        if not directories and args.agent == "auto":
            print("No supported agent was detected. The CLI is installed. Use --agent to register a skill.")
        return 0
    except (OSError, ValueError) as exc:
        print(f"Pebble installation: {text(str(exc))}", file=sys.stderr)
        return 1
