"use strict";
const $ = (id) => document.getElementById(id), all = (q) => [...document.querySelectorAll(q)];
const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
let S = null, held = null, notice = null, cat = "", page = 0, histKey = "", view = "setup";
const goTo = (v) => { view = $("view-" + v) ? v : "setup"; };        // "program" of older versions is part of Setup now
goTo(location.hash.slice(1));
window.addEventListener("hashchange", () => { goTo(location.hash.slice(1)); render(); });
const LADDER = [1, 2, 3, 4, 5, 6, 8, 10, 12, 15, 20, 25, 33, 40, 50, 66, 80, 100];
const every = (p) => { const h = 100 / p; return h <= 1.05 ? "about one every hour" : `about one every ${h < 10 ? h.toFixed(1).replace(/\.0$/, "") : Math.round(h)} hours`; };
const RATE = { off: "Only the events you plan yourself in the panel.", rare: "About one every 20 hours of running time.", normal: "About one every 8 hours of running time.",
  often: "About one every 3 hours of running time.", busy: "About one every hour of running time." };

// ---------------------------------------------------------------- companion
async function act(body) {
  try {
    const r = await fetch("/api/do", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    if (!r.ok) toast(`The program refused this (${r.status}). Open this page by double-clicking its icon next to the clock.`);
  } catch { /* shown as not running */ }
  setTimeout(poll, 150);
}
async function poll() {
  try { S = await (await fetch("/api/state")).json(); } catch { S = null; }
  render();
}
function toast(t) { $("toast").textContent = t; $("toast").hidden = false; clearTimeout(toast.t); toast.t = setTimeout(() => { $("toast").hidden = true; }, 5000); }

// ---------------------------------------------------------------- colours
const rgb = (h) => [1, 3, 5].map((i) => parseInt(h.substr(i, 2), 16));
const rgba = (h, a) => `rgba(${rgb(h).join(",")},${a})`;
const mix = (a, b, t) => "#" + rgb(a).map((v, i) => Math.round(v + (rgb(b)[i] - v) * t).toString(16).padStart(2, "0")).join("");
const lum = (h) => { const c = rgb(h).map((v) => (v /= 255) <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4); return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]; };
const contrast = (a, b) => { const x = lum(a), y = lum(b); return (Math.max(x, y) + 0.05) / (Math.min(x, y) + 0.05); };

function preview(v, glass) {
  const p = $("prev"), card = p.querySelector(".p-card"), icon = p.querySelector(".p-icon"), box = p.querySelector(".p-box"), btn = p.querySelector(".p-btn"), half = v.grad_size / 2;
  card.style.background = v.grad ? `linear-gradient(${v.grad_dir}deg, ${rgba(v.bg, v.alpha)} ${50 - half}%, ${rgba(v.bg2, v.alpha)} ${50 + half}%)` : rgba(v.bg, v.alpha);
  card.style.color = v.text; card.style.borderColor = rgba(mix(v.box, v.text, 0.2), 0.6); card.classList.toggle("glass", glass);
  p.querySelector(".p-head").style.background = box.style.background = rgba(v.box, v.box_alpha);
  p.querySelector("em").style.color = v.accent;
  btn.style.background = v.accent; btn.style.color = lum(v.accent) > 0.3 ? "#0b1020" : "#fff";
  icon.style.background = v.icon_bg; icon.style.borderColor = mix(v.icon_bg, v.icon_fg, 0.35); icon.querySelector("svg").style.fill = v.icon_fg;
  icon.style.opacity = v.icon_idle; icon.title = "As it looks with nothing going on";
  $("hard").hidden = contrast(v.text, mix("#7a93ad", v.grad ? mix(v.bg, v.bg2, 0.5) : v.bg, v.alpha)) >= 3;
}
// the page itself in the colours of the panel's theme (solid: a page has nothing to show through)
function paint(v) {
  const r = document.documentElement.style, back = v.grad ? mix(v.bg, v.bg2, 0.5) : v.bg, light = lum(back) > 0.4;
  const surface = mix(v.bg, v.box, Math.max(0.3, Math.min(0.85, v.box_alpha + 0.1)));
  const accent = contrast(v.accent, surface) >= 2 ? v.accent : v.text;
  const vars = { "--bg": v.bg, "--surface": surface, "--surface-2": mix(surface, v.text, 0.08), "--line": mix(surface, v.text, 0.16), "--text": v.text,
    "--muted": mix(v.text, surface, 0.42), "--accent": accent, "--on-accent": lum(accent) > 0.3 ? "#0b1020" : "#ffffff", "--track": mix(surface, v.text, 0.22) };
  for (const k in vars) r.setProperty(k, vars[k]);
  r.colorScheme = light ? "light" : "dark";
  document.body.style.background = v.grad ? `linear-gradient(${v.grad_dir}deg, ${v.bg} ${50 - v.grad_size / 2}%, ${v.bg2} ${50 + v.grad_size / 2}%) fixed` : v.bg;
}
// the slider or colour being moved keeps its own value until the companion has answered
function edit(k, v, done) {
  held = { ...(held || {}), [k]: v };
  render();
  if (done) { const q = held; act({ cmd: "look", set: q }).then(() => setTimeout(() => { held = null; }, 200)); }
}

