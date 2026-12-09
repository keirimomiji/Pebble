---
name: pebble
description: Test software workflows through seeded, imperfect user behaviour. Use for behavioural QA, browser and CLI testing, or gameplay testing through available host tools.
---

# Pebble

Use Pebble to exercise a real workflow with different goals, levels of experience, and reactions to the software. In the commands below, invoke `pebble` through the installed launcher or run `python "<Pebble skill directory>/scripts/pebble.py"` with Python 3.10+. Run from the target project and resolve the script relative to the loaded `SKILL.md`. Plugin and skill installs include the runner.

1. Read the project's README, existing tests and relevant instructions. Identify the intended user task, an isolated test target and the steps a user can actually discover. Run `pebble doctor` for local environment hints.
2. Design a small action set for the target. Give each action a stable ID and only describe affordances visible or learnable by a player. Express concrete failure conditions as checks. Use [the adapter reference](references/adapters.md) or `pebble guide adapters`.
3. Choose an adapter. For local browser and command runs use `pebble test --config CONFIG --out REPORT`. When the host can operate the target through MCP or native tools, follow [the host guide](references/mcp.md) or run `pebble guide mcp`. Discover tools through the host, and use the actual observation after every action.
4. Read the report with `pebble report REPORT --verbose`. Cite the run seed, step, observed response and reproduction sequence for each observed problem. Identify host-recorded evidence as such. Keep interpretations, hypotheses and tool failures distinct from observations.
5. When authorised to retest, use the same configuration, seed, action budget and initial state on the revision. Check that the relevant sequence ran before treating a finding's absence as an improvement. Use `pebble compare BEFORE AFTER`.

Keep inputs, accounts and saved data in the agreed test scope. If the host cannot observe or execute a step, record its limitation in the session and describe the missing capability.
