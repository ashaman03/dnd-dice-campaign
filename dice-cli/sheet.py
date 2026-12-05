#!/usr/bin/env python3
"""Load character config sheets from characters/*.toml and match names."""
from __future__ import annotations

import re
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CHAR_DIR = ROOT / "characters"
ABILITIES = ("str", "dex", "con", "int", "wis", "cha")
SKILL_ABILITY = {
    "athletics": "str",
    "acrobatics": "dex",
    "sleight of hand": "dex",
    "stealth": "dex",
    "arcana": "int",
    "history": "int",
    "investigation": "int",
    "nature": "int",
    "religion": "int",
    "animal handling": "wis",
    "insight": "wis",
    "medicine": "wis",
    "perception": "wis",
    "survival": "wis",
    "deception": "cha",
    "intimidation": "cha",
    "performance": "cha",
    "persuasion": "cha",
}

_WS = re.compile(r"[^a-z0-9]+")


def norm(s: str) -> str:
    return _WS.sub(" ", (s or "").lower()).strip()


def tokens(s: str) -> list[str]:
    return [t for t in norm(s).split() if t]


def compact(s: str) -> str:
    return "".join(tokens(s))


class SheetError(ValueError):
    pass


def _read_toml(path: Path) -> dict:
    with path.open("rb") as f:
        data = tomllib.load(f)
    data["_path"] = str(path)
    data["_id"] = path.stem.lower()
    return data


def list_paths() -> list[Path]:
    return sorted(CHAR_DIR.glob("*.toml"))


def load_all() -> dict[str, dict]:
    out = {}
    for path in list_paths():
        data = _read_toml(path)
        name = data.get("name") or path.stem
        out[name] = data
    if not out:
        raise SheetError(f"No character sheets in {CHAR_DIR}")
    return out


def _candidates(query: str, items: list[tuple[str, object]]) -> list[object]:
    """items is list of (label, value). Prefer exact / alias / unique substring."""
    q = norm(query)
    qc = compact(query)
    if not q:
        return []
    exact, alias, prefix, contains, allc = [], [], [], [], []
    for label, value in items:
        labels = [label]
        if isinstance(value, dict):
            labels.extend(value.get("aliases") or [])
        scored = []
        for lab in labels:
            ln, lc = norm(lab), compact(lab)
            if q == ln or qc == lc:
                exact.append(value)
                break
            if q == ln or qc == lc or q == norm(lab):
                alias.append(value)
                break
            if ln.startswith(q) or lc.startswith(qc) or q.startswith(ln):
                prefix.append(value)
            elif q in ln or qc in lc or ln in q or qc and qc in lc:
                contains.append(value)
            scored.append((ln, lc))
        else:
            allc.append(value)
    # unique in order of quality, de-dupe by id
    def dedupe(seq):
        out = []
        for v in seq:
            if any(v is x or v == x for x in out):
                continue
            out.append(v)
        return out

    for group in (exact, alias, prefix, contains):
        group = dedupe(group)
        if len(group) == 1:
            return group
        if len(group) > 1:
            return group
    return []


def find_character(query: str, sheets: dict[str, dict] | None = None) -> dict:
    sheets = sheets if sheets is not None else load_all()
    items = []
    for name, data in sheets.items():
        items.append((name, data))
        items.append((data.get("_id", name), data))
        for a in data.get("aliases") or []:
            items.append((a, data))
    hits = _candidates(query, items)
    if len(hits) == 1:
        return hits[0]
    names = ", ".join(sorted(sheets))
    if not hits:
        raise SheetError(f"No character matching '{query}'. Known: {names}.")
    labels = ", ".join(sorted({h["name"] for h in hits}))
    raise SheetError(f"'{query}' is ambiguous ({labels}). Be more specific.")


def weapons(char: dict) -> list[dict]:
    return list(char.get("weapons") or [])


def default_weapon(char: dict) -> dict:
    ws = weapons(char)
    if not ws:
        raise SheetError(f"{char.get('name')} has no weapons in the sheet.")
    return ws[0]


def _weapon_labels(w: dict) -> list[str]:
    labels = [w.get("name") or ""]
    labels.extend(w.get("aliases") or [])
    return [x for x in labels if x]