// ---------------------------------------------------------------- drawing
const seg = (id, v) => all(`#${id} button`).forEach((b) => b.classList.toggle("on", b.dataset.v === v));
const put = (n, v) => { if (document.activeElement !== n || n.type === "checkbox") { if (n.type === "checkbox") n.checked = !!v; else n.value = v; } };
function render() {
  all("nav button").forEach((b) => b.classList.toggle("on", b.dataset.view === view));
  all("main > section").forEach((s) => { s.hidden = s.id !== "view-" + view; });
  $("dot").className = "dot" + (!S ? "" : S.connected ? " on" : " wait");
  $("sub").textContent = !S ? "The program is not running" : !S.connected ? "Waiting for the simulator" : S.airport ? `At ${S.airport.icao}${S.units.length ? `, ${S.units.length} vehicles out` : ""}` : "Connected, no airport nearby";
  document.querySelector("main").classList.toggle("off", !S);
  if (!S) return;
  const L = S.look, v = { ...L.v, ...(held || {}) }, follow = L.theme === "clearway", c = S.config, P = S.program;
  document.documentElement.dataset.theme = lum(v.bg) > 0.4 ? "light" : L.theme === "black" ? "black" : "dark";
  paint(v);
  seg("theme", L.theme);
  document.querySelector('#theme [data-v="clearway"]').hidden = !L.clearway;
  $("followBox").hidden = !follow; $("colours").hidden = follow;
  $("glassRow").classList.toggle("off", follow); $("animRow").classList.toggle("off", follow);
  put($("glass"), L.glass); put($("anim"), L.anim);
  if (!render.size) { put($("scale"), L.scale); $("scaleV").textContent = L.scale + "%"; }
  $("coloursOf").textContent = "of " + L.theme[0].toUpperCase() + L.theme.slice(1);
  all("[data-k]").forEach((n) => { if (n.value !== v[n.dataset.k]) n.value = v[n.dataset.k]; });
  all("[data-n]").forEach((n) => {
    const k = n.dataset.n, pc = !k.startsWith("grad");
    n.value = pc ? Math.round(v[k] * 100) : v[k];
    n.parentNode.querySelector("b").textContent = n.value + (k === "grad_dir" ? "°" : "%");
  });
  $("grad").checked = !!v.grad; $("gradBox").hidden = !v.grad; $("reset").hidden = !L.edited;
  preview(v, L.glass);

  garage(S.vehicles);
  voice(S.voice);
  $("cars").hidden = $("sirensRow").hidden = !S.full;
  seg("livery", c.livery);
  all("[data-c]").forEach((n) => put(n, c[n.dataset.c]));
  all("[data-r]").forEach((n) => { if (n !== render.moving) n.value = c[n.dataset.r]; n.parentNode.querySelector("b").textContent = n.value + (n.dataset.r === "volume" ? "%" : ""); });
  put(document.querySelector('[data-c="metar"]'), P.metar);
  $("soundErr").hidden = !P.sound; $("soundErr").textContent = P.sound ? "No sound: " + P.sound : "";

  seg("rate", S.events.rate);
  seg("max3", S.events.max3 === null ? "any" : String(S.events.max3));
  const q = S.events.quiet;
  $("quiet").hidden = !q;
  if (q) $("quiet").textContent = `Quiet for now, after "${q.title}": ` + (q.rest ? "nothing new comes by chance until your next flight." : `nothing new comes by chance for ${q.min} more minutes of running time.`);
  flight(S);
  chosen(S.events);
  $("rateCustom").hidden = S.events.rate !== "custom";
$("pctRow").hidden = S.events.rate === "off";
if (!pctHeld) $("pct").value = LADDER.indexOf(S.events.pct) < 0 ? 8 : LADDER.indexOf(S.events.pct);
$("pctV").textContent = LADDER[+$("pct").value] + "%";
$("rateHint").textContent = (S.events.rate === "off" ? RATE.off : `A ${S.events.pct}% chance per hour of running time: ${every(S.events.pct)}.`) + ` ${S.events.count} so far, in ${S.events.hours.toFixed(1)} hours.`;
  const key = S.events.history + "|" + cat + "|" + page;
  if (view === "history" && key !== histKey) { histKey = key; history_(); }

  all("[data-p]").forEach((n) => put(n, n.dataset.p === "with_sim" ? P.with_sim.on : P[n.dataset.p]));
  $("withSimRow").hidden = !P.with_sim.available;
  const a = S.aircraft, facts = [["Version", S.version], ["Simulator", S.connected ? "connected" : "not connected"], ["Aircraft", a ? a.type : "none yet"],
    a && ["Doors and engines", a.profile ? (a.profile === "own" ? "from your GSX profile" : "from the GSX profile that came with the aircraft") : { "aircraft files": "from the aircraft's own files", simulator: "from the simulator" }[a.measured] || "typical figures for this type"],
    ["Airport", S.airport ? `${S.airport.icao}, taxiways from ${S.airport.source}` : "none nearby"], S.full && ["GSX passengers", S.gsx ? "found" : "not found: only the stretcher is available"],
    P.gatefinder && ["GateFinder", "linked"], P.known !== null && ["Airports to divert to", `${P.known} looked up so far`],
    ["Stories", S.events.total]].filter(Boolean);
  const h = facts.map(([k, t]) => `<dt>${k}</dt><dd>${esc(t)}</dd>`).join("");
  if ($("facts").dataset.h !== h) { $("facts").dataset.h = h; $("facts").innerHTML = h; }
  $("gsxTip").hidden = !(S.connected && S.full && S.gsx && a && !a.profile);
  const n = S.notices.at(-1);
  if (n && notice !== null && n.t > notice && n.kind === "warn") toast(n.text);
  notice = n ? n.t : 0;
}

