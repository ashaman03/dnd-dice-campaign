"""Tests for the dice screen API. Run from the dice folder:

    python3 -m unittest discover -s gui/tests -v
"""
import json
import os
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

GUI = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(GUI))
import server  # noqa: E402
import roll  # noqa: E402


def call(base, path, body=None, headers=None):
    req = urllib.request.Request(base + path, headers=headers or {})
    if body is not None:
        req = urllib.request.Request(base + path, data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json", **(headers or {})})
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


class GuiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        os.environ["DICE_GUI_SLOTS"] = str(Path(cls.tmp.name) / "slots.json")
        os.environ.pop("DICE_GUI_KEY", None)
        cls.srv = server.make_server("127.0.0.1", 0)
        cls.base = f"http://127.0.0.1:{cls.srv.server_address[1]}"
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.tmp.cleanup()

    def setUp(self):
        p = Path(os.environ["DICE_GUI_SLOTS"])
        if p.exists():
            p.unlink()
        call(self.base, "/api/history/clear", {})

    def j(self, path, body=None, **kw):
        status, raw = call(self.base, path, body, **kw)
        return status, json.loads(raw)

    # -- page and state
    def test_page_and_health(self):
        status, raw = call(self.base, "/")
        self.assertEqual(status, 200)
        self.assertIn(b"<title>Dice</title>", raw)
        self.assertEqual(self.j("/healthz")[1], {"ok": True})

    def test_default_slots(self):
        _, st = self.j("/api/state")
        self.assertEqual(st["slot_ids"], ["p1", "p2", "p3", "p4"])
        self.assertEqual([st["slots"][s]["name"] for s in st["slot_ids"]],
                         [server.DEFAULT_SLOTS[s][0] for s in st["slot_ids"]])
        self.assertTrue(st["sheets"])

    # -- button generation
    def test_macros_generated_from_sheet(self):
        _, st = self.j("/api/state")
        for slot in st["slot_ids"]:
            m = self.j("/api/macros/" + st["slots"][slot]["sheet"])[1]
            from_sheet = server.sheet.weapons(server._sheet_by_id(m["sheet"]))
            self.assertEqual([a["name"] for a in m["attacks"]], [w["name"] for w in from_sheet])
            self.assertEqual([s["ability"] for s in m["saves"]],
                             ["str", "dex", "con", "int", "wis", "cha"])
            self.assertTrue(any(c["group"] == "skill" for c in m["checks"]))
            self.assertEqual(sum(1 for c in m["checks"] if c["group"] == "ability"), 6)

    def test_extras_listed_only_if_optional(self):
        m = self.j("/api/macros/" + self.j("/api/state")[1]["slots"]["p3"]["sheet"])[1]
        ids = [e["id"] for e in m["extras"]]
        self.assertTrue(ids)  # the third sample character has optional extras
        for a in m["attacks"]:
            for e in a["extras"]:
                self.assertIn(e, ids)

    def test_unknown_sheet_404(self):
        self.assertEqual(call(self.base, "/api/macros/nobody")[0], 404)

    # -- slots
    def test_rename_persists(self):
        status, r = self.j("/api/slot", {"slot": "p1", "name": "  Rook   the Bold "})
        self.assertTrue(r["ok"])
        self.assertEqual(r["slot"]["name"], "Rook the Bold")
        # fresh read from disk
        self.assertEqual(self.j("/api/state")[1]["slots"]["p1"]["name"], "Rook the Bold")
        saved = json.loads(Path(os.environ["DICE_GUI_SLOTS"]).read_text())
        self.assertEqual(saved["p1"]["name"], "Rook the Bold")
        # internal id and other slots unchanged
        self.assertEqual(set(saved), {"p1", "p2", "p3", "p4"})
        # the roll summary uses the display name
        _, res = self.j("/api/roll", {"slot": "p1", "kind": "save", "target": "dex"})
        self.assertTrue(res["summary"].startswith("Rook the Bold DEX save:"))

    def test_rename_cleans_and_limits(self):
        _, r = self.j("/api/slot", {"slot": "p2", "name": "<b>" + "x" * 80})
        self.assertLessEqual(len(r["slot"]["name"]), server.MAX_NAME)
        self.assertNotIn("<", r["slot"]["name"])
        # empty name keeps the old one
        before = self.j("/api/state")[1]["slots"]["p2"]["name"]
        _, r = self.j("/api/slot", {"slot": "p2", "name": "   "})
        self.assertEqual(r["slot"]["name"], before)

    def test_switch_sheet_persists_and_bad_inputs(self):
        sheets = [s["id"] for s in self.j("/api/state")[1]["sheets"]]
        other = sheets[-1]
        _, r = self.j("/api/slot", {"slot": "p1", "sheet": other})
        self.assertEqual(r["slot"]["sheet"], other)
        self.assertEqual(self.j("/api/state")[1]["slots"]["p1"]["sheet"], other)
        self.assertEqual(self.j("/api/slot", {"slot": "p9", "name": "x"})[0], 400)
        self.assertEqual(self.j("/api/slot", {"slot": "p1", "sheet": "../etc/passwd"})[0], 400)

    # -- rolls
    def test_save_and_check_roll(self):
        _, r = self.j("/api/roll", {"slot": "p3", "kind": "save", "target": "str"})
        self.assertTrue(r["ok"])
        self.assertRegex(r["summary"], r"^.+ STR save: -?\d+ \(d20 \d+( [+-]\d+)?")
        self.assertTrue(r["lines"])
        _, c = self.j("/api/roll", {"slot": "p3", "kind": "check", "target": "athletics"})
        self.assertRegex(c["summary"], r"Athletics: -?\d+ \(d20 \d+")

    def test_party_bonus_toggle(self):
        real = server._sheet_by_id

        def with_bonus(sid):
            c = real(sid)
            c["party_save_bonus"] = 3
            return c

        with mock.patch.object(server, "_sheet_by_id", with_bonus), \
                mock.patch.object(roll, "d", lambda sides: 10):
            _, on = self.j("/api/roll", {"slot": "p1", "kind": "save", "target": "dex", "aura": True})
            _, off = self.j("/api/roll", {"slot": "p1", "kind": "save", "target": "dex", "aura": False})
            _, m = self.j("/api/macros/" + self.j("/api/state")[1]["slots"]["p1"]["sheet"])
        self.assertEqual(on["total"] - off["total"], 3)
        self.assertIn("incl. party bonus +3", on["summary"])
        self.assertNotIn("incl. party bonus", off["summary"])
        self.assertEqual(m["aura"], 3)

    def test_advantage_shows_both_dice(self):
        seq = iter([3, 17])
        with mock.patch.object(roll, "d", lambda sides: next(seq)):
            _, r = self.j("/api/roll", {"slot": "p3", "kind": "save", "target": "con", "mode": "adv"})
        self.assertIn("3/17→17", r["summary"])
        self.assertEqual(r["nat"], 17)

    def test_mocked_crit_doubles_dice_and_each_die_rolled(self):
        calls = []

        def fake_d(sides):
            calls.append(sides)
            return 20 if len(calls) == 1 else 3  # first call is the d20: natural 20

        with mock.patch.object(roll, "d", fake_d):
            _, r = self.j("/api/roll", {"slot": "p3", "kind": "attack", "target": 0})
        self.assertTrue(r["ok"])
        self.assertTrue(r["crit"])
        self.assertEqual(r["nat"], 20)
        self.assertIn("CRIT", r["summary"])
        self.assertIn("NAT 20", r["summary"])
        m = self.j("/api/macros/" + self.j("/api/state")[1]["slots"]["p3"]["sheet"])[1]
        base_dice = server.sheet.weapons(server._sheet_by_id(m["sheet"]))[0]["damage_dice"]
        n, sides = server.sheet.parse_dice(base_dice)
        # one d20 + every damage die rolled on its own, doubled for the crit
        self.assertGreaterEqual(len(calls) - 1, n * 2)
        self.assertEqual(calls[0], 20)
        self.assertIn("dice doubled", " ".join(r["lines"]))

    def test_mocked_nat1_is_miss_without_damage(self):
        with mock.patch.object(roll, "d", lambda sides: 1):
            _, r = self.j("/api/roll", {"slot": "p3", "kind": "attack", "target": 0})
        self.assertTrue(r["fumble"])
        self.assertFalse(r["crit"])
        self.assertIn("miss", r["summary"])
        self.assertNotIn("dmg", r["summary"])

    def test_unknown_extras_ignored_and_bad_requests(self):
        _, r = self.j("/api/roll", {"slot": "p3", "kind": "attack", "target": 0, "extras": ["bogus"]})
        self.assertTrue(r["ok"])
        self.assertEqual(r["extras"], [])
        self.assertEqual(self.j("/api/roll", {"slot": "p3", "kind": "attack", "target": 99})[0], 400)
        self.assertEqual(self.j("/api/roll", {"slot": "p3", "kind": "save", "target": "luck"})[0], 400)
        self.assertEqual(self.j("/api/roll", {"slot": "p3", "kind": "check", "target": "nope"})[0], 400)
        self.assertEqual(self.j("/api/roll", {"slot": "zz", "kind": "save", "target": "str"})[0], 400)
        status, _ = call(self.base, "/api/roll", None)
        self.assertEqual(status, 404)

    def test_every_button_rolls(self):
        """Every generated button should produce a result or a clean error, never a 500."""
        _, st = self.j("/api/state")
        for slot in st["slot_ids"]:
            m = self.j("/api/macros/" + st["slots"][slot]["sheet"])[1]
            for a in m["attacks"]:
                status, _ = self.j("/api/roll", {"slot": slot, "kind": "attack", "target": a["index"],
                                                 "extras": a["extras"], "versatile": True})
                self.assertIn(status, (200, 400), (slot, a))
            for s in m["saves"]:
                status, _ = self.j("/api/roll", {"slot": slot, "kind": "save", "target": s["ability"]})
                self.assertEqual(status, 400 if s["disabled"] else 200)
            for c in m["checks"]:
                self.assertEqual(self.j("/api/roll", {"slot": slot, "kind": "check", "target": c["key"]})[0], 200)

    def test_history_short_and_clear(self):
        for _ in range(server.HISTORY_MAX + 5):
            self.j("/api/roll", {"slot": "p1", "kind": "save", "target": "str"})
        h = self.j("/api/history")[1]["history"]
        self.assertEqual(len(h), server.HISTORY_MAX)
        self.assertGreater(h[0]["id"], h[-1]["id"])  # newest first
        self.j("/api/history/clear", {})
        self.assertEqual(self.j("/api/history")[1]["history"], [])

    def test_post_needs_json(self):
        req = urllib.request.Request(self.base + "/api/slot", data=b"slot=p1", method="POST")
        with self.assertRaises(urllib.error.HTTPError) as cm:
            urllib.request.urlopen(req)
        self.assertEqual(cm.exception.code, 415)

    def test_server_binds_localhost_by_default(self):
        self.assertEqual(self.srv.server_address[0], "127.0.0.1")
        self.assertEqual(server.DEFAULT_PORT, 8795)


class KeyTests(unittest.TestCase):
    def test_key_required_then_cookie(self):
        tmp = tempfile.TemporaryDirectory()
        old = dict(os.environ)
        os.environ["DICE_GUI_SLOTS"] = str(Path(tmp.name) / "s.json")
        os.environ["DICE_GUI_KEY"] = "sekrit"
        srv = server.make_server("127.0.0.1", 0)
        base = f"http://127.0.0.1:{srv.server_address[1]}"
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            self.assertEqual(call(base, "/")[0], 401)
            self.assertEqual(call(base, "/api/state")[0], 401)
            self.assertEqual(call(base, "/healthz")[0], 200)
            self.assertEqual(call(base, "/api/state?t=wrong")[0], 401)
            req = urllib.request.Request(base + "/?t=sekrit")
            with urllib.request.urlopen(req) as r:
                self.assertEqual(r.status, 200)
                cookie = r.headers["Set-Cookie"].split(";")[0]
            self.assertEqual(call(base, "/api/state", headers={"Cookie": cookie})[0], 200)
        finally:
            srv.shutdown()
            os.environ.clear()
            os.environ.update(old)
            tmp.cleanup()


if __name__ == "__main__":
    unittest.main()
