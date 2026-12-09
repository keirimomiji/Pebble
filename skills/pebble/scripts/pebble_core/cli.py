from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path

from . import SKILL, VERSION
from .adapters import browser_support, inspection
from .distribution import active_root, install_paths, load_state, uninstall, version_tuple
from .engine import Scenario
from .model import Config, PebbleError, bounded_int, read_json, strings, text, write_json
from .runs import capability_map, compare_reports, format_report, new_report, next_host_step, read_report, run_session
from .updater import apply_release, auto_release, latest_release, rollback, set_auto


DEFAULT_CONFIG = Path(".pebble") / "config.json"


def dump(data) -> None:
    print(json.dumps(data, ensure_ascii=False, indent=2))


def initialise(args) -> int:
    location = args.project.resolve()
    details = inspection(location)
    path = args.config or location / DEFAULT_CONFIG
    config = {
        "schema": 1, "title": location.name,
        "adapter": args.adapter or ("browser" if args.url else "host"),
        "seed": 42, "runs": 8, "steps": 16, "goals": ["Complete the intended workflow"], "actions": {},
    }
    if args.url:
        if config["adapter"] != "browser":
            raise PebbleError("--url is for browser configurations.")
        config["url"] = args.url
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with path.open("x", encoding="utf-8") as file:
            json.dump(config, file, ensure_ascii=False, indent=2)
            file.write("\n")
    except FileExistsError as exc:
        raise PebbleError("Kept the existing project configuration.") from exc
    dump({"config": str(path), **details})
    return 0


def configured(args) -> Config:
    path = args.config
    if not path.is_file():
        raise PebbleError("Configuration file is missing. Run pebble init or pass --config.")
    return Config.load(path)


def capabilities(args, config):
    return capability_map(read_json(args.capabilities), config) if args.capabilities else None


def simulate(args) -> int:
    config = configured(args)
    seed = bounded_int(args.seed if args.seed is not None else config.data.get("seed", 42), "seed", 0, 2**63 - 1)
    steps = bounded_int(args.steps if args.steps is not None else config.data.get("steps", 16), "steps", 1, 200)
    if args.session or args.observation:
        if args.command != "simulate" or not args.session or not args.observation:
            raise PebbleError("Host mode requires simulate with both --session and --observation.")
        if args.runs is not None or args.plan or args.out or args.strategy != "behaviour":
            raise PebbleError("Use --session as the single report path for a host session.")
        record = json.load(sys.stdin) if args.observation == "-" else read_json(Path(args.observation))
        result = next_host_step(config, args.session, record, Scenario.generate(seed, config.data, steps), capabilities(args, config))
        dump(result)
        return 0 if result["stop"] not in {
            "host interaction unavailable", "host interaction denied", "host interaction unsupported",
        } else 1
    if args.capabilities:
        raise PebbleError("--capabilities applies to host sessions.")
    if config.data["adapter"] not in ("cli", "browser"):
        raise PebbleError("For host or Roblox, provide --session and --observation. Run pebble guide for the protocol.")
    if not config.actions:
        raise PebbleError("Configure at least one action using the adapter reference.")
    strategy = "scripted" if args.plan else args.strategy
    if args.plan and args.strategy != "behaviour":
        raise PebbleError("--plan defines the policy. Omit --strategy when replaying.")
    plan = tuple(strings(read_json(args.plan), "plan", nonempty=True)) if args.plan else ()
    count = bounded_int(args.runs if args.runs is not None else (config.data.get("runs", 8) if args.command == "test" else 1), "runs", 1, 200)
    runs = [
        run_session(config, Scenario.generate((seed + index) % 2**63, config.data, steps), strategy, plan)
        for index in range(count)
    ]
    report = new_report(config, strategy, runs)
    if args.out:
        destination = args.out
    else:
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        destination = Path(".pebble") / "runs" / f"{stamp}-{uuid.uuid4().hex[:8]}.json"
    write_json(destination, report)
    print(format_report(report))
    print(f"Report written to {destination}")
    if any(run["diagnostics"] for run in runs):
        return 1
    return 2 if args.fail_on_observed and any(item["kind"] == "observed" for item in report["findings"]) else 0


def doctor(args) -> int:
    result = {
        "python": ".".join(map(str, sys.version_info[:3])),
        "pebble": VERSION, "managed_installation": bool(os.environ.get("PEBBLE_INSTALLATION")),
        **inspection(args.project.resolve()),
    }
    root, detected = install_paths("project", args.project, "auto", None)
    result["detected_agents"] = [kind for kind, folder in (("codex", ".agents"), ("claude", ".claude"))
                                 if any(folder in path.parts for path in detected)]
    if result["managed_installation"]:
        state = load_state(active_root())
        result["auto_update"] = state["auto"]
        result["previous_version"] = state["previous"]
    try:
        browser_support()
        result["playwright_importable"] = True
    except PebbleError:
        result["playwright_importable"] = False
    result["host_tool_discovery"] = "Use the active host's callable tools and pass an optional capability inventory."
    if args.config or args.capabilities:
        args.config = args.config or args.project / DEFAULT_CONFIG
        config = configured(args)
        result["adapter"] = config.data["adapter"]
        if config.data["adapter"] == "cli":
            argv = strings(config.data.get("command"), "command", nonempty=True)
            result["cli_command_resolves"] = (
                argv[0] == "{python}" or bool(shutil.which(argv[0])) or (config.local_directory() / argv[0]).is_file()
            )
        if args.capabilities:
            mapping = capabilities(args, config)
            result["available_tools_by_action"] = mapping
            result["actions_without_tools"] = [key for key, values in mapping.items() if not values]
    dump(result)
    return 0