const PH = [["g", "At the gate"], ["o", "Taxiing out"], ["h", "On the runway"], ["c", "Climb"], ["r", "Cruise"], ["d", "Descent"], ["i", "Taxiing in"], ["p", "Parked after the flight"]];
async function chosen(E) {
  if (!chosen.cats) {
    chosen.cats = {};
    try { const r = await (await fetch("/api/scenarios")).json(); for (const k in r) chosen.cats[k] = r[k]; } catch { chosen.cats = null; return; }
  }
  const phases = E.off_phases || "", cats = E.off_cats || [], lists = Object.values(chosen.cats).flatMap((c) => c.list), n = E.possible;
  const btn = (attr, k, name, count, off) => `<button ${attr}="${k}" class="${off ? "" : "on"}" aria-pressed="${!off}">${esc(name)} <small>${count}</small></button>`;
  const h1 = PH.map(([k, name]) => btn("data-ph", k, name, n ? n.phases[k] : lists.filter((x) => x[2].includes(k)).length, phases.includes(k))).join("");
  const h2 = Object.entries(chosen.cats).map(([k, c]) => btn("data-ct", k, c.name, n ? n.cats[k] : c.list.length, cats.includes(k))).join("");
  if ($("offPh").dataset.h !== h1) { $("offPh").dataset.h = h1; $("offPh").innerHTML = h1; }
  if ($("offCat").dataset.h !== h2) { $("offCat").dataset.h = h2; $("offCat").innerHTML = h2; }
  $("offN").textContent = n ? `${n.left} of ${E.total} stories` : `all ${E.total} stories`;
  $("offNone").hidden = !n; $("offWarn").hidden = !n || n.left > 0;
}

