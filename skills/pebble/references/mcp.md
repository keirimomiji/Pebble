# Existing MCP connections

The host agent owns the MCP connection, credentials and permissions. Pebble provides the seeded decision and stores an observation trace. The same protocol works with native tools or manual inputs.

## Discover and select tools

1. Use the current host's tool discovery or MCP tool search. For Roblox look for Studio selection, viewport capture, playtesting and keyboard or mouse input. For browser testing look for opening the target, reading a snapshot, and clicking or typing. A connection with only asset or script search can inspect a project but cannot execute gameplay.
2. Check callable tool descriptions and determine which configured actions each can perform. Discover the current project or tab before choosing it. Use the intended test session and follow the host and server's approvals.
3. Optionally save an inventory JSON and run `pebble doctor --config CONFIG --capabilities TOOLS.json`. The inventory maps action IDs to actual tool names. Pebble returns available MCP candidates before native candidates. The host selects the appropriate tool and validates its parameters.

An inventory entry looks like this. Use the actual name exposed in your host.

~~~json
[{"kind":"mcp","tool":"studio.user_keyboard_input","actions":["open-menu"]},
 {"kind":"native","tool":"keyboard","actions":["open-menu"]}]
~~~

## Execute and record

Start with a real snapshot. Populate state, text, and the currently visible or already learned action IDs from the configuration. Include a short evidence note that identifies the tool output or retained artefact.

~~~json
{
  "state": "Tutorial",
  "text": "Use the arrow keys to move. Press Esc for the menu.",
  "actions": ["open-menu", "move-forward"],
  "source": {"kind":"mcp","tool":"studio.screen_capture","evidence":"Initial playtest viewport capture"}
}
~~~

Run one decision and store the report locally.

~~~text
pebble simulate --config CONFIG --session SESSION.json --observation OBSERVATION.json --capabilities TOOLS.json
~~~

On each iteration, read `pending.action`, execute exactly that action with a listed or otherwise verified tool, capture the resulting observation, and send it with its `"action"` ID to the same session command. The `source` identifies the actual interaction tool. Use `source.evidence` to identify the resulting observation and any separate inspection tool. Keep the configuration unchanged during the run. Omit `--capabilities` when the host can validate tools at each step but cannot export an inventory. Use `--observation -` to read JSON from stdin where convenient.

If a tool is missing, use an authorised equivalent native tool, such as host browser interaction or a local test runner. If execution is unavailable, denied or unsupported, acknowledge the pending action with `{"action":"open-menu","outcome":"unsupported","reason":"The connection exposes snapshots only"}` (choose the actual outcome). The session records a diagnostic, without an executed step or an observed software finding. An unavailable initial snapshot uses the same envelope without an action ID. A denied operation remains subject to the original permission boundary.

## Roblox Studio walkthrough

Use a disposable Studio place or test copy. If your connection exposes them, call `list_roblox_studios`, select the identified place, and start a local playtest with `start_stop_play` under the host's permission rules. Use `screen_capture` for visible cues. Bind player actions in your recipe to available tools such as `user_keyboard_input` and `user_mouse_input`. Tool names can differ across servers, so inspect their schemas in the host.

For a tutorial, set up actions to read the prompt, continue, skip, open the menu or attempt a movement described by the prompt. Record the viewport after each chosen action. In a progression loop, use separate goals for a newcomer learning rewards, a casual player checking progress, and a competitive player trying a challenge. Log elapsed time, repeated attempts and displayed rewards if observable. Runtime logs can support diagnosis after a finding. The decision engine should see what the player could see, rather than internal scripts or hidden values.

End the playtest you started when the session finishes. Script inspection is a fallback for inferences only. An agent without Studio input can still use the bridge with manual observations from an authorised tester.
