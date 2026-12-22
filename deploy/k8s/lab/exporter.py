"""Internal metrics only. A pod-local file selects a bounded test, never HTTP input."""

import socket
import tempfile
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from fault_lab import capture

marker = Path("/tmp/probe")
active = ""
sample = ""


def measure():
    global active, sample
    requested = marker.read_text().strip() if marker.exists() else ""
    if requested != active:
        sample = ""
        if requested:
            with tempfile.TemporaryDirectory() as folder:
                (row,) = capture(Path(folder), requested)
            sample = f"opspilot_lab_{row['metric']} {int(row['samples'][0])}\n"
            if requested == "healthy":
                sample += "opspilot_lab_decoy 1\n"
            print(row["observation"], flush=True)
        active = requested
    try:
        with socket.create_connection(("target-redis", 6379), timeout=0.4) as client:
            client.sendall(b"PING\r\n")
            up = int(client.recv(32).startswith(b"+PONG"))
    except OSError:
        up = 0
    return f"redis_up {up}\n" + sample


class Metrics(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path != "/metrics":
            self.send_error(404)
            return
        body = measure().encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/plain; version=0.0.4")
        self.end_headers()
        self.wfile.write(body)


HTTPServer(("0.0.0.0", 8080), Metrics).serve_forever()
