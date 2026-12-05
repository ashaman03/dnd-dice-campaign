#!/usr/bin/env python3
"""Roll an attack (or a save-DC spell) from a character sheet.

Usage:
  attack.py <character> <weapon> [adv|dis] [--extra NAME]... [--versatile] [--crit]
  attack.py <character> list
  attack.py <character>            # same as list

  --extra quarry   optional extra dice on the sheet (repeatable)
  --extra gwm      Great Weapon Master (-5 to hit, +10 damage) if the weapon allows it
  --versatile      use the weapon's versatile dice (e.g. 1d8 instead of 1d6)
  --crit           treat the attack as a crit (for tests); a natural 20 already crits

Natural 20 is a crit for everyone. Damage dice are doubled and every die is
rolled separately. A natural 1 is a miss and damage is not rolled.
"""
from __future__ import annotations

import argparse
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import roll
import sheet


def _is_todo(v) -> bool:
    return v is None or (isinstance(v, str) and v.strip().upper() == "TODO") or v == ""


def _natural_d20(detail: str, total: int, mod: int) -> int:
    m = __import__("re").search(r"-> (\d+)", detail)
    if m:
        return int(m.group(1))
    m = __import__("re").search(r"\[(\d+)\]", detail)
    if m:
        return int(m.group(1))
    return total - mod


def _match_extra(weapon: dict, query: str) -> dict:
    extras = list(weapon.get("extras") or [])
    items = []
    for ex in extras:
        items.append((ex.get("id") or "", ex))
        items.append((ex.get("name") or "", ex))
        for a in ex.get("aliases") or []:
            items.append((a, ex))
    hits = sheet._candidates(query, items)
    names = ", ".join(filter(None, (ex.get("id") or ex.get("name") for ex in extras))) or "(none)"
    if len(hits) == 1:
        return hits[0]
    if not hits:
        raise sheet.SheetError(
            f"No extra matching '{query}' on {weapon.get('name')}. Options: {names}."
        )
    labels = ", ".join(ex.get("id") or ex.get("name") or "?" for ex in hits)
    raise sheet.SheetError(f"'{query}' is ambiguous ({labels}). Be more specific.")


def _resolve_extras(weapon: dict, requested: list[str]) -> list[dict]:
    chosen = []
    seen = set()
    for q in requested:
        ex = _match_extra(weapon, q)
        key = ex.get("id") or ex.get("name")
        if key in seen:
            continue
        seen.add(key)
        chosen.append(ex)
    return chosen


def _active_extras(weapon: dict, requested: list[str], is_crit: bool, is_nat20: bool = False) -> list[dict]:
    chosen = _resolve_extras(weapon, requested)
    chosen_ids = {ex.get("id") for ex in chosen}
    # quarry and quarry_big shouldn't both apply
    if "quarry" in chosen_ids and "quarry_big" in chosen_ids:
        chosen = [ex for ex in chosen if ex.get("id") != "quarry"]
    out = []
    for ex in list(weapon.get("extras") or []):
        when = (ex.get("when") or "optional").lower()
        eid = ex.get("id")
        if when == "always":
            out.append(ex)
        elif when in ("nat20", "nat_20") and is_nat20:
            out.append(ex)
        elif when == "crit" and is_crit:
            out.append(ex)
        elif when == "optional" and eid in chosen_ids:
            out.append(ex)
        elif when == "optional" and (ex.get("name") or "") in chosen_ids:
            out.append(ex)
    return out


def _crit_floor(weapon: dict, active: list[dict]) -> int:
    floor = int(weapon.get("crit_range") or 20)
    for ex in active:
        if ex.get("crit_range"):
            floor = min(floor, int(ex["crit_range"]))
    return floor


def _roll_pool(count: int, sides: int, gwf: bool = False) -> tuple[list[int], list[str]]:
    faces, notes = [], []
    for _ in range(count):
        face = roll.d(sides)
        if gwf and face <= 2:
            new = roll.d(sides)
            notes.append(f"{face}→{new}")
            faces.append(new)
        else:
            faces.append(face)
    return faces, notes


