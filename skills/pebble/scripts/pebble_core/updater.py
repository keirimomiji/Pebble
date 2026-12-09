from __future__ import annotations

import io
import json
import re
import stat
import subprocess
import sys
import time
import zipfile
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from .distribution import (
    install_lock, load_state, owned_tree, remove_owned_tree, stage_version, state_path, version_tuple,
)
from .model import PebbleError, text, write_json


REPOSITORY = "keirimomiji/Pebble"
LATEST = f"https://api.github.com/repos/{REPOSITORY}/releases/latest"
ALLOWED_HOSTS = {
    "api.github.com", "github.com", "release-assets.githubusercontent.com",
    "objects.githubusercontent.com", "github-releases.githubusercontent.com",
}
MAX_ARCHIVE_BYTES = 8 * 1024 * 1024
CHECK_INTERVAL = 24 * 60 * 60
PINNED_DIGEST = re.compile(r"sha256:([0-9a-f]{64})\Z", re.ASCII)
FILE_COMPONENT = re.compile(r"[a-zA-Z0-9_-][a-zA-Z0-9_.-]*\Z", re.ASCII)
RESERVED_COMPONENT = re.compile(r"(?:CON|PRN|AUX|NUL|COM[0-9]|LPT[0-9])(?:\..*)?\Z", re.IGNORECASE)


def valid_url(url: str) -> bool:
    parsed = urlsplit(url)
    return (parsed.scheme == "https" and parsed.hostname in ALLOWED_HOSTS
            and parsed.port in (None, 443) and not parsed.username and not parsed.password)


class GithubRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not valid_url(newurl):
            raise PebbleError("GitHub redirected to an unapproved release host.")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def fetch(url: str, limit: int) -> bytes:
    if not valid_url(url):
        raise PebbleError("Unexpected release URL.")
    request = Request(url, headers={"User-Agent": "Pebble-updater/1", "Accept": "application/vnd.github+json"})
    with build_opener(GithubRedirects()).open(request, timeout=6) as response:
        payload = response.read(limit + 1)
    if len(payload) > limit:
        raise PebbleError("Release response exceeds its size limit.")
    return payload


@dataclass(frozen=True)
class Asset:
    name: str
    url: str
    digest: str
    size: int

    @classmethod
    def parse(cls, assets: list[dict], version: str, name: str, limit: int) -> Asset:
        entries = [item for item in assets if item.get("name") == name]
        if len(entries) != 1:
            raise PebbleError(f"Expected exactly one official asset named {name}.")
        asset = entries[0]
        digest = PINNED_DIGEST.fullmatch(str(asset.get("digest", "")))
        expected_url = f"https://github.com/{REPOSITORY}/releases/download/v{version}/{name}"
        size = asset.get("size")
        if (not digest or asset.get("browser_download_url") != expected_url or asset.get("state") != "uploaded"
                or type(size) is not int or not 0 < size <= limit):
            raise PebbleError(f"GitHub did not supply valid size, URL and SHA-256 metadata for {name}.")
        return cls(name, expected_url, digest.group(1), size)

    def download(self) -> bytes:
        payload = fetch(self.url, self.size)
        if len(payload) != self.size or sha256(payload).hexdigest() != self.digest:
            raise PebbleError(f"Verification failed for {self.name}.")
        return payload


@dataclass(frozen=True)
class Release:
    version: str
    changelog: str
    archive: Asset
    checksums: Asset

    def verified_archive(self) -> bytes:
        manifest = self.checksums.download().decode("ascii")
        expected = f"{self.archive.digest}  {self.archive.name}"
        if manifest.strip() != expected:
            raise PebbleError("The published checksum file disagrees with GitHub's asset digest.")
        return self.archive.download()


def latest_release() -> Release | None:
    try:
        record = json.loads(fetch(LATEST, 1024 * 1024))
    except HTTPError as exc:
        if exc.code == 404:
            return None
        raise
    tag = record.get("tag_name")
    if record.get("draft") or record.get("prerelease") or not isinstance(tag, str) or not tag.startswith("v"):
        raise PebbleError("GitHub did not return a stable Pebble release.")
    version = tag[1:]
    version_tuple(version)
    assets = record.get("assets")
    if not isinstance(assets, list) or any(not isinstance(asset, dict) for asset in assets):
        raise PebbleError("GitHub did not return release assets.")
    archive = Asset.parse(assets, version, f"pebble-v{version}.zip", MAX_ARCHIVE_BYTES)
    checksums = Asset.parse(assets, version, "SHA256SUMS", 4096)
    return Release(version, text(record.get("body") or "", 2500), archive, checksums)


