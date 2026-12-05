#!/usr/bin/env python3
"""Sheet math, dice, and the sample-party log for Rollslip.

Characters come from static/party.json. Hit points, gold, and the roll log
live in the campaign directory. The demo does not call any outside tool.
"""
from __future__ import annotations

import json
import random
import re
import threading
import time
from pathlib import Path

ABILITIES = ("str", "dex", "con", "int", "wis", "cha")
SKILLS = (
    ("athletics", "str"),
    ("acrobatics", "dex"),
    ("sleight of hand", "dex"),
    ("stealth", "dex"),
    ("arcana", "int"),
    ("history", "int"),
    ("investigation", "int"),
    ("nature", "int"),
    ("religion", "int"),
    ("animal handling", "wis"),
    ("insight", "wis"),
    ("medicine", "wis"),
    ("perception", "wis"),
    ("survival", "wis"),
    ("deception", "cha"),
    ("intimidation", "cha"),
    ("performance", "cha"),
    ("persuasion", "cha"),
)
SKILL_ABILITY = dict(SKILLS)
_DICE = re.compile(
    r"^(?P<count>\d*)d(?P<sides>\d+)(?:(?P<keep>kh|kl)(?P<keep_n>\d+))?(?P<mod>[+-]\d+)?$",
    re.IGNORECASE,
)
_REFUSED = frozenset({"gm", "sealed", "npc"})


class CampaignError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


def sgn(n: int) -> str:
    return f"+{n}" if n >= 0 else str(n)


def ability_modifier(score: int) -> int:
    return (int(score) - 10) // 2


def proficiency_bonus(level: int) -> int:
    return 2 + (int(level) - 1) // 4


def skill_label(key: str) -> str:
    small = {"of": "of"}
    return " ".join(small.get(word, word.capitalize()) for word in key.split())


def parse_notation(notation: str) -> dict:
    match = _DICE.fullmatch((notation or "").strip())
    if not match:
        raise CampaignError(f"invalid dice notation {notation!r}")
    count = int(match.group("count") or "1")
    sides = int(match.group("sides"))
    keep = (match.group("keep") or "").lower() or None
    keep_n = int(match.group("keep_n")) if keep else None
    modifier = int(match.group("mod") or "0")
    if count < 1 or count > 40 or sides < 2 or sides > 100:
        raise CampaignError("that dice expression is out of range")
    if keep and (keep_n < 1 or keep_n > count):
        raise CampaignError("keep count is out of range")
    return {
        "count": count,
        "sides": sides,
        "keep": keep,
        "keep_n": keep_n,
        "modifier": modifier,
    }


def dice_faces(dice: str) -> tuple[int, int]:
    match = re.fullmatch(r"(\d*)d(\d+)", (dice or "").strip(), re.IGNORECASE)
    if not match:
        raise CampaignError(f"cannot parse damage dice {dice!r}")
    count = int(match.group(1) or "1")
    sides = int(match.group(2))
    if count < 1 or count > 40 or sides < 2 or sides > 100:
        raise CampaignError("that dice expression is out of range")
    return count, sides


def format_notation(count: int, sides: int, bonus: int) -> str:
    base = f"{count}d{sides}"
    if bonus:
        return base + sgn(bonus)
    return base


def roll_dice(notation: str, rng, adv: bool = False, dis: bool = False) -> dict:
    if adv and dis:
        raise CampaignError("cannot roll with both advantage and disadvantage")
    spec = parse_notation(notation)
    count = spec["count"]
    sides = spec["sides"]
    keep = spec["keep"]
    keep_n = spec["keep_n"]
    modifier = spec["modifier"]
    mode = "normal"
    if adv or dis:
        if not (count == 1 and sides == 20 and not keep):
            raise CampaignError("advantage and disadvantage apply to a single d20")
        count = 2
        keep = "kh" if adv else "kl"
        keep_n = 1
        mode = "advantage" if adv else "disadvantage"
    rolls = [int(rng.randint(1, sides)) for _ in range(count)]
    if keep:
        ordered = sorted(rolls, reverse=(keep == "kh"))
        kept = ordered[:keep_n]
    else:
        kept = list(rolls)
    total = sum(kept) + modifier
    d20 = kept[0] if sides == 20 and len(kept) == 1 else None
    return {
        "notation": notation.strip(),
        "mode": mode,
        "rolls": rolls,
        "kept": kept,
        "modifier": modifier,
        "total": total,
        "d20": d20,
        "nat20": d20 == 20,
        "nat1": d20 == 1,
        "crit_threat": False,
    }


def _ability_for(member: dict, which: str) -> int:
    scores = member.get("abilities") or {}
    if which == "finesse":
        return max(ability_modifier(scores.get("str", 10)), ability_modifier(scores.get("dex", 10)))
    if which == "spell":
        key = member.get("spellcasting")
        if key not in ABILITIES:
            raise CampaignError(f"{member.get('name')} has no spellcasting ability")
        return ability_modifier(scores.get(key, 10))
    if which not in ABILITIES:
        raise CampaignError(f"unknown ability {which!r}")
    return ability_modifier(scores.get(which, 10))