def _fmt_faces(faces: list[int], gwf_notes: list[str] | None = None) -> str:
    body = ", ".join(str(x) for x in faces)
    if gwf_notes:
        return f"[{body}] GWF {', '.join(gwf_notes)}"
    return f"[{body}]"


def _todo_damage_line(weapon: dict) -> str:
    typ = weapon.get("damage_type") or ""
    return f"  Dmg:  TODO (damage dice are not in the sheet{', ' + typ if typ else ''})"


def format_weapon_line(w: dict) -> str:
    kind = (w.get("kind") or "attack").lower()
    name = w.get("name") or "?"
    bits = [f"  {name}"]
    if kind == "save":
        bits.append(f"DC {w.get('save_dc', '?')} {(w.get('save_ability') or '').upper()} save")
    else:
        atk = w.get("attack_bonus")
        if not _is_todo(atk):
            bits.append(f"{sheet.format_bonus(int(atk))} to hit")
    dice = w.get("damage_dice")
    mod = w.get("damage_modifier")
    typ = w.get("damage_type") or ""
    if _is_todo(dice):
        bits.append("damage TODO")
    else:
        dmg = str(dice)
        if not _is_todo(mod) and int(mod) != 0:
            dmg += f"{int(mod):+d}"
        if typ:
            dmg += f" {typ}"
        bits.append(dmg)
    always = []
    optional = []
    for ex in w.get("extras") or []:
        when = (ex.get("when") or "optional").lower()
        label = ex.get("id") or ex.get("name")
        piece = label
        if ex.get("dice"):
            piece = f"{label} {ex['dice']}"
        elif ex.get("flat"):
            piece = f"{label} {int(ex['flat']):+d}"
        if when == "always":
            always.append(piece)
        elif when == "optional":
            optional.append(piece)
    if always:
        bits.append("+ " + ", ".join(always) + " (always)")
    if optional:
        bits.append("optional: " + ", ".join(optional))
    if w.get("qty") == 0:
        bits.append("qty 0")
    if w.get("range"):
        bits.append(str(w["range"]))
    return "  ".join(bits[:2]) + ("  —  " + " · ".join(bits[2:]) if len(bits) > 2 else "")


def list_weapons(char: dict) -> str:
    who = char["name"]
    lines = [f"{who} weapons and spells:"]
    for w in sheet.weapons(char):
        prefix = "  (default) " if w is sheet.weapons(char)[0] or w == sheet.default_weapon(char) else "            "
        # first weapon is default
        lines.append(prefix.replace("(default) ", "(default) " if w == sheet.default_weapon(char) else "           ") + format_weapon_line(w).lstrip())
    # fix first-line default marker more simply
    lines = [f"{who} weapons and spells:"]
    for i, w in enumerate(sheet.weapons(char)):
        mark = "(default) " if i == 0 else "          "
        lines.append("  " + mark + format_weapon_line(w).lstrip())
    return "\n".join(lines)


def resolve_damage_dice(weapon: dict, active: list[dict], versatile: bool) -> tuple[str | None, str]:
    """Return (dice expr or None if TODO, note about replacements)."""
    note = ""
    dice = weapon.get("damage_dice")
    for ex in active:
        if ex.get("replace_dice"):
            dice = ex["replace_dice"]
            note = f" ({ex.get('name') or ex.get('id')}: {dice})"
    if versatile and weapon.get("versatile") and not any(ex.get("replace_dice") for ex in active):
        dice = weapon["versatile"]
        note = " (versatile)"
    if _is_todo(dice):
        return None, ""
    return str(dice), note


