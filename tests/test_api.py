#!/usr/bin/env python3
"""Rules and HTTP tests for the fictional sample party."""
from __future__ import annotations

import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from campaign import (  # noqa: E402
    Campaign,
    CampaignError,
    ability_modifier,
    build_sheet,
    combine_oneliner,
    oneliner_attack,
    oneliner_damage,
    proficiency_bonus,
)

PARTY = ROOT / "static" / "party.json"


def free_port() -> int:
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


class Bag:
    def __init__(self, values):
        self.values = list(values)

    def randint(self, low, high):
        face = self.values.pop(0)
        if face < low or face > high:
            raise AssertionError(f"scripted {face} outside {low}..{high}")
        return face


class TestRules(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="rollslip-"))
        self.camp = Campaign(self.tmp, PARTY)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def sheet(self, name):
        return next(item for item in self.camp.snapshot()["party"] if item["name"] == name)

    def test_proficiency_and_modifier_formula(self):
        self.assertEqual(ability_modifier(8), -1)
        self.assertEqual(ability_modifier(9), -1)
        self.assertEqual(ability_modifier(10), 0)
        self.assertEqual(ability_modifier(11), 0)
        self.assertEqual(ability_modifier(12), 1)
        self.assertEqual([proficiency_bonus(level) for level in (1, 5, 9, 13, 17)], [2, 3, 4, 5, 6])

    def test_sample_party_math(self):
        bram = self.sheet("Bram Calder")
        self.assertEqual(bram["hp_max"], 49)
        self.assertEqual(bram["ac"], 16)
        sword = next(item for item in bram["weapons"] if item["id"] == "greatsword")
        self.assertEqual(sword["atk"], 7)
        self.assertEqual(sword["dmg_dice"], "2d6")
        self.assertEqual(sword["dmg_bonus"], 4)
        self.assertTrue(sword["gwf"])
        self.assertEqual(sword["crit_on"], 19)
        axe = next(item for item in bram["weapons"] if item["id"] == "handaxe")
        self.assertFalse(axe["gwf"])
        saves = {item["key"]: item["mod"] for item in bram["saves"]}
        self.assertEqual(saves["str"], 7)
        self.assertEqual(saves["wis"], 1)
        skills = {item["key"]: item["mod"] for item in bram["skills"]}
        self.assertEqual(skills["athletics"], 7)
        self.assertEqual(skills["intimidation"], 3)

        nessa = self.sheet("Nessa Quill")
        self.assertEqual(nessa["hp_max"], 38)
        self.assertEqual(nessa["ac"], 19)
        self.assertEqual(nessa["spell_dc"], 15)
        self.assertEqual(nessa["spell_attack"], 7)
        hammer = next(item for item in nessa["weapons"] if item["id"] == "warhammer")
        self.assertEqual((hammer["atk"], hammer["dmg_dice"], hammer["dmg_bonus"], hammer["versatile"]), (5, "1d8", 2, "1d10"))
        cure = next(item for item in nessa["spells"] if item["id"] == "cure-wounds")
        self.assertEqual(cure["dmg_bonus"], 7)
        self.assertEqual(cure["roll"], "heal")
        nessa_saves = {item["key"]: item["mod"] for item in nessa["saves"]}
        self.assertEqual(nessa_saves["wis"], 8)
        self.assertEqual(nessa_saves["dex"], 1)
        self.assertEqual(nessa_saves["str"], 3)
        nessa_skills = {item["key"]: item["mod"] for item in nessa["skills"]}
        self.assertEqual(nessa_skills["religion"], 4)
        self.assertEqual(nessa_skills["insight"], 7)

        cass = self.sheet("Cassian Reed")
        self.assertEqual(cass["hp_max"], 38)
        self.assertIn("Uncanny Dodge", cass["reaction"]["text"])
        rapier = next(item for item in cass["weapons"] if item["id"] == "rapier")
        self.assertEqual((rapier["atk"], rapier["dmg_dice"], rapier["dmg_bonus"]), (7, "1d8", 4))
        self.assertEqual(rapier["optional"]["dice"], "3d6")
        cass_skills = {item["key"]: item["mod"] for item in cass["skills"]}
        self.assertEqual(cass_skills["stealth"], 10)
        self.assertEqual(cass_skills["perception"], 7)
        self.assertEqual(cass_skills["investigation"], 4)

        ivo = self.sheet("Ivo Thorn")
        self.assertEqual(ivo["hp_max"], 32)
        self.assertEqual(ivo["ac"], 15)
        self.assertEqual(ivo["spell_dc"], 15)
        bolt = next(item for item in ivo["spells"] if item["id"] == "fire-bolt")
        self.assertEqual((bolt["atk"], bolt["dmg_dice"], bolt["dmg_bonus"]), (7, "2d10", 0))
        dagger = ivo["weapons"][0]
        self.assertEqual((dagger["atk"], dagger["dmg_bonus"]), (5, 2))
        ivo_saves = {item["key"]: item["mod"] for item in ivo["saves"]}
        self.assertEqual(ivo_saves["str"], -1)
        self.assertEqual(ivo_saves["int"], 7)

    def test_finesse_and_magic_bonus(self):
        hero = {
            "name": "Test Hero",
            "short": "Test",
            "class_name": "Fighter",
            "subclass": "",
            "level": 5,
            "hp_max": 10,
            "ac": 10,
            "abilities": {"str": 10, "dex": 16, "con": 10, "int": 10, "wis": 10, "cha": 10},
            "saving_throws": [],
            "skills": {},
            "weapons": [{
                "id": "rapier",
                "name": "Rapier +1",
                "dice": "1d8",
                "dtype": "piercing",
                "ability": "finesse",
                "magic": 1,
            }],
            "spells": [],
        }
        weapon = build_sheet(hero)["weapons"][0]
        self.assertEqual(weapon["atk"], 7)
        self.assertEqual(weapon["dmg_bonus"], 4)

    def test_scripted_attack_damage_and_gwf(self):
        attack = self.camp.roll_attack("Bram Calder", "greatsword", ac=15, rng=Bag([12]))
        self.assertEqual(attack["record"]["total"], 19)
        self.assertTrue(attack["hit"])
        self.assertFalse(attack["suggest_crit"])
        self.assertEqual(attack["oneliner"], "Bram Calder: Greatsword attack 19 vs AC 15 hit (#1)")
        crit = self.camp.roll_attack("Bram Calder", "greatsword", ac=10, rng=Bag([19]))
        self.assertTrue(crit["suggest_crit"])
        self.assertIn("critical", crit["oneliner"])
        self.assertIn("Champion", crit["explain"])
        miss = self.camp.roll_attack("Bram Calder", "greatsword", ac=30, rng=Bag([19]))
        self.assertFalse(miss["hit"])
        self.assertFalse(miss["suggest_crit"])
        self.assertNotIn("critical", miss["oneliner"])
        nat = self.camp.roll_attack("Bram Calder", "greatsword", ac=30, rng=Bag([20]))
        self.assertTrue(nat["hit"])
        self.assertIn("nat 20", nat["oneliner"])
        whiff = self.camp.roll_attack("Bram Calder", "greatsword", ac=2, rng=Bag([1]))
        self.assertFalse(whiff["hit"])
        self.assertIn("nat 1", whiff["oneliner"])

        damage = self.camp.roll_damage("Bram Calder", "greatsword", rng=Bag([1, 6, 4]))
        self.assertEqual(damage["record"]["rolls"], [6, 4])
        self.assertEqual(damage["record"]["total"], 14)
        self.assertEqual(damage["record"]["notation"], "2d6+4")
        self.assertIn("1 into 6", damage["gwf_note"])
        plain = self.camp.roll_damage("Bram Calder", "greatsword", rng=Bag([3, 4]))
        self.assertEqual(plain["record"]["total"], 11)
        self.assertIsNone(plain["gwf_note"])
        doubled = self.camp.roll_damage("Bram Calder", "greatsword", crit=True, rng=Bag([1, 6, 2, 5, 3, 4]))
        self.assertEqual(doubled["record"]["notation"], "4d6+4")
        self.assertEqual(doubled["record"]["rolls"], [6, 5, 3, 4])

    def test_advantage_keeps_the_higher_die(self):
        save = self.camp.roll_check("Nessa Quill", "save", "wis", adv=True, rng=Bag([4, 17]))
        self.assertEqual(save["modifier"], 8)
        self.assertEqual(save["record"]["rolls"], [4, 17])
        self.assertEqual(save["record"]["kept"], [17])
        self.assertEqual(save["record"]["total"], 25)
        self.assertEqual(save["record"]["mode"], "advantage")
        low = self.camp.roll_check("Bram Calder", "skill", "athletics", dis=True, rng=Bag([18, 5]))
        self.assertEqual(low["record"]["kept"], [5])
        self.assertEqual(low["modifier"], 7)
        with self.assertRaises(CampaignError):
            self.camp.roll_check("Bram Calder", "save", "str", adv=True, dis=True, rng=Bag([10, 10]))

    def test_sneak_attack_and_versatile_notation(self):
        hit = self.camp.roll_damage("Cassian Reed", "rapier", sneak=True, rng=Bag([4, 2, 3, 6]))
        self.assertEqual(hit["record"]["notation"], "1d8+4")
        self.assertEqual(hit["extras"][0]["notation"], "3d6")
        self.assertIn("Sneak Attack", hit["oneliner"])
        crit = self.camp.roll_damage("Cassian Reed", "rapier", crit=True, sneak=True, rng=Bag([1, 1, 1, 1, 1, 1, 1, 1]))
        self.assertEqual(crit["record"]["notation"], "2d8+4")
        self.assertEqual(crit["extras"][0]["notation"], "6d6")
        hammer = self.camp.roll_damage("Nessa Quill", "warhammer", versatile=True, rng=Bag([8]))
        self.assertEqual(hammer["record"]["notation"], "1d10+2")
        flame = self.camp.roll_damage("Nessa Quill", "sacred-flame", crit=True, rng=Bag([3, 4]))
        self.assertEqual(flame["record"]["notation"], "2d8")
        self.assertIn("Dexterity", flame["explain"])
        self.assertFalse(flame["crit"])

    def test_uncanny_dodge_and_half_hit_points(self):
        preview = self.camp.apply_hp("Cassian Reed", delta=-8, confirm=False)
        self.assertTrue(preview["needs_confirm"])
        self.assertIn("Uncanny Dodge", preview["prompt"])
        self.assertFalse(preview["applied"])
        self.assertEqual(self.sheet("Cassian Reed")["hp"], 38)
        applied = self.camp.apply_hp("Cassian Reed", delta=-8, confirm=True)
        self.assertTrue(applied["applied"])
        self.assertEqual(applied["hp"], 30)
        self.assertTrue(applied["check_state"]["ok"])
        quiet = self.camp.apply_hp("Bram Calder", delta=-1, confirm=False)
        self.assertTrue(quiet["applied"], quiet)
        self.assertEqual(quiet["hp"], 48)
        self.camp.apply_hp("Bram Calder", set_to=24)
        half = self.camp.apply_hp("Bram Calder", delta=-1, confirm=False)
        self.assertTrue(half["needs_confirm"])
        self.assertIn("half hit points", half["prompt"])

    def test_heal_gold_and_reset(self):
        self.camp.apply_hp("Ivo Thorn", set_to=20)
        healed = self.camp.apply_hp("Ivo Thorn", delta=8)
        self.assertEqual(healed["hp"], 28)
        self.assertTrue(healed["check_state"]["ok"])
        spent = self.camp.apply_gold(-5, "sample lantern stew")
        self.assertEqual(spent["gold"], 81)
        refunded = self.camp.apply_gold(5, "sample refund")
        self.assertEqual(refunded["gold"], 86)
        self.assertTrue(refunded["check_state"]["ok"])
        with self.assertRaises(CampaignError):
            self.camp.apply_gold(-1000, "too much")
        self.camp.roll_attack("Ivo Thorn", "dagger", rng=Bag([10]))
        restored = self.camp.reset()
        self.assertEqual(restored["gold"], 86)
        self.assertEqual(next(item["hp"] for item in restored["party"] if item["name"] == "Ivo Thorn"), 32)
        self.assertEqual(restored["rolls"], [])
        self.assertIn("check-state: PASS", restored["session_brief"])

    def test_oneliners_and_refused_commands(self):
        record = {"seq": 4, "total": 19, "nat20": False, "nat1": False, "mode": "normal", "crit_threat": False}
        line = oneliner_attack("Bram Calder", "Greatsword", record, ac=15, hit=True)
        self.assertEqual(line, "Bram Calder: Greatsword attack 19 vs AC 15 hit (#4)")
        damage = oneliner_damage(
            "Cassian Reed",
            "Rapier",
            {"seq": 5, "notation": "1d8+4", "total": 9},
            dtype="piercing",
            extras=[{"notation": "3d6", "total": 11, "seq": 6, "label": "Sneak Attack"}],
        )
        combined = combine_oneliner(line, damage)
        self.assertIn("#4", combined)
        self.assertIn("#5", combined)
        self.assertIn("#6", combined)
        self.assertIn("11 Sneak Attack", combined)
        joined = combine_oneliner(
            "Nessa Quill: Spiritual Weapon attack 18 vs AC 14 hit (#7)",
            "Nessa Quill: Spiritual Weapon 1d8+4 = 8 force (#8)",
        )
        self.assertEqual(
            joined,
            "Nessa Quill: Spiritual Weapon attack 18 vs AC 14 hit; 1d8+4 = 8 force (#7, #8)",
        )
        with self.assertRaises(CampaignError) as ctx:
            self.camp.refuse_external("gm", "thread")
        self.assertIn("not available", str(ctx.exception).lower())
        sealed = self.tmp / "sealed"
        sealed.mkdir()
        with self.assertRaises(CampaignError):
            Campaign(sealed, PARTY)

    def test_names_are_the_sample_four(self):
        names = [item["name"] for item in json.loads(PARTY.read_text(encoding="utf-8"))["party"]]
        self.assertEqual(names, ["Bram Calder", "Nessa Quill", "Cassian Reed", "Ivo Thorn"])