def _damage_bonus(member: dict, raw: dict) -> int:
    mode = raw.get("dmg_mode")
    if mode is None:
        mode = "flat" if "flat_bonus" in raw else "ability"
    magic = int(raw.get("magic") or 0)
    if mode == "ability":
        return _ability_for(member, raw.get("ability") or "str") + magic
    if mode == "spell":
        return _ability_for(member, "spell") + magic + int(raw.get("extra_bonus") or 0)
    if mode == "flat":
        return int(raw.get("flat_bonus") or 0)
    raise CampaignError(f"unknown damage mode {mode!r} on {raw.get('name')}")


def _normalize_action(member: dict, raw: dict, group: str) -> dict:
    if not isinstance(raw, dict) or not raw.get("id") or not raw.get("name"):
        raise CampaignError(f"{member.get('name')} has an action without an id and a name")
    if not re.fullmatch(r"[a-z0-9-]+", raw["id"]):
        raise CampaignError(f"action id {raw['id']!r} should be lowercase words")
    roll = raw.get("roll") or "attack"
    if roll not in ("attack", "damage", "heal", "auto"):
        raise CampaignError(f"unknown roll type {roll!r} on {raw['name']}")
    level = int(member.get("level") or 1)
    bonus_prof = proficiency_bonus(level)
    magic = int(raw.get("magic") or 0)
    attack = None
    if roll == "attack":
        if raw.get("attack_mode") == "spell":
            attack = bonus_prof + _ability_for(member, "spell") + magic
        else:
            attack = bonus_prof + _ability_for(member, raw.get("ability") or "str") + magic
    dice = raw.get("dice") or ""
    dice_faces(dice)
    dmg_bonus = _damage_bonus(member, raw)
    crit_on = 20
    if group == "weapon" and roll == "attack":
        crit_on = int(member.get("crit_on") or 20)
        if crit_on < 1 or crit_on > 20:
            raise CampaignError("crit range is out of bounds")
    optional = None
    if raw.get("sneak"):
        sneak = member.get("sneak_dice") or ""
        dice_faces(sneak)
        optional = {"id": "sneak", "label": "Sneak Attack", "dice": sneak.lower()}
    extra = []
    if raw.get("gwf"):
        extra.append("Great Weapon Fighting: reroll a 1 or 2 on these weapon dice once, then keep the new roll.")
    if optional:
        extra.append(f"{optional['label']}: {optional['dice']} (doubled on a critical hit).")
    if crit_on < 20 and roll == "attack":
        extra.append(f"Improved Critical: a {crit_on} or 20 on the attack die is a critical hit if the attack hits.")
    if raw.get("note"):
        extra.append(str(raw["note"]))
    spell_dc = None
    if member.get("spellcasting"):
        spell_dc = 8 + bonus_prof + _ability_for(member, "spell")
    save = raw.get("save") or None
    out = {
        "id": raw["id"],
        "name": raw["name"],
        "atk": attack,
        "dmg_dice": dice.lower(),
        "dmg_bonus": dmg_bonus,
        "dmg_type": (raw.get("dtype") or "").lower(),
        "props": raw.get("props") or "",
        "qty": raw.get("qty"),
        "extra": extra,
        "versatile": (raw.get("versatile") or "").lower() or None,
        "gwf": bool(raw.get("gwf")),
        "optional": optional,
        "roll": roll,
        "can_crit": roll == "attack",
        "save": save,
        "dc": int(raw["dc"]) if raw.get("dc") else (spell_dc if save else None),
        "crit_on": crit_on,
        "group": group,
    }
    if out["versatile"]:
        dice_faces(out["versatile"])
    return out


