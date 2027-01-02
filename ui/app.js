"use strict";
const $ = id => document.getElementById(id);
const COLOURS = { RED: "#ff7a70", BLUE: "#6fb4ff", GREEN: "#6fe08f", GOLD: "#ffce5c", NOVA: "#c79bff" };
const SPARE = ["#ff9f5a", "#e9f1f4", "#5fe3dd", "#ff9ad0"];
let s = null, drawn = "", crewDrawn = "", modelsDrawn = "", lastLine = -1;

// h("p.dim", {onclick}, "text", child...)
function h(tag, props, ...kids) {
  const [name, ...classes] = tag.split(".");
  const e = document.createElement(name);
  if (classes.length) e.className = classes.join(" ");
  for (const [k, v] of Object.entries(props || {})) k.startsWith("on") ? e.addEventListener(k.slice(2), v) : k in e && k !== "list" ? e[k] = v : e.setAttribute(k, v);
  e.append(...kids.filter(k => k !== null && k !== undefined && k !== false));
  return e;
}
const colour = name => COLOURS[name.toUpperCase()] || SPARE[[...name].reduce((a, c) => a + c.charCodeAt(0), 0) % SPARE.length];
const gb = n => `${n.toFixed(1)} GB`;

function complain(text) { $("notice").textContent = text || ""; $("notice").hidden = !text; }
async function post(path, body) {
  try {
    const r = await fetch(path, { method: "POST", headers: { "X-Squadron": "1", "Content-Type": "application/json" }, body: JSON.stringify(body || {}) });
    const data = await r.json();
    if (!r.ok) throw new Error(data.error);
    complain("");
    return data;
  } catch (e) { complain(e.message === "Failed to fetch" ? "Squadron has stopped. Start it again with start-squadron.bat." : e.message); return null; }
}
async function send(path, body) { const r = await post(path, body); await look(); return r; }

