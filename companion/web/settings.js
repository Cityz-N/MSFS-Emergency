"use strict";
const $ = (id) => document.getElementById(id), all = (q) => [...document.querySelectorAll(q)];
const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
let S = null, held = null, notice = null, cat = "", page = 0, histKey = "", view = "setup";
const goTo = (v) => { view = v === "services" ? "vehicles" : $("view-" + v) ? v : "setup"; };        // "services" was one page until 4.0.0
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

function popRules(p) {                                         // the sliders of the pop-up as styles; also in MEPanel.js
  var pale = lum(p.ink || "#ffffff") < 0.2 ? "255, 255, 255" : "0, 0, 0", d = p.dark / 100, s = p.spread / 100, e = p.edge / 100, a = [], i, w = [[1, 0], [-1, 0], [0, 1], [0, -1], [0.7, 0.7], [-0.7, 0.7], [0.7, -0.7], [-0.7, -0.7]];
  function one(x, y, blur, o) { a.push(x.toFixed(3) + "em " + y.toFixed(3) + "em " + blur.toFixed(3) + "em rgba(" + pale + ", " + (o * d).toFixed(3) + ")"); }
  if (e && d) for (i = 0; i < 8; i++) one(w[i][0] * e, w[i][1] * e, 0, 1);
  if (s && d) { one(0, 0, 0.06, 1); one(0, 0, 0.12, 1); one(0, 0.06, Math.min(0.19, s), 1); one(0, 0, s * 0.43, 0.85); one(0, 0, s, 0.7); }
  i = a.slice(); a = [];                                       // the red and amber words: an outline as well, or they are lost over snow (2.4 of the 4.5 that small text needs)
  if (s && d && e < 0.09) w.forEach(function (q) { one(q[0] * 0.09, q[1] * 0.09, 0, 1); });
  a = a.concat(i); i = i.join(", ") || "none";
  return { shadow: i, mark: a.join(", ") || "none", ground: function (c) { c = p.tint === "black" ? "#000000" : c; return "linear-gradient(90deg, " + c + " 0%, " + rgba(c, 0.45) + " " + p.length * 0.45 + "%, " + rgba(c, 0.13) + " " + p.length * 0.76 + "%, " + rgba(c, 0) + " " + p.length + "%)"; },       // the same colour down to nothing, and softly (measured in the simulator)
    depth: p.depth / 100, wide: p.wide / 100 };
}
function preview(v, glass, pop) {
  $("stage").className = "prev stage" + ["now", "before", "anim"].filter((k) => $("stage").classList.contains(k)).map((k) => " " + k).join("") + (pop.window === "clear" ? ` clear${pop.line === "off" ? " g-noline" : ""}` : "") + (pop.window === "clear" && lum(pop.ink) < 0.2 ? " inkdark" : "") + (pop.icon === "logo" ? " logo" : "");
  $("stage").style.setProperty("--ink", pop.ink); $("stage").style.setProperty("--ink2", mix(pop.ink, "#8494ae", 0.2)); $("stage").querySelector(".p-peek").style.fontSize = 13 * pop.size / 100 + "px";
  $("prev").classList.toggle("logo", pop.icon === "logo"); $("prev").style.setProperty("--logo", pop.logo);
  const rules = popRules(pop), sty = $("stage").querySelector(".p-peek").style;
  sty.setProperty("--shadow", rules.shadow); sty.setProperty("--mark", rules.mark); sty.setProperty("--ground", rules.ground("#ffc35c")); sty.setProperty("--depth", rules.depth); sty.setProperty("--wide", rules.wide + "em");
  const st = $("stage"), dot_ = st.querySelector(".p-icon"), peek = st.querySelector(".p-peek");                 // the pop-up as it comes in the simulator, in the same colours
  st.classList.toggle("glass", glass);
  dot_.style.background = rgba(v.icon_bg, v.icon_alpha); peek.style.backgroundColor = rgba(v.bg, v.alpha); peek.style.color = v.text;
  const p = $("prev"), card = p.querySelector(".p-card"), icon = p.querySelector(".p-icon"), idle = p.querySelector(".p-icon.idle"), box = p.querySelector(".p-box"), btn = p.querySelector(".p-btn"), half = v.grad_size / 2;
  card.style.background = v.grad ? `linear-gradient(${v.grad_dir}deg, ${rgba(v.bg, v.alpha)} ${50 - half}%, ${rgba(v.bg2, v.alpha)} ${50 + half}%)` : rgba(v.bg, v.alpha);
  card.style.color = v.text; card.style.borderColor = rgba(mix(v.box, v.text, 0.2), 0.6); card.classList.toggle("glass", glass);
  p.querySelector(".p-head").style.background = box.style.background = rgba(v.box, v.box_alpha);
  p.querySelector("em").style.color = v.accent;
  btn.style.background = v.accent; btn.style.color = lum(v.accent) > 0.3 ? "#0b1020" : "#fff";
  icon.style.background = rgba(v.icon_bg, v.icon_alpha); icon.style.borderColor = mix(v.icon_bg, v.icon_fg, 0.35); icon.querySelector("svg").style.fill = v.icon_fg;
  icon.title = "With vehicles out"; idle.title = "With no event and nobody dispatched"; idle.style.opacity = v.icon_idle;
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
const tick = (n, on) => { n.classList.toggle("on", !!on); n.setAttribute("aria-pressed", !!on); };
const AWAY = [300, 450, 525, 600, 750, 950, 1200, 1500, 2000, 2500, 3000];
const put = (n, v) => { if (document.activeElement !== n || n.type === "checkbox") { if (n.type === "checkbox") n.checked = !!v; else n.value = v; } };
function render() {
  all("nav button").forEach((b) => { b.classList.toggle("on", b.dataset.view === view); b.setAttribute("aria-current", b.dataset.view === view ? "page" : "false"); });
  const R = S && S.resume;
  $("resume").hidden = !R; $("despawn").disabled = !S || !S.loose;
  all("main > section").forEach((s) => { s.hidden = s.id !== "view-" + view; });
  $("dot").className = "dot" + (!S ? "" : S.connected ? " on" : " wait");
  $("sub").textContent = !S ? "The program is not running" : !S.connected ? "Waiting for the simulator" : S.airport ? `${S.water ? "On the water" : S.wild ? "Away from any airport" : `At ${S.airport.icao}`}${S.units.length ? `, ${S.units.length} vehicles out` : ""}` : "Connected, no airport nearby";
  if (R) $("sub").textContent += R.crash ? `. The program stopped ${R.min < 1 ? "just now" : R.min < 90 ? R.min + " min ago" : Math.round(R.min / 60) + " h ago"} during: ${R.what}` : `. Can be brought back: ${R.what}`;
  document.querySelector("main").classList.toggle("off", !S);
  if (!S) return;
  const L = S.look, v = { ...L.v, ...(held || {}) }, c = S.config, P = S.program;
  $("resume").title = R ? (R.how === "all" ? "Brings back: " : "Brings back only the event: ") + R.what : "";
  document.documentElement.dataset.theme = lum(v.bg) > 0.4 ? "light" : L.theme === "black" ? "black" : "dark";
  paint(v);
  seg("theme", L.theme);
  all("[data-fx]").forEach((n) => put(n, L[n.dataset.fx])); $("stage").classList.toggle("anim", !!L.anim);
  if (!render.size) { put($("scale"), L.scale); $("scaleV").textContent = L.scale + "%"; }
  $("coloursOf").textContent = "of " + L.theme[0].toUpperCase() + L.theme.slice(1);
  all("[data-k]").forEach((n) => { if (n.value !== v[n.dataset.k]) n.value = v[n.dataset.k]; });
  all("[data-n]").forEach((n) => {
    const k = n.dataset.n, pc = !k.startsWith("grad");
    n.value = pc ? Math.round(v[k] * 100) : v[k];
    n.parentNode.querySelector("b").textContent = n.value + (k === "grad_dir" ? "°" : "%");
  });
  $("grad").checked = !!v.grad; $("gradBox").hidden = !v.grad; $("reset").hidden = !L.edited;
  const pop = { ...L.pop, ...((held && held.pop) || {}) };
  all("[data-pop]").forEach((n) => n.querySelectorAll("button").forEach((b) => b.classList.toggle("on", b.dataset.v === pop[n.dataset.pop])));
  $("popMore").hidden = pop.window !== "clear"; $("popLogo").hidden = pop.icon !== "logo"; all(".ofRound").forEach((n) => { n.hidden = pop.icon === "logo"; });
  all("[data-ink]").forEach((n) => { if (n.value !== pop[n.dataset.ink]) n.value = pop[n.dataset.ink]; });
  all("[data-pn]").forEach((n) => {
    const k = n.dataset.pn; n.value = pop[k];
    n.parentNode.querySelector("b").textContent = k === "edge" || k === "wide" || k === "spread" ? (pop[k] ? (pop[k] * 0.13).toFixed(1) + " px" : "none") : pop[k] + "%";
  });
  document.querySelector('[data-of="dark"]').hidden = !pop.spread && !pop.edge; document.querySelector('[data-of="length"]').hidden = !pop.depth; document.querySelector('[data-of="wide"]').hidden = pop.line === "off";
  preview(v, L.glass, pop);

  garage(S.vehicles);
  voice(S.voice);
  $("sirensRow").hidden = !S.full;
  seg("how", c.instant ? "1" : "0"); seg("flames", !c.flames ? "off" : c.air ? "air" : "ground");
  $("awayRow").classList.toggle("dim", c.instant); $("away").disabled = c.instant;
  if (!awayHeld) { $("away").value = AWAY.reduce((q, x, i) => Math.abs(x - c.away) < Math.abs(AWAY[q] - c.away) ? i : q, 0); $("away").nextElementSibling.textContent = c.away + " m"; }
  seg("livery", c.livery); seg("region", c.region || "");
  all("[data-c]").forEach((n) => n.tagName === "BUTTON" ? tick(n, c[n.dataset.c]) : put(n, c[n.dataset.c]));
  all("[data-r]").forEach((n) => { if (n !== render.moving) n.value = c[n.dataset.r]; n.parentNode.querySelector("b").textContent = n.dataset.r === "gap" ? n.value + " m" : n.value === "0" ? "Off" : n.value + "%"; });
  put(document.querySelector('[data-c="metar"]'), P.metar); put(document.querySelector('[data-c="hold_keys"]'), P.hold_keys);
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

  $("newCard").hidden = !P.new;
  if (P.new && $("newVersion").dataset.v !== P.new) $("newVersion").innerHTML = ((v) => { $("newVersion").dataset.v = v; return `Version ${esc(P.new)} is available. <a href="https://github.com/Cityz-N/MSFS-Emergency/releases" target="_blank" rel="noopener">Get it on GitHub</a>`; })(P.new);
  all("[data-p]").forEach((n) => put(n, n.dataset.p === "with_sim" ? P.with_sim.on : P[n.dataset.p]));
  $("withSim").hidden = !P.with_sim.available;
  $("surpriseRow").classList.toggle("dim", !c.strangers); document.querySelector("[data-c=surprise]").disabled = !c.strangers;
  $("addr").textContent = location.origin + "/";
  $("repeat").checked = S.events.repeat;
  $("repeatNote").textContent = S.events.repeat ? "Now and then, in about 1 of 20 events, a story that you already had comes back. Never one of your last 10." : "A story only comes back after you have had all the others of its kind for that part of the flight.";
  $("had").textContent = `You have had ${S.events.had} of ${S.events.total} stories.`; $("hadBar").style.width = 100 * S.events.had / S.events.total + "%";
  trouble(); if (view === "positions") drawPositions();
  const n = S.notices.at(-1);
  if (n && notice !== null && n.t > notice && n.kind === "warn") toast(n.text);
  notice = n ? n.t : 0;
}

const PH = [["g", "At the gate"], ["o", "Taxiing out"], ["h", "On the runway"], ["c", "Climb"], ["r", "Cruise"], ["d", "Descent"], ["i", "Taxiing in"], ["p", "Parked after the flight"]];
const SV = [[1, "Minor"], [2, "Urgent"], [3, "Emergency"]];
async function chosen(E) {
  if (!chosen.cats) {
    chosen.cats = {};
    try { const r = await (await fetch("/api/scenarios")).json(); for (const k in r) chosen.cats[k] = r[k]; } catch { chosen.cats = null; return; }
  }
  const phases = E.off_phases || "", cats = E.off_cats || [], sev = E.off_sev || [], lists = Object.values(chosen.cats).flatMap((c) => c.list), n = E.possible;
  const btn = (attr, k, name, count, off) => `<button ${attr}="${k}" class="${off ? "" : "on"}" aria-pressed="${!off}">${esc(name)} <small>${count}</small></button>`;
  const h1 = PH.map(([k, name]) => btn("data-ph", k, name, n ? n.phases[k] : lists.filter((x) => x[2].includes(k)).length, phases.includes(k))).join("");
  const h2 = Object.entries(chosen.cats).map(([k, c]) => btn("data-ct", k, c.name, n ? n.cats[k] : c.list.length, cats.includes(k))).join("");
  const h0 = SV.map(([k, name]) => btn("data-sv", k, name, n ? n.sev[k] : lists.filter((x) => x[3] === k).length, sev.includes(k))).join("");
  if ($("offSev").dataset.h !== h0) { $("offSev").dataset.h = h0; $("offSev").innerHTML = h0; }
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
  const rows = p ? [["Flight", p.callsign || "without a number"], ["Route", `${p.origin} to ${p.dest}`], ["Alternate", p.alt || "none"], ["Aircraft", p.type], ["On board", `${p.pax ? p.pax + " passengers" : "no passengers"}, ${kg} of cargo`],
    ["Cruise", `FL${p.level}, ${Math.floor(p.minutes / 60)} h ${String(p.minutes % 60).padStart(2, "0")}`]] : [];
  fill("sbPlan", rows.map(([k, t]) => `<dt>${k}</dt><dd>${esc(t)}</dd>`).join(""));
  $("sbUsed").textContent = B.busy ? "loading" : p ? (B.used ? "used for the events" : "not used now: it is not for where the aircraft is") : "";
  $("sbErr").hidden = !B.error; $("sbErr").textContent = B.error || "";
  $("sbNote").textContent = p ? "The stories know your route, alternate, passengers and cargo." : S.program.gatefinder ? "Without SimBrief, the flight in GateFinder is used." : "Without SimBrief everything works too. The stories then just do not know your destination.";
  $("sbLoad").disabled = !!B.busy;
}

const DESK = { acars: "They only write to you, like ACARS messages. Nobody reads them out.", urgent: "In the air they write, and call only in an emergency. On the ground they phone you.",
  voice: "Every message is spoken: by satellite phone in the air, by phone on the ground." };
function voice(V) {
  const there = V.there && !V.busy;
  all("#voiceSet > :not(h2):not(#voiceNone)").forEach((n) => { n.hidden = !there; }); $("voiceNone").hidden = there; $("voiceOnRow").hidden = $("voiceAtcRow").hidden = !there; $("voiceVolRow").hidden = !there;
  $("voiceLoad").hidden = there; $("voiceTest").hidden = $("voiceGone").hidden = !there; $("voiceHand").hidden = V.there || V.busy;
  $("voiceLoad").disabled = $("voiceUse").disabled = V.busy;
  $("voiceLoad").textContent = V.busy ? `Working, ${V.part}%` : "Download voices";
  const disk = Math.round(V.mb * 1.88 / 10) * 10;
  $("voiceNote").textContent = V.busy ? "You can go on using everything else." : there ? `Installed, about ${disk} MB on the disk. Made on this PC by a computer voice, without internet or account. While somebody speaks, it uses about 500 MB of memory.` :
    `Your crew and the services speak their messages to you, with a computer voice made on this PC. ${V.mb} MB to download, about ${disk} MB on the disk. No account.`;
  put($("voiceOn"), V.on); put($("voiceAtc"), V.atc); seg("voiceMe", V.captain); seg("voiceCo", V.company); $("deskNote").textContent = DESK[V.company] || "";
  if (!voice.held) $("voiceVol").value = V.volume;
  $("voiceVolV").textContent = $("voiceVol").value === "0" ? "Off" : $("voiceVol").value + "%"; $("voiceTest").disabled = !V.on;
  $("voiceErr").hidden = !V.error; $("voiceErr").textContent = V.error;
}

function garage(G) {
  $("garage").hidden = $("extras").hidden = !G;
  if (!G) { $("remake").hidden = true; return; }
  const ready = G.sims.filter((s) => s.base || s.gsx), any = G.sims.some((s) => s.made);
  fill("needs", G.sims.map((s) => {
    const lack = [s.base ? "" : "MSFS's own vehicles", s.gsx ? "" : "GSX"].filter(Boolean).join(" and "), k = s.remake ? "bad" : "";
    const hint = s.lacks ? ". Make them again for the new movements of the passengers" : s.motion ? `, ${s.motion} passengers with the new movements` : "";
    return `<dt class="${k}">MSFS ${s.year}</dt><dd class="${k}">${k ? "\u2717 from an older version: make them again" : (s.made ? "made" : "not made yet") + (lack ? `, without ${lack}` : ", with GSX")}${hint}</dd>`;
  }).join("") || '<dt class="bad">Simulator</dt><dd class="bad">\u2717 MSFS was not found on this PC</dd>');
  const old = G.sims.filter((s) => s.remake).map((s) => s.year), lacks = old.length ? [] : G.sims.filter((s) => s.lacks).map((s) => s.year), remake = [...old, ...lacks];
  $("remake").hidden = !remake.length; $("remake").classList.toggle("busy", G.busy);
  $("remakeHead").textContent = G.busy ? "Making the extras again" : lacks.length ? "New movements for the passengers" : "The vehicles are part of the download now";
  $("remakeText").textContent = G.busy ? "Leave the simulator closed until this is done." : G.error || (lacks.length ? `Your extras for MSFS ${lacks.join(" and ")} still work, but they are from before the latest GSX passenger animations, including cuffed stair descents, police escorts and car entry. ` + (S.connected ? "Close the simulator, then make" : "Make") + " the extras again, once. It takes less than a minute." : "") || `The ones you made for MSFS ${remake.join(" and ")} are not used any more. ` + (S.connected ? "Close the simulator, then make the extras again" : "Make the extras again before you start the simulator") + ": that brings back the stairs and the airport fire truck, and frees about 500 MB.";
  $("remakeGo").textContent = G.busy ? `${G.part}%` : "Make them again"; $("remakeGo").disabled = G.busy || !ready.length;
  put($("full"), G.on);
  $("make").textContent = G.busy ? `Working, ${G.part}%` : any ? "Make them again" : "Make the extras";
  $("make").disabled = G.busy || !ready.length; $("unmake").hidden = !any || G.busy;
  $("makeNote").textContent = G.busy ? "Leave the simulator closed until this is done." : "Takes less than a minute. Close the simulator first.";
  $("makeErr").hidden = !G.error; $("makeErr").textContent = G.error;
}

const fill = (id, h) => { if ($(id).dataset.h !== h) { $(id).dataset.h = h; $(id).innerHTML = h; } };

// ---------------------------------------------------------------- troubleshoot
let U = null, checked = 0;                                       // the last answer of the check, and when
async function check() {
  if (check.busy) return;
  check.busy = true;
  try { U = await (await fetch("/api/setup")).json(); checked = Date.now(); } catch { U = null; }
  check.busy = false;
  trouble();
}
function trouble() {
  if (!U || !S) return;
  const P = S.program, a = S.aircraft, own = !S.who;
  const rows = U.rows.map((r) => ({ ...r, what: r.year ? r.what.replace(/^MSFS [0-9]+: /, "").replace(/^./, (c) => c.toUpperCase()) : r.what }));
  const both = rows.filter((r) => r.what === "Voices"), now = rows.filter((r) => !r.year && r.what !== "Voices"), broken = P.sound ? [{ ok: false, what: "Sound", text: P.sound }] : [];
  now.push(...broken);
  if (own) now.push({ ok: a ? true : null, what: "Aircraft", text: a ? a.type : "none yet" });
  if (own && a) now.push({ ok: true, what: "Doors and engines", text: a.profile ? (a.profile === "own" ? "from your GSX profile" : "from the GSX profile that came with the aircraft") : { "aircraft files": "from the aircraft's own files", simulator: "from the simulator" }[a.measured] || "typical figures for this type" });
  now.push({ ok: S.airport && !S.wild ? true : null, what: "Airport", text: S.wild ? "none, you are away from any airport" : S.airport ? `${S.airport.icao}, taxiways from ${S.airport.source}` : "none nearby" });
  if (P.gatefinder) now.push({ ok: true, what: "GateFinder", text: "linked" });
  if (P.known !== null) now.push({ ok: null, what: "Airports to divert to", text: `${P.known} looked up so far` });
  both.push({ ok: true, what: "Version", text: S.version + (P.new ? `. ${P.new} is available` : "") }, { ok: null, what: "Stories", text: S.events.total });
  const lines = (l) => l.map((r) => { const k = r.ok === false ? "bad" : ""; return `<i class="${r.ok ? "ok" : k}">${r.ok ? "\u2713" : k ? "\u2717" : "\u2013"}</i><b class="${k}">${esc(r.what)}</b><span class="${k}">${esc(r.text)}</span>`; }).join("");
  const table = (l) => `<div class="state">${lines(l)}</div>`, years = [...new Set(rows.map((r) => r.year).filter(Boolean))];
  fill("stIn", years.map((y) => `<h3>MSFS ${y}</h3>` + table(rows.filter((r) => r.year === y))).join("") + (years.length ? "<h3>For both</h3>" : "") + table(both));
  fill("stNow", lines(now));
  $("gsxTip").hidden = !(S.connected && S.full && S.gsx && own && a && !a.profile);
  const n = rows.filter((r) => r.ok === false).length + broken.length;
  $("live").classList.toggle("bad", n > 0); $("live").querySelector(".mark").textContent = n ? "!" : "\u2713";
  $("sum").textContent = n ? `${n} thing${n > 1 ? "s need" : " needs"} your attention. Start with the first line marked with a cross` : "Everything needed is in place";
  document.querySelector("nav [data-view=trouble]").classList.toggle("bad", n > 0); $("tsCount").hidden = !n; $("tsCount").textContent = n; $("tsSmall").textContent = n ? `${n} problem${n > 1 ? "s" : ""} found` : "live check, report";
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
document.addEventListener("click", (e) => { const b = e.target.closest("[data-view]"); if (b) { view = b.dataset.view; history.replaceState(null, "", "#" + view); scrollTo(0, 0); render(); if (view === "trouble") check(); if (view === "positions") places(); } });
all("nav button").forEach((b) => { b.title = b.querySelector("span").firstChild.textContent; b.setAttribute("aria-label", b.title); });
click("theme", (e) => { if (e.target.dataset.v) act({ cmd: "look", theme: e.target.dataset.v }); });
all("[data-pop]").forEach((n) => n.addEventListener("click", (e) => { if (e.target.dataset.v) act({ cmd: "look", pop: { [n.dataset.pop]: e.target.dataset.v } }); }));
const popEdit = (k, v, done) => {                                // the same as edit(), for the pop-up
  held = { ...(held || {}), pop: { ...((held && held.pop) || {}), [k]: v } }; render();
  if (done) act({ cmd: "look", pop: { [k]: v } }).then(() => setTimeout(() => { held = null; }, 200));
};
all("[data-ink]").forEach((n) => { n.addEventListener("input", () => popEdit(n.dataset.ink, n.value)); n.addEventListener("change", () => popEdit(n.dataset.ink, n.value, true)); });
all("[data-pn]").forEach((n) => { n.addEventListener("input", () => popEdit(n.dataset.pn, +n.value)); n.addEventListener("change", () => popEdit(n.dataset.pn, +n.value, true)); });
click("reset", () => act({ cmd: "look", reset: true }));
$("scale").addEventListener("input", () => { render.size = true; $("scaleV").textContent = $("scale").value + "%"; });
$("scale").addEventListener("change", () => act({ cmd: "look", scale: +$("scale").value }).then(() => { $("scale").blur(); render.size = false; }));
all("[data-fx]").forEach((b) => b.addEventListener("change", () => act({ cmd: "look", [b.dataset.fx]: b.checked })));
function play() {                                                // the pop-up comes as it would in the simulator; without animations it is simply there
  const st = $("stage"); clearTimeout(play.t);
  st.classList.remove("now"); st.classList.add("before");
  play.t = setTimeout(() => { st.classList.remove("before"); st.classList.add("now"); }, 700);
}
click("play", play);
click("how", (e) => { if (e.target.dataset.v) act({ cmd: "config", instant: e.target.dataset.v === "1" }); });
click("flames", (e) => { const v = e.target.dataset.v; if (v) act({ cmd: "config", flames: v !== "off", air: v === "air" }); });
let awayHeld = false;
$("away").addEventListener("input", () => { awayHeld = true; $("away").nextElementSibling.textContent = AWAY[$("away").value] + " m"; });
$("away").addEventListener("change", () => act({ cmd: "config", away: AWAY[$("away").value] }).then(() => setTimeout(() => { awayHeld = false; }, 200)));
$("repeat").addEventListener("change", () => act({ cmd: "event", do: "repeat", on: $("repeat").checked }));
click("resume", () => act({ cmd: "resume" })); click("despawn", () => { act({ cmd: "clear" }); toast("Everything is removed. Resume last events brings it back"); });
click("addrCopy", () => navigator.clipboard.writeText($("addr").textContent).then(() => toast("Copied")));
all("[data-k]").forEach((n) => { n.addEventListener("input", () => edit(n.dataset.k, n.value)); n.addEventListener("change", () => edit(n.dataset.k, n.value, true)); });
all("[data-n]").forEach((n) => {
  const val = () => n.dataset.n.startsWith("grad") ? +n.value : n.value / 100;
  n.addEventListener("input", () => edit(n.dataset.n, val())); n.addEventListener("change", () => edit(n.dataset.n, val(), true));
});
$("grad").addEventListener("change", () => edit("grad", $("grad").checked, true));
click("region", (e) => { if (e.target.dataset.v !== undefined) act({ cmd: "config", region: e.target.dataset.v }); });
  click("livery", (e) => { if (e.target.dataset.v !== undefined) act({ cmd: "config", livery: e.target.dataset.v }); });
all("[data-c]").forEach((n) => n.tagName === "BUTTON" ? n.addEventListener("click", () => act({ cmd: "config", [n.dataset.c]: !S.config[n.dataset.c] })) : n.addEventListener("change", () => act({ cmd: "config", [n.dataset.c]: n.checked })));
all("[data-r]").forEach((n) => {
  n.addEventListener("input", () => { render.moving = n; render(); });
  n.addEventListener("change", () => act({ cmd: "config", [n.dataset.r]: +n.value }).then(() => setTimeout(() => { render.moving = null; }, 200)));
});
$("full").addEventListener("change", () => act({ cmd: "vehicles", on: $("full").checked }));
const say = (b) => act({ cmd: "voice", ...b });
click("voiceLoad", () => say({ do: "download" })); click("voiceUse", () => say({ do: "file", path: $("voiceFile").value })); click("voiceTest", () => say({ do: "test" }));
click("voiceGone", () => { if (confirm("Remove the voices from this PC? They can be downloaded again.")) say({ do: "remove" }); });
click("voiceMe", (e) => { if (e.target.dataset.v) say({ captain: e.target.dataset.v }); });
click("voiceCo", (e) => { if (e.target.dataset.v) say({ company: e.target.dataset.v }); });
$("voiceOn").addEventListener("change", () => say({ on: $("voiceOn").checked })); $("voiceAtc").addEventListener("change", () => say({ atc: $("voiceAtc").checked }));
$("voiceVol").addEventListener("input", () => { voice.held = true; $("voiceVolV").textContent = $("voiceVol").value + "%"; });
$("voiceVol").addEventListener("change", () => say({ volume: +$("voiceVol").value }).then(() => { voice.held = false; }));
click("max3", (e) => { const v = e.target.dataset.v; if (v) act({ cmd: "event", do: "limit", n: v === "any" ? null : +v }); });
click("papers", async () => { await check(); if (U) navigator.clipboard.writeText(U.report).then(() => toast("Copied")); else toast("The program is not running"); });
for (const id of ["make", "remakeGo"]) click(id, () => act({ cmd: "vehicles", do: "make" }));
click("unmake", () => { if (confirm("Remove the extras from the Community folder? They can be made again.")) act({ cmd: "vehicles", do: "remove" }); });
click("flight", (e) => { if (e.target.dataset.v) act({ cmd: "event", do: "flight", flight: e.target.dataset.v }); });
$("sbUser").addEventListener("input", () => { flight.typed = true; });
const sbSave = () => act({ cmd: "event", do: "simbrief", user: $("sbUser").value }).then(() => { flight.typed = false; });
click("sbLoad", sbSave);
$("sbUser").addEventListener("keydown", (e) => { if (e.key === "Enter") sbSave(); });
click("offPh", (e) => { const k = e.target.closest("[data-ph]")?.dataset.ph, o = S.events.off_phases || ""; if (k) act({ cmd: "event", do: "pick", phases: o.includes(k) ? o.replace(k, "") : o + k }); });
click("offCat", (e) => { const k = e.target.closest("[data-ct]")?.dataset.ct, o = S.events.off_cats || []; if (k) act({ cmd: "event", do: "pick", cats: o.includes(k) ? o.filter((x) => x !== k) : [...o, k] }); });
click("offSev", (e) => { const k = +e.target.closest("[data-sv]")?.dataset.sv, o = S.events.off_sev || []; if (!k) return; act({ cmd: "event", do: "pick", sev: o.includes(k) ? o.filter((x) => x !== k) : [...o, k] }); });
click("offNone", () => act({ cmd: "event", do: "pick", phases: "", cats: [], sev: [] }));
click("rate", (e) => { if (e.target.dataset.v && e.target.dataset.v !== "custom") act({ cmd: "event", do: "rate", rate: e.target.dataset.v }); });
let pctHeld = false;
$("pct").addEventListener("input", () => { pctHeld = true; $("pctV").textContent = LADDER[+$("pct").value] + "%"; });
$("pct").addEventListener("change", () => act({ cmd: "event", do: "rate", pct: LADDER[+$("pct").value] }).then(() => { pctHeld = false; }));
click("cats", (e) => { if (e.target.dataset.cat !== undefined) { cat = e.target.dataset.cat; page = 0; render(); } });
click("newer", () => { page--; render(); });
click("older", () => { page++; render(); });
click("forget", () => { if (confirm("Clear the whole event history? This cannot be undone.")) act({ cmd: "event", do: "forget" }); });
all("[data-p]").forEach((n) => n.addEventListener("change", () => act({ cmd: "program", [n.dataset.p]: n.checked })));
all("[data-reset]").forEach((b) => b.addEventListener("click", () => { act({ cmd: "program", panel_reset: true }); toast("The icon goes back to the left side of the screen"); }));

// ---------------------------------------------------------------- asset positions: metres outwards and behind the nose. What is moved on one side moves on the other
const KINDS = {
  door: { name: "Doors", max: 3, text: "The door itself. Its slide, the stairs and everybody who goes in or out move along, so start here.", rows: ["f", "r", "h"] },
  slide: { name: "Slides", max: 8, text: "The evacuation slides, one for each passenger door. Those that are out move at once.", rows: ["f", "r", "h"] },
  stairs: { name: "Stairs", max: 2.5, text: "Where the stairs stand at the door, the same at each door. Those that are there move at once.", rows: ["f", "d", "h"] },
  fire: { name: "Fire and smoke", max: 8, text: "Where flames and smoke come out, and what the water is aimed at.", rows: ["f", "r", "h"], show: "Light it" },
  leak: { name: "Fuel leaks", max: 8, text: "Where the fuel comes out and the puddle grows.", rows: ["f", "r"], show: "Let it leak" } };
const WORD = { f: "Forward", y: "Behind the nose", r: "Outwards", d: "Gap to the door", h: "Height" }, POINT = { slide: "Slide", stairs: "Stairs", fire: "Fire and smoke", leak: "Fuel leak" };
const num = (v) => (v > 0 ? "+" : v < 0 ? "\u2212" : "") + Math.abs(v).toFixed(1) + " m";
let G = null, kind = "door", item = "", adding = false, pull = null, had = null;
async function places() {
  if (pull || places.busy) return;
  places.busy = true;
  try { const q = await (await fetch("/api/places")).json(); if (!pull) G = q; } catch { G = null; }
  places.busy = false;
  if (G && had) { const n = G.doors.list.find((d) => !had.includes(d.id)); if (n) { item = n.id; had = null; } }
  drawPositions();
}
const send = (q) => act(q).then(() => { setTimeout(places, 120); setTimeout(places, 500); });
const shut = (d) => d.deck !== "cargo" && d.slide === false, sides = (d) => (d.side === "both" ? 2 : 1);
function doorName(d) {
  const row = G.doors.list.filter((x) => x.deck === d.deck), n = row.indexOf(d), s = d.side === "both" ? "s" : "";
  return d.deck === "upper" ? `Upper deck ${n + 1}` : d.deck === "cargo" ? `Cargo door ${n + 1}` : n === 0 ? "Front door" + s : n === row.length - 1 ? "Rear door" + s : `Door${s} ${n + 1}`;
}
// {id: {name, x: metres outwards before it was moved, y: behind the nose, side, m: {f, r, d, h} moved by}}
function items() {
  const w = G.width / 2, k = G.span / 40, D = G.doors.list, out = {};
  if (kind === "door") for (const d of D) out[d.id] = { name: doorName(d), x: w, y: d.at + (d.added ? 0 : d.f), side: d.side, m: { f: d.f, r: d.r, h: d.h }, d };
  if (kind === "slide") {
    out.all = { name: "All slides", x: null, side: "both", m: G.slides.all || {} };
    for (const d of D) if (d.deck !== "cargo" && d.slide !== null) out[d.id] = { name: doorName(d).replace(/ doors?/, ""), x: w + d.r + k, y: d.at, side: d.side, m: G.slides[d.id] || {}, d };
  }
  if (kind === "stairs") { const d = D.find((x) => x.deck === "main" && x.side !== "right"); if (d) out.all = { name: "Stairs", x: w + d.r + 2 * k, y: d.at, side: "left", m: G.stairs }; }
  if (kind === "fire" || kind === "leak") for (const [key, id, name, y, x] of G.places) if ((id === "leak") === (kind === "leak")) out[id] = { name, x, y, side: "both", m: G.spots[id] || {}, key };
  return out;
}
const moved = (m) => Object.values(m).some((v) => Math.abs(v) > 0.04);
const dot = (square, x, y, k) => (square ? `<rect class="dot2" x="${x - 0.8 * k}" y="${y - 0.8 * k}" width="${1.6 * k}" height="${1.6 * k}" rx="${0.3 * k}"/>` : `<circle class="dot2" cx="${x}" cy="${y}" r="${0.8 * k}"/>`) + `<circle class="ring" cx="${x}" cy="${y}" r="${1.35 * k}"/>`;
function plan(I) {
  const k = Math.max(G.span, G.length) / 40, w = G.span + 6 * k;
  $("plan").setAttribute("viewBox", `${-w / 2} ${-2 * k} ${w} ${G.length + 4 * k}`); $("plan").style.setProperty("--k", k);
  let h = [...G.hull.keys()].reverse().map((i) => `<polygon class="${i > 2 ? "pod" : "hull"}" points="${G.hull[i].map(([f, r]) => `${r},${G.nose - f}`).join(" ")}"/>`).join("");
  const plus = pull ? pull.d : { f: 0, r: 0 }, every = kind === "slide" ? I.all.m : {};
  for (const [i, q] of Object.entries(I)) {
    if (q.x === null) continue;
    const on = i === item || kind === "slide" && item === "all", f = (q.m.f || 0) + (every.f || 0) + (on ? plus.f : 0), out = (q.m.r || 0) + (q.m.d || 0) + (every.r || 0) + (on ? plus.r : 0), mid = q.x < 0.5;
    const added = q.d && q.d.added && kind === "door", up = added ? plus.f * on : f;                 // an added one is drawn where it is
    for (const s of mid ? [1] : q.side === "left" ? [-1] : q.side === "right" ? [1] : [-1, 1]) {
      const x = s * (q.x + out), y = q.y - up;
      if (Math.abs(up) + Math.abs(out) > 0.05) h += `<circle class="was" cx="${s * q.x}" cy="${q.y}" r="${0.8 * k}"/>`;
      h += `<g class="at${on ? " on" : ""}${q.d && shut(q.d) ? " shut" : added ? " new" : moved(q.m) ? " moved" : ""}${q.d && q.d.deck === "cargo" ? " cargo" : ""}" data-item="${esc(i)}" data-side="${s}" tabindex="0" role="button" aria-label="${esc(q.name)}${mid ? "" : s < 0 ? ", left" : ", right"}"><circle class="hit" cx="${x}" cy="${y}" r="${1.7 * k}"/>${dot(q.d && q.d.deck === "cargo", x, y, k)}</g>`;
    }
  }
  const at = document.activeElement && document.activeElement.closest && document.activeElement.closest("#plan g.at"), key = at && [at.dataset.item, at.dataset.side];
  if (plan.h === h) return;
  plan.h = h; $("plan").innerHTML = h;
  if (key) { const n = all("#plan g.at").find((x) => x.dataset.item === key[0] && x.dataset.side === key[1]); if (n) n.focus(); }
}
function legend() {
  const d = kind === "door", sign = (c) => `<svg viewBox="-1.6 -1.6 3.2 3.2" aria-hidden="true">${c === "was" ? '<circle class="was" r=".8"/>' : `<g class="at ${c}">${dot(c.includes("cargo"), 0, 0, 1)}</g>`}</svg>`;
  const rows = (d ? [[G.has_slides ? "Door with slide" : "Door", ""], ["Cargo door", "cargo"], ["Door without slide", "shut"], ["Added cargo door", "new cargo"], ["Added door", "new"], ["Moved cargo door", "moved cargo"], ["Moved door", "moved"]] :
    [[POINT[kind], ""], ...(kind === "slide" ? [["No slide", "shut"]] : []), ["Moved", "moved"]]).concat([["Selected", "on"], ["Where it was", "was"]]);
  fill("legend", rows.map(([t, c]) => `<li>${sign(c)}${t}</li>`).join(""));
  $("planNote").textContent = [(d || kind === "slide") && "Above the wing there is no room for a slide.", kind === "stairs" && "Drawn at the first door.", KINDS[kind].rows.includes("h") && "Height can only be changed with the buttons."].filter(Boolean).join(" ");
}
function drawPositions() {
  const why = !G || !S ? "The program is not running." : S.who ? `Your orders go to ${S.who.name} now. Choose your own aircraft on the panel's map first.` : !G.ready ? "Load a flight first. Then your aircraft appears here, seen from above." : "";
  $("posOff").hidden = !why; $("posOff").textContent = why;
  all("#view-positions > :not(#posOff)").forEach((n) => { n.hidden = !!why; });
  if (why) return;
  const K = KINDS[kind], I = items(); if (!I[item]) item = Object.keys(I)[0] || "";
  $("posPlane").textContent = G.type;
  fill("posKinds", Object.entries(KINDS).map(([k, x]) => `<button data-kind="${k}" class="${k === kind ? "on" : ""}">${x.name}</button>`).join(""));
  fill("posKept", G.kept.map(([t, w]) => `<div class="kept"><span class="grow"><b>${esc(t)}</b>${t === G.type ? " now" : ""}<small>${w.join(", ")}</small></span><span class="acts"><button class="delete" data-drop="${esc(t)}">Remove</button></span></div>`).join("") || '<p class="muted">Nothing was moved yet.</p>');
  const q = I[item], isDoor = kind === "door", d = isDoor && q ? q.d : null, none = !q || kind === "slide" && !G.has_slides;
  $("posText").textContent = none ? kind === "slide" ? "This aircraft has no slides." : "There is nothing to move here on this aircraft." : d && d.deck === "cargo" ? "Smoke from the hold comes out here while the door is open, and the firefighters go to the hold here. It has no slide." : K.text;
  $("posItems").hidden = none || Object.keys(I).length < 2; $("doorBox").hidden = !isDoor; $("posRows").hidden = $("posBack").hidden = none; $("posShow").hidden = none || !K.show;
  legend();
  if (none) { $("posName").textContent = K.name; $("posHint").textContent = ""; return plan(kind === "slide" ? { all: I.all } : {}); }
  const mid = q.x !== null && q.x < 0.5, plus = pull ? pull.d : { f: 0, r: 0 };
  $("posName").innerHTML = esc(q.name) + (mid || kind === "stairs" ? "" : ` <span class="muted">${q.side === "both" ? "both sides move together" : `on the ${q.side} only`}</span>`);
  fill("posItems", Object.entries(I).map(([i, x]) => `<button data-pick="${esc(i)}" class="${i === item ? "on" : ""}">${esc(x.name)}${!(x.d && x.d.added && isDoor) && moved(x.m) ? ", moved" : ""}</button>`).join(""));
  if (d) {
    const D = G.doors, cargo = D.list.filter((x) => x.deck === "cargo").reduce((n, x) => n + sides(x), 0);
    $("doorCount").textContent = `${D.count} of at most ${D.most} doors, ${D.slides} with a slide. Cargo doors: ${cargo} of at most ${D.holds}.`;
    all("[data-deck]").forEach((x) => { x.disabled = x.dataset.deck === "cargo" ? cargo >= D.holds : D.count > D.most - 2; });
    $("doorAdd").disabled = D.count > D.most - 2 && cargo >= D.holds; $("doorAdd").textContent = adding ? "Cancel" : "Add doors"; $("doorKinds").hidden = !adding;
    $("doorDrop").disabled = d.deck !== "cargo" && D.list.filter((x) => x.deck !== "cargo").length < 2; $("doorDrop").textContent = d.side === "both" ? "Remove these doors" : "Remove this door"; $("doorOwn").disabled = !D.changed;
  }
  fill("posRows", (d && d.added ? ["y", "r", "h"] : K.rows).map((a) => {
    const v = a === "y" ? d.at - plus.f : (q.m[a] || 0) + (a === "f" ? plus.f : a === "h" ? 0 : plus.r), w = mid && a === "r" ? "To the right" : WORD[a];
    return `<div class="row"><span class="grow">${w}</span><div class="stepper"><button data-by="${a}:-1" aria-label="${w}, less">\u2212</button><b class="${a !== "y" && Math.abs(v) > 0.04 ? "moved" : ""}">${a === "y" ? v.toFixed(1) + " m" : num(v)}</b><button data-by="${a}:1" aria-label="${w}, more">+</button></div></div>`;
  }).join("") + (d && (d.deck !== "cargo" || d.added) ? `<div class="row"><span class="grow">Side</span><div class="seg slim">${[["left", "Left"], ["both", "Both"], ["right", "Right"]].map(([v, t]) => `<button data-side-is="${v}" class="${v === d.side ? "on" : ""}">${t}</button>`).join("")}</div></div>` : ""));
  const f = q.key && G.fires[q.key], lit = f && !f.out;
  $("posBack").disabled = !moved(d && d.added ? { r: d.r, h: d.h } : q.m); $("posShow").textContent = lit ? "Take it away again" : K.show || "";
  $("posHint").textContent = q.d && shut(q.d) && (isDoor || kind === "slide") ? "Above the wing: no slide here, so it stays shut in an evacuation." :
    d && d.deck === "cargo" ? (d.added ? "If your aircraft never tells the program when this door is open, it counts as open while you stand with the engines off." : "The simulator tells the program when this one is open.") :
    K.show ? lit ? "It is out there now and follows every click." : "The first button shows it in the simulator while you move it. Only on the ground." : "";
  plan(I);
}
// by: {f, r, h}, metres; r: outwards, for the stairs the gap to the door
function shove(by) {
  const q = items()[item]; if (!q) return;
  if (kind === "door") send({ cmd: "doors", do: "move", id: item, ...by });
  else if (kind === "slide") send({ cmd: "slide", door: item, ...by });
  else if (kind === "stairs") send({ cmd: "tune", f: by.f || 0, d: by.r || 0, h: by.h || 0 });
  else send({ cmd: "spot", target: q.key, ...by });
}
const where = (e) => { const p = new DOMPoint(e.clientX, e.clientY).matrixTransform($("plan").getScreenCTM().inverse()); return [p.x, p.y]; };
$("plan").addEventListener("pointerdown", (e) => {
  const g = e.target.closest("g.at"); if (!g) return;
  if (!(kind === "slide" && item === "all")) item = g.dataset.item;
  pull = { at: where(e), side: +g.dataset.side, d: { f: 0, r: 0 } }; $("plan").setPointerCapture(e.pointerId); drawPositions();
});
$("plan").addEventListener("pointermove", (e) => {
  if (!pull) return;
  const [x, y] = where(e), q = items()[item], max = KINDS[kind].max, fix = (v, was) => Math.round((Math.max(-max, Math.min(max, was + v)) - was) * 10) / 10;
  pull.d = { f: q.d && q.d.added && kind === "door" ? Math.round((pull.at[1] - y) * 10) / 10 : fix(pull.at[1] - y, q.m.f || 0), r: fix((x - pull.at[0]) * pull.side, q.m.r || q.m.d || 0) }; drawPositions();
});
["pointerup", "pointercancel"].forEach((k) => $("plan").addEventListener(k, () => {
  if (!pull) return;
  const d = pull.d; pull = null;
  if (k === "pointerup" && (d.f || d.r)) shove(d); else drawPositions();
}));
$("plan").addEventListener("keydown", (e) => {
  const g = e.target.closest("g.at"), by = { ArrowUp: ["f", 0.1], ArrowDown: ["f", -0.1], ArrowRight: ["r", 0.1], ArrowLeft: ["r", -0.1] }[e.key];
  if (!g || !by && e.key !== "Enter" && e.key !== " ") return;
  e.preventDefault(); item = g.dataset.item;
  if (by) shove({ [by[0]]: by[1] * (by[0] === "r" ? +g.dataset.side : 1) });
  drawPositions();
});
$("view-positions").addEventListener("click", (e) => {
  const b = e.target.closest("button"); if (!b || !G) return;
  const t = b.dataset, q = items()[item];
  if (t.kind) { kind = t.kind; item = ""; adding = false; return drawPositions(); }
  if (t.pick) { item = t.pick; return drawPositions(); }
  if (b.id === "doorAdd") { adding = !adding; return drawPositions(); }
  if (t.deck) { had = G.doors.list.map((d) => d.id); adding = false; toast(t.deck === "cargo" ? "Added on the right. Now pull it to its place" : "Added on both sides. Now pull them to their place"); return send({ cmd: "doors", do: "add", deck: t.deck }); }
  if (b.id === "doorDrop") return send({ cmd: "doors", do: "drop", id: item });
  if (b.id === "doorOwn") return send({ cmd: "doors", do: "back" });
  if (t.sideIs) return send({ cmd: "doors", do: "side", id: item, side: t.sideIs });
  if (t.by) { const [a, n] = t.by.split(":"), v = 0.1 * n; return shove(a === "y" ? { f: -v } : { [a === "d" ? "r" : a]: v }); }
  if (b.id === "posBack") return send(kind === "door" ? { cmd: "doors", do: "back", id: item } : kind === "slide" ? { cmd: "slide", door: item, back: true } : kind === "stairs" ? { cmd: "tune", f: -q.m.f, d: -q.m.d, h: -q.m.h } : { cmd: "spot", target: q.key, back: true });
  if (b.id === "posShow") { const f = G.fires[q.key]; return send({ cmd: "fire", target: q.key, on: !(f && !f.out) }); }
  if (t.drop && confirm(`Forget what was moved on the ${t.drop}?`)) send({ cmd: "kept", type: t.drop });
});

poll(); check(); if (view === "positions") places();
let beat = 0;
setInterval(() => {
  if (document.hidden) return;
  beat++;
  if (beat % 3 === 0) poll();
  if (view === "trouble" ? beat % 8 === 0 : beat % 120 === 0) check();
  if (view === "positions" && beat % 6 === 0) places();
  const s = Math.round((Date.now() - checked) / 1000); $("ago").textContent = !U ? "never: the program is not running" : s < 1 ? "just now" : s + " s ago";
}, 500);
