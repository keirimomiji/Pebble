import io
import json
import os
import subprocess
import sys
import unittest
import zipfile
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "skills" / "pebble"
ENTRY = SKILL / "scripts" / "pebble.py"
sys.path.insert(0, str(ENTRY.parent))
sys.path.insert(0, str(ROOT / "tools"))
from package_release import package
from pebble_core import VERSION
from pebble_core.distribution import install, install_paths, load_state, uninstall
from pebble_core.engine import Policy, Scenario
from pebble_core.model import Config, Observation, PebbleError, read_json, write_json
from pebble_core.runs import capability_map, compare_reports, new_report, next_host_step, run_session
from pebble_core.updater import apply_release, latest_release, rollback, set_auto, unpack_skill


def command(*arguments, cwd=ROOT, env=None):
    return subprocess.run([sys.executable, "-X", "utf8", *map(str, arguments)], cwd=cwd, env=env,
                          capture_output=True, text=True, encoding="utf-8", timeout=35)


class RuntimeTests(unittest.TestCase):
    def test_seeded_engine_cli_observes_repeatable_real_transitions(self):
        config = Config.load(ROOT / "examples" / "workshop.json")
        scenario = Scenario.generate(42, config.data, 7)
        same = Scenario.generate(42, config.data, 7)
        self.assertEqual(scenario, same)
        self.assertNotEqual(scenario.profile, Scenario.generate(43, config.data, 7).profile)
        plan = ("begin", "measure", "cut", "retry", "finish")
        actual = run_session(config, scenario, "scripted", plan)
        self.assertEqual(actual, run_session(config, scenario, "scripted", plan))
        self.assertEqual(actual["stop"], "adapter reported goal")
        self.assertEqual(len(actual["steps"]), 5)
        report = new_report(config, "scripted", [actual])
        self.assertEqual(report["findings"][0]["id"], "duplicate-cut-request")
        self.assertEqual(report["findings"][0]["evidence"], [{"run": 1, "seed": 42, "step": 4}])
        comparison = compare_reports(report, report)
        self.assertEqual(comparison["observed_in_both"], ["duplicate-cut-request"])
        self.assertTrue(comparison["same_strategy_and_scenarios"])

    def test_actions_come_from_observation(self):
        config = Config.load(ROOT / "examples" / "arcade.json")
        policy = Policy(Scenario.generate(1, config.data, 5))
        self.assertEqual(policy.choose(Observation("Any scene", "", ("drill",)), config.actions).action, "drill")
        self.assertIsNone(policy.choose(Observation("No cues", "", ()), config.actions).action)
        with self.assertRaises(PebbleError):
            Observation.parse({"actions": ["unconfigured"]}, config.actions)

    def test_unspecified_cli_arguments_and_generic_goal_are_distinct(self):
        config = Config.load(ROOT / "examples" / "arcade.json")
        config.data["goals"] = ["Understand progression rewards"]
        scenario = Scenario.generate(42, config.data, 4)
        run = run_session(config, scenario, "scripted", ("enter", "challenge"))
        report = new_report(config, "scripted", [run])
        self.assertEqual(run["stop"], "adapter reported goal")
        self.assertEqual(report["scenario_goals"][0]["status"], "criterion not observed")
        del config.data["actions"]["enter"]["args"]
        with self.assertRaisesRegex(PebbleError, "explicit args"):
            run_session(config, scenario, "scripted")

    def test_host_mcp_pending_action_and_fallback(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            config_file = root / "config.json"
            config_data = read_json(ROOT / "examples" / "workshop.json")
            config_data["adapter"] = "host"
            write_json(config_file, config_data)
            config = Config.load(config_file)
            scenario = Scenario.generate(42, config.data, 2)
            source = {"kind": "mcp", "tool": "browser.snapshot", "evidence": "Initial viewport"}
            session = root / "trace.json"
            tools = capability_map([
                {"kind": "native", "tool": "native.click", "actions": ["skip"]},
                {"kind": "mcp", "tool": "browser.click", "actions": ["skip", "measure"]},
            ], config)
            actual = next_host_step(config, session, {"state": "Intro", "actions": ["skip", "begin"], "source": source}, scenario, tools)
            self.assertEqual(actual["pending"]["action"], "skip")
            self.assertEqual([tool["kind"] for tool in actual["pending"]["tools"]], ["mcp", "native"])
            with self.assertRaises(PebbleError):
                next_host_step(config, session, {"action": "begin", "outcome": "unavailable"}, scenario, tools)
            next_host_step(config, session, {
                "action": "skip", "state": "Bench", "text": "Bench controls are locked.",
                "actions": ["measure"], "source": {"kind": "native", "tool": "native.click", "evidence": "Current viewport"},
            }, scenario, tools)
            result = next_host_step(config, session, {
                "action": "measure", "outcome": "denied", "reason": "Pressing Measure needs approval.",
            }, scenario, tools)
            self.assertEqual(result["stop"], "host interaction denied")
            report = read_json(session)
            self.assertEqual(report["metrics"]["completed_actions"], 1)
            self.assertEqual(report["findings"][0]["id"], "skip-locks-bench")
            self.assertEqual(report["runs"][0]["steps"][0]["source"]["kind"], "native")
            self.assertEqual(len(report["runs"][0]["diagnostics"]), 1)

    def test_inaccessible_initial_host_session_creates_no_executed_steps(self):
        config = Config.load(ROOT / "examples" / "roblox-tutorial.json")
        with TemporaryDirectory() as temp:
            session = Path(temp) / "run.json"
            result = next_host_step(config, session, {"outcome": "unavailable", "reason": "No Studio connection"},
                                    Scenario.generate(4, config.data, 3), None)
            self.assertEqual(result["steps"], 0)
            self.assertEqual(read_json(session)["findings"], [])

    def test_host_advertises_unsupported_actions_without_fabricating_an_execution(self):
        config = Config.load(ROOT / "examples" / "roblox-tutorial.json")
        with TemporaryDirectory() as temp:
            session = Path(temp) / "run.json"
            result = next_host_step(config, session, {
                "state": "Tutorial", "actions": ["continue"],
                "source": {"kind": "mcp", "tool": "studio.capture", "evidence": "Viewport"},
            }, Scenario.generate(4, config.data, 3), capability_map([], config))
            self.assertEqual(result["stop"], "host interaction unsupported")
            self.assertEqual(result["actions_without_tools"], ["continue"])
            self.assertEqual(read_json(session)["metrics"]["completed_actions"], 0)

    def test_init_doctor_compare_and_report_entry_points(self):
        with TemporaryDirectory() as temp:
            work = Path(temp)
            created = command(ENTRY, "init", "--project", work)
            self.assertEqual(created.returncode, 0, created.stderr)
            original = (work / ".pebble" / "config.json").read_bytes()
            repeated = command(ENTRY, "init", "--project", work)
            self.assertEqual(repeated.returncode, 1)
            self.assertEqual((work / ".pebble" / "config.json").read_bytes(), original)
            doctor = command(ENTRY, "doctor", "--project", work)
            self.assertEqual(json.loads(doctor.stdout)["pebble"], VERSION)
            report_file = work / "sim.json"
            simulation = command(ENTRY, "simulate", "--config", ROOT / "examples" / "arcade.json",
                                 "--seed", 43, "--steps", 4, "--out", report_file)
            self.assertEqual(simulation.returncode, 0, simulation.stderr)
            self.assertGreater(read_json(report_file)["metrics"]["completed_actions"], 0)
            report = command(ENTRY, "report", report_file, "--verbose")
            self.assertEqual(report.returncode, 0, report.stderr)
            self.assertIn("Run 1 seed 43", report.stdout)
            comparison = command(ENTRY, "compare", report_file, report_file)
            self.assertTrue(json.loads(comparison.stdout)["same_strategy_and_scenarios"])

    @unittest.skipUnless(os.getenv("PEBBLE_BROWSER_TEST") == "1", "Set PEBBLE_BROWSER_TEST=1 for an actual browser run.")
    def test_real_browser_observes_fixture_and_closes_context(self):
        with subprocess.Popen([sys.executable, str(ROOT / "examples" / "demo.py"), "workshop", "--serve", "--port", "0"],
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True) as target:
            try:
                url = target.stdout.readline().strip().split(" at ")[1]
                config = Config.load(ROOT / "examples" / "browser.json")
                config.data["url"] = url
                if os.getenv("PEBBLE_BROWSER_CHANNEL"):
                    config.data["browser_channel"] = os.environ["PEBBLE_BROWSER_CHANNEL"]
                run = run_session(config, Scenario.generate(42, config.data, 2), "scripted", ("skip", "back"))
                self.assertFalse(run["diagnostics"])
                report = new_report(config, "scripted", [run])
                self.assertEqual(report["metrics"]["completed_actions"], 2)
                self.assertEqual(report["findings"][0]["id"], "skip-locks-bench")
            finally:
                target.terminate()
                target.wait(timeout=5)


def release_fixture(skill, version, *, corrupt=False, broken_start=False):
    payload = io.BytesIO()
    with zipfile.ZipFile(payload, "w", zipfile.ZIP_DEFLATED) as archive:
        for path in skill.rglob("*"):
            if path.is_file() and "__pycache__" not in path.parts:
                name = path.relative_to(skill).as_posix()
                content = path.read_bytes()
                if name == "VERSION":
                    content = version.encode()
                elif broken_start and name == "scripts/pebble.py":
                    content = b'raise SystemExit("broken startup")\n'
                archive.writestr(f"skills/pebble/{name}", content)
    archive = payload.getvalue()
    digest = sha256(archive).hexdigest()
    name = f"pebble-v{version}.zip"
    manifest = f"{digest}  {name}\n".encode()
    base = f"https://github.com/keirimomiji/Pebble/releases/download/v{version}"
    assets = {
        f"{base}/{name}": archive + b"broken" if corrupt else archive,
        f"{base}/SHA256SUMS": manifest,
    }
    info = {"tag_name": f"v{version}", "draft": False, "prerelease": False, "body": "Fixture changelog",
            "assets": [
                {"name": filename, "state": "uploaded", "browser_download_url": f"{base}/{filename}",
                 "size": len(value), "digest": f"sha256:{sha256(value).hexdigest()}"}
                for filename, value in [(name, archive), ("SHA256SUMS", manifest)]
            ]}
    assets["https://api.github.com/repos/keirimomiji/Pebble/releases/latest"] = json.dumps(info).encode()
    return lambda url, limit: assets[url]


class DistributionTests(unittest.TestCase):
    def test_install_update_rollback_uninstall_and_preserve_data(self):
        with TemporaryDirectory() as temp:
            project = Path(temp)
            root, skills = install_paths("project", project, "both", None)
            config = root.parent / "config.json"
            write_json(config, {"my_data": True})
            first = install(root, skills)
            self.assertEqual(first, install(root, skills))
            self.assertFalse(first["auto"])
            self.assertTrue(all((directory / "SKILL.md").is_file() for directory in skills))
            launcher = root / "bin" / "pebble.py"
            shim = skills[0] / "scripts" / "pebble.py"
            self.assertEqual(command(shim, "version", cwd=project).stdout.strip(), VERSION)
            wrapper = root / "bin" / ("pebble.cmd" if os.name == "nt" else "pebble")
            def invoke_wrapper(*arguments):
                invocation = f'"{wrapper}" {subprocess.list2cmdline(arguments)}' if os.name == "nt" else [str(wrapper), *arguments]
                return subprocess.run(invocation, shell=os.name == "nt", cwd=project,
                                      capture_output=True, text=True, timeout=10)

            version_status = invoke_wrapper("version")
            self.assertEqual(version_status.stdout.strip(), VERSION, version_status.stderr)
            help_status = invoke_wrapper("uninstall", "--help")
            self.assertEqual(help_status.returncode, 0, help_status.stderr)
            self.assertTrue(wrapper.is_file())
            set_auto(root, True)
            self.assertTrue(load_state(root)["auto"])
            set_auto(root, False)
            major, minor, current_patch = map(int, VERSION.split("."))
            next_version = f"{major}.{minor}.{current_patch + 1}"
            for options in ({"corrupt": True}, {"broken_start": True}):
                with patch("pebble_core.updater.fetch", release_fixture(SKILL, next_version, **options)):
                    with self.assertRaises(PebbleError):
                        apply_release(root, latest_release())
                self.assertEqual(load_state(root)["version"], VERSION)
                self.assertFalse((root / "versions" / next_version).exists())
            with patch("pebble_core.updater.fetch", release_fixture(SKILL, next_version)):
                release = latest_release()
                self.assertEqual(apply_release(root, release), next_version)
            self.assertEqual(command(launcher, "version", cwd=project).stdout.strip(), next_version)
            self.assertEqual(rollback(root), VERSION)
            self.assertEqual(command(launcher, "version", cwd=project).stdout.strip(), VERSION)
            self.assertEqual(read_json(config), {"my_data": True})
            uninstalled = invoke_wrapper("uninstall")
            self.assertEqual(uninstalled.returncode, 0, uninstalled.stderr)
            self.assertFalse(root.exists())
            self.assertTrue(all(not directory.exists() for directory in skills))
            self.assertTrue(config.exists())

    def test_global_and_existing_skill_are_safe(self):
        with TemporaryDirectory() as temp:
            home = Path(temp)
            root, skills = install_paths("global", ROOT, "claude", None, home=home)
            skills[0].mkdir(parents=True)
            existing = skills[0] / "personal.txt"
            existing.write_text("Keep me", encoding="utf-8")
            with self.assertRaises(PebbleError):
                install(root, skills)
            self.assertFalse(root.exists())
            self.assertEqual(existing.read_text(encoding="utf-8"), "Keep me")
            generic_root, generic = install_paths("global", ROOT, "generic", home / "custom" / "skills", home=home)
            install(generic_root, generic)
            uninstall(generic_root)
            self.assertTrue(existing.exists())
            self.assertFalse(generic[0].exists())

    def test_zip_validation_rejects_parent_and_windows_reserved_paths(self):
        for name in ("skills/pebble/../../outside.py", "skills/pebble/SCRIPT.NUL/CON.txt",
                     "skills/pebble/scripts/a.py:stream"):
            with self.subTest(name=name), TemporaryDirectory() as temp:
                payload = io.BytesIO()
                with zipfile.ZipFile(payload, "w") as archive:
                    archive.writestr(name, "No output")
                with self.assertRaises(PebbleError):
                    unpack_skill(payload.getvalue(), Path(temp))

    def test_release_archive_installs(self):
        with TemporaryDirectory() as temp:
            work = Path(temp)
            archive, checksum, _, _, _ = package(work, f"v{VERSION}")
            self.assertEqual(checksum.read_text(encoding="ascii").split()[0], sha256(archive.read_bytes()).hexdigest())
            extract = work / "verified"
            unpack_skill(archive.read_bytes(), extract)
            extraction = work / "release"
            with zipfile.ZipFile(archive) as release:
                release.extractall(extraction)
            project = work / "my sample project"
            project.mkdir()
            result = command(extraction / "install.py", "--project", project, "--agent", "codex", cwd=work)
            self.assertEqual(result.returncode, 0, result.stderr)
            version = command(project / ".pebble/install/bin/pebble.py", "version", cwd=project)
            self.assertEqual(version.stdout.strip(), VERSION, version.stderr)
            with self.assertRaises(ValueError):
                package(work, "v9.9.9")

    def test_host_packages_include_the_same_executable_skill(self):
        with TemporaryDirectory() as temp:
            work = Path(temp)
            _, _, plugin, skill, checksums = package(work, f"v{VERSION}")
            expected = {
                f"{sha256(path.read_bytes()).hexdigest()}  {path.name}"
                for path in (plugin, skill)
            }
            self.assertEqual(set(checksums.read_text(encoding="ascii").splitlines()), expected)
            with zipfile.ZipFile(skill) as bundle:
                self.assertEqual({name.split("/")[0] for name in bundle.namelist()}, {"pebble"})
                self.assertEqual(bundle.read("pebble/SKILL.md"), (SKILL / "SKILL.md").read_bytes())
                self.assertEqual(bundle.read("pebble/LICENSE"), (ROOT / "LICENSE").read_bytes())
                bundle.extractall(work / "skill")
            with zipfile.ZipFile(plugin) as bundle:
                for manifest in ("plugin.json", ".codex-plugin/plugin.json", ".claude-plugin/plugin.json"):
                    self.assertEqual(json.loads(bundle.read(manifest))["version"], VERSION)
                self.assertEqual(bundle.read("skills/pebble/SKILL.md"), (SKILL / "SKILL.md").read_bytes())
                bundle.extractall(work / "plugin")
            for launcher in (
                work / "skill/pebble/scripts/pebble.py",
                work / "plugin/skills/pebble/scripts/pebble.py",
            ):
                result = command(launcher, "version", cwd=work)
                self.assertEqual(result.stdout.strip(), VERSION, result.stderr)


if __name__ == "__main__":
    unittest.main()
