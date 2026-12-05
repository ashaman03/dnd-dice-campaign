#!/usr/bin/env python3
"""Phone-first dice screen. Small stdlib HTTP server + JSON API.

Rolls go through the same tested modules as the command line
(attack.py, save.py, check.py, roll.py, sheet.py in the folder above).

  python3 gui/server.py                 # http://127.0.0.1:8795
  python3 gui/server.py --port 8800
  DICE_GUI_KEY=secret python3 gui/server.py   # require ?t=secret (then a cookie)

Binds 127.0.0.1 only unless you pass --host. It does not publish a public address.

Slots p1..p4 are fixed ids. Each slot has a display name and a sheet id,
saved in slots.json next to this file (or the path in DICE_GUI_SLOTS).
"""
from __future__ import annotations

import argparse
import hmac
import json
import mimetypes
import os
import re
import sys
import threading
from collections import deque
from http import cookies
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

HERE = Path(__file__).resolve().parent
PARENT = HERE.parent
if str(PARENT) not in sys.path:
    sys.path.insert(0, str(PARENT))

import attack  # noqa: E402
import check as checkmod  # noqa: E402
import save as savemod  # noqa: E402
import sheet  # noqa: E402

DEFAULT_PORT = 8795
SLOT_IDS = ("p1", "p2", "p3", "p4")
# Default slot -> (display name, sheet id). Slot ids never change; names can.
DEFAULT_SLOTS = {
    "p1": ("Bram", "bram"),
    "p2": ("Nessa", "nessa"),
    "p3": ("Cassian", "cassian"),
    "p4": ("Ivo", "ivo"),
}
MAX_NAME = 24
HISTORY_MAX = 25
AURA_KEYS = ("party_save_bonus",)
# Name of the "party bonus" switch on the save helpers.
_BONUS_KW = "apply_party_bonus"


def _save_info(char: dict, ab: str, on: bool) -> dict:
    info = sheet.save_info(char, ab, **{_BONUS_KW: bool(on)})
    info["applied"] = info.get("party_bonus_applied", 0)
    return info

_lock = threading.Lock()
_history: deque = deque(maxlen=HISTORY_MAX)
_seq = [0]


def slots_path() -> Path:
    return Path(os.environ.get("DICE_GUI_SLOTS") or HERE / "slots.json")


# ---------------------------------------------------------------- slots

def _clean_name(name, fallback: str) -> str:
    s = re.sub(r"[\x00-\x1f\x7f<>]", "", str(name or "")).strip()
    s = re.sub(r"\s+", " ", s)[:MAX_NAME].strip()
    return s or fallback


def _sheet_ids() -> list[str]:
    return [p.stem.lower() for p in sheet.list_paths()]


def default_slots() -> dict:
    ids = _sheet_ids()
    out = {}
    for i, sid in enumerate(SLOT_IDS):
        name, want = DEFAULT_SLOTS[sid]
        use = want if want in ids else (ids[i % len(ids)] if ids else want)
        out[sid] = {"name": name, "sheet": use}
    return out


def load_slots() -> dict:
    slots = default_slots()
    path = slots_path()
    try:
        saved = json.loads(path.read_text())
    except (OSError, ValueError):
        saved = {}
    ids = set(_sheet_ids())
    if isinstance(saved, dict):
        for sid in SLOT_IDS:
            s = saved.get(sid)
            if not isinstance(s, dict):
                continue
            slots[sid]["name"] = _clean_name(s.get("name"), slots[sid]["name"])
            if str(s.get("sheet", "")).lower() in ids:
                slots[sid]["sheet"] = str(s["sheet"]).lower()
    return slots


def save_slots(slots: dict) -> None:
    path = slots_path()
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps({k: slots[k] for k in SLOT_IDS}, indent=2) + "\n")
    os.replace(tmp, path)


def update_slot(slot: str, name=None, sheet_id=None) -> dict:
    if slot not in SLOT_IDS:
        raise ApiError(f"Unknown slot '{slot}'. Slots are p1-p4.")
    with _lock:
        slots = load_slots()
        if name is not None:
            slots[slot]["name"] = _clean_name(name, slots[slot]["name"])
        if sheet_id is not None:
            sid = str(sheet_id).lower()
            if sid not in _sheet_ids():
                raise ApiError(f"No sheet '{sheet_id}'.")
            slots[slot]["sheet"] = sid
        save_slots(slots)
        return slots[slot]


class ApiError(Exception):
    def __init__(self, msg: str, status: int = 400):
        super().__init__(msg)
        self.status = status


# ---------------------------------------------------------------- sheets