def do_attack(
    char: dict,
    weapon: dict,
    mode: str | None = None,
    extras: list[str] | None = None,
    versatile: bool = False,
    force_crit: bool = False,
) -> str:
    who = char["name"]
    wname = weapon.get("name") or "weapon"
    kind = (weapon.get("kind") or "attack").lower()
    extras = extras or []
    lines = [f"{who}  {wname}" + (f"  ({mode})" if mode in ("adv", "dis") else "")]

    if kind == "save":
        dc = weapon.get("save_dc", "?")
        ab = (weapon.get("save_ability") or "").upper()
        lines.append(f"  Save: DC {dc} {ab}")
        dmg_line = _damage_block(weapon, extras, versatile, is_crit=False, skip_attack_mods=True)
        lines.extend(dmg_line)
        return "\n".join(lines)

    atk = weapon.get("attack_bonus")
    if _is_todo(atk):
        raise sheet.SheetError(f"{wname} has no attack bonus (TODO).")
    atk = int(atk)

    # GWM and other attack_mod extras need to be known before the roll, so
    # resolve optional extras first (crit-only extras do not change to-hit).
    pre = _resolve_extras(weapon, extras)
    for ex in pre:
        if ex.get("attack_mod"):
            atk += int(ex["attack_mod"])

    expr = f"d20{atk:+d}" if atk != 0 else "d20"
    total, detail = roll.roll(expr, mode if mode in ("adv", "dis") else None)
    import re
    # Use the kept d20 face (adv/dis keeps the number after '->').
    natural = total - atk
    m = re.search(r"-> (\d+)", detail)
    if m:
        natural = int(m.group(1))
    else:
        m = re.search(r"\[(\d+)\]", detail)
        if m:
            natural = int(m.group(1))
    # roll.py already tags NAT 20 / nat 1 on a straight d20; we'll add our own flag.
    detail = re.sub(r"\s+NAT 20!", "", detail)
    detail = re.sub(r"\s+nat 1\b", "", detail)

    # Quarry (etc.) can widen crit range even before we know if we crit; those
    # extras are optional and already in `pre`.
    crit_floor = int(weapon.get("crit_range") or 20)
    for ex in pre:
        if ex.get("crit_range"):
            crit_floor = min(crit_floor, int(ex["crit_range"]))

    is_crit = force_crit or natural >= crit_floor
    is_fumble = natural == 1 and not force_crit

    flag = ""
    if is_fumble:
        flag = "  nat 1  (miss)"
    elif is_crit and natural == 20:
        flag = "  NAT 20!  CRIT"
    elif is_crit:
        flag = f"  CRIT ({natural} in crit range {crit_floor}-20)"

    gwm_note = ""
    if any(ex.get("id") == "gwm" or (ex.get("attack_mod") and ex.get("id") == "gwm") for ex in pre):
        gwm_note = "  incl. GWM -5"
    elif any(ex.get("attack_mod") for ex in pre):
        gwm_note = "  incl. attack modifier"

    lines.append(f"  Hit:  {detail} = {total}{flag}{gwm_note}")

    if is_fumble:
        lines.append("  Dmg:  (not rolled — natural 1)")
        return "\n".join(lines)

    lines.extend(_damage_block(weapon, extras, versatile, is_crit=is_crit, skip_attack_mods=False, is_nat20=(natural == 20)))
    if is_crit and natural == 20 and any(
        (ex.get("id") == "vorpal") for ex in (weapon.get("extras") or [])
    ):
        lines.append("  (Nat 20 beheads a creature with a head; the 6d8 is if it can't be beheaded.)")
    return "\n".join(lines)