function flight(S) {
  const B = S.simbrief || {}, p = B.plan;
  seg("flight", S.events.flight || "auto");
  $("flightHint").textContent = (S.events.flight === "auto" ? (S.events.cargo ? "Now: a cargo flight" : "Now: a passenger flight") + (B.used ? ", from your SimBrief plan." : ", from the aircraft's name. A plan without passengers makes it a cargo flight.") :
    S.events.cargo ? "Only stories that fit a freighter: the crew, the load, dangerous goods, animals, cold chain, doors." : "Stories with passengers and cabin crew, and all the others.");
  if (!flight.typed) put($("sbUser"), B.user || "");
  const kg = p && p.cargo_kg >= 1000 ? `${(p.cargo_kg / 1000).toFixed(1)} t` : p ? `${p.cargo_kg} kg` : "";
  $("sbNote").textContent = B.busy ? "Loading..." : B.error ? B.error : p ? `${p.callsign ? p.callsign + ", " : ""}${p.origin} to ${p.dest}${p.alt ? " (alternate " + p.alt + ")" : ""}, ${p.type}, ` +
    `${p.pax ? p.pax + " passengers" : "no passengers"}, ${kg} of cargo, FL${p.level}, ${Math.floor(p.minutes / 60)} h ${String(p.minutes % 60).padStart(2, "0")}.` +
    (B.used ? " Used for the events." : " Not used now: it is not for where the aircraft is.") : B.user ? "" : S.program.gatefinder ? "Without SimBrief, the flight in GateFinder is used." : "Without SimBrief everything works too; the stories then just do not know your destination.";
  $("sbLoad").disabled = !!B.busy;
}

function voice(V) {
  $("voiceGet").hidden = V.there && !V.busy; $("voiceSet").hidden = !V.there || V.busy;
  $("voiceLoad").disabled = $("voiceUse").disabled = V.busy; $("voiceHand").hidden = V.busy;
  $("voiceLoad").textContent = V.busy ? `Working, ${V.part}%` : "Download voices";
  $("voiceNote").textContent = V.busy ? "You can go on using everything else." : `${V.mb} MB to download, about ${Math.round(V.mb * 1.88 / 10) * 10} MB on the disk. While somebody speaks, it uses about 500 MB of memory.`;
  put($("voiceOn"), V.on); put($("voiceAtc"), V.atc); seg("voiceMe", V.captain); seg("voiceCo", V.company);
  if (!voice.held) $("voiceVol").value = V.volume;
  $("voiceVolV").textContent = $("voiceVol").value + "%"; $("voiceTest").disabled = !V.on;
  $("voiceErr").hidden = !V.error; $("voiceErr").textContent = V.error;
}

