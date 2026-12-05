(() => {
  const $ = (sel, el = document) => el.querySelector(sel);
  const $$ = (sel, el = document) => [...el.querySelectorAll(sel)];

  let state = null;
  let mode = "api";
  let tab = "party";
  let busy = false;

  const params = new URLSearchParams(location.search);
  const token = params.get("t") || params.get("token") || "";
  const headers = { "Content-Type": "application/json" };
  if (token) headers["X-Dnd-Token"] = token;

  function pageUrl(path) {
    return new URL(String(path || "").replace(/^\//, ""), document.baseURI);
  }

  if ("serviceWorker" in navigator && location.protocol.startsWith("http")) {
    navigator.serviceWorker.register(pageUrl("sw.js")).catch(() => {});
  }

  function esc(s) {
    return String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  }

  function sgn(n) {
    const x = Number(n);
    if (Number.isNaN(x)) return "";
    return x >= 0 ? `+${x}` : String(x);
  }

  async function api(path, opts = {}) {
    const url = pageUrl(path);
    if (token) url.searchParams.set("t", token);
    const res = await fetch(url, {
      credentials: "same-origin",
      cache: "no-store",
      ...opts,
      headers: { ...headers, ...(opts.headers || {}) },
    });
    const text = await res.text();
    let data = {};
    try { data = text ? JSON.parse(text) : {}; } catch { data = { error: text.slice(0, 180) }; }
    if (res.status === 401) throw new Error(data.error || "This server wants an access token. Open the link that includes ?t=…");
    if (!res.ok) throw new Error(data.error || `Request failed (${res.status})`);
    return data;
  }

  async function call(path, opts = {}) {
    if (mode === "api") return api(path, opts);
    const url = new URL(path, "http://rollslip.local");
    if ((opts.method || "GET") === "GET") return Rollslip.get(url.pathname, url.searchParams);
    return Rollslip.post(url.pathname, opts.body ? JSON.parse(opts.body) : {});
  }

  function member(name) {
    return (state?.party || []).find((p) => p.name === name);
  }

  function actionOf(person, id) {
    return [...(person.weapons || []), ...(person.spells || [])].find((item) => item.id === id);
  }

  function setBanner() {
    const el = $("#banner");
    if (!state) { el.hidden = true; el.classList.add("hidden"); return; }
    const check = state.check_state || {};
    el.hidden = false;
    el.classList.remove("hidden", "pass", "fail");
    el.classList.add(check.ok ? "pass" : "fail");
    el.textContent = check.ok ? "check-state: PASS" : (check.text || "check-state: FAIL");
  }

  function showResult(oneliner, explain) {
    const el = $("#result");
    if (!oneliner) { el.hidden = true; el.classList.add("hidden"); return; }
    el.hidden = false;
    el.classList.remove("hidden");
    el.innerHTML = `<p>${esc(oneliner)}</p>${explain ? `<p class="tiny">${esc(explain)}</p>` : ""}<button type="button" class="gold wide" data-copy>Copy for the DM</button>`;
    $("[data-copy]", el).onclick = () => copy(oneliner);
  }

  async function copy(text) {
    try {
      await navigator.clipboard.writeText(text);
      toast("Copied.");
    } catch {
      const area = document.createElement("textarea");
      area.value = text;
      document.body.appendChild(area);
      area.select();
      document.execCommand("copy");
      area.remove();
      toast("Copied.");
    }
  }

  function toast(msg) {
    const btn = $("[data-copy]");
    if (!btn) return;
    const old = btn.textContent;
    btn.textContent = msg;
    setTimeout(() => { if (btn.textContent === msg) btn.textContent = old; }, 1200);
  }

  function closeModal() {
    const modal = $("#modal");
    modal.hidden = true;
    modal.classList.add("hidden");
    modal.innerHTML = "";
  }

  function openSheet(html) {
    const modal = $("#modal");
    modal.hidden = false;
    modal.classList.remove("hidden");
    modal.innerHTML = `<div class="sheet">${html}</div>`;
    modal.onclick = (event) => { if (event.target === modal) closeModal(); };
  }

  function renderTabs() {
    const nav = $("#tabs");
    const buttons = [`<button type="button" data-tab="party" class="tab">Party</button>`];
    for (const person of state?.party || []) {
      buttons.push(`<button type="button" data-tab="${esc(person.name)}" class="tab" style="--who:${esc(person.color)}">${esc(person.short)}</button>`);
    }
    nav.innerHTML = buttons.join("");
    $$(".tab", nav).forEach((button) => {
      button.classList.toggle("on", button.dataset.tab === tab);
      button.addEventListener("click", () => { tab = button.dataset.tab; render(); });
    });
  }

  async function refresh() {
    state = await call("/api/state");
    const where = [state.today, state.location].filter(Boolean).join(" · ");
    const saved = state.storage === "browser" ? "saved in this browser" : "saved on this computer";
    $("#subtitle").textContent = [where, saved].filter(Boolean).join(" · ");
    setBanner();
    render();
  }

  function render() {
    renderTabs();
    const main = $("#main");
    if (!state) { main.innerHTML = "<p class='sub'>Loading…</p>"; return; }
    main.innerHTML = tab === "party" ? partyView() : characterView(tab);
    bindMain();
  }

  function partyView() {
    const form = state.formation || {};
    const byName = Object.fromEntries((state.party || []).map((person) => [person.name, person]));
    const box = (names) => (names || []).map((name) => {
      const color = byName[name]?.color || "#d4a017";
      const label = byName[name]?.short || name;
      return `<div class="who" style="--who:${esc(color)}">${esc(label)}</div>`;
    }).join("");
    const cards = (state.party || []).map((person) => {
      const pct = person.hp_max ? Math.max(0, Math.min(100, Math.round((person.hp / person.hp_max) * 100))) : 0;
      return `<div class="card accent" style="--who:${esc(person.color)}">
        <div class="row space"><strong class="who-name" style="--who:${esc(person.color)}">${esc(person.name)}</strong><span>AC ${esc(person.ac)}</span></div>
        <div class="tiny">${esc(person.klass)} · level ${esc(person.level)}</div>
        <div class="hp-num">${person.hp}<span class="tiny"> / ${person.hp_max}</span></div>
        <div class="hp-bar${pct <= 50 ? " low" : ""}"><span style="width:${pct}%"></span></div>
      </div>`;
    }).join("");
    const rolls = (state.rolls || []).map((roll) => {
      const extra = roll.mode && roll.mode !== "normal" ? ` · ${roll.mode}` : "";
      return `<li><span><span class="seq">#${esc(roll.seq)}</span> ${esc(roll.who)} · ${esc(roll.why)}${esc(extra)}</span><strong>${esc(roll.total)}</strong></li>`;
    }).join("") || "<li class='tiny'>No rolls yet.</li>";
    return `
      <div class="card">
        <h2>Box formation</h2>
        <div class="formation">
          <p class="tiny" style="grid-column:1 / -1;margin:0 0 4px">${esc(form.text || "box")}</p>
          <div class="lab">Front</div>
          ${box(form.front)}
          <div class="lab">Rear</div>
          ${box(form.rear)}
        </div>
      </div>
      ${cards}
      <div class="card">
        <h2>Party gold</h2>
        <div class="row space"><div class="hp-num">${esc(state.gold)} <span class="tiny">gp</span></div>
        <button type="button" data-gold>Adjust</button></div>
      </div>
      <div class="card">
        <h2>Session</h2>
        <pre class="brief">${esc(state.session_brief || "")}</pre>
      </div>
      <div class="card">
        <h2>Recent rolls</h2>
        <ul class="rolls">${rolls}</ul>
      </div>
      <div class="card">
        <p class="tiny">Fictional sample party for this demo. One tap rolls the dice and explains them here, so an AI dungeon master only needs the one-line result. Add the page to your home screen from the browser menu.</p>
        <button type="button" class="ghost wide" data-reset>Reset sample</button>
      </div>
    `;
  }

  function characterView(name) {
    const person = member(name);
    if (!person) return `<p>No sheet for ${esc(name)}.</p>`;
    const pct = person.hp_max ? Math.max(0, Math.min(100, Math.round((person.hp / person.hp_max) * 100))) : 0;
    const attacks = (person.weapons || []).map((weapon) => buttonFor(weapon)).join("");
    const spells = (person.spells || []).map((spell) => buttonFor(spell)).join("");
    const saves = (person.saves || []).map((save) =>
      `<button type="button" class="save${save.proficient ? " pro" : ""}" style="--who:${esc(person.color)}" data-kind="save" data-key="${esc(save.key)}">${esc(save.label)} <strong>${sgn(save.mod)}</strong><small>${save.proficient ? "proficient" : "ability"}</small></button>`
    ).join("");
    const skills = (person.skills || []).map((skill) =>
      `<button type="button" class="skill${skill.proficient ? " pro" : ""}" style="--who:${esc(person.color)}" data-kind="skill" data-key="${esc(skill.key)}">${esc(skill.label)} <strong>${sgn(skill.mod)}</strong><small>${esc(skill.ability.toUpperCase())}${skill.proficient ? " · prof" : ""}</small></button>`
    ).join("");
    const abilities = (person.abilities || []).map((ability) =>
      `<button type="button" class="save" data-kind="ability" data-key="${esc(ability.key)}">${esc(ability.label)} <strong>${sgn(ability.mod)}</strong><small>check</small></button>`
    ).join("");
    const features = (person.features || []).map((line) => `<li>${esc(line)}</li>`).join("");
    return `
      <div class="card accent" style="--who:${esc(person.color)}">
        <div class="tiny">${esc(person.klass)} · level ${esc(person.level)}</div>
        <div class="row space"><div class="hp-num">${person.hp}<span class="tiny"> / ${person.hp_max}</span></div><div class="stat"><b>${esc(person.ac)}</b><span>AC</span></div></div>
        <div class="hp-bar${pct <= 50 ? " low" : ""}"><span style="width:${pct}%"></span></div>
        <p class="tiny">${esc(person.ac_breakdown || "")}</p>
        <div class="row">
          <button type="button" class="danger" data-dmg style="flex:1">Damage</button>
          <button type="button" class="ok" data-heal style="flex:1">Heal</button>
        </div>
      </div>
      <div class="card">
        <h2>Attacks</h2>
        <div class="grid">${attacks || "<p class='stub'>No weapons on the sheet.</p>"}</div>
      </div>
      <div class="card">
        <h2>Spells and features</h2>
        ${person.spell_dc ? `<p class="tiny">Spell save DC ${esc(person.spell_dc)} · spell attack ${sgn(person.spell_attack)}</p>` : ""}
        ${person.slots ? `<p class="tiny">Slots ${esc(person.slots)}. Not counted down.</p>` : ""}
        <div class="grid">${spells || "<p class='stub'>No spells on this sheet.</p>"}</div>
      </div>
      <div class="card">
        <h2>Saving throws</h2>
        <div class="grid saves">${saves}</div>
      </div>
      <div class="card">
        <h2>Ability checks</h2>
        <div class="grid saves">${abilities}</div>
      </div>
      <div class="card">
        <h2>Skills</h2>
        <div class="grid skills">${skills}</div>
      </div>
      <div class="card">
        <h2>Notes</h2>
        <ul class="features">${features}</ul>
      </div>
    `;
  }

  function buttonFor(action) {
    const dice = [action.dmg_dice, action.dmg_bonus ? sgn(action.dmg_bonus) : "", action.dmg_type].filter(Boolean).join(" ");
    const qty = action.qty ? ` · ×${action.qty}` : "";
    let side = "Roll";
    if (action.atk != null) side = sgn(action.atk);
    else if (action.roll === "heal") side = "Heal";
    else if (action.roll === "auto") side = "Auto";
    return `<button type="button" class="attack" data-act="${esc(action.id)}"><span>${esc(action.name)}${esc(qty)}<div class="meta">${esc(dice)}${action.props ? " · " + esc(action.props) : ""}</div></span><strong>${esc(side)}</strong></button>`;
  }

  function bindMain() {
    const main = $("#main");
    $("[data-gold]", main)?.addEventListener("click", goldSheet);
    $("[data-reset]", main)?.addEventListener("click", resetSample);
    $("[data-dmg]", main)?.addEventListener("click", () => hpSheet(tab, "damage"));
    $("[data-heal]", main)?.addEventListener("click", () => hpSheet(tab, "heal"));
    $$("[data-act]", main).forEach((button) => button.addEventListener("click", () => openAction(tab, button.dataset.act)));
    $$("[data-kind]", main).forEach((button) => button.addEventListener("click", () => checkSheet(tab, button.dataset.kind, button.dataset.key)));
  }

  function openAction(name, id) {
    const action = actionOf(member(name), id);
    if (!action) return;
    if (action.roll === "attack") attackSheet(name, id);
    else directSheet(name, id);
  }

  async function resetSample() {
    if (!window.confirm("Reset hit points, gold, and the roll log back to the sample?")) return;
    await withBusy(async () => {
      state = await call("/api/reset", { method: "POST", body: "{}" });
      closeModal();
      const where = [state.today, state.location].filter(Boolean).join(" · ");
      $("#subtitle").textContent = where;
      setBanner();
      render();
      showResult("Sample party reset.", "Hit points, gold, and the roll log are back to the start.");
    });
  }

  function goldSheet() {
    openSheet(`
      <h2>Party gold</h2>
      <p class="note">Current pool: ${esc(state.gold)} gp.</p>
      <label class="field">Amount (use a minus to spend)</label>
      <input type="number" id="g-amt" step="1" placeholder="e.g. 12 or -5">
      <label class="field">Reason</label>
      <input type="text" id="g-why" maxlength="200" placeholder="why the gold changed">
      <div class="row" style="margin-top:12px">
        <button type="button" class="ghost" data-cancel style="flex:1">Cancel</button>
        <button type="button" class="gold" data-go style="flex:1">Apply</button>
      </div>
    `);
    $("[data-cancel]").onclick = closeModal;
    $("[data-go]").onclick = async () => {
      const amount = Number($("#g-amt").value);
      const reason = $("#g-why").value.trim();
      await withBusy(async () => {
        const result = await call("/api/gold", { method: "POST", body: JSON.stringify({ amount, reason }) });
        closeModal();
        await refresh();
        showResult(result.oneliner, result.check_state?.text);
      });
    };
  }

  function hpSheet(name, hpMode) {
    const title = hpMode === "heal" ? `Heal ${name}` : `Damage ${name}`;
    const person = member(name);
    openSheet(`
      <h2>${esc(title)}</h2>
      <p class="note">${esc(person.hp)} / ${esc(person.hp_max)} HP. This changes the character, not a foe. Damage to Cassian asks about Uncanny Dodge. A critical hit, or damage at half hit points or below, asks you to confirm first.</p>
      <label class="field">Amount</label>
      <input type="number" id="h-amt" min="1" step="1" value="1">
      ${hpMode === "damage" ? `<label class="check"><input type="checkbox" id="h-crit"> This is a critical hit</label>` : ""}
      <div id="h-react"></div>
      <div class="row" style="margin-top:12px">
        <button type="button" class="ghost" data-cancel style="flex:1">Cancel</button>
        <button type="button" class="${hpMode === "heal" ? "ok" : "danger"}" data-go style="flex:1">${hpMode === "heal" ? "Heal" : "Preview / apply"}</button>
      </div>
    `);
    $("[data-cancel]").onclick = closeModal;
    $("[data-go]").onclick = () => applyHp(name, hpMode, false);
  }

  async function applyHp(name, hpMode, confirm) {
    const amount = Number($("#h-amt").value);
    if (!Number.isFinite(amount) || amount <= 0) { alert("Enter a positive amount."); return; }
    const body = {
      who: name,
      delta: hpMode === "heal" ? amount : -amount,
      crit: $("#h-crit")?.checked || false,
      confirm: !!confirm,
    };
    await withBusy(async () => {
      const result = await call("/api/hp", { method: "POST", body: JSON.stringify(body) });
      if (result.needs_confirm) {
        const box = $("#h-react");
        box.innerHTML = `<div class="react">${esc(result.prompt)}</div><button type="button" class="danger wide" data-confirm>Apply this damage</button>`;
        $("[data-confirm]").onclick = () => applyHp(name, hpMode, true);
        return;
      }
      closeModal();
      await refresh();
      showResult(result.oneliner, result.prompt || result.check_state?.text);
    });
  }

  function attackSheet(name, actionId) {
    const person = member(name);
    const action = actionOf(person, actionId);
    if (!action) return;
    const extras = (action.extra || []).map((line) => `<li>${esc(line)}</li>`).join("");
    openSheet(`
      <h2>${esc(action.name)}</h2>
      <p class="note">${action.atk == null ? "" : sgn(action.atk) + " to hit · "}${esc(action.dmg_dice)}${action.dmg_bonus ? sgn(action.dmg_bonus) : ""} ${esc(action.dmg_type || "")}${action.props ? " · " + esc(action.props) : ""}</p>
      <p class="tiny">This roll is for a foe. It does not change ${esc(person.short)}'s hit points.</p>
      ${extras ? `<ul class="tiny">${extras}</ul>` : ""}
      <div class="toggle" id="ad">
        <button type="button" data-mode="normal" class="on">Normal</button>
        <button type="button" data-mode="adv">Advantage</button>
        <button type="button" data-mode="dis">Disadvantage</button>
      </div>
      <label class="field">Target AC (optional)</label>
      <input type="number" id="a-ac" min="1" step="1" placeholder="leave blank to decide after the roll">
      ${action.versatile ? `<label class="check"><input type="checkbox" id="a-vers"> Versatile (${esc(action.versatile)})</label>` : ""}
      ${action.optional ? `<label class="check"><input type="checkbox" id="a-sneak"> ${esc(action.optional.label)} (${esc(action.optional.dice)})</label>` : ""}
      <div class="row" style="margin-top:8px">
        <button type="button" class="ghost" data-cancel style="flex:1">Close</button>
        <button type="button" class="gold" data-roll style="flex:1">Roll attack</button>
      </div>
      <div id="a-out" style="margin-top:12px"></div>
    `);
    $("[data-cancel]").onclick = closeModal;
    $$("#ad button").forEach((button) => button.onclick = () => {
      $$("#ad button").forEach((item) => item.classList.remove("on"));
      button.classList.add("on");
    });
    $("[data-roll]").onclick = () => rollAttack(name, actionId);
  }

  function renderPending(result) {
    const miss = result.hit === false;
    const critLabel = result.suggest_crit ? "Critical damage" : "Crit, roll damage";
    return `
      <p><strong>${esc(result.oneliner)}</strong></p>
      <p class="tiny">${esc(result.explain)}</p>
      <div class="row">
        <button type="button" class="ghost" data-copy-atk style="flex:1">Copy attack</button>
        ${miss ? "" : `<button type="button" class="ok" data-hit style="flex:1">Hit, roll damage</button>`}
        ${miss ? "" : `<button type="button" class="${result.suggest_crit ? "gold" : "danger"}" data-crit style="flex:1">${esc(critLabel)}</button>`}
      </div>
    `;
  }

  async function rollAttack(name, actionId) {
    const rollMode = $("#ad .on")?.dataset.mode || "normal";
    const ac = $("#a-ac").value;
    await withBusy(async () => {
      const result = await call("/api/roll/attack", {
        method: "POST",
        body: JSON.stringify({
          who: name,
          weapon_id: actionId,
          adv: rollMode === "adv",
          dis: rollMode === "dis",
          ac: ac === "" ? null : Number(ac),
        }),
      });
      const out = $("#a-out");
      out.innerHTML = renderPending(result);
      showResult(result.oneliner, result.explain);
      $("[data-copy-atk]", out).onclick = () => copy(result.oneliner);
      $("[data-hit]", out)?.addEventListener("click", () => rollDamage(name, actionId, result, false));
      $("[data-crit]", out)?.addEventListener("click", () => rollDamage(name, actionId, result, true));
    });
  }

  async function rollDamage(name, actionId, attack, crit) {
    await withBusy(async () => {
      const result = await call("/api/roll/damage", {
        method: "POST",
        body: JSON.stringify({
          who: name,
          weapon_id: actionId,
          crit: crit || attack.record?.nat20 || attack.suggest_crit,
          versatile: $("#a-vers")?.checked || false,
          sneak: $("#a-sneak")?.checked || false,
        }),
      });
      const attackLine = attack.hit === false ? attack.oneliner : attack.oneliner.replace(/\bmiss\b/, "hit");
      const combined = (await call("/api/oneliner", {
        method: "POST",
        body: JSON.stringify({ attack: attackLine, damage: result.oneliner }),
      })).oneliner;
      const out = $("#a-out");
      out.innerHTML = `<p><strong>${esc(combined)}</strong></p><p class="tiny">${esc(result.explain)}</p>${result.gwf_note ? `<p class="react">${esc(result.gwf_note)}</p>` : ""}<button type="button" class="gold wide" data-copy-all>Copy for the DM</button>`;
      $("[data-copy-all]", out).onclick = () => copy(combined);
      showResult(combined, result.explain);
    });
  }

  function directSheet(name, actionId) {
    const action = actionOf(member(name), actionId);
    const heal = action.roll === "heal";
    const save = action.save && action.dc ? `DC ${action.dc} ${action.save} save. ` : "";
    const auto = action.roll === "auto" ? "This hits automatically. " : "";
    openSheet(`
      <h2>${esc(action.name)}</h2>
      <p class="note">${esc(auto)}${esc(save)}${esc(action.dmg_dice)}${action.dmg_bonus ? sgn(action.dmg_bonus) : ""} ${esc(action.dmg_type || "")}${action.props ? " · " + esc(action.props) : ""}</p>
      ${(action.extra || []).map((line) => `<p class="tiny">${esc(line)}</p>`).join("")}
      ${action.can_crit ? `<label class="check"><input type="checkbox" id="d-crit"> Critical hit (double the dice)</label>` : ""}
      <div class="row" style="margin-top:12px">
        <button type="button" class="ghost" data-cancel style="flex:1">Close</button>
        <button type="button" class="gold" data-roll style="flex:1">${heal ? "Roll healing" : "Roll"}</button>
      </div>
      <div id="d-out" style="margin-top:12px"></div>
    `);
    $("[data-cancel]").onclick = closeModal;
    $("[data-roll]").onclick = () => rollDirect(name, actionId, heal);
  }

  async function rollDirect(name, actionId, heal) {
    await withBusy(async () => {
      const result = await call("/api/roll/damage", {
        method: "POST",
        body: JSON.stringify({ who: name, weapon_id: actionId, crit: $("#d-crit")?.checked || false }),
      });
      const out = $("#d-out");
      const apply = heal ? `<button type="button" class="ok wide" data-apply>Apply ${esc(result.record.total)} healing</button>` : `<button type="button" class="gold wide" data-copy-d>Copy for the DM</button>`;
      out.innerHTML = `<p><strong>${esc(result.oneliner)}</strong></p><p class="tiny">${esc(result.explain)}</p>${apply}`;
      $("[data-copy-d]", out)?.addEventListener("click", () => copy(result.oneliner));
      $("[data-apply]", out)?.addEventListener("click", async () => {
        const healed = await call("/api/hp", {
          method: "POST",
          body: JSON.stringify({ who: name, delta: result.record.total, confirm: true }),
        });
        closeModal();
        await refresh();
        showResult(healed.oneliner, result.explain);
      });
      showResult(result.oneliner, result.explain);
    });
  }

  async function checkSheet(name, kind, key) {
    let preview = null;
    try {
      preview = await call(`/api/check-preview?who=${encodeURIComponent(name)}&kind=${encodeURIComponent(kind)}&key=${encodeURIComponent(key)}`);
    } catch (err) {
      preview = { text: err.message, notes: [] };
    }
    const title = kind === "save" ? `${key.toUpperCase()} save` : kind === "ability" ? `${key.toUpperCase()} check` : key;
    openSheet(`
      <h2>${esc(name)} · ${esc(title)}</h2>
      <p class="note">${esc(preview.text || "")}</p>
      <div class="toggle" id="ad">
        <button type="button" data-mode="normal" class="on">Normal</button>
        <button type="button" data-mode="adv">Advantage</button>
        <button type="button" data-mode="dis">Disadvantage</button>
      </div>
      <div class="row" style="margin-top:12px">
        <button type="button" class="ghost" data-cancel style="flex:1">Close</button>
        <button type="button" class="gold" data-roll style="flex:1">Roll</button>
      </div>
      <div id="c-out" style="margin-top:12px"></div>
    `);
    $("[data-cancel]").onclick = closeModal;
    $$("#ad button").forEach((button) => button.onclick = () => {
      $$("#ad button").forEach((item) => item.classList.remove("on"));
      button.classList.add("on");
    });
    $("[data-roll]").onclick = async () => {
      const rollMode = $("#ad .on")?.dataset.mode || "normal";
      await withBusy(async () => {
        const result = await call("/api/roll/check", {
          method: "POST",
          body: JSON.stringify({ who: name, kind, key, adv: rollMode === "adv", dis: rollMode === "dis" }),
        });
        $("#c-out").innerHTML = `<p><strong>${esc(result.oneliner)}</strong></p><p class="tiny">${esc(result.explain)}</p><button type="button" class="gold wide" data-copy-c>Copy for the DM</button>`;
        $("[data-copy-c]").onclick = () => copy(result.oneliner);
        showResult(result.oneliner, result.explain);
      });
    };
  }

  async function withBusy(fn) {
    if (busy) return;
    busy = true;
    try {
      await fn();
    } catch (err) {
      const box = $("#a-out") || $("#d-out") || $("#c-out") || $("#h-react");
      const msg = `<p class="error">${esc(err.message)}</p>`;
      if (box) box.insertAdjacentHTML("beforeend", msg);
      else alert(err.message);
    } finally {
      busy = false;
    }
  }

  document.addEventListener("keydown", (event) => { if (event.key === "Escape") closeModal(); });
  $("#refresh").addEventListener("click", () => refresh().catch((err) => alert(err.message)));

  async function boot() {
    let remote = null;
    try {
      const url = pageUrl("api/state");
      if (token) url.searchParams.set("t", token);
      const res = await fetch(url, { headers, cache: "no-store", credentials: "same-origin" });
      const text = await res.text();
      let data = null;
      try { data = JSON.parse(text); } catch { data = null; }
      if (res.status === 401) {
        $("#subtitle").textContent = "Access token required";
        $("#main").innerHTML = `<div class="card"><p class="error">${esc(data?.error || "This server wants an access token.")}</p><p class="tiny">Open the link that includes ?t=… or start the server without DND_TOKEN.</p></div>`;
        return;
      }
      if (res.ok && data && data.party) remote = data;
    } catch {
      remote = null;
    }
    if (remote) {
      mode = "api";
      state = remote;
    } else {
      mode = "local";
      try {
        state = await Rollslip.load();
      } catch (err) {
        $("#subtitle").textContent = err.message;
        $("#main").innerHTML = `<div class="card"><p class="error">${esc(err.message)}</p><p class="tiny">From the project folder, run <strong>python3 server.py</strong> and open the printed link.</p></div>`;
        return;
      }
    }
    const where = [state.today, state.location].filter(Boolean).join(" · ");
    const saved = state.storage === "browser" ? "saved in this browser" : "saved on this computer";
    $("#subtitle").textContent = [where, saved].filter(Boolean).join(" · ");
    setBanner();
    render();
  }

  boot();
})();
