from __future__ import annotations

import json
from dataclasses import asdict
from hashlib import sha256
from pathlib import Path

from . import VERSION
from .adapters import AdapterUnavailable, open_adapter
from .engine import Decision, Policy, Scenario, changed
from .model import Config, Observation, PebbleError, strings, text, write_json, read_json


def new_run(scenario: Scenario, source: str) -> dict:
    return {"scenario": asdict(scenario), "source": source, "initial": None, "steps": [], "stop": "", "diagnostics": []}


def append_step(run: dict, policy: Policy, before: Observation, decision: Decision, after: Observation, source: dict):
    policy.observe(before, decision.action, after)
    run["steps"].append({
        "number": len(run["steps"]) + 1,
        "action": decision.action,
        "reason": decision.reason,
        "after": asdict(after),
        "source": source,
    })


def run_session(config: Config, scenario: Scenario, strategy: str, plan: tuple[str, ...] = ()) -> dict:
    run = new_run(scenario, config.data["adapter"])
    policy = Policy(scenario, strategy, plan)
    try:
        with open_adapter(config) as adapter:
            observation = adapter.start()
            run["initial"] = asdict(observation)
            while True:
                decision = policy.choose(observation, config.actions)
                if decision.action is None:
                    run["stop"] = decision.reason
                    break
                actual = adapter.perform(decision.action)
                append_step(run, policy, observation, decision, actual, {"kind": adapter.kind})
                observation = actual
    except AdapterUnavailable as exc:
        run["diagnostics"].append(text(str(exc)))
        run["stop"] = "adapter unavailable"
    return run


def fingerprint(config: Config) -> str:
    contents = json.dumps(config.data, sort_keys=True, ensure_ascii=False).encode("utf-8")
    return sha256(contents).hexdigest()


def capability_map(data: object, config: Config) -> dict[str, list[dict]]:
    if not isinstance(data, list) or len(data) > 128:
        raise PebbleError("Capabilities must be a list of up to 128 available tool descriptions.")
    result = {action: [] for action in config.actions}
    for entry in data:
        if not isinstance(entry, dict) or entry.get("kind") not in ("mcp", "native"):
            raise PebbleError("Each capability needs kind mcp or native.")
        tool = text(entry.get("tool", ""), 160)
        if not tool:
            raise PebbleError("Each capability needs a tool name.")
        for action in strings(entry.get("actions"), "capability.actions", nonempty=True):
            if action not in result:
                raise PebbleError(f"Capability names an unknown action: {action}.")
            candidate = {"kind": entry["kind"], "tool": tool}
            if candidate not in result[action]:
                result[action].append(candidate)
    for items in result.values():
        items.sort(key=lambda item: item["kind"] != "mcp")
    return result


def host_source(data: dict) -> dict:
    source = data.get("source")
    if not isinstance(source, dict) or source.get("kind") not in ("mcp", "native", "manual"):
        raise PebbleError("An executed host observation needs source.kind (mcp, native or manual).")
    tool = text(source.get("tool", ""), 160)
    evidence = text(source.get("evidence", ""), 450)
    if not tool or not evidence:
        raise PebbleError("An executed host observation needs the tool name and an evidence note.")
    return {"kind": source["kind"], "tool": tool, "evidence": evidence}


def host_observation(data: dict, config: Config, capabilities: dict | None) -> tuple[Observation, list[str]]:
    observation = Observation.parse(data, config.actions)
    if capabilities is None:
        return observation, []
    supported = tuple(action for action in observation.actions if capabilities[action])
    unmatched = [action for action in observation.actions if not capabilities[action]]
    return Observation(observation.state, observation.text, supported, observation.status), unmatched


def next_host_step(config: Config, path: Path, data: dict, scenario: Scenario, capabilities: dict | None) -> dict:
    if config.data["adapter"] not in ("host", "roblox"):
        raise PebbleError("Host sessions require the host or roblox adapter.")
    if not isinstance(data, dict):
        raise PebbleError("Host observation must be an object.")
    path.parent.mkdir(parents=True, exist_ok=True)
    lock = path.with_name(path.name + ".lock")
    try:
        lock.mkdir()
    except FileExistsError as exc:
        raise PebbleError("This host session is already being written.") from exc
    try:
        return accept_host_step(config, path, data, scenario, capabilities)
    finally:
        lock.rmdir()