function garage(G) {
  $("garage").hidden = !G;
  if (!G) { $("remake").hidden = true; return; }
  const ready = G.sims.filter((s) => s.build && s.gsx), made = G.sims.some((s) => s.made);
  const rows = G.sims.flatMap((s) => [[`MSFS ${s.year}`, (s.made ? s.remake ? "made by an older version: make them again" : s.old ? "vehicles are made (by an older version, they still work)" : "vehicles are made" : "no vehicles yet")],
    ["H145 Action Pack", s.build ? `found, build ${s.build}${s.build === 500 || s.build === 406 ? "" : ": builds 406 and 500 were tried"}` : s.build === 0 ? "found, build unknown" : "not found"], ["GSX", s.gsx ? "found" : "not found"],
    ["MSFS's own vehicles", s.base ? "found" : s.year === 2024 ? "the simulator places its own" : "not found: no airport fire truck and no stairs, a city fire engine comes instead"]]);
  const h = rows.map(([k, t]) => `<dt>${k}</dt><dd>${esc(t)}</dd>`).join("") || "<dt>Simulator</dt><dd>MSFS was not found on this PC</dd>";
  if ($("needs").dataset.h !== h) { $("needs").dataset.h = h; $("needs").innerHTML = h; }
  $("steps").hidden = made;
  const remake = G.sims.filter((s) => s.remake).map((s) => s.year);
  $("remake").hidden = !remake.length && !G.busy; $("remake").classList.toggle("busy", G.busy);
  $("remakeHead").textContent = G.busy ? (made ? "Making the vehicles again" : "Making the vehicles") : "Your vehicles need updating";
  $("remakeText").textContent = G.busy ? "Leave the simulator closed until this is done." : G.error || `This update changed the vehicles and effects of MSFS ${remake.join(" and ")}. ` + (S.connected ? "Close the simulator, then make them again." : "Make them again before you start the simulator. It takes about a minute.");
  $("remakeGo").textContent = G.busy ? `${G.part}%` : "Make them again"; $("remakeGo").disabled = G.busy || !ready.length;
  put($("full"), G.on && made); $("full").disabled = !made; $("garageOn").classList.toggle("off", !made);
  $("fullWhy").textContent = made ? "" : G.busy ? "the vehicles are being made" : ready.length ? "make the vehicles first" : "GSX and the H145 Action Pack are needed first";
  if (!garage.typed) put($("pack"), G.folder);
  $("make").textContent = G.busy ? `Working, ${G.part}%` : made ? "Make them again" : "Make the vehicles";
  $("make").disabled = G.busy || !ready.length; $("unmake").hidden = !made || G.busy; $("packSet").disabled = G.busy;
  $("makeNote").textContent = G.busy ? "Leave the simulator closed until this is done." : made ? (G.on ? "Made and switched on. Start the simulator after making them." : "Made, but switched off: turn on the switch above.") : "About 500 MB in the Community folder of each simulator. Close the simulator first.";
  $("makeErr").hidden = !G.error; $("makeErr").textContent = G.error;
}

