# Rollslip

A phone-friendly D&D 5e (2014) companion. Tap the sheet — an attack, save, skill, or spell — and the page rolls the right dice, explains the result in plain language, and gives you one line to paste to an AI dungeon master. The math stays outside the chat, which saves tokens.

This was built with Grok Bot by a mechanical engineer, not a professional developer. The four characters are fictional and live in this repo.

![The sample party](docs/screenshots/party.png)

![A greatsword attack, explained, with one line to copy](docs/screenshots/oneliner.png)

## Run it locally

Python 3.10 or newer. No packages to install.

```bash
python3 server.py
```

Open http://127.0.0.1:8787. No account and no access token.

Hit points, gold, and the roll log are saved in `sample-campaign/` on that computer. **Reset sample** on the Party tab puts the demo back to the start.

An access token is optional, and off unless you set one:

```bash
DND_TOKEN='a-long-random-string' python3 server.py
```

Then open `http://127.0.0.1:8787/?t=a-long-random-string`.

### Static hosting

The `static/` folder is a complete site. Dice, hit points, and gold run in the browser and stay on that phone.

```bash
python3 -m http.server 8080 -d static
```

Host `static/` as the site root. `index.html` has to be at `/`.

## Sample party

Level 5, made up for this demo:

| Character | Class | What the buttons show |
| --- | --- | --- |
| Bram Calder | Fighter (Champion) | Greatsword, Great Weapon Fighting, crits on a 19–20 |
| Nessa Quill | Cleric (Life) | Warhammer, a few spells, Ring of Protection |
| Cassian Reed | Rogue (Thief) | Rapier, sneak attack, Uncanny Dodge before damage lands |
| Ivo Thorn | Wizard (Evocation) | Cantrips and a few spells, mage armor already in the AC |

Nothing here is from a real table.

![Bram's sheet](docs/screenshots/sheet.png)

## Tests

```bash
python3 -m unittest discover -s tests -v
node tests/test_static.mjs
python3 tests/dry_run.py
```

Node is only used for the browser-engine check.

## Notes

One tap is one attack. Extra Attack is a second tap. Spell slots are shown and not counted down. Dungeons & Dragons is a trademark of Wizards of the Coast. This is an unofficial demo, written in original wording, and it is not published by Wizards.