def build_sheet(member: dict) -> dict:
    """Computed sheet for one raw character. Hit points are filled in later."""
    name = (member.get("name") or "").strip()
    if not name:
        raise CampaignError("a character is missing a name")
    level = int(member.get("level") or 1)
    bonus_prof = proficiency_bonus(level)
    scores = member.get("abilities") or {}
    for ability in ABILITIES:
        if ability not in scores:
            raise CampaignError(f"{name} is missing {ability}")
    prof_saves = {str(item).lower() for item in (member.get("saving_throws") or [])}
    skill_ranks = {str(key).lower(): value for key, value in (member.get("skills") or {}).items()}
    for key, rank in skill_ranks.items():
        if key not in SKILL_ABILITY:
            raise CampaignError(f"{name} has an unknown skill {key!r}")
        if rank not in ("proficient", "expertise"):
            raise CampaignError(f"{name} has a bad rank for {key}")
    item_bonus = int(member.get("save_bonus") or 0)
    item_from = member.get("save_bonus_from") or ""
    saves = []
    for ability in ABILITIES:
        base = ability_modifier(scores[ability])
        trained = ability in prof_saves
        total = base + (bonus_prof if trained else 0) + item_bonus
        parts = f"{ability.upper()} {sgn(base)}"
        if trained:
            parts += f" + prof {sgn(bonus_prof)}"
        if item_bonus:
            parts += f" + {item_from or 'item'} {sgn(item_bonus)}"
        saves.append({
            "key": ability,
            "label": ability.upper(),
            "mod": total,
            "proficient": trained,
            "parts": parts,
        })
    skills = []
    for key, ability in SKILLS:
        base = ability_modifier(scores[ability])
        rank = skill_ranks.get(key)
        mult = 2 if rank == "expertise" else 1 if rank == "proficient" else 0
        total = base + bonus_prof * mult
        if rank == "expertise":
            parts = f"{ability.upper()} {sgn(base)} + expertise {sgn(bonus_prof * 2)}"
        elif rank == "proficient":
            parts = f"{ability.upper()} {sgn(base)} + prof {sgn(bonus_prof)}"
        else:
            parts = f"{ability.upper()} {sgn(base)}"
        skills.append({
            "key": key,
            "label": skill_label(key),
            "ability": ability,
            "mod": total,
            "proficient": bool(rank),
            "expertise": rank == "expertise",
            "parts": parts,
        })
    skills.sort(key=lambda row: (not row["proficient"], row["label"]))
    ability_mods = [
        {
            "key": ability,
            "label": ability.upper(),
            "score": int(scores[ability]),
            "mod": ability_modifier(scores[ability]),
            "parts": f"{ability.upper()} {sgn(ability_modifier(scores[ability]))}",
        }
        for ability in ABILITIES
    ]
    weapons = [_normalize_action(member, raw, "weapon") for raw in (member.get("weapons") or [])]
    spells = [_normalize_action(member, raw, "spell") for raw in (member.get("spells") or [])]
    ids = [item["id"] for item in weapons + spells]
    if len(ids) != len(set(ids)):
        raise CampaignError(f"{name} has two actions with the same id")
    spell_dc = None
    spell_attack = None
    if member.get("spellcasting"):
        spell_mod = _ability_for(member, "spell")
        spell_dc = 8 + bonus_prof + spell_mod
        spell_attack = bonus_prof + spell_mod
    subclass = member.get("subclass") or ""
    klass = member.get("class_name") or "Adventurer"
    if subclass:
        klass = f"{klass} ({subclass})"
    return {
        "name": name,
        "short": member.get("short") or name.split()[0],
        "level": level,
        "klass": klass,
        "class_name": member.get("class_name") or "",
        "subclass": subclass,
        "hp_max": int(member.get("hp_max") or 1),
        "ac": member.get("ac"),
        "ac_breakdown": member.get("ac_breakdown") or "",
        "color": member.get("color") or "#d4a017",
        "features": list(member.get("features") or []),
        "slots": member.get("slots") or "",
        "reaction": member.get("reaction"),
        "weapons": weapons,
        "spells": spells,
        "saves": saves,
        "skills": skills,
        "abilities": ability_mods,
        "spell_dc": spell_dc,
        "spell_attack": spell_attack,
        "proficiency": bonus_prof,
    }


def oneliner_attack(who: str, weapon: str, rec: dict, ac=None, hit=None) -> str:
    bits = [f"{who}: {weapon} attack {rec.get('total')}"]
    if ac is not None and ac != "":
        bits.append(f"vs AC {ac}")
    else:
        bits.append("vs AC")
    if rec.get("nat20"):
        bits.append("nat 20")
    elif rec.get("nat1"):
        bits.append("nat 1")
    elif rec.get("crit_threat") and hit is True:
        bits.append("critical")
    if hit is True:
        bits.append("hit")
    elif hit is False:
        bits.append("miss")
    if rec.get("mode") and rec["mode"] != "normal":
        bits.append(rec["mode"])
    line = " ".join(bits)
    if rec.get("seq"):
        line += f" (#{rec['seq']})"
    return line


def oneliner_damage(who: str, weapon: str, rec: dict, dtype: str = "", extras: list | None = None) -> str:
    typ = f" {dtype}" if dtype else ""
    parts = [f"{rec.get('notation')} = {rec.get('total')}{typ}".rstrip()]
    ids = [f"#{rec['seq']}"] if rec.get("seq") else []
    for extra in extras or []:
        if extra.get("label"):
            parts.append(f"{extra.get('notation')} = {extra.get('total')} {extra['label']}".strip())
        else:
            bit = f"{extra.get('notation')} = {extra.get('total')}"
            if extra.get("dtype"):
                bit += f" {extra['dtype']}"
            parts.append(bit.strip())
        if extra.get("seq"):
            ids.append(f"#{extra['seq']}")
    line = f"{who}: {weapon} " + "; ".join(parts)
    if ids:
        line += " (" + ", ".join(ids) + ")"
    return line


