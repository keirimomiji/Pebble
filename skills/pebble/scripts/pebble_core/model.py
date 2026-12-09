from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path


class PebbleError(ValueError):
    pass


TRAITS = (
    "curiosity", "impatience", "attention", "risk_tolerance", "forgetfulness", "frustration",
    "experience", "competitiveness", "misunderstanding", "exploration", "habit", "inconsistency",
)
INTENTS = {"goal", "explore", "learn", "skip", "retry", "back", "challenge", "wait", "habit"}
STATES = {"ready", "goal", "blocked", "abandoned"}
IDENTIFIER = re.compile(r"[a-z0-9][a-z0-9_-]{0,63}\Z")


def read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, value) -> None:
    from tempfile import NamedTemporaryFile

    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as file:
        temporary = Path(file.name)
        try:
            json.dump(value, file, indent=2, ensure_ascii=False, allow_nan=False)
            file.write("\n")
            file.close()
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)


def text(value: object, limit: int = 4000) -> str:
    if not isinstance(value, str):
        raise PebbleError("Expected a string.")
    value = re.sub(r"\x1b\[[0-?]*[ -/]*[@-~]", "", value)
    value = re.sub(r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}", "[email]", value)
    value = re.sub(r"(?i)\b(?:bearer\s+|(?:api[_ -]?key|password|token)\s*[:=]\s*)\S+", "[secret]", value)
    value = re.sub(r"\b(?:gh[pousr]_|github_pat_|sk-)[\w-]{12,}\b", "[secret]", value)
    value = re.sub(re.escape(str(Path.home())), "[home]", value, flags=re.IGNORECASE)
    value = re.sub(re.escape(Path.home().as_posix()), "[home]", value, flags=re.IGNORECASE)
    value = "".join(char for char in value if char.isprintable() or char in "\n\t")
    return value.strip()[:limit]


def probability(value: object, label: str) -> float:
    if type(value) not in (int, float) or not 0 <= value <= 1:
        raise PebbleError(f"{label} must be a number between 0 and 1.")
    return float(value)


def bounded_int(value: object, label: str, low: int, high: int) -> int:
    if type(value) is not int or not low <= value <= high:
        raise PebbleError(f"{label} must be an integer from {low} to {high}.")
    return value


def strings(value: object, label: str, *, nonempty: bool = False) -> list[str]:
    if not isinstance(value, list) or any(not isinstance(item, str) or not item for item in value):
        raise PebbleError(f"{label} must be a list of nonempty strings.")
    if nonempty and not value:
        raise PebbleError(f"{label} needs at least one entry.")
    return value


@dataclass(frozen=True)
class Action:
    id: str
    label: str
    intent: str
    effort: float
    risk: float
    ambiguity: float
    goals: tuple[str, ...]

    @classmethod
    def from_config(cls, identifier: str, config: dict) -> Action:
        if not IDENTIFIER.fullmatch(identifier) or not isinstance(config, dict):
            raise PebbleError(f"Invalid action definition for {identifier!r}.")
        intent = config.get("intent", "goal")
        if not isinstance(intent, str) or intent not in INTENTS:
            raise PebbleError(f"Unknown intent on action {identifier}.")
        return cls(
            identifier, text(config.get("label", identifier.replace("-", " ")), 120), intent,
            probability(config.get("effort", 0.3), f"{identifier}.effort"),
            probability(config.get("risk", 0.2), f"{identifier}.risk"),
            probability(config.get("ambiguity", 0.2), f"{identifier}.ambiguity"),
            tuple(text(goal, 160) for goal in strings(config.get("goals", []), f"{identifier}.goals")),
        )


@dataclass(frozen=True)
class Observation:
    state: str
    text: str
    actions: tuple[str, ...]
    status: str = "ready"

    @classmethod
    def parse(cls, data: dict, allowed: dict[str, Action]) -> Observation:
        if not isinstance(data, dict):
            raise PebbleError("An observation must be an object.")
        actions = strings(data.get("actions", []), "observation.actions")
        if len(set(actions)) != len(actions) or any(action not in allowed for action in actions):
            raise PebbleError("Observation contains duplicate or unconfigured actions.")
        status = data.get("status", "ready")
        if not isinstance(status, str) or status not in STATES:
            raise PebbleError("Unknown observation status.")
        return cls(text(data.get("state", ""), 180), text(data.get("text", "")), tuple(actions), status)


