#!/usr/bin/env python3
"""Front door for the dice tools.

Short commands, spaces or underscores, case-insensitive:

  run.py bram_attack                 # default / first weapon
  run.py bram_attack_greatsword
  run.py cassian_attack_rapier adv
  run.py nessa_save_dex
  run.py cassian_check_stealth dis
  run.py cassian_attack extra sneak
  run.py ivo_attack_fire_bolt
  run.py bram list                   # list that character's weapons
  run.py list                        # list every command

Run with no arguments for an interactive prompt. Type a command, `list`, or `q`.
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import attack
import check as checkmod
import save as savemod
import sheet

ACTIONS = ("attack", "save", "check", "list")
MODES = {"adv": "adv", "advantage": "adv", "dis": "dis", "disadvantage": "dis"}
FLAG_WORDS = {
    "versatile": "versatile",
    "crit": "crit",
    "no_party_bonus": "no_party_bonus",
    "nopartybonus": "no_party_bonus",
    "no-party-bonus": "no_party_bonus",
    "no_bonus": "no_party_bonus",
    "no-bonus": "no_party_bonus",
}


def _help_text(sheets: dict[str, dict] | None = None) -> str:
    sheets = sheets if sheets is not None else sheet.load_all()
    lines = [
        "Commands (spaces or underscores; case does not matter):",
        "  <name>_attack                  default weapon",
        "  <name>_attack_<weapon>         named weapon (fuzzy)",
        "  <name>_save_<ability>          str dex con int wis cha",
        "  <name>_check_<skill>           e.g. cassian_check_stealth",
        "  <name> list                    weapons on that sheet",
        "  list                           this list",
        "Optional after any roll: adv | dis, extra <name>, versatile, crit, no-party-bonus",
        "",
    ]
    preferred = ("Bram Calder", "Nessa Quill", "Cassian Reed", "Ivo Thorn")
    names = [n for n in preferred if n in sheets] + [n for n in sheets if n not in preferred]
    for name in names:
        char = sheets.get(name)
        if not char:
            continue
        klass = char.get("class") or ""
        ac = char.get("ac", "?")
        hp = char.get("hp_max", "?")
        lines.append(f"{name}  ({klass})  AC {ac}  HP {hp}")
        weapons = []
        for i, w in enumerate(sheet.weapons(char)):
            tag = w["name"]
            if i == 0:
                tag += " [default]"
            weapons.append(tag)
        lines.append("  attack:  " + ", ".join(weapons))
        lines.append("  save:    str, dex, con, int, wis, cha")
        prof = [k.replace("_", " ") for k, v in (char.get("skills") or {}).items() if v.get("proficient")]
        lines.append("  check:   any skill" + (f" (proficient: {', '.join(prof)})" if prof else ""))
        extra_ids = []
        for w in sheet.weapons(char):
            for ex in w.get("extras") or []:
                if (ex.get("when") or "optional").lower() == "optional" and ex.get("id"):
                    if ex["id"] not in extra_ids:
                        extra_ids.append(ex["id"])
        if extra_ids:
            lines.append("  extras:  " + ", ".join(extra_ids))
        lines.append("")
    lines.append("Examples:  bram_attack   |   nessa save dex adv   |   cassian_attack extra sneak")
    lines.append("Interactive: type a command, list, or q to quit.")
    return "\n".join(lines)


def _character_names(sheets: dict[str, dict]) -> list[str]:
    names = []
    for name, data in sheets.items():
        names.append(name)
        names.append(data.get("_id") or name)
        names.extend(data.get("aliases") or [])
    # Longer names first so "staff" cannot steal a prefix it shouldn't.
    return sorted({n for n in names if n}, key=lambda s: -len(s))


def _split_combined(tok: str, sheets: dict[str, dict]) -> list[str]:
    """bram_attack_greatsword -> [bram, attack, greatsword]. Leave unknown tokens alone."""
    low = tok.lower().replace("-", "_")
    for name in _character_names(sheets):
        n = name.lower().replace("-", "_")
        if low == n:
            return [n]
        if low.startswith(n + "_"):
            rest = low[len(n) + 1:]
            for action in ACTIONS:
                if rest == action:
                    return [n, action]
                if rest.startswith(action + "_"):
                    target = rest[len(action) + 1:].replace("_", " ")
                    return [n, action, target]
            return [n, rest.replace("_", " ")]
    return [tok]


def _tokenize(argv: list[str], sheets: dict[str, dict]) -> list[str]:
    """Split combined commands; keep extra names (divine_strike, quarry_big) intact."""
    raw: list[str] = []
    for a in argv:
        raw.extend(a.split())
    out: list[str] = []
    i = 0
    while i < len(raw):
        tok = raw[i]
        if tok.startswith("--"):
            key = tok.lower()
            if key.startswith("--extra=") or key.startswith("--extra:"):
                out.append("--extra")
                out.append(tok.split("=", 1)[-1] if "=" in tok else tok.split(":", 1)[-1])
                i += 1
                continue
            out.append(key)
            if key in ("--extra",) and i + 1 < len(raw) and not raw[i + 1].startswith("--"):
                out.append(raw[i + 1])
                i += 2
                continue
            i += 1
            continue
        if "=" in tok:
            k, v = tok.split("=", 1)
            out.append(k.lower())
            out.append(v)
            i += 1
            continue
        low = tok.lower().replace("-", "_")
        if low in FLAG_WORDS or low in MODES or low in ("extra", "list", "ls", "help", "q", "quit", "exit"):
            out.append(low)
            if low == "extra" and i + 1 < len(raw) and not raw[i + 1].startswith("--"):
                out.append(raw[i + 1])
                i += 2
                continue
            i += 1
            continue
        out.extend(_split_combined(tok, sheets))
        i += 1
    return out


def parse_command(argv: list[str], sheets: dict[str, dict] | None = None) -> dict:
    """Parse a short command into a dispatch plan. Raises SheetError / ValueError."""
    sheets = sheets if sheets is not None else sheet.load_all()
    tokens = _tokenize(argv, sheets)
    if not tokens:
        raise ValueError("No command. Try bram_attack, nessa_save_dex, list, or q.")

    if tokens[0] in ("help", "--help", "-h"):
        return {"action": "help"}
    if tokens[0] in ("list", "ls") and (len(tokens) == 1 or tokens[1] in MODES or tokens[1] in FLAG_WORDS):
        return {"action": "help"}

    # Flags and trailing extras can appear anywhere after the name; pull them out.
    mode = None
    extras: list[str] = []
    versatile = False
    force_crit = False
    no_party_bonus = False
    body = []
    i = 0
    while i < len(tokens):
        t = tokens[i].lower()
        if t in ("--adv",) or t in MODES:
            mode = MODES.get(t, "adv" if "adv" in t else "dis")
            i += 1
            continue
        if t in ("--versatile", "versatile"):
            versatile = True
            i += 1
            continue
        if t in ("--crit", "crit"):
            force_crit = True
            i += 1
            continue
        if t in ("--no-party-bonus", "--nopartybonus", "--no-bonus", "no_party_bonus",
                 "nopartybonus", "no-party-bonus", "no_bonus", "no-bonus"):
            no_party_bonus = True
            i += 1
            continue
        if t in ("--extra", "extra"):
            if i + 1 >= len(tokens):
                raise ValueError("extra needs a name, e.g. extra quarry")
            extras.append(tokens[i + 1])
            i += 2
            continue
        if t.startswith("--extra="):
            extras.append(t.split("=", 1)[1])
            i += 1
            continue
        body.append(tokens[i])
        i += 1

    if not body:
        raise ValueError("No character or action in that command.")

    # body[0] should be the character; may be followed by action and a target.
    # Character names are short (bram, nessa, cassian, ivo) and unique prefixes work.
    char = sheet.find_character(body[0], sheets)
    rest = body[1:]

    action = None
    if rest and rest[0].lower() in ACTIONS:
        action = rest[0].lower()
        rest = rest[1:]
    elif rest and rest[0].lower() in ("ls",):
        action = "list"
        rest = rest[1:]
    else:
        # bram list already handled if list was in body
        action = "attack"

    if action == "list":
        return {"action": "list", "char": char}

    target = " ".join(rest).strip() or None
    return {
        "action": action,
        "char": char,
        "target": target,
        "mode": mode,
        "extras": extras,
        "versatile": versatile,
        "force_crit": force_crit,
        "no_party_bonus": no_party_bonus,
    }


def dispatch(argv: list[str], sheets: dict[str, dict] | None = None) -> str:
    sheets = sheets if sheets is not None else sheet.load_all()
    plan = parse_command(argv, sheets)
    action = plan["action"]
    if action == "help":
        return _help_text(sheets)
    char = plan["char"]
    if action == "list":
        return attack.list_weapons(char)
    if action == "attack":
        weapon = sheet.find_weapon(char, plan.get("target"))
        return attack.do_attack(
            char,
            weapon,
            mode=plan.get("mode"),
            extras=plan.get("extras") or [],
            versatile=plan.get("versatile") or False,
            force_crit=plan.get("force_crit") or False,
        )
    if action == "save":
        if not plan.get("target"):
            raise sheet.SheetError(
                f"Which save? Try {char['name'].lower()}_save_dex (str, dex, con, int, wis, cha)."
            )
        ability = sheet.find_ability(plan["target"])
        return savemod.do_save(char, ability, mode=plan.get("mode"), apply_party_bonus=not plan.get("no_party_bonus"))
    if action == "check":
        if not plan.get("target"):
            raise sheet.SheetError(f"Which check? Try {char['name'].lower()}_check_athletics.")
        return checkmod.do_check(char, plan["target"], mode=plan.get("mode"))
    raise sheet.SheetError(f"Unknown action '{action}'.")


def interactive() -> int:
    sheets = sheet.load_all()
    print("Dice front door. Type list for commands, q to quit.")
    while True:
        try:
            line = input("dice> ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return 0
        if not line:
            continue
        if line.lower() in ("q", "quit", "exit"):
            return 0
        if line.lower() in ("list", "ls", "help", "?"):
            print(_help_text(sheets))
            continue
        try:
            print(dispatch(line.split(), sheets))
        except (sheet.SheetError, ValueError) as e:
            print(e, file=sys.stderr)
        except SystemExit as e:
            # argparse errors shouldn't kill the prompt if we get them
            if e.code not in (0, None):
                print(e, file=sys.stderr)


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv:
        return interactive()
    try:
        print(dispatch(argv))
        return 0
    except (sheet.SheetError, ValueError) as e:
        print(e, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