def combine_oneliner(atk_line: str, dmg_line: str) -> str:
    """Join an attack line and a damage line into one paste-ready result."""
    attack = re.sub(r"\s*\((#[^)]+)\)\s*$", r" \1", atk_line or "")
    damage = dmg_line or ""
    damage = re.sub(r"^[^:]+:\s+\S+(?:\s+\S+)*?\s+(?=\d*d\d+)", "", damage)
    ids = re.findall(r"#\d+", attack) + re.findall(r"#\d+", damage)
    attack = re.sub(r"\s*#\d+", "", attack).strip().rstrip(",")
    damage = re.sub(r"\s*\((?:#\d+(?:,\s*)?)+\)$", "", damage)
    damage = re.sub(r"\s*#\d+", "", damage).strip()
    line = attack
    if damage:
        line = line.rstrip(",") + "; " + damage
    if ids:
        seen = []
        for item in ids:
            if item not in seen:
                seen.append(item)
        line += " (" + ", ".join(seen) + ")"
    return line


class Campaign:
    def __init__(self, campaign_dir: str | Path, party_path: str | Path):
        self.root = Path(campaign_dir).resolve()
        if any(part.lower() == "sealed" for part in self.root.parts):
            raise CampaignError("refusing a campaign path inside sealed/", 500)
        self.party_path = Path(party_path).resolve()
        if not self.party_path.is_file():
            raise CampaignError(f"party file missing: {self.party_path}", 500)
        self.state_path = self.root / "state.json"
        self.log_path = self.root / "rolllog.jsonl"
        self._lock = threading.RLock()
        self.party = self._read_party()
        self.root.mkdir(parents=True, exist_ok=True)
        if not self.log_path.exists():
            self.log_path.write_text("", encoding="utf-8")
        if not self.state_path.exists():
            self.reset()
        else:
            self.load_state()

    def _read_party(self) -> dict:
        try:
            data = json.loads(self.party_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise CampaignError("party file is not valid JSON", 500) from exc
        for key in ("today", "location", "session", "gold", "formation", "party"):
            if key not in data:
                raise CampaignError(f"party file missing {key}", 500)
        if not isinstance(data["party"], list) or not data["party"]:
            raise CampaignError("party file is missing a party list", 500)
        for raw in data["party"]:
            build_sheet(raw)
        names = [raw["name"] for raw in data["party"]]
        if len(names) != len(set(names)):
            raise CampaignError("duplicate character names", 500)
        return data

    def sheet_for(self, name: str) -> dict:
        for raw in self.party["party"]:
            if raw["name"].lower() == (name or "").strip().lower():
                return build_sheet(raw)
        raise CampaignError(f"no party member {name!r}")

    def load_state(self) -> dict:
        with self._lock:
            try:
                state = json.loads(self.state_path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as exc:
                raise CampaignError("could not read the saved party state", 500) from exc
        if not isinstance(state, dict):
            raise CampaignError("saved state is not an object", 500)
        return state

    def _write_state(self, state: dict) -> None:
        text = json.dumps(state, ensure_ascii=False, indent=2) + "\n"
        tmp = self.state_path.with_suffix(".json.tmp")
        tmp.write_text(text, encoding="utf-8")
        tmp.replace(self.state_path)

    def reset(self) -> dict:
        state = {
            "today": self.party["today"],
            "location": self.party["location"],
            "session": int(self.party["session"]),
            "gold": int(self.party["gold"]),
            "hp": {raw["name"]: int(raw["hp_max"]) for raw in self.party["party"]},
        }
        with self._lock:
            self._write_state(state)
            self.log_path.write_text("", encoding="utf-8")
        return self.snapshot()

    def require_member(self, name: str, state: dict | None = None) -> dict:
        state = state if state is not None else self.load_state()
        sheet = self.sheet_for(name)
        hp_map = state.get("hp") or {}
        if sheet["name"] not in hp_map:
            raise CampaignError(f"no saved hit points for {sheet['name']}")
        sheet["hp"] = int(hp_map[sheet["name"]])
        return sheet

    def find_action(self, who: str, action_id: str, versatile: bool = False) -> dict:
        member = self.require_member(who)
        for action in list(member["weapons"]) + list(member["spells"]):
            if action["id"] == action_id:
                action = dict(action)
                if versatile:
                    if not action.get("versatile"):
                        raise CampaignError(f"{action['name']} is not versatile")
                    action["dmg_dice"] = action["versatile"]
                    action["name"] = action["name"] + " (versatile)"
                action["_member"] = member["name"]
                action["_crit_on"] = action.get("crit_on") or 20
                return action
        raise CampaignError(f"no action {action_id!r} for {member['name']}")

    def _read_log(self) -> list[dict]:
        if not self.log_path.is_file():
            return []
        records = []
        for line in self.log_path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                records.append(json.loads(line))
            except json.JSONDecodeError as exc:
                raise CampaignError("roll log has a line that is not JSON", 500) from exc
        return records

    def _commit(self, rec: dict) -> dict:
        with self._lock:
            previous = self._read_log()
            rec = dict(rec)
            rec["seq"] = (previous[-1]["seq"] + 1) if previous else 1
            rec["ts"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
            line = json.dumps(rec, ensure_ascii=False, separators=(",", ":"))
            with self.log_path.open("a", encoding="utf-8") as handle:
                handle.write(line + "\n")
            return rec

    def roll(self, notation: str, who: str, why: str, adv: bool = False, dis: bool = False, rng=None) -> dict:
        member = self.require_member(who)
        why = " ".join((why or "").split())
        if not why or len(why) > 160:
            raise CampaignError("a short reason is required for every roll")
        rng = rng or random.SystemRandom()
        rec = roll_dice(notation, rng, adv=adv, dis=dis)
        rec["who"] = member["name"]
        rec["why"] = why
        return self._commit(rec)

    def recent_rolls(self, n: int = 15) -> list[dict]:
        n = max(1, min(int(n), 50))
        rows = self._read_log()[-n:]
        rows.reverse()
        public = []
        for rec in rows:
            public.append({
                "seq": rec.get("seq"),
                "ts": rec.get("ts"),
                "who": rec.get("who"),
                "why": rec.get("why"),
                "notation": rec.get("notation"),
                "mode": rec.get("mode"),
                "rolls": rec.get("rolls"),
                "kept": rec.get("kept"),
                "modifier": rec.get("modifier"),
                "total": rec.get("total"),
            })
        return public

    def verify_log(self) -> str:
        records = self._read_log()
        expected = None
        for rec in records:
            seq = rec.get("seq")
            if expected is None:
                expected = seq
            if seq != expected:
                raise CampaignError(f"roll log sequence jumps at #{seq}", 500)
            expected = seq + 1
            kept = rec.get("kept") or []
            modifier = int(rec.get("modifier") or 0)
            if int(rec.get("total")) != sum(int(face) for face in kept) + modifier:
                raise CampaignError(f"roll log total does not match the dice at #{seq}", 500)
        if records and records[0].get("seq") != 1:
            raise CampaignError("roll log does not start at #1", 500)
        return f"roll log: PASS ({len(records)} records)"

    def check_state(self) -> dict:
        issues = []
        state = self.load_state()
        names = [raw["name"] for raw in self.party["party"]]
        hp_map = state.get("hp") if isinstance(state.get("hp"), dict) else None
        if hp_map is None:
            issues.append("saved hit points are missing")
            hp_map = {}
        for raw in self.party["party"]:
            sheet = build_sheet(raw)
            if raw["name"] not in hp_map:
                issues.append(f"missing hit points for {raw['name']}")
                continue
            current = hp_map[raw["name"]]
            if isinstance(current, bool) or not isinstance(current, int):
                issues.append(f"hit points for {raw['name']} are not a whole number")
            elif current < 0 or current > sheet["hp_max"]:
                issues.append(f"hit points for {raw['name']} are outside 0 to {sheet['hp_max']}")
            if not sheet["weapons"] and not sheet["spells"]:
                issues.append(f"{raw['name']} has no actions")
        for name in hp_map:
            if name not in names:
                issues.append(f"saved hit points name an unknown character, {name}")
        gold = state.get("gold")
        if isinstance(gold, bool) or not isinstance(gold, int):
            issues.append("gold is not a whole number")
        elif gold < 0:
            issues.append("gold is negative")
        formation = self.party.get("formation") or {}
        placed = list(formation.get("front") or []) + list(formation.get("rear") or [])
        if sorted(placed) != sorted(names) or len(placed) != len(set(placed)):
            issues.append("formation must list each character once")
        if (formation.get("mode") or "box") != "box":
            issues.append("formation mode is not box")
        try:
            self.verify_log()
        except CampaignError as exc:
            issues.append(str(exc))
        ok = not issues
        text = "check-state: PASS" if ok else "check-state: FAIL\n" + "\n".join(f"- {item}" for item in issues)
        return {"ok": ok, "text": text, "issues": issues}

    def formation(self) -> dict:
        form = self.party["formation"]
        front = list(form.get("front") or [])
        rear = list(form.get("rear") or [])
        text = f"Box. Front: {', '.join(front)}. Rear: {', '.join(rear)}."
        return {
            "mode": form.get("mode") or "box",
            "front": front,
            "rear": rear,
            "order": list(form.get("order") or front + rear),
            "text": text,
        }

    def session_brief(self) -> str:
        state = self.load_state()
        lines = [
            f"{self.party.get('title', 'Sample party')} — session {state.get('session')}",
            f"{state.get('today')} · {state.get('location')}",
            self.party.get("blurb") or "",
            "Party:",
        ]
        for raw in self.party["party"]:
            sheet = build_sheet(raw)
            current = (state.get("hp") or {}).get(raw["name"], sheet["hp_max"])
            lines.append(f"- {sheet['name']}, {sheet['klass']} {sheet['level']}: {current}/{sheet['hp_max']} HP, AC {sheet['ac']}")
        lines.append(f"Gold: {state.get('gold')} gp")
        lines.append(self.formation()["text"])
        lines.append(self.check_state()["text"])
        return "\n".join(line for line in lines if line is not None)

    def snapshot(self) -> dict:
        state = self.load_state()
        people = []
        for raw in self.party["party"]:
            sheet = self.require_member(raw["name"], state)
            people.append(sheet)
        check = self.check_state()
        try:
            log_ok = self.verify_log()
        except CampaignError as exc:
            log_ok = str(exc)
        return {
            "title": self.party.get("title"),
            "ruleset": self.party.get("ruleset") or "D&D 5e (2014)",
            "today": state.get("today"),
            "location": state.get("location"),
            "session": state.get("session"),
            "gold": state.get("gold"),
            "party": people,
            "formation": self.formation(),
            "check_state": check,
            "session_brief": self.session_brief(),
            "rolls": self.recent_rolls(15),
            "log_ok": log_ok,
            "storage": "server",
            "demo": True,
        }

    def check_preview(self, name: str, kind: str, key: str) -> dict:
        member = self.require_member(name)
        kind = (kind or "skill").lower()
        key = (key or "").strip().lower()
        if kind == "save":
            row = next((item for item in member["saves"] if item["key"] == key), None)
            label = f"{key.upper()} save" if row else key
        elif kind == "ability":
            row = next((item for item in member["abilities"] if item["key"] == key), None)
            label = f"{key.upper()} check" if row else key
        else:
            row = next((item for item in member["skills"] if item["key"] == key), None)
            label = row["label"] if row else skill_label(key)
        if row is None:
            raise CampaignError(f"no {kind} named {key!r} on {member['name']}")
        modifier = int(row["mod"])
        notation = f"1d20{sgn(modifier)}"
        text = f"{member['name']} {label}: {sgn(modifier)} ({row['parts']}) -> roll {notation} --who {member['name']}"
        return {
            "text": text,
            "modifier": modifier,
            "notation": notation,
            "notes": [],
            "who": member["name"],
            "label": label,
        }

    def _explain_attack(self, rec: dict, weapon: dict, ac, hit) -> str:
        bits = [f"{weapon['name']}: rolled {rec.get('rolls')}"]
        if rec.get("mode") and rec["mode"] != "normal":
            bits.append(f"{rec['mode']}, kept {rec.get('kept')}")
        bits.append(f"modifier {sgn(rec.get('modifier') or 0)}, total {rec.get('total')}")
        if rec.get("nat20"):
            bits.append("Natural 20: automatic hit, and a critical hit.")
        elif rec.get("nat1"):
            bits.append("Natural 1: automatic miss.")
        elif ac is not None:
            bits.append(f"vs AC {ac}: {'HIT' if hit else 'MISS'}.")
        else:
            bits.append("Compare this total to the target's AC.")
        crit_on = int(weapon.get("crit_on") or 20)
        d20 = rec.get("d20")
        if crit_on < 20 and d20 and d20 >= crit_on and not rec.get("nat20"):
            if hit is False:
                bits.append(f"The {d20} would have been a critical hit on a hit (Champion, crit on {crit_on}–20).")
            else:
                bits.append(f"Rolled {d20}: critical hit on a hit (Champion, crit on {crit_on}–20).")
        return " ".join(bits)

    def roll_attack(self, who: str, action_id: str, ac=None, adv: bool = False, dis: bool = False, rng=None) -> dict:
        action = self.find_action(who, action_id)
        if action["roll"] != "attack" or action["atk"] is None:
            raise CampaignError(f"{action['name']} has no attack roll")
        notation = f"1d20{sgn(int(action['atk']))}"
        rec = self.roll(notation, who, f"{action['name']} attack", adv=adv, dis=dis, rng=rng)
        hit = None
        if rec.get("nat20"):
            hit = True
        elif rec.get("nat1"):
            hit = False
        elif ac is not None:
            hit = rec["total"] >= int(ac)
        crit_on = int(action.get("crit_on") or 20)
        d20 = rec.get("d20")
        rec["crit_threat"] = bool(d20 and d20 >= crit_on and not rec.get("nat1"))
        suggest_crit = bool(rec.get("nat20") or (rec["crit_threat"] and hit is not False and d20 and d20 >= crit_on))
        if rec.get("nat1"):
            suggest_crit = False
        explain = self._explain_attack(rec, action, ac, hit)
        line = oneliner_attack(rec["who"], action["name"], rec, ac=ac, hit=hit)
        return {
            "record": rec,
            "weapon": {key: value for key, value in action.items() if not key.startswith("_")},
            "hit": hit,
            "suggest_crit": suggest_crit,
            "explain": explain,
            "oneliner": line,
        }

    def _roll_pool(self, count: int, sides: int, rng, gwf: bool) -> tuple[list[int], list[dict]]:
        rolls = []
        rerolls = []
        for _ in range(count):
            face = int(rng.randint(1, sides))
            if gwf and face <= 2:
                new_face = int(rng.randint(1, sides))
                rerolls.append({"from": face, "to": new_face})
                face = new_face
            rolls.append(face)
        return rolls, rerolls

    def roll_damage(
        self,
        who: str,
        action_id: str,
        crit: bool = False,
        versatile: bool = False,
        sneak: bool = False,
        rng=None,
    ) -> dict:
        action = self.find_action(who, action_id, versatile=versatile)
        if action["roll"] == "attack" and not action["dmg_dice"]:
            raise CampaignError(f"{action['name']} has no damage dice")
        rng = rng or random.SystemRandom()
        use_crit = bool(crit) and action["can_crit"]
        count, sides = dice_faces(action["dmg_dice"])
        if use_crit:
            count *= 2
        bonus = int(action["dmg_bonus"])
        rolls, rerolls = self._roll_pool(count, sides, rng, gwf=bool(action.get("gwf")))
        notation = format_notation(count, sides, bonus)
        why = f"{action['name']} damage" + (" crit" if use_crit else "")
        if action["roll"] == "heal":
            why = f"{action['name']} healing"
        elif action["roll"] == "auto":
            why = f"{action['name']} damage"
        rec = self._commit({
            "who": self.require_member(who)["name"],
            "why": why,
            "notation": notation,
            "mode": "normal",
            "rolls": rolls,
            "kept": rolls,
            "modifier": bonus,
            "total": sum(rolls) + bonus,
            "d20": None,
            "nat20": False,
            "nat1": False,
            "gwf_rerolls": rerolls,
        })
        extras = []
        if sneak:
            if not action.get("optional"):
                raise CampaignError(f"{action['name']} has no Sneak Attack")
            sneak_count, sneak_sides = dice_faces(action["optional"]["dice"])
            if use_crit:
                sneak_count *= 2
            sneak_rolls, _ = self._roll_pool(sneak_count, sneak_sides, rng, gwf=False)
            sneak_notation = format_notation(sneak_count, sneak_sides, 0)
            extra = self._commit({
                "who": rec["who"],
                "why": f"{action['name']} Sneak Attack" + (" crit" if use_crit else ""),
                "notation": sneak_notation,
                "mode": "normal",
                "rolls": sneak_rolls,
                "kept": sneak_rolls,
                "modifier": 0,
                "total": sum(sneak_rolls),
                "d20": None,
                "nat20": False,
                "nat1": False,
            })
            extra["label"] = "Sneak Attack"
            extra["dtype"] = action.get("dmg_type") or ""
            extras.append(extra)
        gwf_note = None
        if rerolls:
            shown = ", ".join(f"{item['from']} into {item['to']}" for item in rerolls)
            gwf_note = f"Great Weapon Fighting rerolled {shown}. The new faces are the ones that count."
        explain = (
            f"{action['name']}: {notation} rolled {rolls} + modifier {sgn(bonus)} = {rec['total']}"
            f"{(' ' + action['dmg_type']) if action.get('dmg_type') else ''}."
        )
        if use_crit:
            explain += " Critical hit: the dice were doubled, and the modifier was not."
        if action["roll"] == "auto":
            explain += " This spell hits automatically, so there is no attack roll."
        if action.get("save") and action.get("dc"):
            explain += f" The target makes a DC {action['dc']} {action['save']} saving throw."
        for extra in extras:
            explain += f" {extra['label']}: {extra['notation']} = {extra['total']} (#{extra['seq']})."
        if gwf_note:
            explain += " " + gwf_note
        if action["roll"] == "heal":
            explain += " Apply it only if you want these hit points on the sheet."
        line = oneliner_damage(rec["who"], action["name"], rec, dtype=action.get("dmg_type") or "", extras=extras)
        return {
            "record": rec,
            "extras": extras,
            "weapon": {key: value for key, value in action.items() if not key.startswith("_")},
            "explain": explain,
            "oneliner": line,
            "gwf_note": gwf_note,
            "crit": use_crit,
            "healing": action["roll"] == "heal",
            "auto": action["roll"] == "auto",
        }

    def roll_check(self, who: str, kind: str, key: str, adv: bool = False, dis: bool = False, rng=None) -> dict:
        preview = self.check_preview(who, kind, key)
        rec = self.roll(preview["notation"], who, preview["label"], adv=adv, dis=dis, rng=rng)
        explain = preview["text"]
        if rec.get("nat20"):
            explain += " Natural 20 on the d20."
        elif rec.get("nat1"):
            explain += " Natural 1 on the d20."
        explain += f" Total {rec.get('total')}."
        line = f"{rec['who']}: {preview['label']} {rec.get('total')}"
        if rec.get("mode") and rec["mode"] != "normal":
            line += f" ({rec['mode']})"
        line += f" (#{rec['seq']})"
        return {
            "record": rec,
            "preview": preview,
            "modifier": preview["modifier"],
            "explain": explain,
            "oneliner": line,
        }

    def needs_reaction_confirm(self, target: str, crit: bool = False) -> dict:
        member = self.require_member(target)
        lines = []
        reaction = member.get("reaction") or None
        if reaction and reaction.get("text"):
            lines.append(str(reaction["text"]))
        if crit:
            lines.append(f"REACT: Critical hit against {member['name']}. Confirm before applying damage.")
        if int(member["hp"]) * 2 <= int(member["hp_max"]):
            lines.append(
                f"REACT: {member['name']} is at or below half hit points "
                f"({member['hp']}/{member['hp_max']}). Confirm before applying damage."
            )
        if not lines:
            return {
                "triggered": False,
                "prompt": f"REACT: none ({member['name']} has no damage reaction, is above half hit points, and this is not a crit).",
            }
        return {"triggered": True, "prompt": "\n".join(lines)}

    def apply_hp(self, name: str, delta: int | None = None, set_to: int | None = None, crit: bool = False, confirm: bool = False) -> dict:
        member = self.require_member(name)
        applying_damage = delta is not None and set_to is None and int(delta) < 0
        preview = {"triggered": False, "prompt": None}
        if applying_damage:
            preview = self.needs_reaction_confirm(member["name"], crit=crit)
            if preview["triggered"] and not confirm:
                return {
                    "needs_confirm": True,
                    "prompt": preview["prompt"],
                    "who": member["name"],
                    "delta": int(delta),
                    "applied": False,
                    "hp": member["hp"],
                    "hp_max": member["hp_max"],
                    "oneliner": "",
                    "check_state": self.check_state(),
                }
        with self._lock:
            state = self.load_state()
            member = self.require_member(name, state)
            before = int(state["hp"][member["name"]])
            if set_to is not None:
                after = int(set_to)
                change = after - before
            else:
                if delta is None:
                    raise CampaignError("hit points need a delta or set_to")
                change = int(delta)
                if change == 0:
                    raise CampaignError("hit point change cannot be 0")
                if abs(change) > 400:
                    raise CampaignError("hit point change is too large")
                after = before + change
            after = max(0, min(int(member["hp_max"]), after))
            state["hp"][member["name"]] = after
            self._write_state(state)
        shown = after - before
        oneliner = f"{member['name']}: HP {after}/{member['hp_max']} ({sgn(shown)})"
        return {
            "needs_confirm": False,
            "prompt": preview.get("prompt"),
            "who": member["name"],
            "delta": shown,
            "applied": True,
            "hp": after,
            "hp_max": member["hp_max"],
            "oneliner": oneliner,
            "check_state": self.check_state(),
        }

    def apply_gold(self, amount: int, reason: str) -> dict:
        if isinstance(amount, bool) or not isinstance(amount, int):
            raise CampaignError("gold amount must be a whole number")
        if amount == 0:
            raise CampaignError("gold change cannot be 0")
        if abs(amount) > 100000:
            raise CampaignError("gold change is too large")
        reason = " ".join((reason or "").split())
        if not reason or len(reason) > 200:
            raise CampaignError("gold changes need a short reason")
        with self._lock:
            state = self.load_state()
            before = int(state.get("gold") or 0)
            after = before + amount
            if after < 0:
                raise CampaignError("that would take the party below 0 gold")
            state["gold"] = after
            self._write_state(state)
        check = self.check_state()
        return {
            "applied": True,
            "gold": after,
            "oneliner": f"Party gold: {before} -> {after} gp ({reason})",
            "check_state": check,
        }

    def refuse_external(self, *args: str) -> None:
        """Safety check kept from the original app: there is no GM or sealed mode."""
        blob = " ".join(args).lower()
        if "sealed" in blob or any(part.lower() == "sealed" for part in Path(blob).parts):
            raise CampaignError("refusing a path or argument that mentions sealed/")
        command = args[0] if args else ""
        if command in _REFUSED or command not in {"session", "check", "apply"}:
            raise CampaignError(f"command {command!r} is not available in this demo")
        raise CampaignError("this demo handles the sheet in-process")