def find_weapon(char: dict, query: str | None) -> dict:
    if not query:
        return default_weapon(char)
    items = []
    for w in weapons(char):
        for lab in _weapon_labels(w):
            items.append((lab, w))
    hits = _candidates(query, items)
    names = ", ".join(w.get("name", "?") for w in weapons(char))
    who = char.get("name")
    if len(hits) == 1:
        return hits[0]
    if not hits:
        raise SheetError(f"No weapon matching '{query}' for {who}. Weapons: {names}.")
    labels = ", ".join(w.get("name", "?") for w in hits)
    raise SheetError(f"'{query}' is ambiguous for {who} ({labels}). Be more specific.")


def find_ability(query: str) -> str:
    q = compact(query)
    aliases = {
        "str": "str", "strength": "str",
        "dex": "dex", "dexterity": "dex",
        "con": "con", "constitution": "con",
        "int": "int", "intelligence": "int",
        "wis": "wis", "wisdom": "wis",
        "cha": "cha", "charisma": "cha",
    }
    if q in aliases:
        return aliases[q]
    raise SheetError(f"No ability matching '{query}'. Use str, dex, con, int, wis, or cha.")


def find_skill(char: dict, query: str) -> tuple[str, dict]:
    skills = char.get("skills") or {}
    items = []
    for key, data in skills.items():
        label = key.replace("_", " ")
        items.append((label, (key, data)))
        items.append((key, (key, data)))
        for a in (data.get("aliases") or [] if isinstance(data, dict) else []):
            items.append((a, (key, data)))
    # also accept bare ability names as a check of that ability
    hits = _candidates(query, items)
    if len(hits) == 1:
        return hits[0]
    # ability check fallback
    try:
        ab = find_ability(query)
        return ab, {"ability": ab, "bonus": ability_mod(char, ab), "proficient": False, "_ability_check": True}
    except SheetError:
        pass
    names = ", ".join(k.replace("_", " ") for k in skills)
    if not hits:
        raise SheetError(f"No skill matching '{query}' for {char.get('name')}. Skills: {names}.")
    labels = ", ".join(h[0].replace("_", " ") for h in hits)
    raise SheetError(f"'{query}' is ambiguous ({labels}). Be more specific.")


def ability_mod(char: dict, ability: str) -> int:
    ab = (char.get("abilities") or {}).get(ability) or {}
    if "mod" in ab and ab["mod"] != "TODO":
        return int(ab["mod"])
    if "score" in ab and ab["score"] != "TODO":
        return (int(ab["score"]) - 10) // 2
    raise SheetError(f"{char.get('name')} is missing {ability} (TODO).")


def save_info(char: dict, ability: str, apply_party_bonus: bool = True) -> dict:
    saves = char.get("saving_throws") or {}
    entry = saves.get(ability) or {}
    if "bonus" not in entry or entry["bonus"] == "TODO":
        raise SheetError(f"{char.get('name')} has no {ability} save bonus (TODO).")
    bonus = int(entry["bonus"])
    party_bonus = int(char.get("party_save_bonus") or 0)
    applied = 0
    if apply_party_bonus and party_bonus:
        applied = party_bonus
        bonus += applied
    return {
        "ability": ability,
        "bonus": bonus,
        "base": int(entry["bonus"]),
        "proficient": bool(entry.get("proficient")),
        "party_bonus_applied": applied,
        "notes": entry.get("notes") or "",
    }


def skill_info(char: dict, query: str) -> dict:
    key, data = find_skill(char, query)
    if data.get("_ability_check"):
        return {
            "name": key,
            "bonus": int(data["bonus"]),
            "proficient": False,
            "ability": data["ability"],
            "ability_check": True,
        }
    if "bonus" not in data or data["bonus"] == "TODO":
        raise SheetError(f"{char.get('name')} has no {key} bonus (TODO).")
    return {
        "name": key.replace("_", " "),
        "bonus": int(data["bonus"]),
        "proficient": bool(data.get("proficient")),
        "expertise": bool(data.get("expertise")),
        "ability": data.get("ability") or SKILL_ABILITY.get(key.replace("_", " "), ""),
        "ability_check": False,
    }


def format_bonus(n: int) -> str:
    return f"+{n}" if n >= 0 else str(n)


def parse_dice(expr: str) -> tuple[int, int]:
    """Return (count, sides) from '1d8' or 'd6' or '4d10'."""
    m = re.fullmatch(r"(\d*)d(\d+)", (expr or "").strip().lower())
    if not m:
        raise SheetError(f"Can't read damage dice '{expr}'. Use something like 1d8 or 4d10.")
    return int(m.group(1) or 1), int(m.group(2))
