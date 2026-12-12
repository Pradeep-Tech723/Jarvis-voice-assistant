"""Local server for the holographic dashboard. Only reachable from this laptop."""
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import jarvis_market

URL = "http://127.0.0.1:8765"
state = {"state": "starting", "note": "Ready", "mode": "hybrid", "model": "Groq + local",
         "last_you": "", "last_tool": "", "tools": 0, "mail_age": None,
         "chat": [], "cards": [], "stocks": [], "sys": {}}


def log(kind, text):
    n = state["chat"][-1]["i"] + 1 if state["chat"] else 1
    state["chat"] = state["chat"][-40:] + [{"i": n, "k": kind, "x": text, "t": time.strftime("%H:%M")}]


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        # Reject other host names so web pages can't read your chat log.
        if self.headers.get("Host", "").split(":")[0] not in ("127.0.0.1", "localhost"):
            return self.send_error(403)
        if self.path.startswith("/api/state"):
            body, kind = json.dumps(state).encode(), "application/json"
        elif self.path == "/":
            body = (Path(__file__).parent / "jarvis_workplace.html").read_bytes()
            kind = "text/html; charset=utf-8"
        else:
            return self.send_error(404)
        self.send_response(200)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


def _refresh():
    last_market = 0
    while True:
        try:
            import psutil
            b = psutil.sensors_battery()
            disk = psutil.disk_usage(str(Path.home()))
            state["sys"] = {"cpu": psutil.cpu_percent(), "ram": psutil.virtual_memory().percent,
                            "disk": disk.percent, "free": disk.free // 2**30,
                            "up": time.time() - psutil.boot_time()}
            if b:
                state["sys"].update(bat=round(b.percent), plug=b.power_plugged)
            if time.time() - last_market > 120:
                last_market = time.time()
                state["stocks"] = [
                    {"sym": d["symbol"], "name": d["name"], "price": d["price"],
                     "pct": d["pct_change"], "above": d["signal"].startswith(("BUY", "STRONG BUY")),
                     "mom": d["pct_change"], "spark": []}
                    for d in jarvis_market.get_market_watchlist()]
        except Exception as e:
            print(f"[HUD] {e}")
        time.sleep(3)


def start():
    try:
        server = ThreadingHTTPServer(("127.0.0.1", 8765), Handler)
    except OSError as e:
        print(f"[HUD not started] {e}")
        return
    threading.Thread(target=server.serve_forever, daemon=True).start()
    threading.Thread(target=_refresh, daemon=True).start()
    print(f"Dashboard: {URL}")