def _sheet_by_id(sid: str) -> dict:
    for path in sheet.list_paths():
        if path.stem.lower() == sid:
            return sheet._read_toml(path)
    raise ApiError(f"No sheet '{sid}'.", 404)


def _is_todo(v) -> bool:
    return attack._is_todo(v)


def _aura(char: dict) -> int:
    for k in AURA_KEYS:
        if char.get(k):
            try:
                return int(char[k])
            except (TypeError, ValueError):
                return 0
    return 0


def _weapon_macro(i: int, w: dict) -> dict:
    kind = (w.get("kind") or "attack").lower()
    dmg = ""
    if _is_todo(w.get("damage_dice")):
        dmg = "damage TODO"
    else:
        dmg = str(w["damage_dice"])
        mod = w.get("damage_modifier")
        if not _is_todo(mod) and int(mod) != 0:
            dmg += f"{int(mod):+d}"
    extras = []
    for ex in w.get("extras") or []:
        if (ex.get("when") or "optional").lower() == "optional":
            extras.append(ex.get("id") or ex.get("name"))
    if kind == "save":
        sub = f"DC {w.get('save_dc', '?')} {(w.get('save_ability') or '').upper()} save"
        todo = False
    else:
        atk = w.get("attack_bonus")
        todo = _is_todo(atk)
        sub = "to hit TODO" if todo else f"{sheet.format_bonus(int(atk))} to hit"
    return {"index": i, "name": w.get("name") or "weapon", "kind": kind, "sub": sub,
            "damage": dmg, "disabled": todo, "extras": extras,
            "versatile": bool(w.get("versatile"))}


def macros_for(sid: str) -> dict:
    char = _sheet_by_id(sid)
    attacks = [_weapon_macro(i, w) for i, w in enumerate(sheet.weapons(char))]

    extras, seen = [], set()
    for w in sheet.weapons(char):
        for ex in w.get("extras") or []:
            if (ex.get("when") or "optional").lower() != "optional":
                continue
            eid = ex.get("id") or ex.get("name")
            if eid in seen:
                continue
            seen.add(eid)
            extras.append({"id": eid, "name": ex.get("name") or eid,
                           "dice": ex.get("dice") or "", "flat": ex.get("flat") or 0})

    saves = []
    for ab in sheet.ABILITIES:
        try:
            info = _save_info(char, ab, False)
            saves.append({"ability": ab, "bonus": info["base"],
                          "proficient": info["proficient"], "disabled": False})
        except sheet.SheetError:
            saves.append({"ability": ab, "bonus": None, "proficient": False, "disabled": True})

    checks = []
    for ab in sheet.ABILITIES:
        try:
            checks.append({"key": ab, "name": ab.upper(), "bonus": sheet.ability_mod(char, ab),
                           "proficient": False, "ability": ab, "group": "ability"})
        except sheet.SheetError:
            pass
    for key, data in (char.get("skills") or {}).items():
        try:
            info = sheet.skill_info(char, key)
        except sheet.SheetError:
            continue
        checks.append({"key": key, "name": info["name"].title(), "bonus": info["bonus"],
                       "proficient": info["proficient"], "ability": info["ability"],
                       "group": "skill"})

    return {
        "sheet": sid,
        "character": char.get("name") or sid,
        "class": char.get("class") or "",
        "ac": char.get("ac"),
        "hp": char.get("hp_max"),
        "aura": _aura(char),
        "attacks": attacks,
        "extras": extras,
        "has_versatile": any(a["versatile"] for a in attacks),
        "saves": saves,
        "checks": checks,
    }


def state() -> dict:
    slots = load_slots()
    sheets = []
    for path in sheet.list_paths():
        d = sheet._read_toml(path)
        sheets.append({"id": path.stem.lower(), "name": d.get("name") or path.stem,
                       "class": d.get("class") or ""})
    return {"slots": slots, "sheets": sheets, "slot_ids": list(SLOT_IDS)}


# ---------------------------------------------------------------- rolling

def _short_d20(detail: str) -> str:
    """'d20+7 [16] +7' -> 'd20 16 +7';  'd20 adv [3, 16] -> 16 +7' -> 'd20 adv 3/16→16 +7'."""
    m = re.match(r"d20 (adv|dis) \[(\d+), (\d+)\] -> (\d+)(?: ([+-]\d+))?", detail)
    if m:
        mode, a, b, pick, mod = m.groups()
        return f"d20 {mode} {a}/{b}→{pick}" + (f" {mod}" if mod else "")
    m = re.match(r"d20\S* \[(\d+)\](?: ([+-]\d+))?", detail)
    if m:
        face, mod = m.groups()
        return f"d20 {face}" + (f" {mod}" if mod else "")
    return detail


