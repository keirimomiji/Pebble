"""Small deliberately flawed applications with an independent transition oracle."""


LABELS = {
    "instructions": "Read instructions", "skip": "Skip instructions", "begin": "Start guided work",
    "back": "Back", "materials": "Browse materials", "measure": "Measure",
    "cut": "Cut piece", "retry": "Send cut request again", "finish": "Finish order",
    "help": "Read tutorial", "skip-tutorial": "Skip tutorial", "enter": "Enter arena",
    "practice": "Practice", "drill": "Repeat drill", "challenge": "Attempt challenge",
    "progress": "Check progression", "collect": "Collect reward",
}

MENUS = {
    "workshop": {
        "intro": ("instructions", "skip", "begin", "materials"),
        "instructions": ("back", "begin", "skip"),
        "materials": ("back", "begin"),
        "bench": ("measure", "cut", "back"),
        "queue": ("retry", "finish", "back"),
        "finished": (),
    },
    "arcade": {
        "intro": ("help", "skip-tutorial", "enter"),
        "tutorial": ("back", "enter"),
        "lobby": ("practice", "challenge", "progress", "back"),
        "practice": ("drill", "progress", "back"),
        "progress": ("back", "challenge", "collect"),
        "finished": (),
    },
}


def initial(target):
    message = "Workshop. Prepare your first order." if target == "workshop" else "Arcade. Learn your first challenge."
    return {"screen": "intro", "message": message}


def observation(target, state):
    screen = state["screen"]
    return {
        "state": screen, "text": state["message"],
        "actions": list(MENUS[target][screen]),
        "status": "goal" if screen == "finished" else "ready",
    }


def transition(target, previous, action, flawed=True):
    state = dict(previous)
    if action not in MENUS[target][state["screen"]]:
        raise ValueError("That action is unavailable on this screen.")
    if target == "workshop":
        fault = workshop(state, action, flawed)
    else:
        fault = arcade(state, action, flawed)
    return state, fault


def show(state, screen, message):
    state.update(screen=screen, message=message)


def workshop(state, action, flawed):
    if action == "back":
        show(state, "intro", "Workshop. Prepare your first order.")
    elif action == "instructions":
        show(state, "instructions", "Measure the piece before cutting. Review the queue before finishing.")
    elif action == "materials":
        show(state, "materials", "Pine is ready to work. Oak is available for future orders.")
    elif action in ("begin", "skip"):
        state.update(locked=action == "skip" and flawed, measured=False, queued=0)
        if state["locked"]:
            show(state, "bench", "Instructions skipped. Bench controls are locked.")
            return "skip-locks-bench"
        show(state, "bench", "Bench is ready. Measure or cut the piece.")
    elif action == "measure":
        if not state["locked"]:
            state["measured"] = True
            show(state, "bench", "Measurement recorded. You can cut the piece.")
    elif action == "cut" and not state["locked"]:
        if state["measured"]:
            state["queued"] = 1
            show(state, "queue", "Queue: 1 request. You can finish the order.")
        else:
            show(state, "bench", "Measure first, then cut the piece.")
    elif action == "retry":
        if flawed:
            state["queued"] += 1
            show(state, "queue", f"Queue: {state['queued']} requests.")
            return "duplicate-cut-request"
        show(state, "queue", "Queue: 1 request. Your request was already recorded.")
    elif action == "finish":
        show(state, "finished", "Order complete.")
    return None


def arcade(state, action, flawed):
    if action == "back":
        show(state, "lobby" if state.get("entered") else "intro",
             "Arena lobby." if state.get("entered") else "Arcade. Learn your first challenge.")
    elif action == "help":
        show(state, "tutorial", "Pick a challenge or practise to learn the controls.")
    elif action in ("enter", "skip-tutorial"):
        state["entered"] = True
        state["locked"] = action == "skip-tutorial" and flawed
        state["points"] = 0
        if state["locked"]:
            show(state, "lobby", "Tutorial closed. Movement is still disabled.")
            return "skip-disables-movement"
        show(state, "lobby", "Arena lobby. Practice is optional.")
    elif action == "practice":
        show(state, "practice", "Practise the same short drill to learn the controls.")
    elif action == "drill":
        if state["locked"]:
            show(state, "practice", "Movement is still disabled.")
        else:
            state["points"] += 80 if flawed else 5
            if flawed:
                show(state, "practice", "Practice reward: 80 points. Challenge reward: 30 points.")
                return "practice-outpays-challenge"
            show(state, "practice", "Practice reward: 5 points. Challenge reward: 30 points.")
    elif action == "challenge":
        if state["locked"]:
            show(state, "lobby", "Movement is still disabled.")
        else:
            show(state, "finished", "Challenge complete. Earned 30 points.")
    elif action == "progress":
        show(state, "progress", f"Progress: {state['points']} points. Reward needs 100.")
    elif action == "collect":
        if state["points"] >= 100:
            show(state, "finished", "Progress reward collected.")
        else:
            show(state, "progress", f"Progress: {state['points']} points. Reward needs 100.")
    return None
