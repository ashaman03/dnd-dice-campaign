#!/usr/bin/env python3
"""Tests for character sheets, attack/save/check, and the run.py front door."""
from __future__ import annotations

import io
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import attack
import check as checkmod
import roll
import run
import save as savemod
import sheet

BRAM = "Bram Calder"
NESSA = "Nessa Quill"
CASSIAN = "Cassian Reed"
IVO = "Ivo Thorn"


class DiceQueue:
    def __init__(self, values):
        self.values = list(values)
        self.calls = []

    def __call__(self, sides):
        if not self.values:
            raise AssertionError(f"unexpected d({sides}) — scripted dice were already used up")
        v = self.values.pop(0)
        if not 1 <= v <= sides:
            raise AssertionError(f"scripted roll {v} is outside 1..{sides}")
        self.calls.append((sides, v))
        return v

    def assert_empty(self):
        if self.values:
            raise AssertionError(f"unused scripted dice left: {self.values}")


class SheetSeedTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.sheets = sheet.load_all()

    def test_four_sample_characters(self):
        self.assertEqual(set(self.sheets), {BRAM, NESSA, CASSIAN, IVO})

    def test_seeded_combat_numbers(self):
        expect = {
            BRAM: dict(ac=16, hp_max=49, level=5, prof=3),
            NESSA: dict(ac=19, hp_max=38, level=5, prof=3, spell_atk=7, spell_dc=15),
            CASSIAN: dict(ac=16, hp_max=38, level=5, prof=3),
            IVO: dict(ac=15, hp_max=32, level=5, prof=3, spell_atk=7, spell_dc=15),
        }
        for name, exp in expect.items():
            c = self.sheets[name]
            self.assertEqual(c["ac"], exp["ac"], name)
            self.assertEqual(c["hp_max"], exp["hp_max"], name)
            self.assertEqual(c["level"], exp["level"], name)
            self.assertEqual(c["proficiency_bonus"], exp["prof"], name)
            if "spell_atk" in exp:
                self.assertEqual(c["spell_attack_bonus"], exp["spell_atk"], name)
                self.assertEqual(c["spell_save_dc"], exp["spell_dc"], name)

    def test_save_bonuses_without_party_bonus(self):
        expected = {
            BRAM: {"str": 7, "dex": 1, "con": 6, "int": -1, "wis": 1, "cha": 0},
            NESSA: {"str": 3, "dex": 1, "con": 3, "int": 2, "wis": 8, "cha": 5},
            CASSIAN: {"str": 0, "dex": 7, "con": 2, "int": 4, "wis": 1, "cha": 2},
            IVO: {"str": -1, "dex": 2, "con": 2, "int": 7, "wis": 4, "cha": 0},
        }
        for name, saves in expected.items():
            char = self.sheets[name]
            for ab, bonus in saves.items():
                info = sheet.save_info(char, ab, apply_party_bonus=False)
                self.assertEqual(info["bonus"], bonus, f"{name} {ab}")
                self.assertEqual(info["party_bonus_applied"], 0)

    def test_party_save_bonus_adds_when_set(self):
        char = dict(self.sheets[BRAM])
        char["party_save_bonus"] = 2
        info = sheet.save_info(char, "dex", apply_party_bonus=True)
        self.assertEqual(info["base"], 1)
        self.assertEqual(info["party_bonus_applied"], 2)
        self.assertEqual(info["bonus"], 3)
        off = sheet.save_info(char, "dex", apply_party_bonus=False)
        self.assertEqual(off["bonus"], 1)
        self.assertEqual(off["party_bonus_applied"], 0)

    def test_sample_party_bonus_defaults_to_zero(self):
        for name, char in self.sheets.items():
            self.assertEqual(int(char.get("party_save_bonus") or 0), 0, name)

    def test_default_weapons(self):
        self.assertEqual(sheet.default_weapon(self.sheets[BRAM])["name"], "Greatsword")
        self.assertEqual(sheet.default_weapon(self.sheets[NESSA])["name"], "Warhammer")
        self.assertEqual(sheet.default_weapon(self.sheets[CASSIAN])["name"], "Rapier")
        self.assertEqual(sheet.default_weapon(self.sheets[IVO])["name"], "Fire Bolt")

    def test_fuzzy_weapons(self):
        bram = self.sheets[BRAM]
        self.assertEqual(sheet.find_weapon(bram, "greatsword")["name"], "Greatsword")
        self.assertEqual(sheet.find_weapon(bram, "AXE")["name"], "Handaxe")
        with self.assertRaises(sheet.SheetError) as ctx:
            sheet.find_weapon(bram, "rapier")
        self.assertIn("rapier", str(ctx.exception).lower())

    def test_cassian_expertise(self):
        info = sheet.skill_info(self.sheets[CASSIAN], "stealth")
        self.assertEqual(info["bonus"], 10)
        self.assertTrue(info["expertise"])


class AttackSaveCheckTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.sheets = sheet.load_all()

    def _patch(self, values):
        q = DiceQueue(values)
        return q, patch.object(roll, "d", q)

    def test_each_character_default_attack(self):
        # d20, then each default weapon's damage dice (no optional extras).
        scripts = {
            BRAM: [11, 3, 4],       # greatsword 2d6+4
            NESSA: [11, 6],         # warhammer 1d8+2
            CASSIAN: [11, 5],       # rapier 1d8+4
            IVO: [11, 4, 5],        # fire bolt 2d10
        }
        expect_hit = {BRAM: 18, NESSA: 16, CASSIAN: 18, IVO: 18}
        for name, dice in scripts.items():
            char = self.sheets[name]
            weapon = sheet.default_weapon(char)
            q, p = self._patch(dice)
            with p:
                out = attack.do_attack(char, weapon)
            self.assertIn(f"{name}  {weapon['name']}", out)
            self.assertIn(f"= {expect_hit[name]}", out)
            self.assertNotIn("NAT 20", out)
            q.assert_empty()

    def test_forced_crit_doubles_weapon_dice_separately(self):
        # Bram greatsword, natural 20. 2d6 becomes 4d6, each die its own roll, +4 once.
        bram = self.sheets[BRAM]
        weapon = sheet.find_weapon(bram, "greatsword")
        q, p = self._patch([20, 3, 4, 5, 6])
        with p:
            out = attack.do_attack(bram, weapon)
        self.assertIn("NAT 20", out)
        self.assertEqual(out.count("NAT 20"), 1)
        self.assertIn("CRIT", out)
        self.assertIn("4d6 [3, 4, 5, 6] +4 slashing", out)
        self.assertIn("=  22 slashing", out)
        q.assert_empty()

    def test_nat1_skips_damage(self):
        cassian = self.sheets[CASSIAN]
        weapon = sheet.find_weapon(cassian, "rapier")
        q, p = self._patch([1])
        with p:
            out = attack.do_attack(cassian, weapon)
        self.assertIn("nat 1", out)
        self.assertIn("not rolled", out)
        q.assert_empty()

    def test_sneak_attack_and_doubles_on_crit(self):
        cassian = self.sheets[CASSIAN]
        weapon = sheet.find_weapon(cassian, "rapier")
        # 20, rapier 2d8 (5, 6) +4, sneak 6d6 (3,3,3,4,4,4)
        q, p = self._patch([20, 5, 6, 3, 3, 3, 4, 4, 4])
        with p:
            out = attack.do_attack(cassian, weapon, extras=["sneak"])
        self.assertIn("NAT 20", out)
        self.assertIn("6d6 [3, 3, 3, 4, 4, 4] piercing (Sneak Attack)", out)
        # 5+6+4 + 3*3+4*3 = 15 + 21 = 36 piercing
        self.assertIn("=  36 piercing", out)
        q.assert_empty()

    def test_champion_crits_on_19(self):
        bram = self.sheets[BRAM]
        weapon = sheet.find_weapon(bram, "greatsword")
        q, p = self._patch([19, 3, 4, 5, 6])
        with p:
            out = attack.do_attack(bram, weapon)
        self.assertIn("CRIT", out)
        self.assertIn("19", out)
        self.assertIn("4d6", out)
        self.assertIn("=  22 slashing", out)
        q.assert_empty()

    def test_gwf_rerolls_ones_and_twos_on_weapon_dice_only(self):
        bram = self.sheets[BRAM]
        weapon = sheet.find_weapon(bram, "greatsword")
        # hit 8; first d6 rolls 1 then reroll 5; second d6 is 3 (kept)
        q, p = self._patch([8, 1, 5, 3])
        with p:
            out = attack.do_attack(bram, weapon)
        self.assertIn("GWF 1→5", out)
        self.assertIn("=  12 slashing", out)  # 5+3+4
        q.assert_empty()

    def test_advantage_nat20(self):
        ivo = self.sheets[IVO]
        weapon = sheet.find_weapon(ivo, "fire bolt")
        # adv 20 and 3, keep 20; crit doubles 2d10 to 4d10
        q, p = self._patch([20, 3, 2, 2, 2, 2])
        with p:
            out = attack.do_attack(ivo, weapon, mode="adv")
        self.assertIn("d20 adv [20, 3] -> 20", out)
        self.assertIn("NAT 20", out)
        self.assertIn("4d10", out)
        self.assertIn("=  8 fire", out)
        q.assert_empty()

    def test_versatile(self):
        nessa = self.sheets[NESSA]
        weapon = sheet.find_weapon(nessa, "warhammer")
        q, p = self._patch([10, 9])
        with p:
            out = attack.do_attack(nessa, weapon, versatile=True)
        self.assertIn("1d10 [9] (versatile) +2 bludgeoning", out)
        self.assertIn("=  11 bludgeoning", out)
        q.assert_empty()

    def test_save_dc_spell(self):
        ivo = self.sheets[IVO]
        weapon = sheet.find_weapon(ivo, "shatter")
        q, p = self._patch([4, 5, 6])
        with p:
            out = attack.do_attack(ivo, weapon)
        self.assertIn("Save: DC 15 CON", out)
        self.assertIn("3d8 [4, 5, 6] thunder", out)
        self.assertIn("=  15 thunder", out)
        q.assert_empty()

    def test_saves_and_checks_with_scripted_d20(self):
        bram = self.sheets[BRAM]
        q, p = self._patch([10])
        with p:
            out = savemod.do_save(bram, "dex", apply_party_bonus=True)
        self.assertIn("= 11", out)  # 10+1, bonus is 0 so no party-bonus note
        self.assertNotIn("party save bonus", out)
        q.assert_empty()

        buffed = dict(bram)
        buffed["party_save_bonus"] = 2
        q, p = self._patch([10])
        with p:
            out = savemod.do_save(buffed, "dex", apply_party_bonus=True)
        self.assertIn("= 13", out)  # 10+1+2
        self.assertIn("party save bonus +2", out)
        q.assert_empty()

        q, p = self._patch([10])
        with p:
            out = savemod.do_save(buffed, "dex", apply_party_bonus=False)
        self.assertIn("= 11", out)
        self.assertIn("party bonus off", out)
        q.assert_empty()

        cassian = self.sheets[CASSIAN]
        q, p = self._patch([10])
        with p:
            out = checkmod.do_check(cassian, "stealth")
        self.assertIn("Stealth", out)
        self.assertIn("= 20", out)  # 10+10
        self.assertIn("expertise", out)
        q.assert_empty()

    def test_bad_inputs_exit_1(self):
        cases = [
            (attack.run_cli, ["bram", "rapier"]),
            (attack.run_cli, ["nobody", "greatsword"]),
            (savemod.run_cli, ["ivo", "luck"]),
            (checkmod.run_cli, ["nessa", "cooking"]),
        ]
        for fn, argv in cases:
            buf = io.StringIO()
            with redirect_stderr(buf):
                code = fn(argv)
            self.assertEqual(code, 1, argv)
            self.assertTrue(buf.getvalue().strip(), argv)


class RunFrontDoorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.sheets = sheet.load_all()

    def test_parse_short_commands(self):
        plan = run.parse_command(["bram_attack"], self.sheets)
        self.assertEqual(plan["action"], "attack")
        self.assertEqual(plan["char"]["name"], BRAM)
        self.assertIsNone(plan["target"])

        plan = run.parse_command(["BRAM", "attack", "rapier"], self.sheets)
        self.assertEqual(plan["target"], "rapier")

        plan = run.parse_command(["nessa_save_dex", "adv"], self.sheets)
        self.assertEqual(plan["action"], "save")
        self.assertEqual(plan["target"], "dex")
        self.assertEqual(plan["mode"], "adv")

        plan = run.parse_command(["cassian_check_stealth"], self.sheets)
        self.assertEqual(plan["action"], "check")
        self.assertEqual(plan["target"], "stealth")

        plan = run.parse_command(["cassian_attack", "extra", "sneak"], self.sheets)
        self.assertEqual(plan["extras"], ["sneak"])
        self.assertIsNone(plan["target"])

        plan = run.parse_command("cassian check sleight of hand dis".split(), self.sheets)
        self.assertEqual(plan["target"], "sleight of hand")
        self.assertEqual(plan["mode"], "dis")

    def test_dispatch_list_and_errors(self):
        out = run.dispatch(["bram", "list"], self.sheets)
        self.assertIn("Greatsword", out)
        out = run.dispatch(["list"], self.sheets)
        self.assertIn("bram_attack", out)
        with self.assertRaises(sheet.SheetError):
            run.dispatch(["bram_attack_rapier"], self.sheets)

    def test_dispatch_rolls_with_scripted_dice(self):
        q = DiceQueue([12, 3, 4])  # bram default: d20, 2d6
        with patch.object(roll, "d", q):
            out = run.dispatch(["bram_attack"], self.sheets)
        self.assertIn("Bram Calder  Greatsword", out)
        self.assertIn("= 19", out)  # 12+7
        q.assert_empty()

        q = DiceQueue([9])
        with patch.object(roll, "d", q):
            out = run.dispatch(["nessa_save_wis"], self.sheets)
        self.assertIn("WIS save", out)
        self.assertIn("= 17", out)  # 9+8
        q.assert_empty()

        q = DiceQueue([4])
        with patch.object(roll, "d", q):
            out = run.dispatch(["cassian_check_stealth"], self.sheets)
        self.assertIn("= 14", out)  # 4+10
        q.assert_empty()

        q = DiceQueue([11, 5, 3, 3, 4])  # rapier d20, 1d8, sneak 3d6
        with patch.object(roll, "d", q):
            out = run.dispatch(["cassian_attack", "extra", "sneak"], self.sheets)
        self.assertIn("Sneak Attack", out)
        self.assertIn("=  19 piercing", out)  # 5+4 + 3+3+4 = 19
        q.assert_empty()

    def test_interactive_list_and_quit(self):
        out = io.StringIO()
        err = io.StringIO()
        with patch("builtins.input", side_effect=["list", "q"]):
            with redirect_stdout(out), redirect_stderr(err):
                code = run.interactive()
        self.assertEqual(code, 0)
        self.assertIn("bram_attack", out.getvalue())

    def test_main_no_args_is_interactive(self):
        with patch.object(run, "interactive", return_value=0) as mocked:
            self.assertEqual(run.main([]), 0)
            mocked.assert_called_once()

    def test_cli_entry_points(self):
        buf = io.StringIO()
        with redirect_stdout(buf):
            code = attack.run_cli(["nessa", "list"])
        self.assertEqual(code, 0)
        self.assertIn("Warhammer", buf.getvalue())
        self.assertIn("Sacred Flame", buf.getvalue())


if __name__ == "__main__":
    unittest.main(verbosity=2)