def _d20_face(detail: str):
    m = re.search(r"-> (\d+)", detail) or re.search(r"\[(\d+)\]", detail)
    return int(m.group(1)) if m else None


def _norm_mode(mode):
    return mode if mode in ("adv", "dis") else None


def roll_for(slot: str, kind: str, target, mode=None, extras=None,
             versatile=False, aura=True) -> dict:
    if slot not in SLOT_IDS:
        raise ApiError(f"Unknown slot '{slot}'.")
    slots = load_slots()
    disp = slots[slot]["name"]
    char = _sheet_by_id(slots[slot]["sheet"])
    mode = _norm_mode(mode)
    result = {"slot": slot, "name": disp, "kind": kind, "mode": mode,
              "crit": False, "fumble": False, "nat": None}
    try:
        if kind == "attack":
            ws = sheet.weapons(char)
            try:
                weapon = ws[int(target)]
            except (ValueError, TypeError, IndexError):
                raise ApiError("Unknown weapon.")
            allowed = {(ex.get("id") or ex.get("name")) for ex in weapon.get("extras") or []
                       if (ex.get("when") or "optional").lower() == "optional"}
            use = [e for e in (extras or []) if e in allowed]
            vers = bool(versatile and weapon.get("versatile"))
            text = attack.do_attack(char, weapon, mode=mode, extras=use, versatile=vers)
            result.update(_summarize_attack(disp, weapon, text))
            result["extras"] = use
            result["versatile"] = vers
        elif kind == "save":
            ab = sheet.find_ability(str(target))
            info = _save_info(char, ab, aura)
            text = savemod.do_save(char, ab, mode=mode, **{_BONUS_KW: bool(aura)})
            result.update(_summarize_d20(disp, f"{ab.upper()} save", text, info["applied"]))
            result["aura"] = info["applied"]
        elif kind == "check":
            key = str(target)
            valid = {c["key"] for c in macros_for(slots[slot]["sheet"])["checks"]}
            if key not in valid:
                raise ApiError("Unknown check.")
            text = checkmod.do_check(char, key, mode=mode)
            label = text.splitlines()[0].split("  ", 1)[1].strip() if "  " in text.splitlines()[0] else key
            result.update(_summarize_d20(disp, label, text, 0))
        else:
            raise ApiError("kind must be attack, save, or check.")
    except (sheet.SheetError, ValueError) as e:
        raise ApiError(str(e))

    result["lines"] = text.splitlines()
    result["time"] = _now()
    with _lock:
        _seq[0] += 1
        result["id"] = _seq[0]
        _history.appendleft({k: result[k] for k in
                             ("id", "summary", "crit", "fumble", "time", "slot", "name")})
    return result


def _now() -> str:
    import time
    return time.strftime("%H:%M:%S")


def _summarize_d20(disp: str, label: str, text: str, aura: int) -> dict:
    lines = text.splitlines()
    body = lines[1] if len(lines) > 1 else lines[0]
    m = re.match(r"\s*(.*?) = (-?\d+)", body)
    detail, total = (m.group(1), int(m.group(2))) if m else (body.strip(), None)
    face = _d20_face(detail)
    short = _short_d20(detail)
    if aura:
        short += f", incl. party bonus {aura:+d}"
    flag = " NAT 20!" if face == 20 else (" nat 1" if face == 1 else "")
    return {"total": total, "nat": face, "crit": face == 20, "fumble": face == 1,
            "summary": f"{disp} {label}: {total} ({short}){flag}"}


def _summarize_attack(disp: str, weapon: dict, text: str) -> dict:
    wname = weapon.get("name") or "weapon"
    lines = text.splitlines()
    hit_total = nat = None
    short = ""
    crit = fumble = False
    dmg = ""
    for ln in lines:
        s = ln.strip()
        if s.startswith("Hit:"):
            m = re.match(r"Hit:\s+(.*?) = (-?\d+)(.*)$", s)
            if m:
                detail, hit_total = m.group(1), int(m.group(2))
                tail = m.group(3)
                nat = _d20_face(detail)
                short = _short_d20(detail)
                crit = "CRIT" in tail
                fumble = "nat 1" in tail
        elif s.startswith("Dmg:"):
            body = s[4:].strip()
            if "  =  " in body:
                dmg = body.split("  =  ", 1)[1]
                dmg = re.sub(r"\s*\(crit, dice doubled\)", "", dmg).strip()
            else:
                dmg = body
        elif s.startswith("Save:"):
            short = s[5:].strip()
    if hit_total is not None:
        out = f"{disp} {wname}: {hit_total} to hit ({short})"
        if crit:
            out += " CRIT" + (" NAT 20!" if nat == 20 else "")
        if fumble:
            out += " nat 1, miss"
        elif dmg:
            out += f" — dmg {dmg}"
    else:
        out = f"{disp} {wname}: {short}" + (f" — dmg {dmg}" if dmg else "")
    return {"total": hit_total, "nat": nat, "crit": crit, "fumble": fumble, "summary": out}


