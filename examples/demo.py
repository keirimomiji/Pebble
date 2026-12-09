#!/usr/bin/env python3
"""Run a local CLI or browser example with ordinary visible actions."""

import argparse
import html
import json
import os
import secrets
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs

from fixtures import LABELS, initial, observation, transition


def serve(target, port, healthy):
    sessions = {}

    class Page(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path != "/":
                self.send_error(404)
                return
            self.render()

        def do_POST(self):
            if self.path != "/":
                self.send_error(404)
                return
            self.render(post=True)

        def render(self, post=False):
            cookie = SimpleCookie(self.headers.get("Cookie", ""))
            session = cookie["pebble-demo"].value if "pebble-demo" in cookie else ""
            if session not in sessions:
                session = secrets.token_hex(12)
                sessions[session] = initial(target)
            if post:
                size = min(200, int(self.headers.get("Content-Length", 0)))
                action = parse_qs(self.rfile.read(size).decode("ascii")).get("action", [""])[0]
                try:
                    sessions[session], _ = transition(target, sessions[session], action, not healthy)
                except ValueError:
                    self.send_error(400, "Action unavailable")
                    return
            visible = observation(target, sessions[session])
            buttons = "".join(f'<button name="action" id="action-{key}" value="{key}">{LABELS[key]}</button>'
                              for key in visible["actions"])
            heading = html.escape(visible["state"].title())
            message = html.escape(visible["text"])
            status = visible["status"]
            body = (f'<!doctype html><html lang="en"><meta charset="utf-8"><title>{heading} | Pebble example</title>'
                    f'<main><h1>{heading}</h1><p id="{status}" role="status">{message}</p>'
                    f'<form method="post">{buttons}</form></main></html>').encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Set-Cookie", f"pebble-demo={session}; Path=/; HttpOnly; SameSite=Strict")
            self.end_headers()
            self.wfile.write(body)

    with ThreadingHTTPServer(("127.0.0.1", port), Page) as server:
        print(f"Example ready at http://127.0.0.1:{server.server_port}/", flush=True)
        server.serve_forever()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("target", choices=("workshop", "arcade"))
    parser.add_argument("action", nargs="?")
    parser.add_argument("--serve", action="store_true")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--healthy", action="store_true")
    parser.add_argument("--state-dir", type=Path)
    args = parser.parse_args()
    if args.serve:
        serve(args.target, args.port, args.healthy)
        return
    directory = args.state_dir or Path(os.environ.get("PEBBLE_SESSION_DIR", ".pebble/demo"))
    directory.mkdir(parents=True, exist_ok=True)
    file = directory / f"{args.target}.json"
    state = json.loads(file.read_text(encoding="utf-8")) if file.is_file() else initial(args.target)
    if args.action and args.action != "reset":
        state, _ = transition(args.target, state, args.action, not args.healthy)
    elif args.action == "reset":
        state = initial(args.target)
    file.write_text(json.dumps(state), encoding="utf-8")
    print(json.dumps(observation(args.target, state)))


if __name__ == "__main__":
    main()
