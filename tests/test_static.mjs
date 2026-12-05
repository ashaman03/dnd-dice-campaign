import fs from "node:fs";
import vm from "node:vm";
import { webcrypto } from "node:crypto";

const root = new URL("..", import.meta.url);
const store = new Map();
const context = {
  console,
  crypto: webcrypto,
  localStorage: {
    getItem: (key) => (store.has(key) ? store.get(key) : null),
    setItem: (key, value) => store.set(key, String(value)),
    removeItem: (key) => store.delete(key),
  },
};
context.globalThis = context;
vm.createContext(context);
vm.runInContext(fs.readFileSync(new URL("static/engine.js", root), "utf8"), context);
const Rollslip = context.Rollslip;
const party = JSON.parse(fs.readFileSync(new URL("static/party.json", root), "utf8"));

function assert(cond, message) {
  if (!cond) throw new Error(message);
}

const snap = Rollslip.boot(party);
const byName = Object.fromEntries(snap.party.map((person) => [person.name, person]));
const bram = byName["Bram Calder"];
const sword = bram.weapons.find((item) => item.id === "greatsword");
assert(sword.atk === 7 && sword.dmg_dice === "2d6" && sword.dmg_bonus === 4 && sword.gwf, "greatsword math");
assert(bram.saves.find((item) => item.key === "str").mod === 7, "Bram strength save");
assert(bram.skills.find((item) => item.key === "athletics").mod === 7, "Bram athletics");

const nessa = byName["Nessa Quill"];
assert(nessa.saves.find((item) => item.key === "wis").mod === 8, "Nessa wisdom save");
assert(nessa.spell_dc === 15, "Nessa spell DC");
const cure = nessa.spells.find((item) => item.id === "cure-wounds");
assert(cure.dmg_bonus === 7 && cure.roll === "heal", "cure wounds");

const cass = byName["Cassian Reed"];
assert(cass.skills.find((item) => item.key === "stealth").mod === 10, "stealth expertise");
assert(cass.reaction.text.includes("Uncanny Dodge"), "uncanny dodge");

const ivo = byName["Ivo Thorn"];
const bolt = ivo.spells.find((item) => item.id === "fire-bolt");
assert(bolt.atk === 7 && bolt.dmg_dice === "2d10", "fire bolt");
assert(ivo.saves.find((item) => item.key === "str").mod === -1, "Ivo strength");

Rollslip._setDice([12]);
const attack = Rollslip.post("/api/roll/attack", { who: "Bram Calder", weapon_id: "greatsword", ac: 15 });
assert(attack.record.total === 19, `attack total ${attack.record.total}`);
assert(attack.oneliner === "Bram Calder: Greatsword attack 19 vs AC 15 hit (#1)", attack.oneliner);

Rollslip._setDice([1, 6, 4]);
const damage = Rollslip.post("/api/roll/damage", { who: "Bram Calder", weapon_id: "greatsword" });
assert(damage.record.rolls.join(",") === "6,4", `gwf rolls ${damage.record.rolls}`);
assert(damage.record.total === 14, `gwf total ${damage.record.total}`);
assert(damage.gwf_note.includes("1 into 6"), damage.gwf_note);

const preview = Rollslip.post("/api/hp", { who: "Cassian Reed", delta: -8, confirm: false });
assert(preview.needs_confirm === true, "uncanny dodge should ask first");
assert(preview.prompt.includes("Uncanny Dodge"), preview.prompt);
assert(Rollslip.snapshot().party.find((person) => person.name === "Cassian Reed").hp === 38, "hp unchanged");

const joined = Rollslip.combineOneliner(
  "Nessa Quill: Spiritual Weapon attack 18 vs AC 14 hit (#7)",
  "Nessa Quill: Spiritual Weapon 1d8+4 = 8 force (#8)",
);
assert(joined === "Nessa Quill: Spiritual Weapon attack 18 vs AC 14 hit; 1d8+4 = 8 force (#7, #8)", joined);

const reset = Rollslip.reset();
assert(reset.rolls.length === 0 && reset.gold === 86, "reset");
console.log("static engine ok");
