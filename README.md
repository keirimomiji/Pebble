<p align="center">
  <img src="./banner.png" alt="Illustrated character framing a heart with her hands">
</p>

# Pebble

*Small interactions. Meaningful discoveries.*

Pebble is an open-source Agent Skill for behavioural testing of software, games and applications. It generates seeded test sessions that take different routes through a workflow, records real interactions and links each observed finding to the step that produced it. Version 0.1.1 is an early alpha.

## Install Pebble in your agent

### Codex

~~~sh
codex plugin marketplace add keirimomiji/Pebble
codex plugin add pebble@pebble-skills
~~~

Open a new agent session and select Pebble's skill. [Codex plugin commands](https://learn.chatgpt.com/docs/developer-commands?surface=cli#codex-plugin)

### Claude Code

~~~sh
claude plugin install pebble --marketplace keirimomiji/Pebble
~~~

Inside Claude Code, you can use `/plugin install pebble --marketplace keirimomiji/Pebble`. Once installed, invoke `/pebble:pebble`. [Claude Code plugin commands](https://code.claude.com/docs/en/plugins/cli-reference)

### Other Agent Skills hosts

- **Skill upload.** Download [the skill ZIP](https://github.com/keirimomiji/Pebble/releases/download/v0.1.1/pebble-skill-v0.1.1.zip) and upload it as a custom skill if your host offers skill upload, as in Claude's Customize → Skills menu. [Claude skill upload](https://support.claude.com/en/articles/12512180-use-skills-in-claude)
- **Skill directory.** Extract the ZIP and place its `pebble` folder in your agent's skills directory. Keep `SKILL.md`, `scripts/`, and `references/` together. [Agent Skills specification](https://agentskills.io/specification)
- **Plugin upload.** Use [the plugin ZIP](https://github.com/keirimomiji/Pebble/releases/download/v0.1.1/pebble-plugin-v0.1.1.zip) if your host accepts Agent Plugins packages. It contains the plugin manifest and the same Pebble skill. [Agent Plugins packaging](https://developers.openai.com/plugins/build/plugins)

Native installation bundles the Python runner. Execution requires Python 3.10+ in the host's environment, plus a way to interact with the target. Access to local apps and MCP tools depends on the host. Once installed, try asking **Use Pebble to test this project's onboarding and report what you actually observe.**

## Run the standalone CLI demo

Install Python 3.10 or newer. Clone the repository or extract the managed `pebble-v0.1.1.zip` from the [GitHub release](https://github.com/keirimomiji/Pebble/releases/latest), then run the installer from that directory. `--agent auto` detects supported installations. Choose `--agent none` if you already installed the plugin and only want the CLI.

**macOS and Linux**

~~~sh
python3 install.py --scope project --agent auto
export PATH="$PWD/.pebble/install/bin:$PATH"
pebble test --config examples/workshop.json --seed 42 --runs 4 --out .pebble/workshop.json
pebble report .pebble/workshop.json --verbose
~~~

**Windows PowerShell**

~~~powershell
python install.py --scope project --agent auto
$env:Path = "$(Join-Path $PWD '.pebble\install\bin');$env:Path"
pebble test --config examples/workshop.json --seed 42 --runs 4 --out .pebble/workshop.json
pebble report .pebble/workshop.json --verbose
~~~

Use `--project PATH` to install the skill in a different project. For a global install use `--scope global`, then add `$HOME/.pebble/install/bin` to your shell's PATH. On PowerShell use `$env:Path = "$(Join-Path $HOME '.pebble\install\bin');$env:Path"`. The installer leaves shell profiles and agent settings alone.

| Host | Install option | Project discovery | Global discovery |
| --- | --- | --- | --- |
| Codex | `--agent codex` | `.agents/skills/pebble` | `~/.agents/skills/pebble` |
| Claude Code | `--agent claude` | `.claude/skills/pebble` | `~/.claude/skills/pebble` |
| Other Agent Skills hosts | `--agent generic --skills-dir PATH` | Host's skills directory | Host's skills directory |

For the skill installed outside a native plugin, invoke `$pebble` in Codex or `/pebble` in Claude Code. Use your host's plugin controls to update or remove a native plugin. The CLI updater applies to managed installs made with `install.py`. [Codex skill discovery](https://learn.chatgpt.com/docs/build-skills#where-codex-loads-local-skills) · [Claude Code skill locations](https://code.claude.com/docs/en/skills)

To verify the managed CLI download, place `SHA256SUMS` beside it and run `sha256sum -c SHA256SUMS` on Linux or `shasum -a 256 -c SHA256SUMS` on macOS. For the two import ZIPs, use `SHA256SUMS-imports` with both ZIPs in the same directory. PowerShell can verify the managed CLI ZIP with the following commands.

~~~powershell
$actual = (Get-FileHash .\pebble-v0.1.1.zip -Algorithm SHA256).Hash.ToLowerInvariant()
$expected = (Get-Content .\SHA256SUMS -Raw).Trim().Split(' ')[0]
if ($actual -ne $expected) { throw 'Pebble release checksum mismatch' }
~~~

## What Pebble tests

Automated tests check known requirements and expected paths. A person may skip instructions, click again when feedback is slow, or try a control out of order. Pebble samples traits such as curiosity, experience and impatience, then chooses among the actions that are currently visible. Limited memory, changing frustration and habits affect later choices. The seed, profile and action trace make those choices inspectable.

- **CLI applications** use configured commands and record real output and exit status.
- **Web applications** use Playwright or an existing browser integration. To try the Playwright adapter, install it with the Python interpreter you use for Pebble, then run the example server in a separate terminal.

  ~~~sh
  python -m pip install -r requirements-browser.txt
  python -m playwright install chromium
  python examples/demo.py workshop --serve
  ~~~

  With that server running, use `pebble test --config examples/browser.json --out .pebble/browser.json`.

- **Roblox, other games, and desktop apps** use the host bridge. Available tools and permissions determine which actions can run.

For your own project, use `pebble init --adapter cli`, `pebble init --url http://localhost:3000`, or `pebble init --adapter host`, then configure visible actions and outcome checks. A matched check is an observed result. Pattern-based interpretations are inferred, and untested predictions are hypothetical. The optional `goal_checks` map verifies each scenario goal independently of an app's terminal state. [Adapter reference](skills/pebble/references/adapters.md)

## MCP integration

Pebble uses the MCP tools already callable in the host. Start with the host's discovery tools or MCP list, identify tools that can both act and observe, and optionally map them to action IDs with `pebble doctor --config CONFIG --capabilities TOOLS.json`. Use the same host connection for each action and submit the observed result to `pebble simulate --session`. The agent handles tool input and approval, and Pebble stores the decision, outcome and tool evidence. A permitted equivalently capable native tool can be used when an MCP tool is unavailable.

For a Roblox tutorial, open a disposable place or a test copy and ask your agent to use Pebble with its existing Studio MCP connection. Use [the sample tutorial recipe](examples/roblox-tutorial.json). The agent can select the place with `list_roblox_studios`, start an authorised local playtest with `start_stop_play`, read the viewport with `screen_capture`, and bind actions such as **Skip** or **Move forward** to available mouse or keyboard tools. After each action the agent records the next viewport and its visible cues. If the connection exposes inspection without input, the running session reports that limitation. [MCP walkthrough and observation format](skills/pebble/references/mcp.md)

## Command reference

| Command | What it does |
| --- | --- |
| `pebble init [--project PATH] [--adapter NAME] [--url URL]` | Detect project hints and create a configuration without overwriting an existing one. |
| `pebble test --config FILE [--runs N] [--seed N] [--steps N] [--out FILE]` | Run a batch of test sessions. Add `--fail-on-observed` for an exit code of 2 when an observed check fires. |
| `pebble simulate --config FILE [--seed N] [--steps N]` | Run a single session by default. Use `--strategy random` for a uniform baseline or `--plan FILE` for a JSON array of action IDs to replay. |
| `pebble simulate --config FILE --session FILE --observation FILE [--capabilities FILE]` | Open or advance a host-driven session. `--observation -` reads stdin. |
| `pebble report FILE [--verbose \| --json]` | Read findings, diagnostics, success criteria and action evidence. |
| `pebble compare BEFORE AFTER` | Compare observed findings and covered state–action pairs. |
| `pebble doctor [--project PATH] [--config FILE] [--capabilities FILE]` | Diagnose runtime, agent registration discovery and tool coverage. |
| `pebble version` | Print the executing version. |
| `pebble update [--check \| --rollback \| --auto on \| --auto off]` | Manage verified stable updates for the current installation. |
| `pebble uninstall` | Remove the managed runtime and agent registrations. Project configuration and reports stay on disk. |
| `pebble guide [skill \| adapters \| mcp]` | Read the active skill and its references. |

To retest a fix, run with the same seed, action budget and initial state. Compare the two reports, then check that the affected action sequence was exercised in both.

## Updates and removal

~~~text
pebble update --check
pebble update
pebble update --rollback
pebble update --auto on
pebble update --auto off
pebble uninstall
~~~

The updater verifies both release assets against the official GitHub SHA-256 digests and cross-checks the ZIP against `SHA256SUMS`. It stages and checks the new runtime before switching versions. The previous version remains available for rollback. Auto-updates are off by default. Opted-in installations check at most daily during normal command use. The new version starts on the next invocation, and host sessions skip automatic checks while they are in progress.

## Architecture

The [skill](skills/pebble/SKILL.md) drives project inspection and adapter selection. A seeded policy consumes visible observations and sends one action at a time to the adapter. The adapters return actual results, and the reporter evaluates checks and records evidence. The runtime uses Python's standard library. Playwright is optional for the local browser adapter. The host agent supplies project reasoning and MCP tool access, so the skill needs no separate model API key.

## Benchmark

In 40 runs per example, Pebble and uniform random testing each triggered all four known fixture faults across Workshop and Arcade. The scripted happy paths found none. With four sessions per example, the independent unstructured host triggered four faults, uniform random triggered three, and Pebble triggered two. All trace replays matched. These fixture results show the trade-off at small budgets and do not establish a benefit over random testing or fidelity to real players. [Metrics, inputs, and reproduction commands](BENCHMARK.md)

## Limitations and roadmap

- This alpha needs configured action IDs and checks. It can describe inferred friction when visible feedback repeats. It does not infer a software defect solely from an adapter timeout.
- Seeded decisions replay when observations match. Rendering, network timing, RNG inside the application and changed game state can alter a live run.
- The portable bridge supports Roblox Studio through host tools. Full Studio gameplay coverage has yet to be validated end to end.
- The next milestones are tested Studio play profiles, richer action binding, and benchmarks against consented human playtest traces.

## Licence

Pebble is licensed under the [MIT Licence](./LICENSE).
