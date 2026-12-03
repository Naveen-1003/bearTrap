"""Decoy container entrypoint: serves the static decoy seed files and runs the Ghost Admin daemon.

Phase 1: static placeholder content only. The container has no outbound network (internal-only
Docker network) and never executes attacker input.
"""
from __future__ import annotations

import os
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

import ghost_admin

SEED_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "seed")
PORT = 8000


class Handler(SimpleHTTPRequestHandler):
    server_version = "nginx"  # do not advertise Python's http.server
    sys_version = ""

    def do_GET(self) -> None:
        if self.path == "/healthz":
            body = b"ok\n"
            self.send_response(200)
            self.send_header("Content-Type", "text/plain")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        super().do_GET()

    def list_directory(self, path):  # never expose directory listings
        self.send_error(404)
        return None

    def log_message(self, fmt, *args) -> None:
        print(f"decoy-http {self.address_string()} {fmt % args}", flush=True)


def main() -> None:
    threading.Thread(target=ghost_admin.run, name="ghost-admin", daemon=True).start()
    handler = partial(Handler, directory=SEED_DIR)
    ThreadingHTTPServer(("0.0.0.0", PORT), handler).serve_forever()


if __name__ == "__main__":
    main()
