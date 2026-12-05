#!/usr/bin/env python3
"""Exercise the sample party the way a table would, on a throwaway copy."""
from __future__ import annotations

import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from campaign import Campaign, CampaignError  # noqa: E402

PARTY = ROOT / "static" / "party.json"
OUT = Path("/tmp/rollslip-dry-run.txt")


def main() -> int:
    lines = []

    def log(msg=""):
        print(msg)
        lines.append(msg)

    work = Path(tempfile.mkdtemp(prefix="rollslip-dry-"))
    try:
        camp = Campaign(work, PARTY)
        state = camp.snapshot()
        names = [person["name"] for person in state["party"]]
        log("Sample party: " + ", ".join(names))
        log(state["session_brief"])
        log("")
        if not state["check_state"]["ok"]:
            log("ERROR: check-state failed before any rolls")
            return 1
        blob = " ".join(names).split()
        for banned in ("V" "al", "D" "ane", "P" "ike", "L" "uke"):
            if banned in blob:
                log("ERROR: sample party still contains a removed name")
                return 1

        attack = camp.roll_attack("Bram Calder", "greatsword", ac=16)
        log(f"Attack: {attack['oneliner']}")
        log(f"  {attack['explain']}")
        if attack["hit"] is not False:
            damage = camp.roll_damage("Bram Calder", "greatsword", crit=bool(attack["suggest_crit"]))
            log(f"Damage: {damage['oneliner']}")
            log(f"  {damage['explain']}")

        save = camp.roll_check("Nessa Quill", "save", "wis")
        log(f"Save: {save['oneliner']}")
        if save["modifier"] != 8:
            log(f"ERROR: expected Nessa's Wisdom save at +8, got {save['modifier']}")
            return 1

        before = next(person["hp"] for person in camp.snapshot()["party"] if person["name"] == "Cassian Reed")
        preview = camp.apply_hp("Cassian Reed", delta=-9, confirm=False)
        if not preview["needs_confirm"] or "Uncanny Dodge" not in preview["prompt"]:
            log("ERROR: Cassian damage did not ask about Uncanny Dodge")
            log(str(preview))
            return 1
        log("Reaction prompt:")
        log(preview["prompt"])
        applied = camp.apply_hp("Cassian Reed", delta=-9, confirm=True)
        healed = camp.apply_hp("Cassian Reed", delta=9)
        if applied["hp"] != before - 9 or healed["hp"] != before:
            log(f"ERROR: hit points did not go {before} -> {before - 9} -> {before}")
            return 1
        log(f"HP: {applied['oneliner']} then {healed['oneliner']}")

        gold0 = camp.load_state()["gold"]
        camp.apply_gold(-5, "dry run spend")
        camp.apply_gold(5, "dry run refund")
        final = camp.snapshot()
        if final["gold"] != gold0 or not final["check_state"]["ok"]:
            log("ERROR: gold or check-state did not settle")
            log(final["check_state"]["text"])
            return 1
        try:
            camp.refuse_external("gm", "notes")
            log("ERROR: a GM command should have been refused")
            return 1
        except CampaignError as exc:
            log(f"Refused a non-demo command: {exc}")
        log("DRY RUN PASS")
        OUT.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return 0
    finally:
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