class TestRepoIsPublicSafe(unittest.TestCase):
    def test_no_private_campaign_strings(self):
        # Pieces are concatenated so this file does not contain the private names.
        names = ["V" "al", "D" "ane", "P" "ike", "L" "uke", "Pen" "hallow", "Mu" "dge", "Har" "row", "Ja" "cob", "Em" "bers"]
        banned = [rf"\b{name}\b" for name in names]
        banned += [
            "/home/" + "box",
            "local" + r"host\.run",
            "try" + "cloud" + "flare",
            "cloud" + "flare",
            r"\bq" + r"\.py\b",
            r"\bdice" + r"\.py\b",
            "DM" + " 4",
            "BEGIN" + " PRIVATE KEY",
            r"AKIA[0-9A-Z]{16}",
        ]
        compiled = [re.compile(pattern) for pattern in banned]
        skip = {".git", "__pycache__", "docs"}
        offenders = []
        for path in ROOT.rglob("*"):
            if not path.is_file() or any(part in skip for part in path.parts):
                continue
            if path.suffix.lower() in {".png", ".pyc"}:
                continue
            text = path.read_text(encoding="utf-8", errors="replace")
            for pattern in compiled:
                if pattern.search(text):
                    offenders.append(f"{path.relative_to(ROOT)} matches {pattern.pattern}")
        self.assertEqual(offenders, [])


