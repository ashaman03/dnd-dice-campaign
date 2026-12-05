# Dice CLI

A small command-line combat roller for D&D 5e (2014). One program rolls any die; character sheets hold weapons, AC, and saves; an attack program reads a sheet and calls the roller.

The four sample characters match the fictional party in the [Rollslip](https://github.com/ashaman03/dnd-dice-campaign) demo app: Bram Calder, Nessa Quill, Cassian Reed, and Ivo Thorn. They are made up for this demo. Nothing here is from a real table.

The same rollers have a phone screen in [gui/](gui/). Pictures of it are in [docs/screenshots/](docs/screenshots/).

Python 3.11 or newer. No packages to install.

## Quick start (front door)

`run.py` is the one to use day to day. Short command names, spaces or underscores, case does not matter.

```bash
./run.py bram_attack                 # Bram's default weapon (Greatsword)
./run.py bram_attack_handaxe
./run.py cassian_attack_rapier adv
./run.py cassian_attack extra sneak  # add Sneak Attack 3d6
./run.py ivo_attack_fire_bolt
./run.py nessa_save_dex
./run.py cassian_check_stealth dis
./run.py ivo list                    # weapons and spells on Ivo's sheet
./run.py list                        # every command
```

Optional words you can add after any roll: `adv`, `dis`, `extra <name>`, `versatile`, `crit`, `no-party-bonus`.

Run with no arguments for a prompt. Type `bram_attack`, get the result, type `list` for commands, `q` to quit.

```bash
./run.py
dice> bram_attack
dice> list
dice> q
```

## The other programs

```bash
# Any die, no character sheet needed
./roll.py d20
./roll.py 2d6+3
./roll.py d20 adv
./roll.py 4d6kh3

# Attack from a sheet (name matching is fuzzy and case-insensitive)
./attack.py bram list
./attack.py bram greatsword
./attack.py bram greatsword adv
./attack.py cassian rapier --extra sneak
./attack.py nessa warhammer --versatile
./attack.py ivo shatter

# Saving throws. If a sheet sets party_save_bonus, it is included by default.
./save.py nessa wis
./save.py bram con adv --no-party-bonus

# Skill or ability checks (party_save_bonus does not apply)
./check.py cassian stealth
./check.py nessa insight
./check.py bram str
```

## Character sheets

One human-editable file per character, in [characters/](characters/):

- `characters/bram.toml`
- `characters/nessa.toml`
- `characters/cassian.toml`
- `characters/ivo.toml`

See [characters/README.md](characters/README.md) for how to add a weapon or change a number. The format is TOML (plain text, `#` comments, easy to edit in a phone text editor).

## Rules these programs follow

- A natural 20 is a crit for everyone. Damage dice are doubled, and every die is rolled on its own (including extra dice like Sneak Attack).
- A natural 1 is a miss. Damage is not rolled.
- Great Weapon Fighting (Bram's greatsword) rerolls 1s and 2s on the *weapon* dice only, not on extra dice.
- Bram's Champion feature crits on a 19 or 20 with a weapon attack.
- If a sheet sets `party_save_bonus` (for example a paladin aura), that bonus is added to saves by default. Turn it off with `--no-party-bonus` or `no-party-bonus`. It does not apply to skill checks. The sample party leaves it at 0.

## Tests

```bash
python3 -m unittest tests.test_combat -v
```
