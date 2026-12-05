#!/usr/bin/env python3
"""Simple dice roller. Usage:
  roll.py d20            one d20
  roll.py 2d6+3          two d6 plus 3
  roll.py d20 adv        advantage (roll 2, keep high)   | dis = disadvantage
  roll.py 4d6kh3         roll 4, keep highest 3 (stat rolls)
Uses the OS secure random source, so every roll is independent and fair."""
import re, secrets, sys

DIE = re.compile(r"^(\d*)d(\d+)(?:kh(\d+))?([+-]\d+)?$", re.I)

def d(sides):
    return secrets.randbelow(sides) + 1

def roll(expr, mode=None):
    m = DIE.match(expr.strip())
    if not m:
        raise ValueError(f"Can't read '{expr}'. Try d20, 2d6+3, or 4d6kh3.")
    n = int(m.group(1) or 1); sides = int(m.group(2))
    keep = int(m.group(3)) if m.group(3) else None; mod = int(m.group(4) or 0)
    if not (1 <= n <= 100 and 2 <= sides <= 1000):
        raise ValueError("Keep it to 1-100 dice with 2-1000 sides.")
    if mode in ("adv", "dis") and n == 1 and sides == 20:
        a, b = d(20), d(20)
        pick = max(a, b) if mode == "adv" else min(a, b)
        return pick + mod, f"d20 {mode} [{a}, {b}] -> {pick}" + (f" {mod:+d}" if mod else "")
    rolls = [d(sides) for _ in range(n)]
    kept = sorted(rolls, reverse=True)[:keep] if keep else rolls
    total = sum(kept) + mod
    detail = f"{expr} {rolls}" + (f" keep {kept}" if keep else "") + (f" {mod:+d}" if mod else "")
    if n == 1 and sides == 20 and rolls[0] in (1, 20):
        detail += "  NAT 20!" if rolls[0] == 20 else "  nat 1"
    return total, detail

if __name__ == "__main__":
    args = sys.argv[1:] or ["d20"]
    mode = args[1].lower() if len(args) > 1 else None
    try:
        total, detail = roll(args[0], mode)
        print(f"{detail} = {total}")
    except ValueError as e:
        print(e); sys.exit(1)