@dataclass
class Config:
    data: dict
    directory: Path
    actions: dict[str, Action]

    @classmethod
    def load(cls, path: Path) -> Config:
        data = read_json(path)
        if not isinstance(data, dict) or data.get("schema") != 1:
            raise PebbleError("Expected a Pebble configuration with schema 1.")
        if data.get("adapter") not in ("host", "roblox", "cli", "browser"):
            raise PebbleError("Select the host, roblox, cli or browser adapter.")
        raw_actions = data.get("actions", {})
        if not isinstance(raw_actions, dict) or len(raw_actions) > 128:
            raise PebbleError("Provide an actions object with up to 128 entries.")
        actions = {key: Action.from_config(key, value) for key, value in raw_actions.items()}
        bounded_int(data.get("runs", 8), "runs", 1, 200)
        bounded_int(data.get("steps", 16), "steps", 1, 200)
        bounded_int(data.get("timeout", 5), "timeout", 1, 120)
        bounded_int(data.get("seed", 42), "seed", 0, 2**63 - 1)
        goals = strings(data.get("goals", ["Complete the intended workflow"]), "goals", nonempty=True)
        goal_checks = data.get("goal_checks", {})
        if (not isinstance(goal_checks, dict) or any(goal not in goals for goal in goal_checks)
                or any(not isinstance(value, str) or not text(value) for value in goal_checks.values())):
            raise PebbleError("goal_checks must map declared goals to visible success text.")
        if "title" in data:
            text(data["title"])
        traits = data.get("traits", {})
        if not isinstance(traits, dict) or set(traits) - set(TRAITS):
            raise PebbleError("traits must map known trait names to values between 0 and 1.")
        for key, value in traits.items():
            probability(value, key)
        strings(data.get("hypotheses", []), "hypotheses")
        rules = data.get("checks", [])
        if not isinstance(rules, list):
            raise PebbleError("checks must be a list.")
        used_ids = set()
        for rule in rules:
            if (not isinstance(rule, dict) or not isinstance(rule.get("id"), str)
                    or not IDENTIFIER.fullmatch(rule["id"]) or rule["id"].startswith(("inferred-", "hypothesis-"))):
                raise PebbleError("Each check needs a lowercase id.")
            if rule["id"] in used_ids:
                raise PebbleError(f"Duplicate check id {rule['id']}.")
            used_ids.add(rule["id"])
            if not isinstance(rule.get("title"), str) or not isinstance(rule.get("recommendation"), str):
                raise PebbleError("Checks need a title and a recommendation.")
            when = rule.get("when")
            condition_keys = {"text_contains", "text_missing", "before_contains", "status", "unchanged"}
            if (not isinstance(when, dict) or set(when) - (condition_keys | {"action"})
                    or not set(when) & (condition_keys - {"before_contains"})):
                raise PebbleError("A check needs at least one condition on the outcome.")
            for key in set(when) - {"unchanged"}:
                if not isinstance(when[key], str) or not when[key]:
                    raise PebbleError("Check conditions must specify nonempty strings.")
            if "action" in when and when["action"] not in actions:
                raise PebbleError(f"Check {rule['id']} refers to an unknown action.")
            if "status" in when and when["status"] not in STATES:
                raise PebbleError(f"Check {rule['id']} refers to an unknown observation status.")
            if "unchanged" in when and type(when["unchanged"]) is not bool:
                raise PebbleError("A check's unchanged condition must be a boolean.")
        return cls(data, path.resolve().parent, actions)

    @property
    def target(self) -> str:
        return text(self.data.get("title", "Target project"), 160)

    def local_directory(self) -> Path:
        base = self.directory.parent if self.directory.name == ".pebble" else self.directory
        return (base / self.data.get("cwd", ".")).resolve()