def accept_host_step(config: Config, path: Path, data: dict, scenario: Scenario, capabilities: dict | None) -> dict:
    digest = fingerprint(config)
    outcome = data.get("outcome", "executed")
    unmatched = []
    if outcome not in ("executed", "unsupported", "denied", "unavailable"):
        raise PebbleError("Host outcome must be executed, unsupported, denied or unavailable.")
    if path.exists():
        report = read_json(path)
        if report.get("schema") != 1 or report.get("mode") != "host" or report.get("config_digest") != digest:
            raise PebbleError("This host session was created using a different configuration or format.")
        if report.get("version") != VERSION and report.get("pending") is not None:
            raise PebbleError("This in-progress session needs the Pebble version that opened it.")
        run = report["runs"][0]
        pending = report["pending"]
        if pending is None:
            raise PebbleError("This host session has finished. Open a new report path to start another.")
        if data.get("action") != pending["action"]:
            raise PebbleError("Acknowledge the pending action using its exact id.")
        policy = Policy(Scenario(**run["scenario"]))
        before = restore_observation(run["initial"], config)
        for step in run["steps"]:
            decision = policy.choose(before, config.actions)
            if decision.action != step["action"]:
                raise PebbleError("Recorded actions disagree with the current replay.")
            after = restore_observation(step["after"], config)
            policy.observe(before, decision.action, after)
            before = after
        decision = policy.choose(before, config.actions)
        if decision.action != pending["action"]:
            raise PebbleError("Pending action disagrees with the current replay.")
        if outcome == "executed":
            observation, unmatched = host_observation(data, config, capabilities)
            append_step(run, policy, before, decision, observation, host_source(data))
    else:
        if "action" in data:
            raise PebbleError("The first observation opens a session and takes no action id.")
        run = new_run(scenario, config.data["adapter"])
        policy = Policy(scenario)
        report = new_report(config, "behaviour", [run])
        report.update(mode="host", config_digest=digest)
        if outcome == "executed":
            observation, unmatched = host_observation(data, config, capabilities)
            run["initial"] = asdict(observation)
            run["initial_source"] = host_source(data)
    if outcome == "executed":
        next_decision = policy.choose(observation, config.actions)
        if next_decision.reason == "no visible configured actions" and unmatched:
            run["diagnostics"].append(f"No available host tools for visible actions: {', '.join(unmatched)}.")
            next_decision = Decision(None, "host interaction unsupported")
    else:
        run["diagnostics"].append(text(data.get("reason", f"Host reported {outcome}."), 450))
        next_decision = Decision(None, f"host interaction {outcome}")
    if next_decision.action is None:
        run["stop"] = next_decision.reason
        report["pending"] = None
    else:
        action = config.actions[next_decision.action]
        report["pending"] = {
            "action": action.id,
            "label": action.label,
            "reason": next_decision.reason,
            "tools": capabilities[action.id] if capabilities is not None else [],
        }
    report.update(summarize(config, [run]))
    write_json(path, report)
    return {"pending": report["pending"], "stop": run["stop"], "steps": len(run["steps"]), "actions_without_tools": unmatched}


def restore_observation(data: dict, config: Config) -> Observation:
    return Observation.parse({**data, "actions": list(data["actions"])}, config.actions)


def matches(when: dict, before: Observation, action: str, after: Observation) -> bool:
    return (
        ("action" not in when or when["action"] == action)
        and ("text_contains" not in when or when["text_contains"].casefold() in after.text.casefold())
        and ("text_missing" not in when or when["text_missing"].casefold() not in after.text.casefold())
        and ("before_contains" not in when or when["before_contains"].casefold() in before.text.casefold())
        and ("status" not in when or when["status"] == after.status)
        and ("unchanged" not in when or when["unchanged"] == (not changed(before, after)))
    )