class TestApi(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.work = Path(tempfile.mkdtemp(prefix="rollslip-api-"))
        cls.port = free_port()
        cls.base = f"http://127.0.0.1:{cls.port}"
        env = os.environ.copy()
        env.pop("DND_TOKEN", None)
        env["DND_CAMPAIGN_DIR"] = str(cls.work)
        env["DND_PORT"] = str(cls.port)
        env["DND_HOST"] = "127.0.0.1"
        cls.log_path = cls.work / "server.log"
        cls.logf = open(cls.log_path, "w", encoding="utf-8")
        cls.proc = subprocess.Popen(
            [sys.executable, str(ROOT / "server.py")],
            cwd=str(ROOT),
            env=env,
            stdout=cls.logf,
            stderr=subprocess.STDOUT,
        )
        cls._wait_up()

    @classmethod
    def _wait_up(cls):
        for _ in range(50):
            if cls.proc.poll() is not None:
                cls.logf.flush()
                raise RuntimeError(cls.log_path.read_text(encoding="utf-8"))
            try:
                urllib.request.urlopen(cls.base + "/healthz", timeout=0.3)
                return
            except Exception:
                time.sleep(0.1)
        raise RuntimeError("server did not start")

    @classmethod
    def tearDownClass(cls):
        if getattr(cls, "proc", None) and cls.proc.poll() is None:
            cls.proc.terminate()
            try:
                cls.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                cls.proc.kill()
        if getattr(cls, "logf", None):
            cls.logf.close()
        if getattr(cls, "work", None):
            shutil.rmtree(cls.work, ignore_errors=True)

    def get(self, path, token=None, allowed=(200,)):
        headers = {}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        req = urllib.request.Request(self.base + path, headers=headers)
        return self._open(req, allowed)

    def post(self, path, body, token=None, allowed=(200,)):
        headers = {"Content-Type": "application/json"}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        req = urllib.request.Request(
            self.base + path,
            data=json.dumps(body).encode(),
            headers=headers,
            method="POST",
        )
        return self._open(req, allowed)

    def _open(self, req, allowed):
        try:
            with urllib.request.urlopen(req, timeout=20) as res:
                raw = res.read()
                data = json.loads(raw) if raw else {}
                self.assertIn(res.status, allowed, data)
                return res.status, data
        except urllib.error.HTTPError as exc:
            raw = exc.read()
            try:
                data = json.loads(raw)
            except Exception:
                data = raw.decode("utf-8", "replace")
            self.assertIn(exc.code, allowed, data)
            return exc.code, data

    def test_health_and_open_state(self):
        code, health = self.get("/healthz")
        self.assertEqual(code, 200)
        self.assertTrue(health["ok"])
        self.assertFalse(health["auth"])
        code, data = self.get("/api/state")
        self.assertEqual(code, 200)
        self.assertEqual([person["name"] for person in data["party"]], ["Bram Calder", "Nessa Quill", "Cassian Reed", "Ivo Thorn"])
        self.assertEqual(data["formation"]["mode"], "box")
        self.assertEqual(data["formation"]["front"], ["Bram Calder", "Nessa Quill"])
        self.assertTrue(data["check_state"]["ok"], data["check_state"])
        self.assertIn("check-state: PASS", data["session_brief"])
        bram = next(person for person in data["party"] if person["name"] == "Bram Calder")
        sword = next(weapon for weapon in bram["weapons"] if weapon["id"] == "greatsword")
        self.assertEqual(sword["atk"], 7)

    def test_attack_is_logged(self):
        before = len((self.work / "rolllog.jsonl").read_text(encoding="utf-8").splitlines())
        code, data = self.post("/api/roll/attack", {"who": "Bram Calder", "weapon_id": "greatsword", "ac": 15})
        self.assertEqual(code, 200)
        self.assertEqual(data["record"]["who"], "Bram Calder")
        self.assertIn(f"#{data['record']['seq']}", data["oneliner"])
        lines = (self.work / "rolllog.jsonl").read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(lines), before + 1)
        logged = json.loads(lines[-1])
        self.assertEqual(logged["seq"], data["record"]["seq"])
        self.assertEqual(logged["total"], data["record"]["total"])

    def test_save_modifier_and_damage_confirm(self):
        _, save = self.post("/api/roll/check", {"who": "Nessa Quill", "kind": "save", "key": "wis"})
        self.assertEqual(save["modifier"], 8)
        self.assertEqual(save["record"]["modifier"], 8)
        self.assertIn("#", save["oneliner"])
        self.post("/api/hp", {"who": "Cassian Reed", "set_to": 38, "confirm": True})
        _, preview = self.post("/api/hp", {"who": "Cassian Reed", "delta": -8, "confirm": False})
        self.assertTrue(preview["needs_confirm"])
        self.assertIn("Uncanny Dodge", preview["prompt"])
        _, state = self.get("/api/state")
        cass = next(person for person in state["party"] if person["name"] == "Cassian Reed")
        self.assertEqual(cass["hp"], 38)
        _, applied = self.post("/api/hp", {"who": "Cassian Reed", "delta": -8, "confirm": True})
        self.assertEqual(applied["hp"], 30)
        self.assertTrue(applied["check_state"]["ok"])
        _, healed = self.post("/api/hp", {"who": "Cassian Reed", "delta": 8})
        self.assertEqual(healed["hp"], 38)

    def test_gold_and_static_party_file(self):
        _, state = self.get("/api/state")
        gold = state["gold"]
        _, spent = self.post("/api/gold", {"amount": -1, "reason": "app test spend"})
        self.assertEqual(spent["gold"], gold - 1)
        _, back = self.post("/api/gold", {"amount": 1, "reason": "app test refund"})
        self.assertEqual(back["gold"], gold)
        self.assertTrue(back["check_state"]["ok"])
        code, party = self.get("/party.json")
        self.assertEqual(code, 200)
        self.assertEqual(party["party"][0]["name"], "Bram Calder")

    def test_token_required_only_when_set(self):
        port = free_port()
        work = Path(tempfile.mkdtemp(prefix="rollslip-token-"))
        env = os.environ.copy()
        env["DND_CAMPAIGN_DIR"] = str(work)
        env["DND_TOKEN"] = "demo-token-123456"
        env["DND_PORT"] = str(port)
        env["DND_HOST"] = "127.0.0.1"
        logf = open(work / "server.log", "w", encoding="utf-8")
        proc = subprocess.Popen(
            [sys.executable, str(ROOT / "server.py")],
            cwd=str(ROOT),
            env=env,
            stdout=logf,
            stderr=subprocess.STDOUT,
        )
        base = f"http://127.0.0.1:{port}"
        try:
            for _ in range(50):
                if proc.poll() is not None:
                    logf.flush()
                    self.fail((work / "server.log").read_text(encoding="utf-8"))
                try:
                    urllib.request.urlopen(base + "/healthz", timeout=0.3)
                    break
                except Exception:
                    time.sleep(0.1)
            else:
                self.fail("token server did not start")
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                urllib.request.urlopen(base + "/api/state", timeout=5)
            self.assertEqual(ctx.exception.code, 401)
            req = urllib.request.Request(base + "/api/state", headers={"Authorization": "Bearer demo-token-123456"})
            with urllib.request.urlopen(req, timeout=5) as res:
                body = json.loads(res.read())
            self.assertEqual(res.status, 200)
            self.assertEqual(body["party"][0]["name"], "Bram Calder")
        finally:
            if proc.poll() is None:
                proc.terminate()
                proc.wait(timeout=5)
            logf.close()
            shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    unittest.main(verbosity=2)
