# Dice screen

A phone-first, dark dice screen on top of the command-line dice tools in the folder above (`dice-cli`). It is a small Python server (standard library only, no installs) that serves one page and a JSON API. Every roll goes through the same tested code as the command line (`attack.py`, `save.py`, `check.py`, `roll.py`).

## Run it

```bash
cd dice-cli
python3 gui/server.py            # http://127.0.0.1:8795
python3 gui/server.py --port 8800
```

It listens on `127.0.0.1` only unless you pass `--host`. Optional access key: `DICE_GUI_KEY=secret python3 gui/server.py`, then open `/?t=secret` once (it sets a cookie).

## Using it

- Four player slots, `p1` to `p4`. The ids never change; the display name and the sheet are yours to change under **Edit P#** and are saved in `gui/slots.json`.
- Buttons are built from the character sheet: one per weapon or spell, six saves, six ability checks and every skill (under **Checks**).
- **Normal / Adv / Dis** at the top applies to the next roll (tap **Adv/Dis: one roll** to make it stay on). **Party save bonus** adds the sheet's aura bonus to saves.
- Chips above the attacks switch on optional extras for the sheet (smite, quarry, and so on). They only apply to weapons that have them.
- Each roll shows a one-line result with a **Copy** button and the full breakdown, die by die. A natural 20 is a crit for everyone and every damage die is rolled on its own. The last 25 rolls are in **History**.

## Files

- `server.py`: server and API
- `static/index.html`: the page
- `tests/test_gui.py`: API tests

API: `GET /api/state`, `GET /api/macros/<sheet>`, `POST /api/slot`, `POST /api/roll`, `GET /api/history`, `POST /api/history/clear`, `GET /healthz`.

## Tests

```bash
cd dice-cli
python3 -m unittest discover -s gui/tests
```
