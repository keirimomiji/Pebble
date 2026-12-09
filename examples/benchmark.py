#!/usr/bin/env python3
"""Benchmark selectors on the public surfaces of two local fixtures."""

import argparse
import json
import sys
import time
import tracemalloc
from collections import Counter
from pathlib import Path

from fixtures import initial, observation, transition

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills" / "pebble" / "scripts"))
from pebble_core.engine import Policy, Scenario
from pebble_core.model import Config, Observation, PebbleError, read_json, write_json
from pebble_core.runs import matches


TARGETS = ("workshop", "arcade")
SCRIPTED = {
    "workshop": ("instructions", "begin", "measure", "cut", "finish"),
    "arcade": ("help", "enter", "challenge"),
}


def trace(config, target, seed, strategy, plan, healthy):
    policy = Policy(Scenario.generate(seed, config.data, 12), strategy, plan)
    private_state = initial(target)
    current = Observation.parse(observation(target, private_state), config.actions)
    rows = []
    while True:
        action = policy.choose(current, config.actions).action
        if action is None:
            return rows
        private_state, oracle = transition(target, private_state, action, flawed=not healthy)
        after = Observation.parse(observation(target, private_state), config.actions)
        matches_found = {
            check["id"] for check in config.data["checks"] if matches(check["when"], current, action, after)
        }
        rows.append((current.state, action, oracle, tuple(sorted(matches_found))))
        policy.observe(current, action, after)
        current = after


def measure(config, target, label, count, plans=None):
    mode = "scripted" if plans is not None else label
    traces, pairs, unique = set(), set(), set()
    faults, confusion = set(), Counter()
    replicas = []
    tracemalloc.start()
    start = time.perf_counter()
    for index in range(count):
        seed = 42 + index
        plan = plans[index] if plans is not None else ()
        for healthy in (False, True):
            rows = trace(config, target, seed, mode, plan, healthy)
            replicas.append((seed, plan, healthy, rows))
            if not healthy:
                traces.add(tuple(row[1] for row in rows))
                pairs.update((row[0], row[1]) for row in rows)
            for _, _, oracle, alerts in rows:
                if oracle:
                    faults.add(oracle)
                for check in config.data["checks"]:
                    key = check["id"]
                    expected, actual = key == oracle, key in alerts
                    if expected and actual:
                        unique.add(key)
                    confusion[(expected, actual)] += 1
    wall_ms = round((time.perf_counter() - start) * 1000, 2)
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    false_positive = confusion[False, True]
    negative = false_positive + confusion[False, False]
    return {
        "base_runs": count,
        "unique_problems": sorted(unique),
        "faults_triggered": sorted(faults),
        "false_positives": false_positive,
        "negative_check_opportunities": negative,
        "false_positive_rate": round(false_positive / negative, 5) if negative else None,
        "missed_fault_occurrences": confusion[True, False],
        "unique_action_traces": len(traces),
        "covered_state_actions": len(pairs),
        "total_actions": sum(len(rows) for _, _, _, rows in replicas),
        "reproducible": all(trace(config, target, seed, mode, plan, healthy) == rows
                            for seed, plan, healthy, rows in replicas),
        "wall_ms": wall_ms,
        "peak_python_kib": round(peak / 1024, 2),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runs", type=int, default=40)
    parser.add_argument("--host-traces", type=Path)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    if not 1 <= args.runs <= 200:
        parser.error("--runs must be between 1 and 200")
    inputs = read_json(args.host_traces) if args.host_traces else {}
    results = {}
    for target in TARGETS:
        config = Config.load(Path(__file__).with_name(f"{target}.json"))
        results[target] = {mode: measure(config, target, mode, args.runs) for mode in ("behaviour", "random")}
        results[target]["scripted"] = measure(config, target, "scripted", args.runs, [SCRIPTED[target]] * args.runs)
        plans = inputs.get(target)
        if plans:
            if any(not isinstance(plan, list) or len(plan) > 12 or any(key not in config.actions for key in plan)
                   for plan in plans):
                raise PebbleError("Host traces must contain up to 12 valid actions each.")
            count = len(plans)
            results[target]["matched_pilot"] = {
                "behaviour": measure(config, target, "behaviour", count),
                "random": measure(config, target, "random", count),
                "scripted": measure(config, target, "scripted", count, [SCRIPTED[target]] * count),
                "unstructured_host": measure(config, target, "host", count, plans),
            }
    if args.out:
        write_json(args.out, results)
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
