# Character config sheets

One file per character. These are plain-text TOML files — you can edit them in any text editor, including on a phone. Lines starting with `#` are comments and are ignored.

Sample party (fictional, for the demo): `bram.toml`, `nessa.toml`, `cassian.toml`, `ivo.toml`.

## What lives in a sheet

- Name, class, level, proficiency bonus
- AC and HP max
- Ability scores and modifiers
- Saving throw bonus for each ability, and whether the character is proficient
- Skill bonuses (proficient, expertise, or neither)
- Weapons and spell attacks: name, to-hit, damage dice, damage modifier, type, range, notes
- Optional extra dice (Sneak Attack, and so on)

`party_save_bonus` is an optional bonus added to every save (for example a paladin's Aura of Protection). It defaults to 0. The save numbers *in the file* do not include it; `save.py` and `run.py` add it at roll time unless you pass `--no-party-bonus`.

## Adding a weapon

Copy an existing `[[weapons]]` block and change the fields. The first weapon in the file is the default for `bram_attack` / `nessa_attack` / etc.

```toml
[[weapons]]
name = "Shortsword"
aliases = ["sword"]          # other names you can type
kind = "attack"              # or "save" for a spell that forces a save
attack_bonus = 5
damage_dice = "1d6"          # use TODO if you don't know yet
damage_modifier = 3
damage_type = "piercing"
range = "melee"
notes = "whatever you want to remember"
```

For a save spell, use `kind = "save"`, `save_ability = "wis"`, and `save_dc = 15` instead of `attack_bonus`.

To add optional extra dice (you turn them on with `--extra NAME` or `extra NAME`):

```toml
  [[weapons.extras]]
  name = "Sneak Attack"
  id = "sneak"
  dice = "3d6"
  damage_type = "piercing"
  when = "optional"
```

`when` can be `always` (included every hit), `optional` (only with `--extra`), `nat20` (only on a natural 20), or `crit` (any crit). Set `double = false` if those dice should not be doubled on a crit.

Other useful fields:

- `versatile = "1d10"` — used when you pass `--versatile`
- `gwf = true` — reroll 1s and 2s on the weapon dice
- `crit_range = 19` — crits on 19-20 (Champion, or a similar feature)
- `qty = 2` — shown on the list
- `flat = 6` — a flat bonus instead of dice
- `attack_mod = -5` — changes the to-hit roll (for example Great Weapon Master)
- `replace_dice = "4d12"` — swap the main damage dice
- `expertise = true` on a skill, along with the already-doubled bonus

## Missing numbers

If you do not know a value, write `TODO`. The programs will still roll to-hit or report a save DC, and will say that damage is TODO.

After you edit a file, try `./run.py <name> list` to confirm it loads.