def _damage_block(
    weapon: dict,
    requested: list[str],
    versatile: bool,
    is_crit: bool,
    skip_attack_mods: bool,
    is_nat20: bool = False,
) -> list[str]:
    active = _active_extras(weapon, requested, is_crit=is_crit, is_nat20=is_nat20)
    dice_expr, dice_note = resolve_damage_dice(weapon, active, versatile)
    if dice_expr is None:
        return [_todo_damage_line(weapon)]

    try:
        count, sides = sheet.parse_dice(dice_expr)
    except sheet.SheetError as e:
        return [f"  Dmg:  {e}"]

    gwf = bool(weapon.get("gwf"))
    roll_count = count * (2 if is_crit else 1)
    faces, gwf_notes = _roll_pool(roll_count, sides, gwf=gwf)
    weapon_total = sum(faces)

    mod = weapon.get("damage_modifier")
    if _is_todo(mod):
        mod_val = None
    else:
        mod_val = int(mod)

    typ = weapon.get("damage_type") or "damage"
    parts = []
    totals = defaultdict(int)

    dice_label = f"{roll_count}d{sides}" if (is_crit or roll_count != count) else dice_expr
    if is_crit and roll_count == count * 2:
        dice_label = f"{roll_count}d{sides}"
    part = f"{dice_label} {_fmt_faces(faces, gwf_notes)}"
    if dice_note:
        part += dice_note
    if mod_val:
        part += f" {mod_val:+d}"
        weapon_total += mod_val
    part += f" {typ}"
    parts.append(part)
    totals[typ] += weapon_total

    extra_notes = []
    for ex in active:
        if skip_attack_mods and ex.get("attack_mod") and not ex.get("dice") and not ex.get("flat"):
            continue
        etyp = ex.get("damage_type") or typ
        label = ex.get("name") or ex.get("id") or "extra"
        # replace_dice already applied to the main pool
        if ex.get("replace_dice") and not ex.get("dice") and not ex.get("flat"):
            continue
        if ex.get("dice"):
            if _is_todo(ex.get("dice")):
                extra_notes.append(f"{label} damage TODO")
                continue
            n, s = sheet.parse_dice(str(ex["dice"]))
            # double on crit unless double = false (vorpal rider is already crit-only)
            do_double = is_crit and (ex.get("double", True) is not False)
            n_roll = n * (2 if do_double else 1)
            # GWF is weapon dice only, not extra dice
            efaces, _ = _roll_pool(n_roll, s, gwf=False)
            etot = sum(efaces)
            parts.append(f"{n_roll}d{s} {_fmt_faces(efaces)} {etyp} ({label})")
            totals[etyp] += etot
        if ex.get("flat"):
            flat = int(ex["flat"])
            parts.append(f"{flat:+d} {etyp} ({label})")
            totals[etyp] += flat

    total_bits = [f"{amt} {t}" for t, amt in totals.items()]
    crit_tag = "  (crit, dice doubled)" if is_crit else ""
    lines = [f"  Dmg:  {' + '.join(parts)}  =  {' + '.join(total_bits)}{crit_tag}"]
    lines.extend(f"        {n}" for n in extra_notes)
    return lines


def parse_cli(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(
        prog="attack.py",
        description="Roll an attack from a character sheet.",
        add_help=True,
    )
    p.add_argument("character", help="Character name (bram, nessa, cassian, ivo)")
    p.add_argument("weapon", nargs="?", default=None, help="Weapon or spell name, or 'list'")
    p.add_argument("mode", nargs="?", default=None, help="adv or dis")
    p.add_argument("--extra", action="append", default=[], help="Optional extra dice (repeatable)")
    p.add_argument("--versatile", action="store_true", help="Use versatile damage dice")
    p.add_argument("--crit", action="store_true", help="Force a crit (also happens on a natural 20)")
    args = p.parse_args(argv)

    # Allow: attack.py bram list / attack.py bram greatsword adv / attack.py bram adv
    # and extras written as bare words after the weapon (handled in run.py mostly).
    if args.weapon and args.weapon.lower() in ("adv", "dis") and not args.mode:
        args.mode, args.weapon = args.weapon.lower(), None
    if args.mode and args.mode.lower() in ("adv", "advantage"):
        args.mode = "adv"
    elif args.mode and args.mode.lower() in ("dis", "disadvantage"):
        args.mode = "dis"
    elif args.mode and args.mode.lower() in ("list", "ls"):
        # attack.py bram greatsword list  is nonsense; ignore
        pass
    elif args.mode and args.mode.lower() not in ("adv", "dis"):
        # maybe the user swapped flags; if weapon is list-like we already handled
        if args.mode.lower() not in ("list", "ls"):
            p.error(f"Unknown mode '{args.mode}'. Use adv or dis.")
    return args


def run_cli(argv: list[str] | None = None) -> int:
    try:
        args = parse_cli(argv)
        char = sheet.find_character(args.character)
        if args.weapon is None or args.weapon.lower() in ("list", "ls"):
            print(list_weapons(char))
            return 0
        weapon = sheet.find_weapon(char, args.weapon)
        print(
            do_attack(
                char,
                weapon,
                mode=args.mode,
                extras=args.extra,
                versatile=args.versatile,
                force_crit=args.crit,
            )
        )
        return 0
    except (sheet.SheetError, ValueError) as e:
        print(e, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(run_cli())