# ---------------------------------------------------------------- http

def _key() -> str:
    return os.environ.get("DICE_GUI_KEY", "")


class Handler(BaseHTTPRequestHandler):
    server_version = "DiceGUI/1"

    def log_message(self, fmt, *args):  # quiet, and never log query strings (key)
        sys.stderr.write("%s %s\n" % (self.command, self.path.split("?")[0]))

    # -- helpers
    def _send(self, status: int, body: bytes, ctype: str, extra=None):
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _json(self, status: int, obj, extra=None):
        self._send(status, json.dumps(obj).encode(), "application/json", extra)

    def _authed(self, query: dict):
        """Returns (ok, set_cookie_header_or_None)."""
        tok = _key()
        if not tok:
            return True, None
        given = (query.get("t") or [""])[0]
        if given and hmac.compare_digest(given, tok):
            return True, {"Set-Cookie": f"dice_t={tok}; Path=/; HttpOnly; SameSite=Strict"}
        jar = cookies.SimpleCookie(self.headers.get("Cookie", ""))
        c = jar.get("dice_t")
        if c and hmac.compare_digest(c.value, tok):
            return True, None
        return False, None

    def _dispatch(self, method: str):
        u = urlparse(self.path)
        query = parse_qs(u.query)
        path = u.path
        if path == "/healthz":
            return self._json(200, {"ok": True})
        ok, cookie = self._authed(query)
        if not ok:
            return self._json(401, {"error": "unauthorized"})
        try:
            if method == "GET":
                if path in ("/", "/index.html"):
                    return self._send(200, (HERE / "static" / "index.html").read_bytes(),
                                      "text/html; charset=utf-8", cookie)
                if path == "/api/state":
                    return self._json(200, state(), cookie)
                m = re.fullmatch(r"/api/macros/([a-z0-9_\-]+)", path)
                if m:
                    return self._json(200, macros_for(m.group(1)))
                if path == "/api/history":
                    return self._json(200, {"history": list(_history)})
                return self._json(404, {"error": "not found"})
            if method == "POST":
                length = int(self.headers.get("Content-Length") or 0)
                if length > 20000:
                    raise ApiError("Too big.", 413)
                if "application/json" not in (self.headers.get("Content-Type") or ""):
                    raise ApiError("Send JSON.", 415)
                try:
                    data = json.loads(self.rfile.read(length) or b"{}")
                except ValueError:
                    raise ApiError("Bad JSON.")
                if not isinstance(data, dict):
                    raise ApiError("Bad JSON.")
                if path == "/api/slot":
                    s = update_slot(str(data.get("slot")), data.get("name"), data.get("sheet"))
                    return self._json(200, {"ok": True, "slot": s})
                if path == "/api/roll":
                    r = roll_for(str(data.get("slot")), str(data.get("kind")), data.get("target"),
                                 mode=data.get("mode"), extras=list(data.get("extras") or []),
                                 versatile=bool(data.get("versatile")),
                                 aura=data.get("aura", True))
                    return self._json(200, {"ok": True, **r})
                if path == "/api/history/clear":
                    with _lock:
                        _history.clear()
                    return self._json(200, {"ok": True})
                return self._json(404, {"error": "not found"})
            return self._json(405, {"error": "method not allowed"})
        except ApiError as e:
            return self._json(e.status, {"ok": False, "error": str(e)})
        except Exception as e:  # keep the server alive
            sys.stderr.write(f"error: {type(e).__name__}: {e}\n")
            return self._json(500, {"ok": False, "error": "Something broke. Check the server log."})

    def do_GET(self):
        self._dispatch("GET")

    def do_POST(self):
        self._dispatch("POST")


def make_server(host: str, port: int) -> ThreadingHTTPServer:
    return ThreadingHTTPServer((host, port), Handler)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Phone-first dice screen.")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=DEFAULT_PORT)
    args = ap.parse_args(argv)
    srv = make_server(args.host, args.port)
    print(f"Dice screen on http://{args.host}:{args.port}"
          + ("  (key required)" if _key() else ""), flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