async function history_() {
  reports();
  let r;
  try { r = await (await fetch(`/api/history?page=${page}&cat=${cat}`)).json(); } catch { return; }
  const names = {};
  (history_.all ||= await (await fetch("/api/scenarios")).json());
  for (const k in history_.all) names[k] = history_.all[k].name;
  $("histN").textContent = r.total ? `${r.total} event${r.total > 1 ? "s" : ""}` : "";
  $("cats").innerHTML = r.cats.length < 2 ? "" : ["", ...r.cats].map((k) => `<button data-cat="${k}" class="${k === cat ? "on" : ""}">${k ? esc(names[k] || "Follow-up") : "All"}</button>`).join("");
  $("hist").innerHTML = r.rows.map((e) => `<details data-past="${e.n}"><summary><span class="grow">${esc(e.title)}<small>${esc(e.kind)}${e.flight ? ", " + esc(e.flight) : ""}</small></span>` +
    `<span class="muted small">${new Date(e.time * 1000).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" })}<br>${esc(e.end)}</span></summary><div class="talk"></div></details>`).join("") ||
    '<p class="muted">Finished events appear here, with the whole conversation.</p>';
  $("pager").hidden = r.pages < 2; $("newer").disabled = !r.page; $("older").disabled = r.page >= r.pages - 1;
  $("pageN").textContent = `Page ${r.page + 1} of ${r.pages}`; $("forget").hidden = !r.total;
  page = r.page;
}
$("hist").addEventListener("toggle", async (ev) => {
  const d = ev.target, box = d.querySelector(".talk");
  if (!d.open || box.innerHTML) return;
  const e = await (await fetch("/api/history?n=" + d.dataset.past)).json();
  box.innerHTML = `<p>${esc(e.text)}</p>` + (e.talk || []).map((t) => `<div class="${t.me ? "me" : ""}"><small>${esc(t.by)}</small>${esc(t.text)}</div>`).join("") + (e.note ? `<p class="muted">${esc(e.end)}. ${esc(e.note)}</p>` : "") +
    (e.reported ? '<p class="muted">Reported as unrealistic</p>' : `<button class="ghost" data-report="${e.n}">Report as unrealistic</button>`);
}, true);
$("hist").addEventListener("click", async (ev) => {
  const n = ev.target.dataset.report, w = ev.target.dataset.why;
  if (n) ev.target.outerHTML = `<div class="why" data-n="${n}"><b class="small">What is wrong with it?</b><div class="chips">${WHY.map(([k, t]) => `<button data-why="${k}">${t}</button>`).join("")}</div></div>`;
  if (!w) return;
  const box = ev.target.closest(".why");
  await act({ cmd: "event", do: "report", n: +box.dataset.n, why: w });
  box.outerHTML = '<p class="muted">Reported as unrealistic</p>';
  reports();
});
const WHY = [["moment", "Wrong moment"], ["flight", "Wrong aircraft or flight"], ["much", "Too much"], ["answer", "Bad answer"], ["never", "Could never happen"], ["other", "Something else"]];
async function reports() {
  let r;
  try { r = (await (await fetch("/api/reports")).json()).text; } catch { return; }
  reports.text = r;
  const n = (r.match(/^## /gm) || []).length;
  $("repN").textContent = n || ""; $("repCopy").hidden = !n;
  $("repHint").textContent = n ? "Each one is kept with its conversation and where the aircraft was, in reports.txt next to the history." : "Use \"Report as unrealistic\" on an event, in the panel or in the history. It is kept here with everything needed to fix it.";
}
reports();
$("repCopy").addEventListener("click", () => navigator.clipboard.writeText(reports.text).then(() => toast("Copied")));

// ---------------------------------------------------------------- clicks
const click = (id, f) => $(id).addEventListener("click", f);
$("nav").addEventListener("click", (e) => { const b = e.target.closest("[data-view]"); if (b) { view = b.dataset.view; history.replaceState(null, "", "#" + view); scrollTo(0, 0); render(); } });
click("theme", (e) => { if (e.target.dataset.v) act({ cmd: "look", theme: e.target.dataset.v }); });
click("copy", () => act({ cmd: "look", copy: true }));
click("reset", () => act({ cmd: "look", reset: true }));
$("scale").addEventListener("input", () => { render.size = true; $("scaleV").textContent = $("scale").value + "%"; });
$("scale").addEventListener("change", () => act({ cmd: "look", scale: +$("scale").value }).then(() => { $("scale").blur(); render.size = false; }));
for (const k of ["glass", "anim"]) $(k).addEventListener("change", () => act({ cmd: "look", [k]: $(k).checked }));
all("[data-k]").forEach((n) => { n.addEventListener("input", () => edit(n.dataset.k, n.value)); n.addEventListener("change", () => edit(n.dataset.k, n.value, true)); });
all("[data-n]").forEach((n) => {
  const val = () => n.dataset.n.startsWith("grad") ? +n.value : n.value / 100;
  n.addEventListener("input", () => edit(n.dataset.n, val())); n.addEventListener("change", () => edit(n.dataset.n, val(), true));
});
$("grad").addEventListener("change", () => edit("grad", $("grad").checked, true));
click("livery", (e) => { if (e.target.dataset.v !== undefined) act({ cmd: "config", livery: e.target.dataset.v }); });
all("[data-c]").forEach((n) => n.addEventListener("change", () => act({ cmd: "config", [n.dataset.c]: n.checked })));
all("[data-r]").forEach((n) => {
  n.addEventListener("input", () => { render.moving = n; render(); });
  n.addEventListener("change", () => act({ cmd: "config", [n.dataset.r]: +n.value }).then(() => setTimeout(() => { render.moving = null; }, 200)));
});
$("full").addEventListener("change", () => act({ cmd: "vehicles", on: $("full").checked }));
$("pack").addEventListener("input", () => { garage.typed = true; });
click("packSet", () => act({ cmd: "vehicles", folder: $("pack").value }).then(() => { garage.typed = false; }));
const say = (b) => act({ cmd: "voice", ...b });
click("voiceLoad", () => say({ do: "download" })); click("voiceUse", () => say({ do: "file", path: $("voiceFile").value })); click("voiceTest", () => say({ do: "test" }));
click("voiceGone", () => { if (confirm("Remove the voices from this PC? They can be downloaded again.")) say({ do: "remove" }); });
click("voiceMe", (e) => { if (e.target.dataset.v) say({ captain: e.target.dataset.v }); });
click("voiceCo", (e) => { if (e.target.dataset.v) say({ company: e.target.dataset.v }); });
$("voiceOn").addEventListener("change", () => say({ on: $("voiceOn").checked })); $("voiceAtc").addEventListener("change", () => say({ atc: $("voiceAtc").checked }));
$("voiceVol").addEventListener("input", () => { voice.held = true; $("voiceVolV").textContent = $("voiceVol").value + "%"; });
$("voiceVol").addEventListener("change", () => say({ volume: +$("voiceVol").value }).then(() => { voice.held = false; }));
click("max3", (e) => { const v = e.target.dataset.v; if (v) act({ cmd: "event", do: "limit", n: v === "any" ? null : +v }); });
click("check", async () => {
  $("check").disabled = true;
  try {
    const r = await (await fetch("/api/setup")).json(), bad = r.rows.filter((x) => x.ok === false).length;
    $("checks").innerHTML = r.rows.map((x) => `<li class="${x.ok ? "ok" : x.ok === null ? "meh" : "no"}"><b>${esc(x.what)}</b> <span>${esc(x.text)}</span></li>`).join("") + `<li class="sum">${bad ? "Start with the first line marked with a cross." : "Everything needed is in place."}</li>`;
    $("checks").hidden = $("papers").hidden = $("papersNote").hidden = false;
    click.report = r.report;
  } catch { toast("The program is not running"); }
  $("check").disabled = false;
});
click("papers", () => navigator.clipboard.writeText(click.report).then(() => toast("Copied")));
for (const id of ["make", "remakeGo"]) click(id, () => act({ cmd: "vehicles", do: "make" }));
click("unmake", () => { if (confirm("Remove the vehicles package from the Community folder? They can be made again.")) act({ cmd: "vehicles", do: "remove" }); });
click("flight", (e) => { if (e.target.dataset.v) act({ cmd: "event", do: "flight", flight: e.target.dataset.v }); });
$("sbUser").addEventListener("input", () => { flight.typed = true; });
const sbSave = () => act({ cmd: "event", do: "simbrief", user: $("sbUser").value }).then(() => { flight.typed = false; });
click("sbLoad", sbSave);
$("sbUser").addEventListener("keydown", (e) => { if (e.key === "Enter") sbSave(); });
click("offPh", (e) => { const k = e.target.closest("[data-ph]")?.dataset.ph, o = S.events.off_phases || ""; if (k) act({ cmd: "event", do: "pick", phases: o.includes(k) ? o.replace(k, "") : o + k }); });
click("offCat", (e) => { const k = e.target.closest("[data-ct]")?.dataset.ct, o = S.events.off_cats || []; if (k) act({ cmd: "event", do: "pick", cats: o.includes(k) ? o.filter((x) => x !== k) : [...o, k] }); });
click("offNone", () => act({ cmd: "event", do: "pick", phases: "", cats: [] }));
click("rate", (e) => { if (e.target.dataset.v && e.target.dataset.v !== "custom") act({ cmd: "event", do: "rate", rate: e.target.dataset.v }); });
let pctHeld = false;
$("pct").addEventListener("input", () => { pctHeld = true; $("pctV").textContent = LADDER[+$("pct").value] + "%"; });
$("pct").addEventListener("change", () => act({ cmd: "event", do: "rate", pct: LADDER[+$("pct").value] }).then(() => { pctHeld = false; }));
click("cats", (e) => { if (e.target.dataset.cat !== undefined) { cat = e.target.dataset.cat; page = 0; render(); } });
click("newer", () => { page--; render(); });
click("older", () => { page++; render(); });
click("forget", () => { if (confirm("Clear the whole event history? This cannot be undone.")) act({ cmd: "event", do: "forget" }); });
all("[data-p]").forEach((n) => n.addEventListener("change", () => act({ cmd: "program", [n.dataset.p]: n.checked })));
click("panelReset", () => { act({ cmd: "program", panel_reset: true }); toast("The icon goes back to the left side of the screen"); });

poll();
setInterval(() => { if (!document.hidden) poll(); }, 1500);
