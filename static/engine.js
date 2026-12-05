/* Browser dice and sheet math for the static demo.
   The numbers follow the same rules as campaign.py. */
(function (root) {
  "use strict";

  const ABILITIES = ["str", "dex", "con", "int", "wis", "cha"];
  const SKILLS = [
    ["athletics", "str"], ["acrobatics", "dex"], ["sleight of hand", "dex"], ["stealth", "dex"],
    ["arcana", "int"], ["history", "int"], ["investigation", "int"], ["nature", "int"],
    ["religion", "int"], ["animal handling", "wis"], ["insight", "wis"], ["medicine", "wis"],
    ["perception", "wis"], ["survival", "wis"], ["deception", "cha"], ["intimidation", "cha"],
    ["performance", "cha"], ["persuasion", "cha"],
  ];
  const SKILL_ABILITY = Object.fromEntries(SKILLS);
  const DICE = /^(\d*)d(\d+)(?:(kh|kl)(\d+))?([+-]\d+)?$/i;
  const KEY = "rollslip-demo-v1";

  let party = null;
  let live = null;
  let diceQueue = [];

  function sgn(n) {
    return n >= 0 ? `+${n}` : String(n);
  }

  function abilityModifier(score) {
    return Math.floor((Number(score) - 10) / 2);
  }

  function proficiencyBonus(level) {
    return 2 + Math.floor((Number(level) - 1) / 4);
  }

  function skillLabel(key) {
    return key.split(" ").map((word) => (word === "of" ? "of" : word.charAt(0).toUpperCase() + word.slice(1))).join(" ");
  }

  function pyList(arr) {
    return "[" + arr.join(", ") + "]";
  }

  function fail(message) {
    const error = new Error(message);
    error.status = 400;
    throw error;
  }

  function abilityFor(member, which) {
    const scores = member.abilities || {};
    if (which === "finesse") {
      return Math.max(abilityModifier(scores.str), abilityModifier(scores.dex));
    }
    if (which === "spell") {
      if (!ABILITIES.includes(member.spellcasting)) fail(`${member.name} has no spellcasting ability`);
      return abilityModifier(scores[member.spellcasting]);
    }
    if (!ABILITIES.includes(which)) fail(`unknown ability ${which}`);
    return abilityModifier(scores[which] ?? 10);
  }

  function damageBonus(member, raw) {
    let mode = raw.dmg_mode;
    if (!mode) mode = Object.prototype.hasOwnProperty.call(raw, "flat_bonus") ? "flat" : "ability";
    const magic = Number(raw.magic || 0);
    if (mode === "ability") return abilityFor(member, raw.ability || "str") + magic;
    if (mode === "spell") return abilityFor(member, "spell") + magic + Number(raw.extra_bonus || 0);
    if (mode === "flat") return Number(raw.flat_bonus || 0);
    fail(`unknown damage mode on ${raw.name}`);
  }

  function diceFaces(dice) {
    const match = /^(\d*)d(\d+)$/i.exec(String(dice || "").trim());
    if (!match) fail(`cannot parse damage dice ${dice}`);
    const count = Number(match[1] || "1");
    const sides = Number(match[2]);
    if (count < 1 || count > 40 || sides < 2 || sides > 100) fail("that dice expression is out of range");
    return [count, sides];
  }

  function formatNotation(count, sides, bonus) {
    const base = `${count}d${sides}`;
    return bonus ? base + sgn(bonus) : base;
  }

  function normalizeAction(member, raw, group) {
    if (!raw || !raw.id || !raw.name) fail(`${member.name} has an action without an id and a name`);
    const roll = raw.roll || "attack";
    const level = Number(member.level || 1);
    const bonusProf = proficiencyBonus(level);
    const magic = Number(raw.magic || 0);
    let attack = null;
    if (roll === "attack") {
      attack = raw.attack_mode === "spell"
        ? bonusProf + abilityFor(member, "spell") + magic
        : bonusProf + abilityFor(member, raw.ability || "str") + magic;
    }
    diceFaces(raw.dice);
    const dmg = damageBonus(member, raw);
    let critOn = 20;
    if (group === "weapon" && roll === "attack") critOn = Number(member.crit_on || 20);
    let optional = null;
    if (raw.sneak) {
      diceFaces(member.sneak_dice);
      optional = { id: "sneak", label: "Sneak Attack", dice: String(member.sneak_dice).toLowerCase() };
    }
    const extra = [];
    if (raw.gwf) extra.push("Great Weapon Fighting: reroll a 1 or 2 on these weapon dice once, then keep the new roll.");
    if (optional) extra.push(`${optional.label}: ${optional.dice} (doubled on a critical hit).`);
    if (critOn < 20 && roll === "attack") {
      extra.push(`Improved Critical: a ${critOn} or 20 on the attack die is a critical hit if the attack hits.`);
    }
    if (raw.note) extra.push(String(raw.note));
    let spellDc = null;
    if (member.spellcasting) spellDc = 8 + bonusProf + abilityFor(member, "spell");
    return {
      id: raw.id,
      name: raw.name,
      atk: attack,
      dmg_dice: String(raw.dice).toLowerCase(),
      dmg_bonus: dmg,
      dmg_type: String(raw.dtype || "").toLowerCase(),
      props: raw.props || "",
      qty: raw.qty == null ? null : raw.qty,
      extra,
      versatile: raw.versatile ? String(raw.versatile).toLowerCase() : null,
      gwf: !!raw.gwf,
      optional,
      roll,
      can_crit: roll === "attack",
      save: raw.save || null,
      dc: raw.dc ? Number(raw.dc) : (raw.save ? spellDc : null),
      crit_on: critOn,
      group,
    };
  }

  function buildSheet(member) {
    const name = String(member.name || "").trim();
    const level = Number(member.level || 1);
    const bonusProf = proficiencyBonus(level);
    const scores = member.abilities || {};
    const profSaves = new Set((member.saving_throws || []).map((item) => String(item).toLowerCase()));
    const skillRanks = {};
    Object.entries(member.skills || {}).forEach(([key, value]) => { skillRanks[key.toLowerCase()] = value; });
    const itemBonus = Number(member.save_bonus || 0);
    const itemFrom = member.save_bonus_from || "";
    const saves = ABILITIES.map((ability) => {
      const base = abilityModifier(scores[ability]);
      const trained = profSaves.has(ability);
      let parts = `${ability.toUpperCase()} ${sgn(base)}`;
      if (trained) parts += ` + prof ${sgn(bonusProf)}`;
      if (itemBonus) parts += ` + ${itemFrom || "item"} ${sgn(itemBonus)}`;
      return {
        key: ability,
        label: ability.toUpperCase(),
        mod: base + (trained ? bonusProf : 0) + itemBonus,
        proficient: trained,
        parts,
      };
    });
    const skills = SKILLS.map(([key, ability]) => {
      const base = abilityModifier(scores[ability]);
      const rank = skillRanks[key];
      const mult = rank === "expertise" ? 2 : rank === "proficient" ? 1 : 0;
      let parts = `${ability.toUpperCase()} ${sgn(base)}`;
      if (rank === "expertise") parts = `${ability.toUpperCase()} ${sgn(base)} + expertise ${sgn(bonusProf * 2)}`;
      else if (rank === "proficient") parts = `${ability.toUpperCase()} ${sgn(base)} + prof ${sgn(bonusProf)}`;
      return {
        key,
        label: skillLabel(key),
        ability,
        mod: base + bonusProf * mult,
        proficient: !!rank,
        expertise: rank === "expertise",
        parts,
      };
    });
    skills.sort((a, b) => (a.proficient === b.proficient ? (a.label < b.label ? -1 : 1) : (a.proficient ? -1 : 1)));
    const weapons = (member.weapons || []).map((raw) => normalizeAction(member, raw, "weapon"));
    const spells = (member.spells || []).map((raw) => normalizeAction(member, raw, "spell"));
    let spellDc = null;
    let spellAttack = null;
    if (member.spellcasting) {
      const spellMod = abilityFor(member, "spell");
      spellDc = 8 + bonusProf + spellMod;
      spellAttack = bonusProf + spellMod;
    }
    const subclass = member.subclass || "";
    let klass = member.class_name || "Adventurer";
    if (subclass) klass = `${klass} (${subclass})`;
    return {
      name,
      short: member.short || name.split(" ")[0],
      level,
      klass,
      class_name: member.class_name || "",
      subclass,
      hp_max: Number(member.hp_max || 1),
      ac: member.ac,
      ac_breakdown: member.ac_breakdown || "",
      color: member.color || "#d4a017",
      features: member.features || [],
      slots: member.slots || "",
      reaction: member.reaction || null,
      weapons,
      spells,
      saves,
      skills,
      abilities: ABILITIES.map((ability) => ({
        key: ability,
        label: ability.toUpperCase(),
        score: Number(scores[ability]),
        mod: abilityModifier(scores[ability]),
        parts: `${ability.toUpperCase()} ${sgn(abilityModifier(scores[ability]))}`,
      })),
      spell_dc: spellDc,
      spell_attack: spellAttack,
      proficiency: bonusProf,
    };
  }

  function fresh() {
    return {
      today: party.today,
      location: party.location,
      session: party.session,
      gold: party.gold,
      hp: Object.fromEntries(party.party.map((raw) => [raw.name, raw.hp_max])),
      rolls: [],
    };
  }

  function loadLive() {
    try {
      const raw = localStorage.getItem(KEY);
      if (!raw) return null;
      const data = JSON.parse(raw);
      if (!data || !data.hp) return null;
      return data;
    } catch (err) {
      return null;
    }
  }

  function saveLive() {
    try { localStorage.setItem(KEY, JSON.stringify(live)); } catch (err) { /* private mode */ }
  }

  function sheetFor(name) {
    const raw = party.party.find((item) => item.name.toLowerCase() === String(name || "").trim().toLowerCase());
    if (!raw) fail(`no party member ${name}`);
    const sheet = buildSheet(raw);
    if (live.hp[sheet.name] == null) fail(`no saved hit points for ${sheet.name}`);
    sheet.hp = Number(live.hp[sheet.name]);
    return sheet;
  }

  function findAction(who, actionId, versatile) {
    const member = sheetFor(who);
    const action = [...member.weapons, ...member.spells].find((item) => item.id === actionId);
    if (!action) fail(`no action ${actionId} for ${member.name}`);
    const copy = JSON.parse(JSON.stringify(action));
    if (versatile) {
      if (!copy.versatile) fail(`${copy.name} is not versatile`);
      copy.dmg_dice = copy.versatile;
      copy.name = `${copy.name} (versatile)`;
    }
    copy._who = member.name;
    return copy;
  }

  function rollDie(sides) {
    if (diceQueue.length) {
      const face = diceQueue.shift();
      if (face < 1 || face > sides) fail("scripted die out of range");
      return face;
    }
    const max = Math.floor(0x100000000 / sides) * sides;
    const buf = new Uint32Array(1);
    let value = 0;
    do {
      crypto.getRandomValues(buf);
      value = buf[0];
    } while (value >= max);
    return (value % sides) + 1;
  }

  function parseNotation(notation) {
    const match = DICE.exec(String(notation || "").trim());
    if (!match) fail(`invalid dice notation ${notation}`);
    return {
      count: Number(match[1] || "1"),
      sides: Number(match[2]),
      keep: match[3] ? match[3].toLowerCase() : null,
      keepN: match[4] ? Number(match[4]) : null,
      modifier: match[5] ? Number(match[5]) : 0,
    };
  }

  function rollDice(notation, adv, dis) {
    if (adv && dis) fail("cannot roll with both advantage and disadvantage");
    const spec = parseNotation(notation);
    let count = spec.count;
    const sides = spec.sides;
    let keep = spec.keep;
    let keepN = spec.keepN;
    let mode = "normal";
    if (adv || dis) {
      if (!(count === 1 && sides === 20 && !keep)) fail("advantage and disadvantage apply to a single d20");
      count = 2;
      keep = adv ? "kh" : "kl";
      keepN = 1;
      mode = adv ? "advantage" : "disadvantage";
    }
    const rolls = Array.from({ length: count }, () => rollDie(sides));
    const kept = keep
      ? [...rolls].sort((a, b) => (keep === "kh" ? b - a : a - b)).slice(0, keepN)
      : rolls.slice();
    const d20 = sides === 20 && kept.length === 1 ? kept[0] : null;
    return {
      notation: String(notation).trim(),
      mode,
      rolls,
      kept,
      modifier: spec.modifier,
      total: kept.reduce((sum, face) => sum + face, 0) + spec.modifier,
      d20,
      nat20: d20 === 20,
      nat1: d20 === 1,
      crit_threat: false,
    };
  }

  function stamp() {
    const now = new Date();
    const pad = (n) => String(n).padStart(2, "0");
    return `${now.getUTCFullYear()}-${pad(now.getUTCMonth() + 1)}-${pad(now.getUTCDate())}T${pad(now.getUTCHours())}:${pad(now.getUTCMinutes())}:${pad(now.getUTCSeconds())}Z`;
  }

  function commit(rec) {
    rec.seq = live.rolls.length ? live.rolls[live.rolls.length - 1].seq + 1 : 1;
    rec.ts = stamp();
    live.rolls.push(rec);
    saveLive();
    return rec;
  }

  function verify() {
    let expected = null;
    for (const rec of live.rolls) {
      if (expected === null) expected = rec.seq;
      if (rec.seq !== expected) return `roll log sequence jumps at #${rec.seq}`;
      expected = rec.seq + 1;
      const total = (rec.kept || []).reduce((sum, face) => sum + face, 0) + Number(rec.modifier || 0);
      if (total !== rec.total) return `roll log total does not match the dice at #${rec.seq}`;
    }
    if (live.rolls.length && live.rolls[0].seq !== 1) return "roll log does not start at #1";
    return `roll log: PASS (${live.rolls.length} records)`;
  }

  function checkState() {
    const issues = [];
    const names = party.party.map((raw) => raw.name);
    for (const raw of party.party) {
      const sheet = buildSheet(raw);
      if (live.hp[raw.name] == null) {
        issues.push(`missing hit points for ${raw.name}`);
        continue;
      }
      const current = live.hp[raw.name];
      if (!Number.isInteger(current) || current < 0 || current > sheet.hp_max) {
        issues.push(`hit points for ${raw.name} are outside 0 to ${sheet.hp_max}`);
      }
    }
    if (!Number.isInteger(live.gold)) issues.push("gold is not a whole number");
    else if (live.gold < 0) issues.push("gold is negative");
    const placed = [...(party.formation.front || []), ...(party.formation.rear || [])];
    if (placed.slice().sort().join("|") !== names.slice().sort().join("|") || new Set(placed).size !== placed.length) {
      issues.push("formation must list each character once");
    }
    const log = verify();
    if (!log.startsWith("roll log: PASS")) issues.push(log);
    const ok = issues.length === 0;
    return {
      ok,
      text: ok ? "check-state: PASS" : `check-state: FAIL\n${issues.map((item) => `- ${item}`).join("\n")}`,
      issues,
    };
  }

  function formation() {
    const front = party.formation.front || [];
    const rear = party.formation.rear || [];
    return {
      mode: party.formation.mode || "box",
      front,
      rear,
      order: party.formation.order || front.concat(rear),
      text: `Box. Front: ${front.join(", ")}. Rear: ${rear.join(", ")}.`,
    };
  }

  function sessionBrief() {
    const lines = [
      `${party.title || "Sample party"} — session ${live.session}`,
      `${live.today} · ${live.location}`,
      party.blurb || "",
      "Party:",
    ];
    for (const raw of party.party) {
      const sheet = buildSheet(raw);
      const current = live.hp[raw.name] ?? sheet.hp_max;
      lines.push(`- ${sheet.name}, ${sheet.klass} ${sheet.level}: ${current}/${sheet.hp_max} HP, AC ${sheet.ac}`);
    }
    lines.push(`Gold: ${live.gold} gp`);
    lines.push(formation().text);
    lines.push(checkState().text);
    return lines.filter((line) => line != null).join("\n");
  }

  function recentRolls(n) {
    const count = Math.max(1, Math.min(Number(n) || 15, 50));
    return live.rolls.slice(-count).reverse().map((rec) => ({
      seq: rec.seq, ts: rec.ts, who: rec.who, why: rec.why, notation: rec.notation,
      mode: rec.mode, rolls: rec.rolls, kept: rec.kept, modifier: rec.modifier, total: rec.total,
    }));
  }

  function snapshot() {
    const check = checkState();
    return {
      title: party.title,
      ruleset: party.ruleset || "D&D 5e (2014)",
      today: live.today,
      location: live.location,
      session: live.session,
      gold: live.gold,
      party: party.party.map((raw) => sheetFor(raw.name)),
      formation: formation(),
      check_state: check,
      session_brief: sessionBrief(),
      rolls: recentRolls(15),
      log_ok: verify(),
      storage: "browser",
      demo: true,
    };
  }

  function checkPreview(name, kind, key) {
    const member = sheetFor(name);
    kind = String(kind || "skill").toLowerCase();
    key = String(key || "").trim().toLowerCase();
    let row = null;
    let label = key;
    if (kind === "save") {
      row = member.saves.find((item) => item.key === key) || null;
      if (row) label = `${key.toUpperCase()} save`;
    } else if (kind === "ability") {
      row = member.abilities.find((item) => item.key === key) || null;
      if (row) label = `${key.toUpperCase()} check`;
    } else {
      row = member.skills.find((item) => item.key === key) || null;
      if (row) label = row.label;
    }
    if (!row) fail(`no ${kind} named ${key} on ${member.name}`);
    const notation = `1d20${sgn(row.mod)}`;
    return {
      text: `${member.name} ${label}: ${sgn(row.mod)} (${row.parts}) -> roll ${notation} --who ${member.name}`,
      modifier: row.mod,
      notation,
      notes: [],
      who: member.name,
      label,
    };
  }

  function explainAttack(rec, weapon, ac, hit) {
    const bits = [`${weapon.name}: rolled ${pyList(rec.rolls)}`];
    if (rec.mode && rec.mode !== "normal") bits.push(`${rec.mode}, kept ${pyList(rec.kept)}`);
    bits.push(`modifier ${sgn(rec.modifier || 0)}, total ${rec.total}`);
    if (rec.nat20) bits.push("Natural 20: automatic hit, and a critical hit.");
    else if (rec.nat1) bits.push("Natural 1: automatic miss.");
    else if (ac != null) bits.push(`vs AC ${ac}: ${hit ? "HIT" : "MISS"}.`);
    else bits.push("Compare this total to the target's AC.");
    const critOn = Number(weapon.crit_on || 20);
    if (critOn < 20 && rec.d20 && rec.d20 >= critOn && !rec.nat20) {
      if (hit === false) bits.push(`The ${rec.d20} would have been a critical hit on a hit (Champion, crit on ${critOn}–20).`);
      else bits.push(`Rolled ${rec.d20}: critical hit on a hit (Champion, crit on ${critOn}–20).`);
    }
    return bits.join(" ");
  }

  function onelinerAttack(who, weapon, rec, ac, hit) {
    const bits = [`${who}: ${weapon} attack ${rec.total}`];
    bits.push(ac != null && ac !== "" ? `vs AC ${ac}` : "vs AC");
    if (rec.nat20) bits.push("nat 20");
    else if (rec.nat1) bits.push("nat 1");
    else if (rec.crit_threat && hit === true) bits.push("critical");
    if (hit === true) bits.push("hit");
    else if (hit === false) bits.push("miss");
    if (rec.mode && rec.mode !== "normal") bits.push(rec.mode);
    let line = bits.join(" ");
    if (rec.seq) line += ` (#${rec.seq})`;
    return line;
  }

  function onelinerDamage(who, weapon, rec, dtype, extras) {
    const parts = [`${rec.notation} = ${rec.total}${dtype ? ` ${dtype}` : ""}`.trimEnd()];
    const ids = rec.seq ? [`#${rec.seq}`] : [];
    for (const extra of extras || []) {
      if (extra.label) parts.push(`${extra.notation} = ${extra.total} ${extra.label}`.trim());
      else parts.push(`${extra.notation} = ${extra.total}${extra.dtype ? ` ${extra.dtype}` : ""}`.trim());
      if (extra.seq) ids.push(`#${extra.seq}`);
    }
    let line = `${who}: ${weapon} ${parts.join("; ")}`;
    if (ids.length) line += ` (${ids.join(", ")})`;
    return line;
  }

  function combineOneliner(atkLine, dmgLine) {
    let attack = String(atkLine || "").replace(/\s*\((#[^)]+)\)\s*$/, " $1");
    let damage = String(dmgLine || "").replace(/^[^:]+:\s+\S+(?:\s+\S+)*?\s+(?=\d*d\d+)/, "");
    const ids = [...attack.matchAll(/#\d+/g)].map((item) => item[0]).concat([...damage.matchAll(/#\d+/g)].map((item) => item[0]));
    attack = attack.replace(/\s*#\d+/g, "").trim().replace(/,+$/, "");
    damage = damage.replace(/\s*\((?:#\d+(?:,\s*)?)+\)$/, "").replace(/\s*#\d+/g, "").trim();
    let line = attack;
    if (damage) line = line.replace(/,+$/, "") + "; " + damage;
    if (ids.length) {
      const seen = [];
      for (const id of ids) if (!seen.includes(id)) seen.push(id);
      line += ` (${seen.join(", ")})`;
    }
    return line;
  }

  function rollPool(count, sides, gwf) {
    const rolls = [];
    const rerolls = [];
    for (let i = 0; i < count; i += 1) {
      let face = rollDie(sides);
      if (gwf && face <= 2) {
        const next = rollDie(sides);
        rerolls.push({ from: face, to: next });
        face = next;
      }
      rolls.push(face);
    }
    return [rolls, rerolls];
  }

  function postAttack(body) {
    const action = findAction(body.who, body.action_id || body.weapon_id, false);
    if (action.roll !== "attack" || action.atk == null) fail(`${action.name} has no attack roll`);
    const ac = body.ac == null || body.ac === "" ? null : Number(body.ac);
    const rec = commit({
      ...rollDice(`1d20${sgn(action.atk)}`, !!body.adv, !!body.dis),
      who: action._who,
      why: `${action.name} attack`,
    });
    let hit = null;
    if (rec.nat20) hit = true;
    else if (rec.nat1) hit = false;
    else if (ac != null) hit = rec.total >= ac;
    const critOn = Number(action.crit_on || 20);
    rec.crit_threat = !!(rec.d20 && rec.d20 >= critOn && !rec.nat1);
    const suggest = !!(rec.nat20 || (rec.crit_threat && hit !== false && rec.d20 >= critOn));
    return {
      record: rec,
      weapon: action,
      hit,
      suggest_crit: rec.nat1 ? false : suggest,
      explain: explainAttack(rec, action, ac, hit),
      oneliner: onelinerAttack(rec.who, action.name, rec, ac, hit),
    };
  }

  function postDamage(body) {
    const action = findAction(body.who, body.action_id || body.weapon_id, !!body.versatile);
    const useCrit = !!body.crit && action.can_crit;
    let [count, sides] = diceFaces(action.dmg_dice);
    if (useCrit) count *= 2;
    const bonus = Number(action.dmg_bonus);
    const [rolls, rerolls] = rollPool(count, sides, !!action.gwf);
    const notation = formatNotation(count, sides, bonus);
    let why = `${action.name} damage${useCrit ? " crit" : ""}`;
    if (action.roll === "heal") why = `${action.name} healing`;
    const rec = commit({
      who: action._who,
      why,
      notation,
      mode: "normal",
      rolls,
      kept: rolls,
      modifier: bonus,
      total: rolls.reduce((sum, face) => sum + face, 0) + bonus,
      d20: null,
      nat20: false,
      nat1: false,
      gwf_rerolls: rerolls,
    });
    const extras = [];
    if (body.sneak) {
      if (!action.optional) fail(`${action.name} has no Sneak Attack`);
      let [sneakCount, sneakSides] = diceFaces(action.optional.dice);
      if (useCrit) sneakCount *= 2;
      const [sneakRolls] = rollPool(sneakCount, sneakSides, false);
      const extra = commit({
        who: rec.who,
        why: `${action.name} Sneak Attack${useCrit ? " crit" : ""}`,
        notation: formatNotation(sneakCount, sneakSides, 0),
        mode: "normal",
        rolls: sneakRolls,
        kept: sneakRolls,
        modifier: 0,
        total: sneakRolls.reduce((sum, face) => sum + face, 0),
        d20: null,
        nat20: false,
        nat1: false,
      });
      extra.label = "Sneak Attack";
      extra.dtype = action.dmg_type || "";
      extras.push(extra);
    }
    let gwfNote = null;
    if (rerolls.length) {
      gwfNote = `Great Weapon Fighting rerolled ${rerolls.map((item) => `${item.from} into ${item.to}`).join(", ")}. The new faces are the ones that count.`;
    }
    let explain = `${action.name}: ${notation} rolled ${pyList(rolls)} + modifier ${sgn(bonus)} = ${rec.total}${action.dmg_type ? ` ${action.dmg_type}` : ""}.`;
    if (useCrit) explain += " Critical hit: the dice were doubled, and the modifier was not.";
    if (action.roll === "auto") explain += " This spell hits automatically, so there is no attack roll.";
    if (action.save && action.dc) explain += ` The target makes a DC ${action.dc} ${action.save} saving throw.`;
    for (const extra of extras) explain += ` ${extra.label}: ${extra.notation} = ${extra.total} (#${extra.seq}).`;
    if (gwfNote) explain += ` ${gwfNote}`;
    if (action.roll === "heal") explain += " Apply it only if you want these hit points on the sheet.";
    return {
      record: rec,
      extras,
      weapon: action,
      explain,
      oneliner: onelinerDamage(rec.who, action.name, rec, action.dmg_type || "", extras),
      gwf_note: gwfNote,
      crit: useCrit,
      healing: action.roll === "heal",
      auto: action.roll === "auto",
    };
  }

  function postCheck(body) {
    const preview = checkPreview(body.who, body.kind, body.key);
    const rec = commit({
      ...rollDice(preview.notation, !!body.adv, !!body.dis),
      who: preview.who,
      why: preview.label,
    });
    let explain = preview.text;
    if (rec.nat20) explain += " Natural 20 on the d20.";
    else if (rec.nat1) explain += " Natural 1 on the d20.";
    explain += ` Total ${rec.total}.`;
    let line = `${rec.who}: ${preview.label} ${rec.total}`;
    if (rec.mode && rec.mode !== "normal") line += ` (${rec.mode})`;
    line += ` (#${rec.seq})`;
    return { record: rec, preview, modifier: preview.modifier, explain, oneliner: line };
  }

  function needsReaction(target, crit) {
    const member = sheetFor(target);
    const lines = [];
    if (member.reaction && member.reaction.text) lines.push(String(member.reaction.text));
    if (crit) lines.push(`REACT: Critical hit against ${member.name}. Confirm before applying damage.`);
    if (member.hp * 2 <= member.hp_max) {
      lines.push(`REACT: ${member.name} is at or below half hit points (${member.hp}/${member.hp_max}). Confirm before applying damage.`);
    }
    if (!lines.length) {
      return { triggered: false, prompt: `REACT: none (${member.name} has no damage reaction, is above half hit points, and this is not a crit).` };
    }
    return { triggered: true, prompt: lines.join("\n") };
  }

  function postHp(body) {
    const member = sheetFor(body.who);
    const hasSet = body.set_to != null;
    const delta = hasSet ? null : Number(body.delta);
    const applying = !hasSet && delta < 0;
    const preview = applying ? needsReaction(member.name, !!body.crit) : { triggered: false, prompt: null };
    if (preview.triggered && !body.confirm) {
      return {
        needs_confirm: true, prompt: preview.prompt, who: member.name, delta, applied: false,
        hp: member.hp, hp_max: member.hp_max, oneliner: "", check_state: checkState(),
      };
    }
    const before = Number(live.hp[member.name]);
    let after = hasSet ? Number(body.set_to) : before + delta;
    if (!hasSet && delta === 0) fail("hit point change cannot be 0");
    after = Math.max(0, Math.min(member.hp_max, after));
    live.hp[member.name] = after;
    saveLive();
    const shown = after - before;
    return {
      needs_confirm: false,
      prompt: preview.prompt,
      who: member.name,
      delta: shown,
      applied: true,
      hp: after,
      hp_max: member.hp_max,
      oneliner: `${member.name}: HP ${after}/${member.hp_max} (${sgn(shown)})`,
      check_state: checkState(),
    };
  }

  function postGold(body) {
    const amount = Number(body.amount);
    const reason = String(body.reason || "").replace(/\s+/g, " ").trim();
    if (!amount) fail("gold change cannot be 0");
    if (!reason || reason.length > 200) fail("gold changes need a short reason");
    const before = live.gold;
    const after = before + amount;
    if (after < 0) fail("that would take the party below 0 gold");
    live.gold = after;
    saveLive();
    return { applied: true, gold: after, oneliner: `Party gold: ${before} -> ${after} gp (${reason})`, check_state: checkState() };
  }

  function useParty(data, keep) {
    party = data;
    live = keep ? (loadLive() || fresh()) : fresh();
    for (const raw of party.party) {
      if (live.hp[raw.name] == null) live.hp[raw.name] = raw.hp_max;
    }
    saveLive();
    return snapshot();
  }

  async function load() {
    const base = (typeof document !== "undefined" && document.baseURI) ? document.baseURI : "http://local/";
    const res = await fetch(new URL("party.json", base), { cache: "no-store" });
    if (!res.ok) throw new Error("Could not load the sample party.");
    return useParty(await res.json(), true);
  }

  function reset() {
    live = fresh();
    saveLive();
    return snapshot();
  }

  function get(pathname, params) {
    if (pathname === "/api/state") return snapshot();
    if (pathname === "/api/rolls") return { rolls: recentRolls(params.get("n") || 15), verify: verify() };
    if (pathname === "/api/check-preview") return checkPreview(params.get("who"), params.get("kind"), params.get("key"));
    fail("not found");
  }

  function post(pathname, body) {
    if (pathname === "/api/roll/attack") return postAttack(body || {});
    if (pathname === "/api/roll/damage") return postDamage(body || {});
    if (pathname === "/api/roll/check") return postCheck(body || {});
    if (pathname === "/api/hp") return postHp(body || {});
    if (pathname === "/api/gold") return postGold(body || {});
    if (pathname === "/api/oneliner") return { oneliner: combineOneliner(body.attack || "", body.damage || "") };
    if (pathname === "/api/reset") return reset();
    fail("not found");
  }

  root.Rollslip = {
    load,
    boot: (data) => useParty(data, false),
    snapshot,
    reset,
    get,
    post,
    buildSheet,
    combineOneliner,
    _setDice(values) { diceQueue = values.slice(); },
  };
})(typeof globalThis !== "undefined" ? globalThis : window);
