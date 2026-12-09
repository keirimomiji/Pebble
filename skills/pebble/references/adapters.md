# Adapter configuration

Run `pebble init --adapter host`, or view runnable configs in the repository's `examples` directory. Pass any config with `--config`. Relative CLI working directories are resolved from the config's parent, or its project root when the parent is `.pebble`.

| Field | Meaning |
| --- | --- |
| `schema` | Set to `1`. |
| `title` | Report label for the target. |
| `adapter` | `browser`, `cli`, `roblox` or `host`. |
| `goals` | Nonempty list of scenario goals sampled by seed. |
| `goal_checks` | Optional goal-to-text map to verify whether each sampled goal was observed. |
| `seed`, `runs`, `steps`, `timeout` | Starting seed, run count, steps per run and per-operation timeout in seconds. |
| `traits` | Optional overrides from 0 to 1. Unspecified traits vary by seed. |
| `actions` | Dictionary of allowed actions keyed by a stable lowercase ID. |
| `checks` | Outcome predicates, short titles and practical recommendations. |
| `hypotheses` | Optional questions to record without evidence. |

Each action accepts a `label`, an `intent` (`goal`, `explore`, `learn`, `skip`, `retry`, `back`, `challenge`, `wait`, `habit`), optional `goals`, and `effort`, `risk` and `ambiguity` from 0 to 1. A goal that matches the sampled goal receives more weight. Retried or blocked transitions raise frustration. Repeated choices can form habits, while attention and forgetfulness limit explicit memory.

Trait fields are `curiosity`, `impatience`, `attention`, `risk_tolerance`, `forgetfulness`, `frustration`, `experience`, `competitiveness`, `misunderstanding`, `exploration`, `habit`, and `inconsistency`.

Define a check with `id`, `title`, `recommendation` and `when`. The `when` fields `action`, `before_contains`, `text_contains`, `text_missing`, `status` and `unchanged` are combined with AND. Include a condition on an outcome. Use goal states and specific text to avoid interpreting unrelated observations as a bug. String checks ignore case. Every matched check points to the recorded step that triggered it.

## Browser

Provide an HTTP(S) `url`. Use a `selector` and `op` for configured actions. Operations are `click`, `fill`, `press`, `back`, and `wait`. `fill` and `press` also use `value`. `wait` accepts `ms`. Pebble only offers selector-backed actions when the element is visible and enabled. Use `goal_selector` for a success indicator. Each run uses a fresh browser context. Optional `browser_channel` selects an installed Chromium-family channel such as `chrome`. For MCP-based browsing or applications that require a host-managed session, use the host bridge.

## CLI

Provide a `command` argument list and optional `probe` arguments. Set action-specific `args`, and optionally set `when_text` to make an action available only when a substring appears in current output. `{python}` in the command is replaced with the current interpreter. The adapter runs argument lists directly. In `protocol: "json"` mode each successful invocation emits `{"state":"…","text":"…","actions":["…"],"status":"ready"}`. `goal`, `blocked` and `abandoned` are also valid statuses. The optional `goal_text` is used by text mode. `PEBBLE_SESSION_DIR` points at a fresh temporary directory per run for fixture state.

## Games, desktop and other software

Use `host` or `roblox` and an existing MCP, native, or manual interaction surface. Read the [host guide](mcp.md). To add another native adapter, implement `start()` and `perform(action_id)` returning `Observation` values and register the adapter in `open_adapter` with its resource cleanup. The reporting and decision engine remain independent of the environment.

For games, compare runs for early abandonment, unclear mechanics, score/reward imbalance, repeated behaviour, and lack of feedback during progression. Those outcomes require evidence from the selected test environment.
