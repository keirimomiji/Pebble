from __future__ import annotations

import random
from collections import Counter, deque
from dataclasses import dataclass

from .model import TRAITS, Action, Observation, PebbleError, text


@dataclass(frozen=True)
class Scenario:
    seed: int
    goal: str
    profile: dict[str, float]
    steps: int

    @classmethod
    def generate(cls, seed: int, config: dict, limit: int) -> Scenario:
        rng = random.Random(seed)
        profile = {trait: round(rng.betavariate(2, 2), 4) for trait in TRAITS}
        profile.update(config.get("traits", {}))
        goal = rng.choice(config.get("goals", ["Complete the intended workflow"]))
        return cls(seed, text(goal, 160), profile, limit)


@dataclass(frozen=True)
class Decision:
    action: str | None
    reason: str


def changed(before: Observation, after: Observation) -> bool:
    return (before.state, before.text, before.status, before.actions) != (
        after.state, after.text, after.status, after.actions
    )


class Policy:
    def __init__(self, scenario: Scenario, strategy: str = "behaviour", plan: tuple[str, ...] = ()):
        if strategy not in {"behaviour", "random", "scripted"}:
            raise PebbleError("Unknown decision policy.")
        self.scenario = scenario
        self.strategy = strategy
        self.plan = iter(plan)
        self.rng = random.Random(scenario.seed ^ 0x504542424C45)
        self.traits = scenario.profile
        span = 2 + round(8 * self.traits["attention"] * (1 - self.traits["forgetfulness"]))
        self.memory = deque(maxlen=span)
        self.habits: Counter[tuple[str, str]] = Counter()
        self.recent_stalls = 0
        self.steps = 0

    def choose(self, observation: Observation, actions: dict[str, Action]) -> Decision:
        if observation.status in {"goal", "abandoned"}:
            return Decision(None, f"adapter reported {observation.status}")
        if self.steps >= self.scenario.steps:
            return Decision(None, "step limit")
        available = [actions[key] for key in observation.actions]
        if not available:
            return Decision(None, "no visible configured actions")
        if self.strategy == "scripted":
            next_action = next(self.plan, None)
            if next_action is None:
                return Decision(None, "end of scripted sequence")
            if next_action not in observation.actions:
                return Decision(None, f"scripted action was unavailable: {next_action}")
            return Decision(next_action, "scripted sequence")
        if self.strategy == "random":
            return Decision(self.rng.choice(available).id, "uniform choice")

        traits = self.traits
        if self.recent_stalls >= 3:
            abandon = min(0.8, (self.recent_stalls - 2) * traits["frustration"] * traits["impatience"] / 2)
            if self.rng.random() < abandon:
                return Decision(None, "abandoned after repeated lack of feedback")
        if self.rng.random() < 0.30 * traits["inconsistency"]:
            return Decision(self.rng.choice(available).id, "inconsistent choice among visible actions")
        ranked = [self.weight(observation, action) for action in available]
        index = self.rng.choices(range(len(available)), weights=[weight for weight, _ in ranked])[0]
        return Decision(available[index].id, ranked[index][1])

    def weight(self, observation: Observation, action: Action) -> tuple[float, str]:
        traits = self.traits
        stalled = min(self.recent_stalls, 3) / 3
        remembered = action.id in self.memory
        motive = {
            "goal": 1.6 + traits["attention"] + traits["experience"],
            "explore": 0.5 + 2.5 * traits["curiosity"] + 2 * traits["exploration"] * (not remembered),
            "learn": 0.6 + 2 * traits["attention"] * (1 - traits["experience"]),
            "skip": 0.25 + 3.7 * traits["impatience"] + traits["forgetfulness"],
            "retry": 0.25 + 3 * stalled * (traits["impatience"] + traits["frustration"]) / 2,
            "back": 0.35 + 2 * stalled * traits["frustration"] + 0.6 * traits["forgetfulness"],
            "challenge": 0.3 + 4 * traits["competitiveness"],
            "wait": 0.25 + 1.6 * (1 - traits["impatience"]),
            "habit": 0.4 + traits["habit"],
        }[action.intent]
        factors = {
            f"{action.intent} affordance": motive,
            "fits the scenario goal": 2.2 * (self.scenario.goal in action.goals),
            "familiar action": min(3, self.habits[(observation.state, action.id)]) * traits["habit"] * 0.55,
            "misread an ambiguous cue": action.ambiguity * traits["misunderstanding"] * (1 - traits["experience"]) * 2.5,
        }
        penalty = action.effort * traits["impatience"] + action.risk * (1 - traits["risk_tolerance"])
        penalty += 0.45 * remembered * traits["exploration"]
        return max(0.06, sum(factors.values()) - penalty), max(factors, key=factors.get)

    def observe(self, before: Observation, action: str, after: Observation) -> None:
        self.memory.append(action)
        self.habits[(before.state, action)] += 1
        self.recent_stalls = self.recent_stalls + 1 if not changed(before, after) or after.status == "blocked" else 0
        self.steps += 1