def summarize(config: Config, runs: list[dict]) -> dict:
    findings = {}
    coverage = set()
    traces = set()
    scenario_goals = []
    configured_goals = {text(key, 160): text(value).casefold() for key, value in config.data.get("goal_checks", {}).items()}
    for run_number, run in enumerate(runs, 1):
        goal = run["scenario"]["goal"]
        cue = configured_goals.get(goal)
        verification = {"run": run_number, "goal": goal, "status": "not configured"}
        if cue is not None:
            verification["status"] = "criterion not observed"
        scenario_goals.append(verification)
        if run["initial"] is None:
            continue
        before = restore_observation(run["initial"], config)
        if cue is not None and cue in before.text.casefold():
            verification.update(status="observed", step=0)
        consecutive = 0
        trace = []
        for step in run["steps"]:
            after = restore_observation(step["after"], config)
            if cue is not None and verification["status"] != "observed" and cue in after.text.casefold():
                verification.update(status="observed", step=step["number"])
            action = step["action"]
            evidence = {"run": run_number, "seed": run["scenario"]["seed"], "step": step["number"]}
            coverage.add((before.state, action))
            trace.append(action)
            for check in config.data.get("checks", []):
                if matches(check["when"], before, action, after):
                    current = findings.setdefault(check["id"], {
                        "id": check["id"], "kind": "observed", "title": text(check["title"], 200),
                        "recommendation": text(check["recommendation"], 800), "evidence": [],
                    })
                    current["evidence"].append(evidence)
            consecutive = 0 if changed(before, after) else consecutive + 1
            if consecutive == 3:
                current = findings.setdefault("inferred-no-feedback", {
                    "id": "inferred-no-feedback", "kind": "inferred",
                    "title": "Three interactions produced the same visible observation.",
                    "recommendation": "Check whether these controls need clearer feedback or a longer observation window.",
                    "evidence": [],
                })
                current["evidence"].append(evidence)
            before = after
        if trace:
            traces.add(tuple(trace))
    for index, hypothesis in enumerate(config.data.get("hypotheses", []), 1):
        key = f"hypothesis-{index}"
        findings[key] = {"id": key, "kind": "hypothetical", "title": text(hypothesis), "evidence": []}
    for finding in findings.values():
        finding["affected_runs"] = len({item["run"] for item in finding["evidence"]})
    return {
        "findings": list(findings.values()),
        "scenario_goals": scenario_goals,
        "metrics": {
            "observed_sessions": sum(run["initial"] is not None for run in runs),
            "completed_actions": sum(len(run["steps"]) for run in runs),
            "unique_action_traces": len(traces),
            "state_actions": sorted(coverage),
        },
    }


def new_report(config: Config, strategy: str, runs: list[dict]) -> dict:
    return {
        "schema": 1, "version": VERSION, "target": config.target, "strategy": strategy,
        "adapter": config.data["adapter"], "runs": runs, **summarize(config, runs),
    }


def read_report(path: Path) -> dict:
    report = read_json(path)
    if not isinstance(report, dict) or report.get("schema") != 1 or not {"runs", "findings", "metrics"} <= report.keys():
        raise PebbleError("Expected a Pebble simulation report.")
    return report


def format_report(report: dict, verbose: bool = False) -> str:
    metrics = report["metrics"]
    lines = [
        f'{report["target"]} | {report["adapter"]} | {report["strategy"]}',
        f'{metrics["observed_sessions"]}/{len(report["runs"])} sessions observed, '
        f'{metrics["completed_actions"]} actions, {len(metrics["state_actions"])} state–action pairs',
    ]
    for item in report["findings"]:
        locations = ", ".join(f'run {e["run"]}, step {e["step"]}' for e in item["evidence"][:5])
        lines.append(f'[{item["kind"]}] {item["title"]} ({item["affected_runs"]} affected runs)')
        if locations:
            lines.append(f'  Evidence: {locations}')
        if item.get("recommendation"):
            lines.append(f'  {item["recommendation"]}')
    for index, run in enumerate(report["runs"], 1):
        for diagnostic in run["diagnostics"]:
            lines.append(f"Run {index} diagnostic: {diagnostic}")
        if verbose:
            lines.append(f'Run {index} seed {run["scenario"]["seed"]}: {run["stop"] or "in progress"}')
            goals = report.get("scenario_goals", [])
            if len(goals) >= index:
                lines.append(f'  Scenario goal: {goals[index - 1]["goal"]} ({goals[index - 1]["status"]})')
            for step in run["steps"]:
                after = step["after"]
                lines.append(f'  {step["number"]}. {step["action"]} → {after["state"]} | {after["text"][:160]}')
    return "\n".join(lines)


def compare_reports(before: dict, after: dict) -> dict:
    def observed(report):
        return {finding["id"] for finding in report["findings"] if finding["kind"] == "observed"}

    left, right = observed(before), observed(after)
    left_pairs = {tuple(pair) for pair in before["metrics"]["state_actions"]}
    right_pairs = {tuple(pair) for pair in after["metrics"]["state_actions"]}
    return {
        "observed_in_both": sorted(left & right),
        "observed_only_before": sorted(left - right),
        "observed_only_after": sorted(right - left),
        "coverage_only_before": sorted(left_pairs - right_pairs),
        "coverage_only_after": sorted(right_pairs - left_pairs),
        "same_strategy_and_scenarios": (
            before["strategy"] == after["strategy"]
            and before["adapter"] == after["adapter"]
            and [run["scenario"] for run in before["runs"]] == [run["scenario"] for run in after["runs"]]
        ),
    }