def unpack_skill(payload: bytes, directory: Path) -> Path:
    seen = set()
    size = 0
    try:
        with zipfile.ZipFile(io.BytesIO(payload)) as archive:
            if len(archive.infolist()) > 250:
                raise PebbleError("Release archive contains too many files.")
            for member in archive.infolist():
                name = member.filename
                parts = name.rstrip("/").split("/")
                mode = member.external_attr >> 16
                if (not parts or any(not FILE_COMPONENT.fullmatch(part) or part.endswith(".")
                                     or RESERVED_COMPONENT.fullmatch(part) for part in parts)
                        or stat.S_IFMT(mode) not in (0, stat.S_IFREG, stat.S_IFDIR)):
                    raise PebbleError("Release archive contains an unsafe path or member.")
                key = "/".join(parts).casefold()
                if key in seen:
                    raise PebbleError("Release archive contains a duplicate path.")
                seen.add(key)
                size += member.file_size
                if size > MAX_ARCHIVE_BYTES:
                    raise PebbleError("Release archive is too large when expanded.")
                if tuple(parts[:2]) != ("skills", "pebble") or member.is_dir():
                    continue
                if len(parts) < 3:
                    raise PebbleError("Release archive has an invalid skill path.")
                destination = directory.joinpath(*parts)
                destination.parent.mkdir(parents=True, exist_ok=True)
                with destination.open("xb") as file:
                    file.write(archive.read(member))
    except zipfile.BadZipFile as exc:
        raise PebbleError("Release asset is not a valid ZIP archive.") from exc
    return directory / "skills" / "pebble"


def apply_release(root: Path, release: Release, *, require_auto: bool = False) -> str:
    payload = release.verified_archive()
    with install_lock(root):
        state = load_state(root)
        if (require_auto and not state["auto"]) or version_tuple(release.version) <= version_tuple(state["version"]):
            return state["version"]
        with TemporaryDirectory(prefix=".pebble-update-", dir=root.parent) as directory:
            skill = unpack_skill(payload, Path(directory))
            existed = release.version in state["versions"]
            stage_version(root, state, skill, release.version)
            try:
                runtime = root / "versions" / release.version / "scripts" / "pebble.py"
                check = subprocess.run([sys.executable, "-E", "-s", str(runtime), "version"], timeout=15,
                                       stdin=subprocess.DEVNULL, capture_output=True, text=True)
                if check.returncode != 0 or check.stdout.strip() != release.version:
                    raise PebbleError("The verified new runtime failed its startup check.")
                state["previous"], state["version"] = state["version"], release.version
                state["last_check"] = int(time.time())
                write_json(state_path(root), state)
            except (OSError, ValueError, subprocess.SubprocessError) as exc:
                if not existed:
                    remove_owned_tree(root / "versions" / release.version, state["versions"][release.version])
                raise PebbleError("Update failed before activation. The previous installation is still available.") from exc
        return release.version


def set_auto(root: Path, enabled: bool) -> None:
    with install_lock(root):
        state = load_state(root)
        state.update(auto=enabled, last_check=0)
        write_json(state_path(root), state)


def rollback(root: Path) -> str:
    with install_lock(root):
        state = load_state(root)
        previous = state["previous"]
        if not previous:
            raise PebbleError("There is no previous version to restore.")
        version_tuple(previous)
        if not owned_tree(root / "versions" / previous, state["versions"][previous]):
            raise PebbleError("The previous version is missing or was modified.")
        state["previous"], state["version"] = state["version"], previous
        state["last_check"] = int(time.time())
        write_json(state_path(root), state)
        return previous


def auto_release(root: Path) -> str | None:
    state = load_state(root)
    now = int(time.time())
    if not state["auto"] or now - state.get("last_check", 0) < CHECK_INTERVAL:
        return None
    with install_lock(root):
        state = load_state(root)
        if not state["auto"] or now - state.get("last_check", 0) < CHECK_INTERVAL:
            return None
        state["last_check"] = now
        write_json(state_path(root), state)
    release = latest_release()
    if release and version_tuple(release.version) > version_tuple(state["version"]):
        result = apply_release(root, release, require_auto=True)
        return result if result == release.version else None
    return None