function gauge(title, all, parts, note) {
  const free = Math.max(0, all - parts.reduce((a, p) => a + p.gb, 0));
  const shown = [...parts, { c: "free", name: "Free", gb: free, colour: "var(--ink)" }];
  return h("div.gauge", {}, h("div.head", {}, h("h3", {}, title), h("span.dim", {}, note)),
    h("div.bar", { role: "img", "aria-label": shown.map(p => `${p.name} ${gb(p.gb)}`).join(", ") },
      ...shown.filter(p => p.gb > 0.05).map(p => h(`i.${p.c}`, { style: `width:${100 * p.gb / all}%` }, p.gb / all > .07 ? gb(p.gb) : ""))),
    h("div.key", {}, ...shown.filter(p => p.gb > 0.05).map(p => h("span", { style: `--c:${p.colour}` }, `${p.name} ${gb(p.full || p.gb)}`))));
}
function drawGauges() {
  const { pc, settings } = s, g = pc.game, seen = settings.seen, out = [];
  for (const [kind, title, box, fallback] of [["ram", "Memory", pc.ram, 8], ["vram", `Graphics memory, ${pc.card || "no card found"}`, pc.vram, 6]]) {
    if (!box.total) continue;
    const used = kind === "ram" ? box.total - box.free : box.used, game = g ? g[kind] : 0;
    const parts = [{ c: "other", name: "Windows and programs", gb: Math.max(0, used - game - box.models), colour: "var(--other)" }];
    if (g) parts.push({ c: "game", name: "The game", gb: game, colour: "var(--game)" });
    else parts.push({ c: "held", name: seen[kind] ? "The game will need" : "The game will need about", gb: Math.min(seen[kind] || fallback, Math.max(0, box.total - used)), full: seen[kind] || fallback, colour: "var(--game)" });
    const short = g ? 0 : (seen[kind] || fallback) - (box.total - used);
    if (box.models) parts.push({ c: "model", name: "Your pilots' model", gb: box.models, colour: "var(--model)" });
    out.push(gauge(title, box.total, parts, `${gb(box.total)} in all`));
    if (short > 0.2 && box.top.length) out.push(h("p.warn", {}, `That is ${gb(short)} short for the game itself. Using the most now: ${box.top.slice(0, 2).map(t => `${t.name} (${gb(t.gb)})`).join(" and ")}.`));
  }
  if (g && g.cpu_percent !== null) out.push(h("p.dim", {}, `The game keeps ${g.cpu_percent}% of the processor busy. The model may use ${s.threads} of its ${pc.threads} threads, and gives way to the game.`));
  $("gauges").replaceChildren(...out);
}
function drawAdvice() {
  const a = s.advice, m = s.models.find(m => m.id === a.pick), gpu = s.settings.device === "gpu", box = gpu ? s.pc.vram : s.pc.ram;
  const hogs = box.top.slice(0, 2).map(t => `${t.name} (${gb(t.gb)})`).join(" and ");
  let text;
  if (!m) text = `There is no room for a model beside the game ${gpu ? "on this card. Run it on the processor instead." : "on this PC."}`;
  else if (s.pc.game && s.loaded.length) text = `The game and your pilots' model are both loaded, with ${gb(s.pc.ram.free)} of memory free.${s.pc.ram.free < 1.5 && hogs ? ` If the game stutters, close something: ${hogs} use the most.` : ""}`;
  else if (a.fits[m.id] === "now") text = `Use ${m.name}. It needs ${gb(m.needs)} and there is room for it beside the game.`;
  else text = `Use ${m.name}, but free some ${gpu ? "graphics " : ""}memory before you play: it needs ${gb(m.needs)} beside the game and ${a.now > 0 ? `only ${gb(a.now)} is left` : "nothing is left"} for it now.${hogs ? ` The largest other programs are ${hogs}.` : ""}`;
  $("advice").textContent = text;
}
function drawModels() {
  const d = s.download, t = s.test, key = JSON.stringify([s.models, s.advice.fits, s.advice.pick, s.in_use, d, t, s.settings.model]);
  if (key === modelsDrawn) return;
  modelsDrawn = key;
  $("models").replaceChildren(...s.models.map(m => {
    const fits = { now: "Fits now", close: "Fits if you close programs", no: "Too big beside the game" }[s.advice.fits[m.id]];
    const score = m.test ? `${m.test.right} of ${m.test.of} orders understood here, ${m.test.seconds} s each` : m.score ? `${m.score} of 40 orders understood in our test` : "Not measured yet";
    const loading = d && d.id === m.id && !d.finished && !d.error, testing = t && t.id === m.id && !t.over, used = s.in_use === m.file;
    const buttons = [];
    if (loading) buttons.push(h("progress", { max: 100, value: d.percent }), h("button", { onclick: () => send("/api/stop-download") }, `Stop at ${Math.floor(d.percent)}%`));
    else if (!m.here) buttons.push(h("button", { onclick: () => send("/api/download", { id: m.id }) }, `Download ${gb(m.gb)}`));
    else {
      buttons.push(h("button", { disabled: testing, onclick: () => send("/api/test", { id: m.id }) }, testing ? `Testing ${t.done} of ${t.of}` : "Test"));
      if (!used) buttons.push(h("button", { onclick: () => send("/api/settings", { model: m.id }) }, "Use"));
    }
    const wrong = d && d.id === m.id && d.error && d.error !== "stopped" ? d.error : t && t.id === m.id && t.error;
    return h("div.model", {}, h("div", {}, h("b", {}, m.name), used && h("span.pick", {}, "In use"), !used && s.advice.pick === m.id && h("span.pick", {}, "Recommended"),
      h("p.dim", {}, `${m.about} ${score}.`), wrong && h("p.warn", {}, wrong)),
      h("span", { className: s.advice.fits[m.id] === "now" ? "" : "warn" }, `${fits}, needs ${gb(m.needs)}`), h("div.do", {}, ...buttons));
  }));
}
function pilotsNow() {
  return [...document.querySelectorAll(".pilot")].map(e => ({ name: e.querySelector(".name").value, role: e.querySelector(".role").value,
    enabled: e.querySelector(".enabled").checked, picks_targets: !!e.querySelector(".picks")?.checked,
    personality: e.querySelector(".manner").value || null, memory: !!e.querySelector(".remembers")?.checked, model: e.querySelector(".uses").value || null, instructions: e.querySelector("textarea").value }));
}
const savePilots = () => send("/api/settings", { pilots: pilotsNow() });
function drawPilots() {
  const key = JSON.stringify([s.settings.pilots, s.models.filter(m => m.here).map(m => m.id)]);
  if (key === drawn || $("pilots").contains(document.activeElement) && drawn && document.activeElement.matches("input,textarea")) return;
  drawn = key; crewDrawn = "";
  $("pilots").replaceChildren(...s.settings.pilots.map((p, i) => {
    const role = h("select.role", { onchange: e => {
      const box = card.querySelector("textarea"), known = Object.values(s.roles).map(r => r.instructions);
      if (!box.value.trim() || known.includes(box.value)) box.value = s.roles[e.target.value].instructions;
      e.target.blur(); savePilots();
    } }, ...Object.entries(s.roles).map(([k, r]) => h("option", { value: k, selected: k === p.role }, r.name)));
    const uses = h("select.uses", { onchange: e => { e.target.blur(); savePilots(); } }, h("option", { value: "" }, "The shared one"),
      ...s.models.filter(m => m.here).map(m => h("option", { value: m.id, selected: m.id === p.model }, m.name)));
    const manner = h("select.manner", { onchange: e => { e.target.blur(); savePilots(); } }, h("option", { value: "" }, "As in the instructions"),
      ...Object.entries(s.personalities).map(([k, name]) => h("option", { value: k, selected: k === p.personality }, name)));
    const heard = h("p.heard", { "aria-live": "polite" });
    const line = h("input", { maxLength: 200, placeholder: p.role === "helper" ? "where do I sell ore?" : "cover me, there's a raider behind us", "aria-label": `Say something to ${p.name}` });
    const card = h("article.pilot", { id: `pilot-${i}`, style: `--c:${colour(p.name)}` },
      h("div.top", {}, h("label", {}, "Name in the game", h("input.name", { value: p.name, maxLength: 20, onchange: savePilots })),
        h("label", {}, "Role", role), h("label", {}, "Personality", manner), h("label", {}, "Model", uses),
        h("button", { onclick: () => send("/api/settings", { pilots: pilotsNow().filter((_, n) => n !== i) }), "aria-label": `Remove ${p.name}` }, "Remove")),
      h("div.duty", {}, h("label", {}, h("input.enabled", { type: "checkbox", checked: p.enabled !== false, onchange: savePilots }), "On duty"),
        h("p.dim", {}, s.roles[p.role].does)),
      p.role === "wingman" && h("div.duty", {}, h("label", {}, h("input.picks", { type: "checkbox", checked: p.picks_targets === true, onchange: savePilots }), "Model picks targets"),
        h("p.dim", {}, "Experimental. Shot at by several enemies, its ships attack the one the model chooses and go on to the next until none is near.")),
      p.role !== "helper" && h("div.duty", {}, h("label", {}, h("input.remembers", { type: "checkbox", checked: p.memory === true, onchange: savePilots }), "Remembers"),
        h("p.dim", {}, "Keeps what you tell it to remember and a short count of every flight, on this PC only. It changes how it talks, never how it flies.")),
      h("div.memory", {}),
      h("label", {}, "Instructions: who it is and how it talks", h("textarea", { value: p.instructions, maxLength: 1500, onchange: savePilots })),
      h("div.crew", {}),
      h("form.row.try", { onsubmit: async e => {
        e.preventDefault();
        if (!line.value.trim()) return;
        heard.textContent = "Thinking. The first answer takes longer, because the model has to load.";
        const r = await post("/api/rehearse", { pilot: pilotsNow()[i], text: line.value });
        heard.textContent = !r ? "" : (r.answer ? `“${r.answer}”` : r.orders.map(o => `${o.ship === "all" ? "Every ship" : o.ship}: ${o.do}${o.target ? ` ${o.target === "player" ? "you" : o.target}` : ""}`).join("; "))
          + `  (${r.seconds} s${r.sample ? `, from the handbook page ${r.sample}` : ""}${r.only_tried ? ", only tried out: nothing was written down" : ""})`;
      } }, line, h("button", {}, "Try it")), heard);
    return card;
  }));
}
function drawCrew() {
  const lit = s.crew.some(c => c.connected), key = JSON.stringify([s.crew, s.flying, s.game_says, lit]);
  if (key === crewDrawn) return;
  crewDrawn = key;
  document.querySelectorAll(".pilot").forEach((card, i) => {
    const c = s.crew[i], p = s.settings.pilots[i];
    if (!c) return;
    const helper = p.role === "helper", steps = [["On board in the game", c.aboard], ["Connected", c.connected]];
    if (!helper) steps.push([c.ships.length > 6 ? `Leads ${c.ships.length} ships` : c.ships.length ? `Leads ${c.ships.map(x => x.name).join(", ")}` : "Has ships", c.ships.length > 0]);
    let next = "", light = null;
    if (p.enabled === false) next = "Off duty. Check On duty to include this pilot in the flight.";
    else if (!s.pc.game) next = "Start the game and load your save.";
    else if (s.game_says && !c.connected) next = s.game_says;
    else if (c.wrong_kind) next = helper ? `In the game ${p.name} is a pilot. Switch on "Your helper" for it there.` : `In the game ${p.name} is the helper. Pick the role Helper here, or take on a companion with that name.`;
    else if (!c.aboard && !c.connected) {
      next = `In the game press P, open AI companions, ${lit ? `press + ${helper ? "Helper" : "Companion"}` : `type ${p.name}, press Take on board`} and check that its name is ${p.name}.`;
      if (lit) light = "board";
      if (c.matches.length && !c.connected) {
        next = h("div", {}, `${p.name} is missing. Use a free in-game name or add ${p.name} under AI companions.`,
          h("div.row", {}, ...c.matches.map(name => h("button", { onclick: () => {
            card.querySelector(".name").value = name;
            savePilots();
          } }, `Use ${name}`))));
      }
    } else if (!s.flying) next = "Ready. Press Launch at the top.";
    else if (!c.connected) next = c.status;
    else if (!helper && !c.ships.length) { next = p.role === "missions" ? `On the AI companions page pick ${p.name}, switch on BRAIN, and switch on The whole company or entrust it some ships.` : `On the AI companions page pick ${p.name}, tick its ships and press Entrust.`; light = "ships"; }
    else if (c.status !== "In the game") next = c.status;
    card.querySelector(".crew").replaceChildren(h("ol.steps", {}, ...steps.map(([t, done]) => h("li", { className: done ? "done" : "" }, t))),
      next && h("div.next", {}, typeof next === "string" ? h("p", {}, next) : next, light && h("button", { onclick: () => send("/api/show", { name: p.name, what: light }) }, "Show me in the game")) || "");
  });
}
const memoryDrawn = new WeakMap(), memoryOpen = new Set();
function drawMemories() {
  document.querySelectorAll(".pilot").forEach((card, i) => {
    const p = s.settings.pilots[i], box = card.querySelector(".memory"), m = p && s.memories[p.name];
    if (!m) return;
    const key = JSON.stringify([m, p.memory]), typing = box.contains(document.activeElement) && document.activeElement.value;
    if (key === memoryDrawn.get(box) || typing) return;
    memoryDrawn.set(box, key);
    const some = m.notes.length + m.flights.length > 0;
    if (!p.memory && !some) return box.replaceChildren();
    const add = h("input", { maxLength: 160, placeholder: "I hate mining", "aria-label": `Something ${p.name} should remember` });
    const erase = h("button", { type: "button", onclick: () => {
      if (!erase.dataset.sure) { erase.dataset.sure = "1"; erase.textContent = "Press again to erase everything"; setTimeout(() => { delete erase.dataset.sure; erase.textContent = "Erase everything"; }, 5000); }
      else send("/api/forget", { name: p.name });
    } }, "Erase everything");
    box.replaceChildren(h("details", { open: memoryOpen.has(p.name), ontoggle: e => memoryOpen[e.target.open ? "add" : "delete"](p.name) }, h("summary", {}, `What ${p.name} remembers (${m.notes.length + m.flights.length})${p.memory ? "" : ", not used while switched off"}`),
      m.problem && h("p.warn", {}, m.problem),
      m.notes.length > 0 && h("ul.notes", {}, ...m.notes.map(n => h("li", {}, h("span", {}, n.text),
        h("button", { type: "button", "aria-label": `Forget ${n.text}`, onclick: () => send("/api/forget", { name: p.name, note: n.id }) }, "Forget")))),
      m.flights.length > 0 && h("ul.flights", {}, ...m.flights.map(t => h("li", {}, t))),
      !some && h("p.dim", {}, `Nothing yet. In the game say “${p.name}, remember that I hate mining”, or write it here.`),
      p.memory && h("form.row", { onsubmit: async e => {
        e.preventDefault();
        const text = add.value.trim();
        if (!text) return;
        add.value = "";
        if (!await send("/api/remember", { name: p.name, text })) add.value = text;
      } }, add, h("button", {}, "Remember")),
      some && erase));
  });
}
let setupKey = "", adding = false;
async function recruit(body) {
  if (adding) return;
  adding = true;
  try {
    const result = await send("/api/add-pilots", body);
    if (result?.added.length) {
      $("added").textContent = `Added ${result.added.join(" and ")}. Select a name to see setup steps.`;
      if (!body.preset && !body.seat) $("newname").value = "";
    }
  } finally { adding = false; }
}
function drawSetup() {
  const pilots = s.settings.pilots, full = pilots.length >= 8, scenario = s.space_ceo;
  const key = JSON.stringify([pilots, s.available, s.ceo_plan, scenario, s.flying, s.next_name,
    s.crew.map(c => [c.aboard, c.connected, c.ships.length]), !!s.pc.game]);
  if (key === setupKey) return;
  setupKey = key;
  const installed = scenario.state === "installed";
  $("ceostate").textContent = installed ? `${scenario.selected ? "Selected" : "Installed"} · v${scenario.version}` : "Scenario";
  $("ceonext").textContent = {
    installed: scenario.selected ? "Selected in Mods. Open Scenarios → Space CEO → Play or continue your save." :
      "Choose Space CEO under Scenarios and press Play. Restart the game if it was open during installation.",
    available: "Install the bundled scenario in the game’s Mods folder. No AI model required.",
    missing_source: "Extract the full Squadron ZIP to restore the bundled scenario.",
    missing_game: "Find Galaxy Unwritten in Steam and copy scenario/SpaceCEO into GalaxyUnwritten/Mods.",
    conflict: "Check the existing Mods/SpaceCEO folder. Squadron will leave its files untouched."
  }[scenario.state];
  $("installceo").hidden = scenario.state !== "available";
  const plan = s.ceo_plan, add = plan.add || [];
  $("addcrew").hidden = !!plan.problem;
  $("addcrew").disabled = !add.length;
  $("addcrew").textContent = add.length ? `${s.flying ? "Add & fly" : "Add"} ${add.map(p => p.name).join(" + ")}` : "Crew configured";
  $("addcrew").onclick = () => recruit({ preset: "ceo", preview: add });
  $("crewnote").textContent = plan.problem || (add.length ? "Keeps your existing pilots." : "Check On duty for the pilots you want to fly.");
  $("capacity").textContent = `${pilots.length} / 8`;
  $("roster").replaceChildren(...pilots.map((p, i) => {
    const c = s.crew[i];
    const state = p.enabled === false ? "Off duty" : c.connected ? (c.ships.length ? `${c.ships.length} ship${c.ships.length === 1 ? "" : "s"}` : "Connected")
      : c.aboard ? "On board" : s.flying ? "Waiting" : "Ready to set up";
    return h("a.member", { href: `#pilot-${i}`, style: `--c:${colour(p.name)}` }, h("b", {}, p.name),
      h("span", {}, s.roles[p.role].name), h("span.dim", {}, state));
  }));
  if (!$("newrole").children.length) {
    $("newrole").append(...Object.entries(s.roles).map(([role, r]) => h("option", { value: role }, r.name)));
  }
  $("newname").placeholder = s.next_name;
  $("newname").disabled = $("newrole").disabled = $("add").disabled = full;
  $("add").textContent = full ? "Roster full" : s.flying ? "Add & fly" : "Add pilot";
  $("newrole").onchange = () => {
    $("rolehint").textContent = full ? "Remove a pilot to free a slot." : s.roles[$("newrole").value].does;
  };
  $("newrole").onchange();
  $("seats").replaceChildren();
  if (!full && s.available.length) {
    $("seats").append(h("h3", {}, s.flying ? "Add & fly from your game" : "Free in your game"), h("div.row", {}, ...s.available.map(seat => {
      const role = seat.helper ? "helper" : "wingman";
      return h("button", { onclick: () => recruit({ name: seat.name, role, seat: true }) },
        `+ ${seat.name} · ${s.roles[role].name}`);
    })));
  }
}
let serverShown = null;
function drawRest() {
  const game = `Galaxy Unwritten ${s.version || ""}`.trim();
  const status = s.pc.game ? s.game_says || `${s.connection} link ready. ${s.crew.filter(c => c.connected).length} of ${s.settings.pilots.filter(p => p.enabled !== false).length} pilots connected.`
    : s.found_game ? "Start the game and load a save." : "Game folder not found in Steam. Start the game to try the native link.";
  $("where").textContent = `${game} · ${status}` + (s.flying && s.loaded.length ? ` ${s.loaded.join(" and ")} loaded.` : "");
  $("fly").textContent = s.flying ? "Stand down" : "Launch"; $("fly").classList.toggle("on", s.flying);
  $("fly").disabled = !s.flying && (!s.runner || !s.in_use || !s.settings.pilots.some(p => p.enabled !== false));
  $("launchhint").textContent = !$("fly").disabled ? "" : !s.runner ? "Set up llama.cpp under Model to launch." :
    !s.in_use ? "Download a model to launch." : s.settings.pilots.length ? "Select On duty for at least one pilot." : "Add a pilot to launch.";
  $("runner").hidden = !!s.runner;
  $("using").textContent = s.runner || "none found yet";
  if (serverShown !== s.settings.server && document.activeElement !== $("server")) $("server").value = serverShown = s.settings.server;
  document.querySelectorAll("[data-device]").forEach(b => b.setAttribute("aria-pressed", b.dataset.device === s.settings.device));
  $("devnote").textContent = s.settings.device === "gpu" ? "Faster, but takes graphics memory from the game." : "Leaves the graphics card to the game.";
  if (!$("order").children.length) $("order").append(...s.orders.map(o => h("option", {}, o)));
  $("phrases").replaceChildren(...s.settings.phrases.map(([t, o], i) => h("span", {}, `“${t}” means ${o}`,
    h("button", { "aria-label": `Forget ${t}`, onclick: () => send("/api/settings", { phrases: s.settings.phrases.filter((_, n) => n !== i) }) }, "Forget"))));
  const last = s.radio.length ? s.radio[s.radio.length - 1].n : 0;
  if (last !== lastLine) {
    lastLine = last;
    const words = { player: "orders", reflex: "on its own", refused: "refused", job: "mission", unsaid: "not said", failed: "problem", joined: "joined the game", loading: "loading" };
    $("radio").replaceChildren(...(s.radio.length ? s.radio.map(r => h("li", { className: r.kind === "said" ? "" : "order" }, h("time", {}, r.at),
      h("b", { style: `--c:${r.who && r.who !== "You" ? colour(r.who) : "var(--text)"}` }, r.who || "Squadron"), h("span", {}, r.kind === "said" ? r.text : `${words[r.kind] || r.kind}${r.text ? `: ${r.text}` : ""}`)))
      : [h("li", {}, "Nothing yet. What you and your pilots say appears here.")]));
    $("radio").scrollTop = $("radio").scrollHeight;
  }
}
async function look() {
  try { s = await (await fetch("/api/state")).json(); } catch { complain("Squadron has stopped. Start it again with start-squadron.bat."); return; }
  if ($("notice").textContent.startsWith("Squadron has stopped")) complain("");
  if (!s.pc) return;
  drawSetup(); drawGauges(); drawAdvice(); drawModels(); drawPilots(); drawCrew(); drawMemories(); drawRest();
}
$("fly").onclick = () => send("/api/fly", { on: !s.flying });
$("install").onclick = () => send("/api/install-runner");
$("ownform").onsubmit = e => { e.preventDefault(); send("/api/settings", { server: $("server").value }); };
document.querySelectorAll("[data-device]").forEach(b => b.onclick = () => send("/api/settings", { device: b.dataset.device }));
$("installceo").onclick = async () => {
  $("installceo").disabled = true;
  try { await send("/api/space-ceo"); } finally { $("installceo").disabled = false; }
};
$("recruit").onsubmit = e => {
  e.preventDefault();
  recruit({ name: $("newname").value.trim() || $("newname").placeholder, role: $("newrole").value });
};
$("teach").onsubmit = e => {
  e.preventDefault();
  const text = $("phrase").value.trim();
  if (!text) return;
  $("phrase").value = "";
  send("/api/settings", { phrases: [...s.settings.phrases, [text, $("order").value]] });
};
look(); setInterval(look, 2000);
