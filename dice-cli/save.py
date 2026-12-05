#!/usr/bin/env python3
"""Roll a saving throw from a character sheet.

Usage:
  save.py <character> <ability> [adv|dis] [--no-party-bonus]

  ability is str, dex, con, int, wis, or cha (or the full name).
  If a sheet sets party_save_bonus (for example a paladin aura), that bonus
  is included by default. Pass --no-party-bonus to roll without it.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import roll
import sheet


def do_save(char: dict, ability: str, mode: str | None = None, apply_party_bonus: bool = True) -> str:
    who = char["name"]
    info = sheet.save_info(char, ability, apply_party_bonus=apply_party_bonus)
    bonus = info["bonus"]
    expr = f"d20{bonus:+d}" if bonus != 0 else "d20"
    total, detail = roll.roll(expr, mode if mode in ("adv", "dis") else None)
    prof = "proficient" if info["proficient"] else "not proficient"
    bits = [f"{who}  {ability.upper()} save", f"  {detail} = {total}  ({prof}"]
    if info["party_bonus_applied"]:
        bits[-1] += f", includes party save bonus {info['party_bonus_applied']:+d}"
    elif char.get("party_save_bonus") and not apply_party_bonus:
        bits[-1] += ", party bonus off"
    bits[-1] += ")"
    # Flag nat 20 / nat 1 on the d20 face
    import re
    m = re.search(r"-> (\d+)", detail) or re.search(r"\[(\d+)\]", detail)
    if m:
        face = int(m.group(1))
        if face == 20:
            bits[-1] += "  NAT 20!"
        elif face == 1:
            bits[-1] += "  nat 1"
    return "\n".join([bits[0], "  " + " ".join(bits[1:]).strip() if False else bits[1]])


def run_cli(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="save.py", description="Roll a saving throw.")
    p.add_argument("character")
    p.add_argument("ability")
    p.add_argument("mode", nargs="?", default=None)
    p.add_argument("--no-party-bonus", action="store_true", help="Do not add party_save_bonus from the sheet")
    try:
        args = p.parse_args(argv)
        mode = args.mode.lower() if args.mode else None
        if mode in ("advantage", "adv"):
            mode = "adv"
        elif mode in ("disadvantage", "dis"):
            mode = "dis"
        elif mode:
            p.error(f"Unknown mode '{args.mode}'. Use adv or dis.")
        char = sheet.find_character(args.character)
        ability = sheet.find_ability(args.ability)
        print(do_save(char, ability, mode=mode, apply_party_bonus=not args.no_party_bonus))
        return 0
    except (sheet.SheetError, ValueError) as e:
        print(e, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(run_cli())