def update(args) -> int:
    root = active_root()
    state = load_state(root)
    if args.auto:
        set_auto(root, args.auto == "on")
        print(f"Automatic updates: {args.auto}")
        return 0
    if args.rollback:
        print(f"Restored Pebble {rollback(root)}.")
        return 0
    release = latest_release()
    if release is None:
        print(f"Installed: {state['version']}. No stable release is published.")
        return 0
    print(f"Installed: {state['version']}. Latest stable: {release.version}.")
    if version_tuple(release.version) <= version_tuple(state["version"]):
        return 0
    if release.changelog:
        print(release.changelog)
    if not args.check:
        print(f"Installed Pebble {apply_release(root, release)}.")
    return 0


def parser() -> argparse.ArgumentParser:
    cli = argparse.ArgumentParser(prog="pebble", description="Seeded behavioural testing for software and games.")
    commands = cli.add_subparsers(dest="command", required=True)
    init = commands.add_parser("init", help="Inspect a project and create a starter configuration.")
    init.add_argument("--project", type=Path, default=Path.cwd())
    init.add_argument("--config", type=Path)
    init.add_argument("--adapter", choices=("host", "roblox", "cli", "browser"))
    init.add_argument("--url")
    for name in ("test", "simulate"):
        run = commands.add_parser(name, help="Run configured simulations or advance a live host session.")
        run.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
        run.add_argument("--seed", type=int)
        run.add_argument("--runs", type=int)
        run.add_argument("--steps", type=int)
        run.add_argument("--out", type=Path)
        run.add_argument("--strategy", choices=("behaviour", "random"), default="behaviour")
        run.add_argument("--plan", type=Path)
        run.add_argument("--session", type=Path)
        run.add_argument("--observation")
        run.add_argument("--capabilities", type=Path)
        run.add_argument("--fail-on-observed", action="store_true")
    report = commands.add_parser("report", help="Read findings and their evidence from a saved run.")
    report.add_argument("path", type=Path)
    display = report.add_mutually_exclusive_group()
    display.add_argument("--json", action="store_true")
    display.add_argument("--verbose", action="store_true")
    diff = commands.add_parser("compare", help="Compare findings and exploration coverage across reports.")
    diff.add_argument("before", type=Path)
    diff.add_argument("after", type=Path)
    diagnose = commands.add_parser("doctor", help="Diagnose the local installation and available adapters.")
    diagnose.add_argument("--project", type=Path, default=Path.cwd())
    diagnose.add_argument("--config", type=Path)
    diagnose.add_argument("--capabilities", type=Path)
    commands.add_parser("version", help="Print the version executing this command.")
    refresh = commands.add_parser("update", help="Verify and install the latest stable GitHub release.")
    mode = refresh.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true")
    mode.add_argument("--rollback", action="store_true")
    mode.add_argument("--auto", choices=("on", "off"))
    commands.add_parser("uninstall", help="Remove the managed install, preserving project reports and configuration.")
    guide = commands.add_parser("guide", help="Read the active skill or an adapter reference.")
    guide.add_argument("topic", choices=("skill", "adapters", "mcp"), default="skill", nargs="?")
    return cli


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    args = parser().parse_args(argv)
    try:
        if (args.command in {"init", "test", "simulate", "report"}
                and not getattr(args, "session", None) and os.environ.get("PEBBLE_INSTALLATION")):
            try:
                installed = auto_release(active_root())
                if installed:
                    print(f"Pebble {installed} is installed and will run on the next invocation.", file=sys.stderr)
            except (OSError, ValueError) as exc:
                print(f"Automatic update deferred: {text(str(exc))}", file=sys.stderr)

        if args.command == "init":
            return initialise(args)
        if args.command in ("test", "simulate"):
            return simulate(args)
        if args.command == "doctor":
            return doctor(args)
        if args.command == "update":
            return update(args)
        if args.command == "version":
            print(VERSION)
        elif args.command == "report":
            report = read_report(args.path)
            if args.json:
                dump(report)
            else:
                print(format_report(report, args.verbose))
        elif args.command == "compare":
            dump(compare_reports(read_report(args.before), read_report(args.after)))
        elif args.command == "guide":
            path = SKILL / ("SKILL.md" if args.topic == "skill" else f"references/{args.topic}.md")
            print(path.read_text(encoding="utf-8"), end="")
        elif args.command == "uninstall":
            uninstall(active_root())
            print("Pebble runtime and agent registrations removed. Project data preserved.")
        return 0
    except (OSError, ValueError) as exc:
        print(f"Pebble: {text(str(exc))}", file=sys.stderr)
        return 1
