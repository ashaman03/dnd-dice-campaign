#!/usr/bin/env python3
"""Roll a skill or ability check from a character sheet.

Usage:
  check.py <character> <skill or ability> [adv|dis]

  Skills: athletics, perception, ... (spaces or underscores are fine)
  Abilities: str, dex, con, int, wis, cha  — rolls a plain ability check.
  party_save_bonus does not apply to checks.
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


def do_check(char: dict, query: str, mode: str | None = None) -> str:
    who = char["name"]
    info = sheet.skill_info(char, query)
    bonus = info["bonus"]
    expr = f"d20{bonus:+d}" if bonus != 0 else "d20"
    total, detail = roll.roll(expr, mode if mode in ("adv", "dis") else None)
    if info.get("ability_check"):
        label = f"{info['name'].upper()} check"
        tag = "ability check"
    else:
        label = info["name"].title() if info["name"] != "sleight of hand" else "Sleight of Hand"
        if info.get("expertise"):
            tag = "expertise"
        elif info["proficient"]:
            tag = "proficient"
        else:
            tag = "not proficient"
        if info.get("ability"):
            tag += f", {info['ability'].upper()}"
    line = f"{who}  {label}\n  {detail} = {total}  ({tag})"
    import re
    m = re.search(r"-> (\d+)", detail) or re.search(r"\[(\d+)\]", detail)
    if m:
        face = int(m.group(1))
        if face == 20:
            line += "  NAT 20!"
        elif face == 1:
            line += "  nat 1"
    return line


def run_cli(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="check.py", description="Roll a skill or ability check.")
    p.add_argument("character")
    p.add_argument("skill")
    p.add_argument("mode", nargs="?", default=None)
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
        print(do_check(char, args.skill, mode=mode))
        return 0
    except (sheet.SheetError, ValueError) as e:
        print(e, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(run_cli())
