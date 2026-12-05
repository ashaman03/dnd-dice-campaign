#!/usr/bin/env python3
"""Local server for the Rollslip demo.

Run `python3 server.py` and open the printed URL. No token is required unless
DND_TOKEN is set (or access_token is set in the config file).
"""
from __future__ import annotations

import json
import os
import secrets
import sys
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from campaign import Campaign, CampaignError, combine_oneliner

ROOT = Path(__file__).resolve().parent
STATIC = ROOT / "static"
PARTY_PATH = STATIC / "party.json"

CONFIG: dict = {}
CAMPAIGN: Campaign | None = None
TOKEN = ""


def load_config(path: str | Path | None = None) -> dict:
    path = Path(path or os.environ.get("DND_APP_CONFIG") or (ROOT / "config.json"))
    cfg = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    cfg.setdefault("host", "127.0.0.1")
    cfg.setdefault("port", 8787)
    cfg.setdefault("campaign_dir", "sample-campaign")
    cfg.setdefault("mode", "demo")
    if os.environ.get("DND_CAMPAIGN_DIR"):
        cfg["campaign_dir"] = os.environ["DND_CAMPAIGN_DIR"]
    if os.environ.get("DND_PORT"):
        cfg["port"] = int(os.environ["DND_PORT"])
    if os.environ.get("DND_HOST"):
        cfg["host"] = os.environ["DND_HOST"]
    if os.environ.get("DND_TOKEN") is not None:
        cfg["access_token"] = os.environ["DND_TOKEN"].strip()
    else:
        cfg["access_token"] = str(cfg.get("access_token") or "").strip()
    campaign_dir = Path(cfg["campaign_dir"])
    if not campaign_dir.is_absolute():
        cfg["campaign_dir"] = str((ROOT / campaign_dir).resolve())
    return cfg


def init(cfg: dict) -> None:
    global CONFIG, CAMPAIGN, TOKEN
    CONFIG = cfg
    TOKEN = str(cfg.get("access_token") or "")
    if TOKEN and len(TOKEN) < 12:
        raise SystemExit("DND_TOKEN must be at least 12 characters when it is set")
    CAMPAIGN = Campaign(cfg["campaign_dir"], PARTY_PATH)


def json_bytes(obj) -> bytes:
    return json.dumps(obj, ensure_ascii=False).encode("utf-8")


