# Dice for the table, built with Grok Bot

I wanted a phone next to the table that could roll from the character sheet and hand me one line for an AI dungeon master, so the chat would not spend tokens on the math. I built it with Grok Bot. I am a mechanical and HV engineer, not a professional developer. The people in here are fictional: a level 5 fighter, cleric, rogue, and wizard made up for this demo.

**Try it live:** https://ashaman03.github.io/dnd-dice-campaign/

## Rollslip, the phone companion

Tap an attack, save, skill, or spell. The page rolls the right dice, explains the result in plain language, and gives you one line to copy. Hit points and gold stay on the device when you use the live site.

![The sample party on a phone](docs/screenshots/party.png)

![A greatsword attack, explained, with one line to copy](docs/screenshots/oneliner.png)

Run it on your computer (Python 3.10 or newer, nothing to install):

```bash
python3 server.py
```

Open http://127.0.0.1:8787. No account. An access key stays off unless you set `DND_TOKEN`. **Reset sample** on the Party tab puts the demo back to the start.

The live site is the `static/` folder. The same folder works on its own:

```bash
python3 -m http.server 8080 -d static
```

![Bram's sheet](docs/screenshots/sheet.png)

## dice-cli, and the slot screen

[dice-cli/](dice-cli/) is the same kind of roller as command-line programs: any die, then attacks, saves, and checks read from a plain-text sheet. `run.py` is the front door (`./run.py bram_attack`).

[dice-cli/gui/](dice-cli/gui/) is a phone screen on top of those programs. Four slots keep a name and a sheet, and every roll goes through the same code as the command line.

![The slot screen](dice-cli/docs/screenshots/gui-home.png)

![Editing a slot](dice-cli/docs/screenshots/gui-edit-slot.png)

![A critical hit, die by die](dice-cli/docs/screenshots/gui-attack-crit.png)

```bash
cd dice-cli
./run.py bram_attack
python3 gui/server.py          # http://127.0.0.1:8795
```

More pictures are in [dice-cli/docs/screenshots/](dice-cli/docs/screenshots/).

## The sample party

| Character | Class |
| --- | --- |
| Bram Calder | Fighter (Champion) |
| Nessa Quill | Cleric (Life) |
| Cassian Reed | Rogue (Thief) |
| Ivo Thorn | Wizard (Evocation) |

## Tests

```bash
python3 -m unittest discover -s tests -v
node tests/test_static.mjs
python3 tests/dry_run.py

cd dice-cli
python3 -m unittest discover -s tests -v
python3 -m unittest discover -s gui/tests -v
```

One tap is one attack. Spell slots on the phone companion are shown and not counted down. Dungeons & Dragons is a trademark of Wizards of the Coast. This is an unofficial demo, in original wording, and it is not published by Wizards.

## Related: Campaign Builder

[Campaign Builder for D&D 5e](https://github.com/ashaman03/campaign-builder-dnd5e) is a companion project: a package of plain Python scripts and rule files that turns one bot into a campaign builder. It interviews the player, writes sealed story cards, and creates one fresh dungeon master bot per card with the party state carried forward. It is an unofficial fan tool, not affiliated with Wizards of the Coast.
