from __future__ import annotations

import json
import os
import subprocess
import sys
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

from .model import Config, Observation, PebbleError, bounded_int, strings, text


class AdapterUnavailable(PebbleError):
    pass


def inspection(root: Path) -> dict:
    if not root.is_dir():
        raise PebbleError("Project directory does not exist.")
    names = {item.name.lower() for item in root.iterdir()}
    detected = []
    if names & {"package.json", "index.html", "vite.config.js", "vite.config.ts"}:
        detected.append("browser")
    if any(name.endswith((".rbxl", ".rbxlx", ".project.json")) for name in names) or names & {"rokit.toml", "aftman.toml"}:
        detected.append("roblox")
    if names & {"pyproject.toml", "cargo.toml", "go.mod", "makefile", "cli.py", "package.json"}:
        detected.append("cli")
    return {
        "candidate_adapters": detected + ["host"],
        "has_project_documentation": any(name.startswith("readme") for name in names),
        "existing_test_folder": bool(names & {"test", "tests", "spec", "specs"}),
    }


class CommandAdapter:
    kind = "cli"

    def __init__(self, config: Config, session_dir: str):
        self.config = config
        self.base = strings(config.data.get("command"), "command", nonempty=True)
        self.base = [sys.executable if part == "{python}" else part for part in self.base]
        self.env = os.environ.copy()
        self.env["PEBBLE_SESSION_DIR"] = session_dir
        self.protocol = config.data.get("protocol", "text")
        if self.protocol not in ("text", "json"):
            raise PebbleError("CLI protocol must be text or json.")
        strings(config.data.get("probe", []), "probe")
        for identifier, action in config.data.get("actions", {}).items():
            if "args" not in action:
                raise PebbleError(f"CLI action {identifier} needs an explicit args list.")
            strings(action["args"], f"{identifier}.args")
            if "when_text" in action:
                text(action["when_text"])
        if "goal_text" in config.data:
            text(config.data["goal_text"])

    def start(self) -> Observation:
        return self.invoke(self.config.data.get("probe", []))

    def perform(self, action: str) -> Observation:
        return self.invoke(self.config.data["actions"][action]["args"])

    def invoke(self, arguments: list[str]) -> Observation:
        try:
            proc = subprocess.run(
                self.base + arguments, cwd=self.config.local_directory(), env=self.env,
                stdin=subprocess.DEVNULL, capture_output=True, encoding="utf-8", errors="replace",
                timeout=self.config.data.get("timeout", 5), check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise AdapterUnavailable("Command exceeded the configured timeout.") from exc
        except OSError as exc:
            raise AdapterUnavailable(f"Could not launch the configured command ({type(exc).__name__}).") from exc
        if self.protocol == "json" and proc.returncode == 0:
            try:
                return Observation.parse(json.loads(proc.stdout), self.config.actions)
            except (ValueError, TypeError) as exc:
                raise AdapterUnavailable(f"Invalid CLI observation: {text(str(exc), 200)}") from exc
        visible = text((proc.stdout + ("\n" + proc.stderr if proc.stderr else "")))
        actions = tuple(
            key for key, action in self.config.data["actions"].items()
            if action.get("when_text", "").casefold() in visible.casefold()
        )
        end = self.config.data.get("goal_text")
        status = "blocked" if proc.returncode else "goal" if end and end in visible else "ready"
        if proc.returncode:
            visible = text(f"Exit code {proc.returncode}.\n{visible}")
        return Observation("command output", visible, actions, status)


def origin(url: str) -> tuple[str, str | None, int | None]:
    parsed = urlsplit(url)
    return parsed.scheme, parsed.hostname, parsed.port or {"http": 80, "https": 443}.get(parsed.scheme)


class BrowserAdapter:
    kind = "browser"

    def __init__(self, config: Config, page, error_type):
        self.config = config
        self.page = page
        self.error_type = error_type
        self.target = config.data.get("url", "")
        if not isinstance(self.target, str):
            raise PebbleError("Browser url must be a string.")
        parsed = urlsplit(self.target)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username or parsed.password:
            raise PebbleError("Browser adapter requires an HTTP(S) url without embedded credentials.")
        self.origin = origin(self.target)
        self.settle_ms = bounded_int(config.data.get("settle_ms", 60), "settle_ms", 0, 3000)
        for identifier, action in config.data.get("actions", {}).items():
            operation = action.get("op", "click")
            if operation not in ("click", "fill", "press", "wait", "back"):
                raise PebbleError(f"Unsupported browser operation for {identifier}.")
            if operation in {"click", "fill", "press"} and not isinstance(action.get("selector"), str):
                raise PebbleError(f"Browser action {identifier} requires a selector.")
            if operation in {"fill", "press"} and not isinstance(action.get("value"), str):
                raise PebbleError(f"Browser action {identifier} requires a value.")
        if "goal_selector" in config.data:
            text(config.data["goal_selector"])
        page.context.route("**/*", self.route)

    def route(self, route):
        request = route.request
        if request.is_navigation_request() and origin(request.url) != self.origin:
            route.abort()
        else:
            route.continue_()

    def start(self) -> Observation:
        try:
            self.page.goto(self.target, wait_until="domcontentloaded")
            return self.observe()
        except self.error_type as exc:
            raise AdapterUnavailable("Configured browser page could not be loaded or read.") from exc

    def observe(self) -> Observation:
        if origin(self.page.url) != self.origin:
            raise AdapterUnavailable("Browser left the configured origin.")
        data = self.config.data
        body = text(self.page.locator("body").inner_text())
        heading = self.page.get_by_role("heading").first
        label = heading.inner_text() if heading.count() and heading.is_visible() else self.page.title()
        state = text(f"{urlsplit(self.page.url).path or '/'} {label}", 180)
        available = []
        for key, action in data["actions"].items():
            selector = action.get("selector")
            if selector:
                element = self.page.locator(selector).first
                if not element.count() or not element.is_visible() or not element.is_enabled():
                    continue
            available.append(key)
        end = data.get("goal_selector")
        goal = bool(end and self.page.locator(end).first.is_visible())
        return Observation(state, body, tuple(available), "goal" if goal else "ready")

    def perform(self, action: str) -> Observation:
        definition = self.config.data["actions"][action]
        operation = definition.get("op", "click")
        try:
            if operation == "back":
                self.page.go_back(wait_until="domcontentloaded")
            elif operation == "wait":
                self.page.wait_for_timeout(bounded_int(definition.get("ms", 250), "wait ms", 0, 5000))
            else:
                locator = self.page.locator(definition["selector"]).first
                if operation == "click":
                    locator.click()
                elif operation == "fill":
                    locator.fill(definition["value"])
                elif operation == "press":
                    locator.press(definition["value"])
            if self.settle_ms:
                self.page.wait_for_timeout(self.settle_ms)
            return self.observe()
        except self.error_type as exc:
            raise AdapterUnavailable(f"Browser could not complete {action}; inspect the target or tool timeout.") from exc


def browser_support():
    try:
        from playwright.sync_api import Error, sync_playwright
    except ImportError as exc:
        raise AdapterUnavailable("Browser dependencies missing. Install Playwright or use the host adapter.") from exc
    return Error, sync_playwright


@contextmanager
def open_adapter(config: Config):
    name = config.data["adapter"]
    if name == "cli":
        with TemporaryDirectory(prefix="pebble-session-") as directory:
            yield CommandAdapter(config, directory)
    elif name == "browser":
        error_type, sync_playwright = browser_support()
        with sync_playwright() as playwright:
            try:
                browser = playwright.chromium.launch(channel=config.data.get("browser_channel"))
            except error_type as exc:
                raise AdapterUnavailable("Chromium could not start. Install Playwright Chromium or select an installed channel.") from exc
            try:
                context = browser.new_context(accept_downloads=False, service_workers="block")
                page = context.new_page()
                page.set_default_timeout(config.data.get("timeout", 5) * 1000)
                yield BrowserAdapter(config, page, error_type)
            finally:
                browser.close()
    else:
        raise AdapterUnavailable("This adapter needs a host observation session. Use simulate --session --observation.")