def whole_number(value, label: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise CampaignError(f"{label} must be a whole number")
    return value


class Handler(BaseHTTPRequestHandler):
    server_version = "Rollslip/1.0"

    def log_message(self, fmt, *args):
        sys.stderr.write("%s - %s\n" % (self.address_string(), fmt % args))

    def _secure(self) -> bool:
        proto = self.headers.get("X-Forwarded-Proto", "")
        return proto.lower() == "https"

    def token_ok(self) -> bool:
        if not TOKEN:
            return True
        parsed = urlparse(self.path)
        query = parse_qs(parsed.query)
        got = (query.get("t") or query.get("token") or [""])[0]
        auth = self.headers.get("Authorization") or ""
        if auth.lower().startswith("bearer "):
            got = got or auth[7:].strip()
        got = got or self.headers.get("X-Dnd-Token") or ""
        cookie = SimpleCookie()
        if self.headers.get("Cookie"):
            cookie.load(self.headers.get("Cookie"))
        if "dnd_token" in cookie:
            got = got or cookie["dnd_token"].value
        return secrets.compare_digest(str(got), TOKEN) if got else False

    def send_json(self, code: int, obj, set_cookie: bool = False):
        body = json_bytes(obj)
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        if set_cookie and TOKEN:
            cookie = f"dnd_token={TOKEN}; Path=/; HttpOnly; SameSite=Lax; Max-Age=2592000"
            if self._secure():
                cookie += "; Secure"
            self.send_header("Set-Cookie", cookie)
        self.end_headers()
        self.wfile.write(body)

    def send_file(self, path: Path, content_type: str):
        data = path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        if path.suffix in {".html", ".js", ".css", ".webmanifest", ".json"}:
            self.send_header("Cache-Control", "no-cache")
        else:
            self.send_header("Cache-Control", "public, max-age=86400")
        self.end_headers()
        self.wfile.write(data)

    def deny(self):
        if urlparse(self.path).path.startswith("/api/"):
            self.send_json(401, {"error": "a valid access token is required"})
            return
        html = (
            "<!doctype html><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'>"
            "<title>Rollslip</title><style>body{font-family:system-ui;background:#0b0d12;color:#eee;"
            "display:flex;min-height:100vh;align-items:center;justify-content:center;margin:0}"
            "form{background:#161a22;padding:24px;border-radius:16px;width:min(92vw,360px)}"
            "input,button{width:100%;box-sizing:border-box;font-size:16px;padding:12px;border-radius:10px;border:0;margin-top:8px}"
            "button{background:#d4a017;font-weight:700}</style>"
            "<form method=get><label>Access token</label>"
            "<input name=t autofocus autocomplete=off><button>Open</button></form>"
        ).encode()
        self.send_response(401)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(html)))
        self.end_headers()
        self.wfile.write(html)

    def body_json(self) -> dict:
        length = int(self.headers.get("Content-Length") or 0)
        if length > 1_000_000:
            raise CampaignError("request too large", 413)
        raw = self.rfile.read(length) if length else b""
        if not raw:
            return {}
        try:
            data = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise CampaignError("invalid JSON") from exc
        if not isinstance(data, dict):
            raise CampaignError("JSON body must be an object")
        return data

    def do_GET(self):
        try:
            self._get()
        except CampaignError as exc:
            self.send_json(exc.status, {"error": str(exc)})
        except Exception as exc:
            self.send_json(500, {"error": "server error", "detail": str(exc)})

    def do_POST(self):
        try:
            self._post()
        except CampaignError as exc:
            self.send_json(exc.status, {"error": str(exc)})
        except Exception as exc:
            self.send_json(500, {"error": "server error", "detail": str(exc)})

    def _get(self):
        parsed = urlparse(self.path)
        path = parsed.path
        if path == "/healthz":
            self.send_json(200, {"ok": True, "mode": CONFIG.get("mode"), "auth": bool(TOKEN)})
            return
        if not self.token_ok():
            self.deny()
            return
        if path in ("/", "/index.html"):
            self.send_file(STATIC / "index.html", "text/html; charset=utf-8")
            return
        static_map = {
            "/app.js": ("app.js", "text/javascript; charset=utf-8"),
            "/engine.js": ("engine.js", "text/javascript; charset=utf-8"),
            "/styles.css": ("styles.css", "text/css; charset=utf-8"),
            "/party.json": ("party.json", "application/json; charset=utf-8"),
            "/manifest.webmanifest": ("manifest.webmanifest", "application/manifest+json"),
            "/sw.js": ("sw.js", "text/javascript; charset=utf-8"),
            "/icon-192.png": ("icon-192.png", "image/png"),
            "/icon-512.png": ("icon-512.png", "image/png"),
            "/apple-touch-icon.png": ("icon-192.png", "image/png"),
            "/favicon.ico": ("icon-192.png", "image/png"),
        }
        if path in static_map:
            name, typ = static_map[path]
            self.send_file(STATIC / name, typ)
            return
        if path == "/api/state":
            self.send_json(200, CAMPAIGN.snapshot(), set_cookie=True)
            return
        if path == "/api/rolls":
            query = parse_qs(parsed.query)
            count = int((query.get("n") or ["15"])[0])
            self.send_json(200, {"rolls": CAMPAIGN.recent_rolls(count), "verify": CAMPAIGN.verify_log()})
            return
        if path == "/api/check-preview":
            query = parse_qs(parsed.query)
            who = (query.get("who") or [""])[0]
            key = (query.get("key") or [""])[0]
            kind = (query.get("kind") or ["skill"])[0]
            self.send_json(200, CAMPAIGN.check_preview(who, kind, key))
            return
        self.send_json(404, {"error": "not found"})

    def _post(self):
        path = urlparse(self.path).path
        if not self.token_ok():
            self.deny()
            return
        data = self.body_json()
        if path == "/api/roll/attack":
            ac = data.get("ac")
            if ac is None or ac == "":
                ac_value = None
            else:
                ac_value = whole_number(ac, "AC")
            self.send_json(200, CAMPAIGN.roll_attack(
                data.get("who") or "",
                data.get("action_id") or data.get("weapon_id") or "",
                ac=ac_value,
                adv=bool(data.get("adv")),
                dis=bool(data.get("dis")),
            ))
            return
        if path == "/api/roll/damage":
            self.send_json(200, CAMPAIGN.roll_damage(
                data.get("who") or "",
                data.get("action_id") or data.get("weapon_id") or "",
                crit=bool(data.get("crit")),
                versatile=bool(data.get("versatile")),
                sneak=bool(data.get("sneak")),
            ))
            return
        if path == "/api/roll/check":
            self.send_json(200, CAMPAIGN.roll_check(
                data.get("who") or "",
                data.get("kind") or "skill",
                data.get("key") or "",
                adv=bool(data.get("adv")),
                dis=bool(data.get("dis")),
            ))
            return
        if path == "/api/hp":
            set_to = data["set_to"] if "set_to" in data and data["set_to"] is not None else None
            delta = data["delta"] if "delta" in data and data["delta"] is not None else None
            if set_to is not None:
                set_to = whole_number(set_to, "set_to")
            if delta is not None:
                delta = whole_number(delta, "delta")
            self.send_json(200, CAMPAIGN.apply_hp(
                data.get("who") or "",
                delta=delta,
                set_to=set_to,
                crit=bool(data.get("crit")),
                confirm=bool(data.get("confirm")),
            ))
            return
        if path == "/api/gold":
            self.send_json(200, CAMPAIGN.apply_gold(whole_number(data.get("amount"), "amount"), data.get("reason") or ""))
            return
        if path == "/api/oneliner":
            self.send_json(200, {"oneliner": combine_oneliner(data.get("attack") or "", data.get("damage") or "")})
            return
        if path == "/api/reset":
            self.send_json(200, CAMPAIGN.reset())
            return
        self.send_json(404, {"error": "not found"})


def main():
    cfg_path = sys.argv[1] if len(sys.argv) > 1 and not sys.argv[1].startswith("-") else None
    init(load_config(cfg_path))
    host = CONFIG.get("host") or "127.0.0.1"
    port = int(CONFIG.get("port") or 8787)
    class Server(ThreadingHTTPServer):
        allow_reuse_address = True

    httpd = Server((host, port), Handler)
    token_note = "access token required" if TOKEN else "no access token"
    print(f"Rollslip demo at http://{host}:{port}  ({token_note})", flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()


if __name__ == "__main__":
    main()
