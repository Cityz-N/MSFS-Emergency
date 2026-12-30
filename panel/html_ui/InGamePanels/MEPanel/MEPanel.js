/* MSFS Emergency panel. Talks to the companion on http://127.0.0.1:8802.
   ES5 on purpose: the sim's browser is old. One text field, the search for events: see "The keyboard" below. */
(function () {
  "use strict";
  var LOCAL = /^https?:$/.test(location.protocol) && /^(127\.0\.0\.1|localhost)$/.test(location.hostname);      // the simulator loads this page from coui://
  var API = LOCAL ? location.origin : "http://127.0.0.1:8802";
  var WEB = LOCAL && !/[?&]sim\b/.test(location.search);           // in a browser: the card alone, always open, as a page. With ?sim as in the simulator, for tests
  var KINDS = [["crash", "Airport fire truck"], ["engine", "City fire engine"], ["ambulance", "Ambulance"], ["police", "Police car"],
               ["command", "Command"], ["hazmat", "Hazmat truck"], ["ops", "Airport ops"], ["engineer", "Engineers"], ["bus", "Bus"], ["tv", "TV van"]];
  var COLOURS = { crash: "#ff7b4a", engine: "#ff5f5f", ambulance: "#f4f4f4", police: "#5b8cff", command: "#c58cff", hazmat: "#c9e265", ops: "#f5c542", engineer: "#ff9f43", bus: "#55cfa0", tv: "#4fb3ff", stairs: "#b9c0cc", tug: "#8fa8ff" };
  var PHASES = { armed: "Waiting until you are in range", deploying: "On the way", ready: "Ready and waiting", following: "Following you",
                 onscene: "Around the aircraft", leaving: "Going back to base", salute: "Water salute" };
  var HINTS = { runway: "Crews wait at the holding points along the runway. They follow you once you have taxied off it.",
                gate: "Crews wait beside your stand and move in when you have parked.",
                now: "Taxiing: they catch up and follow you. Stopped: they surround the aircraft." };
  var THEIRS = { runway: "Crews wait at the holding points along the runway, follow it once it has taxied off, and surround it when it has parked.",
                 gate: "Crews wait beside its stand and move in when it has parked.",
                 now: "Taxiing: they catch up and follow it. Stopped: they surround it." };

  /* the pilot's plan for the landing: decides how soon they come onto the runway */
  function tick(attr, on) {
    return '<div class="em-tick' + (on ? " on" : "") + '" ' + attr + '="' + (on ? 0 : 1) + '"><b><svg viewBox="0 0 24 24"><path d="M5 12.500l4.500 4.500L19 7.500"/></svg></b><span class="grow">Plan to stop on the runway</span></div><div class="em-hint">' +
      (on ? "They come onto the runway and surround you as soon as you have stopped." : "They stay beside the runway. If you stop on it anyway, they come when the parking brake is set, the engines are off, or after 20 seconds.") + "</div>";
  }

  function el(id) { return document.getElementById(id); }
  /* what the panel does, for the log of the program (see the page's head) */
  function tell(what, more) { if (window.rsLog) window.rsLog(what, more); }
  function careful(where, fn) { try { fn(); } catch (e) { tell("error", where + ": " + (e && e.message || e) + " " + String(e && e.stack || "").split("\n").slice(0, 3).join(" ")); } }
  tell("script read", "TemplateElement " + typeof TemplateElement + ", customElements " + !!window.customElements + ", " + document.readyState);
  function esc(s) { return String(s == null ? "" : s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;"); }
  function load(key, fallback) {
    try {
      var v = (typeof GetStoredData === "function") ? GetStoredData(key) : window.localStorage.getItem(key);
      return v ? JSON.parse(v) : fallback;
    } catch (e) { return fallback; }
  }
  function save(key, value) {
    try {
      var s = JSON.stringify(value);
      if (typeof SetStoredData === "function") SetStoredData(key, s); else window.localStorage.setItem(key, s);
    } catch (e) { /* ignore */ }
  }
  function show(node, on) { node.classList.toggle("hidden", !on); }
  /* only touch the page when something changed: redrawing on every poll would swallow clicks */
  function html(node, s) { if (node._html !== s) { node._html = s; node.innerHTML = s; } }
  function rows(node, list) {                                     // a list whose texts change all the time: [before the text, the text, behind it]. Only what is new is touched, a text by itself
    var old = node._rows || [], i, r, h = function (q) { return q[0] + "<span>" + q[1] + "</span>" + q[2]; };
    node._rows = list;
    if (old.length !== list.length) { node.innerHTML = list.map(h).join(""); return; }
    for (i = 0; i < list.length; i++) {
      r = list[i];
      if (old[i][0] !== r[0] || old[i][2] !== r[2]) node.children[i].outerHTML = h(r);
      else if (old[i][1] !== r[1]) node.children[i].querySelector("span").innerHTML = r[1];
    }
  }
  function roughly(m) {                                           // metres, in few steps: every new number is painted again, and a translucent card shows that
    for (var i = 0, q = [50, 100, 200, 300, 400, 600, 800, 1000, 1500, 2000]; i < q.length; i++) if (m <= q[i]) return q[i];
    return Math.ceil(m / 1000) * 1000;
  }
  function text(id, s) { var n = el(id); if (n._text !== s) { n._text = s; n.textContent = s; } }
  function pick(t, attr) {
    while (t && t !== document) {
      if (t.getAttribute && t.getAttribute(attr) !== null) return t.getAttribute(attr);
      t = t.parentNode;
    }
    return null;
  }
  function up2(t, id) { while (t) { if (t.id === id) return true; t = t.parentNode; } return false; }
  function tap(node, fn) { node.addEventListener("click", fn); }

  var stopHere = null, landing = false;
  var S = null, MAP = null, mapKey = "", mapBusy = false, open = false, tab = "dispatch", lastError = 0, timer = null;
  var prefs = load("MSFSEM_PREFS", null) || {};
  var add = {}, late = {}, added = {};          // how many more of each kind were chosen than are out there (below 0: fewer); what was just sent for or sent home and is not right in the list yet: [how many there will be, when that was, is it fewer]; how many of the chosen ones are there for more people of an inspection
  var mode = prefs.mode || "now", runway = null, stand = null, group = null, page = 0;
  var place_ = "ahead", picking = false, pan = null, medWho = "medic", medCuffs = 0, STORIES = null, evCat = "", evAll = false, evFind = null, FOUND = [], finding = 0, evId = "", evPage = 0, evWhen = "now", evParts = "", evMin = 20, evMany = 1, allTalk = false, medKey = "";
  var found = !!(load("MSFSEM_FOUND", 0) || load("MSFSEM_POS", null) || load("MSFSEM_PREFS", null));     // the icon was clicked before: until then it does not fade, or new users miss it
  var peek = null, peekSeen = "", peekTimer = null, peekHover = false, lastRight = 0;     // peek: { mode: "news" or "hand", key }
  var LOOKS = [["all", "All the way round"], ["wheels", "Wheels"], ["brakes", "Brakes"], ["wing", "Wings"], ["flaps", "Flaps"], ["lights", "Lights"], ["doors", "Doors"], ["engine", "Engines"], ["belly", "Belly"], ["tail", "Tail"], ["cockpit", "Cockpit"]];
  var looks = { all: 1 }, crew = null;                             // what is looked at; how many people were asked for a moment ago: { engineer, ops, at }
  var FIT = 4, PEOPLE = 10;                                        // as in companion/survey.py: how many come in one vehicle, and at most
  var medExit = "", ARR = null, arrAt = "", arrTime = 0, arrGroup = "", arrPage = 0;     // ARR: runways and stands where the services can wait
  var medN = 1, medItems = 0, medHow = "walk", zoom = prefs.zoom3 || 6, fold = {};                    // fold: the parts that were opened, until the panel is closed

  var ALL = { crash: 4, engine: 4, ambulance: 6, police: 4, command: 1, hazmat: 3, ops: 2, engineer: 2, bus: 4, tv: 2 };          // "Full dispatch"; for a small aircraft half of each, and one bus
  var ask = { engineer: 0, ops: 0 };             // people chosen for an inspection while none of their vehicles is out: they come once that is confirmed
  var MOST = 32;                              // vehicles at once, shared freely between the kinds
  /* how many of each kind are out there, or will be once the aircraft is in range */
  function there() {
    var o = {}, w = S && S.mission && S.mission.want || {}, i, k;
    for (i = 0; S && i < S.units.length; i++) { k = S.units[i]; if (!k.leaving) o[k.kind] = (o[k.kind] || 0) + 1; }
    for (k in w) if (w.hasOwnProperty(k) && w[k] > (o[k] || 0)) o[k] = w[k];
    return o;
  }
  function soon() {                                                // the same, with those who were sent for a moment ago
    var o = there(), k;
    for (k in late) if (late.hasOwnProperty(k)) { if (Date.now() - late[k][1] > 3000) delete late[k]; else if (late[k][2] ? late[k][0] < (o[k] || 0) : late[k][0] > (o[k] || 0)) o[k] = late[k][0]; }
    return o;
  }
  function homing(k) {                                             // how many of them are on their way home, with those recalled a moment ago
    var n = 0, m = 0, i, l = late[k];
    for (i = 0; S && i < S.units.length; i++) if (S.units[i].kind === k) { if (S.units[i].leaving) n++; else m++; }
    return n + (l && l[2] && Date.now() - l[1] < 3000 && l[0] < m ? m - l[0] : 0);
  }
  /* the numbers in the boxes: what is out there, and what comes on top or goes. more: only what comes on top, for an order: who is sent home needs the red arrow.
     Airport vehicles do not leave the airport */
  function chosen(more) {
    var out = {}, o = soon(), i, k, n;
    for (i = 0; i < KINDS.length; i++) {
      k = KINDS[i][0]; n = S && S.wild && (k === "ops" || k === "engineer" || k === "crash") ? 0 : add[k] || 0;
      n = (o[k] || 0) + (more ? Math.max(0, n) : Math.max(-(o[k] || 0), n));
      if (n) out[k] = n;
    }
    return out;
  }
  function wanted() { var n = 0, q = chosen(), k; for (k in q) n += q[k]; return n; }
  function sent(units) { var k; for (k in units) if (units.hasOwnProperty(k)) { late[k] = [units[k], Date.now()]; if (add[k] > 0) add[k] = added[k] = 0; } }
  function everyone(kinds) {                                       // what "Full dispatch" adds to those that are out: {kind: how many}. Never less than are out. kinds: those that can come
    var o = soon(), out = {}, left = MOST, small = !!S.aircraft && S.aircraft.small, i, k, n;
    for (k in o) if (ALL[k]) left -= o[k];
    for (i = 0; i < KINDS.length; i++) {
      k = KINDS[i][0]; out[k] = 0;
      if (!ALL[k] || kinds && kinds.indexOf(k) < 0 || S.wild && (k === "ops" || k === "engineer" || k === "crash")) continue;
      n = Math.max(0, Math.min(left, (small ? k === "bus" ? 1 : Math.ceil(ALL[k] / 2) : ALL[k]) - (o[k] || 0)));
      left -= n; out[k] = n;
    }
    return out;
  }
  function same(q) { for (var k in q) if ((add[k] || 0) !== q[k]) return false; return true; }        // the numbers show that already
  function none() { var o = soon(), q = {}, i; for (i = 0; i < KINDS.length; i++) q[KINDS[i][0]] = -(o[KINDS[i][0]] || 0); return q; }          // every number at 0
  function lit(t) { while (t && t.classList) { if (t.classList.contains("em-do")) return t.classList.contains("lit"); t = t.parentNode; } return false; }
  var known = found;                                              // the settings were there when the page was loaded
  /* MSFS 2020 only lets us read what was saved a moment after the page is loaded ("dataStorageReady"): then once more */
  function recall() {
    if (WEB || known) return;
    var p = load("MSFSEM_PREFS", null);
    if (!p && !load("MSFSEM_POS", null) && !load("MSFSEM_FOUND", 0)) return;
    known = found = true;
    if (p) { prefs = p; mode = p.mode || mode; zoom = p.zoom3 || zoom; }
    if (!S) LOOK = load("MSFSEM_LOOK", LOOK); else if (LOOK) save("MSFSEM_LOOK", LOOK);
    locked = load("MSFSEM_LOCK", null); lockShown();
    save("MSFSEM_UP", Date.now());
    tell("settings read", "a moment after the start");
    applyLook(); scale(); render();
  }
  function remember() { save("MSFSEM_PREFS", { mode: mode, zoom3: zoom, nocars: prefs.nocars, remade: prefs.remade }); }

  // ------------------------------------------------------------ appearance
  var LOOK = load("MSFSEM_LOOK", null), lookKey = "", PAL = { light: false };
  function rgbOf(h) { return [parseInt(h.substr(1, 2), 16) || 0, parseInt(h.substr(3, 2), 16) || 0, parseInt(h.substr(5, 2), 16) || 0]; }
  function hexOf(c) { for (var o = "#", i = 0; i < 3; i++) o += ("0" + Math.max(0, Math.min(255, Math.round(c[i]))).toString(16)).slice(-2); return o; }
  function rgba(h, a) { return "rgba(" + rgbOf(h).join(", ") + ", " + a + ")"; }
  function mixHex(a, b, t) { var x = rgbOf(a), y = rgbOf(b); return hexOf([x[0] + (y[0] - x[0]) * t, x[1] + (y[1] - x[1]) * t, x[2] + (y[2] - x[2]) * t]); }
  function lum(h) {
    var c = rgbOf(h), i;
    for (i = 0; i < 3; i++) { c[i] /= 255; c[i] = c[i] <= 0.03928 ? c[i] / 12.92 : Math.pow((c[i] + 0.055) / 1.055, 2.4); }
    return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2];
  }
  function popLook() { return LOOK && LOOK.pop || { window: "clear", text: "wide", shade: "faint", tint: "line", line: "on", icon: "logo", logo: "#ffffff", ink: "#ffffff", size: 100, spread: 88, dark: 100, edge: 0, depth: 16, length: 85, wide: 25 }; }
  function readable(h, text, ground) {                           // a colour for words: moved towards the colour of the text until small letters can be read (4.5 to 1)
    for (var t = 0, x = h, a, b; t <= 1; t += 0.1) { x = mixHex(h, text, t); a = lum(x); b = lum(ground); if ((Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05) >= 4.7) break; }
    return x;
  }
  function popRules(p) {                                         // the sliders of the pop-up as styles; also in settings.js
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
  function popClass() {                                          // the window beside the icon: transparent, or as it was until 4.1.0
    var p = popLook();
    return (p.window === "classic" ? "" : " clear thru" + (p.line === "off" ? " g-noline" : "") + (lum(p.ink || "#ffffff") < 0.2 ? " inkdark" : "")) + (p.icon === "round" ? "" : " logo only");
  }
  function applyLook() {
    var v;
    if (S && S.look) LOOK = S.look;
    if (!LOOK || !LOOK.v) { v = "light" + popClass(); if (el("em-root").className !== v) el("em-root").className = v; if (WEB) document.body.style.backgroundColor = "#d9dfea"; return; }
    var c = LOOK.v, pop = popRules(popLook()), key = JSON.stringify(c) + LOOK.scale + LOOK.glass + LOOK.anim + JSON.stringify(popLook()), tag = el("em-look-style"), back = c.grad ? mixHex(c.bg, c.bg2, 0.5) : c.bg;
    if (key === lookKey) return;
    var size = LOOK.scale + "x" + popLook().size, sized = lookKey && size !== applyLook.size;
    lookKey = key; applyLook.size = size;
    save("MSFSEM_LOOK", LOOK);
    if (!tag) { tag = document.createElement("style"); tag.id = "em-look-style"; document.head.appendChild(tag); }
    if (WEB) document.body.style.backgroundColor = mixHex(back, lum(back) > 0.4 ? "#6d7c99" : "#000000", lum(back) > 0.4 ? 0.16 : 0.35);
    var light = lum(back) > 0.4, soft = mixHex(c.box, c.text, 0.1), half = c.grad_size / 2, R = "#em-root.lk";
    PAL = { light: light, box: c.box, taxi: mixHex(c.box, c.text, 0.22), stand: mixHex(c.box, c.text, 0.1), road: mixHex(c.box, "#f5b14c", 0.3), runway: mixHex(c.box, c.text, 0.34),
            text: c.text, muted: mixHex(c.text, c.box, 0.35), accent: lum(c.accent) > lum(c.box) === lum(c.text) > lum(c.box) ? c.accent : c.text };
    tag.textContent = R + " { --bg: " + rgba(c.bg, c.alpha) + "; --surface: " + rgba(c.box, c.box_alpha) + "; --surface-2: " + rgba(soft, Math.max(0.12, c.box_alpha)) +
      "; --line: " + rgba(mixHex(c.box, c.text, 0.2), Math.max(0.3, c.box_alpha)) + "; --text: " + c.text + "; --muted: " + mixHex(mixHex(c.text, c.accent, 0.35), back, 0.05 + 0.2 * c.alpha) +
      "; --accent: " + c.accent + "; --accent-t: " + readable(c.accent, c.text, mixHex(back, c.box, 0.5)) + "; --accent-soft: " + rgba(c.accent, 0.18) + "; --on-accent: " + (lum(c.accent) > 0.3 ? "#0b1020" : "#ffffff") +
      "; --bubble: " + rgba(c.icon_bg, c.icon_alpha == null ? 1 : c.icon_alpha) + "; --bubble-line: " + mixHex(c.icon_bg, c.icon_fg, 0.35) + "; --glyph: " + c.icon_fg + "; --mapbg: " + rgba(c.box, Math.max(0.7, c.box_alpha)) +
      "; --kb: " + soft + "; --kt: " + c.text + "; --kh: " + mixHex(c.box, c.text, 0.2) + "; --kr: " + rgba(c.text, 0.22) + "; --krose: " + (light ? "#a83232" : "#ff8a8a") + "; --logo: " + popLook().logo + "; }\n" + R + " #em-peek { font-size: " + (popLook().size || 100) / 100 + "em; --ink: " + (popLook().ink || "#ffffff") + "; --ink2: " + mixHex(popLook().ink || "#ffffff", "#8494ae", 0.2) + "; }\n" +
      R + ".clear.thru #em-peek { text-shadow: " + pop.shadow + "; }\n" + R + ".clear.thru #em-peek .em-pill, " + R + ".clear.thru #em-peek .em-sub.hot { text-shadow: " + pop.mark + "; }\n" + R + ".clear.thru #em-peek::before { background-image: " + pop.ground("#ffc35c") + "; opacity: " + pop.depth + "; }\n" + R + ".clear.thru #em-peek.s3::before { background-image: " + pop.ground("#ff8a8a") + "; }\n" + R + ".clear.thru #em-peek.s1::before { background-image: " + pop.ground("#96aaff") + "; }\n" + R + ".clear.thru #em-peek::after { width: " + pop.wide + "em; border-radius: " + pop.wide / 2 + "em; }\n" +
      R + " #em-bubble.idle { opacity: " + c.icon_idle + "; }\n" + R + " #em-bubble.idle:hover { opacity: 1; }\n" +
      (c.alpha < 0.6 ? R + " #em-card, " + R + " #em-peek { text-shadow: 0 0 0.25em " + back + ", 0 0 0.5em " + back + "; }\n" +
        R + " .em-btn.primary, " + R + " .em-seg-btn.on, " + R + " .em-chip.on { text-shadow: none; }\n" : "") +
      (c.grad ? R + " #em-card::before, " + R + " #em-peek::before { background-color: transparent; background-image: linear-gradient(" + c.grad_dir + "deg, " + rgba(c.bg, c.alpha) + " " + (50 - half) + "%, " +
        rgba(c.bg2, c.alpha) + " " + (50 + half) + "%); }\n" : "");
    el("em-root").className = (light ? "light" : "dark") + " lk" + (LOOK.glass ? " glass" : "") + (LOOK.anim ? " anim" : "") + popClass();
    nudge("icon"); nudge("card");
    if (sized) scale();
  }
  function sendLook(q) { q.cmd = "look"; act(q); }

  // ------------------------------------------------------------ companion
  function request(method, path, body, done) {
    var x = new XMLHttpRequest();
    x.open(method, API + path, true);
    x.timeout = 4000;
    x.onload = function () { var r = null; try { r = JSON.parse(x.responseText); } catch (e) { /* bad answer */ } done(x.status === 200 ? r : null); };
    x.onerror = x.ontimeout = function () { done(null); };
    if (body) { x.setRequestHeader("Content-Type", "application/json"); x.send(JSON.stringify(body)); } else x.send();
  }
  function act(body) { request("POST", "/api/do", body, function () { setTimeout(poll, 120); }); }
  var began = false, run = 0, told = false;                       // told: the page is only drawn because the program said something, not because of a click
  function poll() {
    clearTimeout(timer);
    request("GET", "/api/state" + (WEB ? "?by=web&see=" + (document.hidden ? 0 : 1) : "?see=" + (open || peek && peek.mode === "hand" ? 1 : 0)), null, function (r) {
      glide(S, r); S = r;
      if (r && r.run !== run) { if (run && window.rsLog) window.rsLog.again(); run = r.run; }
      if (!r) lastError = Date.now(); else checkMap();
      if (WEB && r && !began) { began = true; if (r.events.active) { setTab("events"); return; } }         // the page is often opened because somebody calls
      told = true; careful("render", render); told = false;
      clearTimeout(timer);
      timer = setTimeout(poll, !r ? 4000 : (open || peek) && steering() ? 400 : open ? (tab === "map" ? 250 : 700) : 2500);
    });
  }
  function checkMap() {
    var k = (S.who ? S.who.id : 0) + ":" + S.map + (S.airport ? S.airport.icao + S.airport.source : "-") + "|" + (S.aircraft ? S.aircraft.type + S.aircraft.n_engines : "");
    if (!open || k === mapKey || mapBusy || !S.airport && !S.water) return;
    mapBusy = true;
    request("GET", "/api/map", null, function (r) {
      mapBusy = false;
      if (!r) return;
      if (!MAP || MAP.icao !== r.icao) pan = null;                // where it was moved to is somewhere else now
      mapKey = k; MAP = r; group = null; page = 0;
      var i, ok = false;
      for (i = 0; i < r.stands.length; i++) if (r.stands[i].name === stand) ok = true;
      if (!ok) stand = null;
      for (ok = false, i = 0; i < r.runways.length; i++) if (r.runways[i].name === runway) ok = true;
      if (!ok) runway = null;
      render();
    });
  }

  /* MSFS 2024 often leaves the last repaint out: a closed card stays on screen, an old tab shines through the next one.
     So after every change the place is painted a few more times (a background nobody can see, 1 and 2 of 255): only where something changed,
     where it was and where it is now. Painted as a whole, a translucent card blinks: so a new text, or a button under the mouse, has only
     its own spot painted again, and the whole card only when its parts move. The icon has a place of its own too.
     What is painted only once is painted on top of what was there: a translucent card gets darker. So a wipe ends with no size at all;
     left where it was, its old place would be painted once more the next time it is needed somewhere else (patches of the card's colour). */
  var WIPES = { icon: { of: ["em-bubble"], left: 0, box: null }, card: { of: ["em-card", "em-peek"], left: 0, box: null }, spot: { of: [], left: 0, box: null } };
  function join(a, b) { return !a ? b : !b ? a : [Math.min(a[0], b[0]), Math.min(a[1], b[1]), Math.max(a[2], b[2]), Math.max(a[3], b[3])]; }
  function boxOf(w) {
    for (var r = null, i = 0, n, q; i < w.of.length; i++) {
      n = el(w.of[i]);
      if (n.classList.contains("hidden")) continue;
      q = n.getBoundingClientRect(); r = join(r, [q.left, q.top, q.right, q.bottom]);
    }
    return r;
  }
  function spotOf(n) {                                           // as much of it as can be seen, with the shadow of its letters
    var q = n.getBoundingClientRect(), c = boxOf(WIPES.card), m = q.right > q.left ? Math.ceil(parseFloat(el("em-root").style.fontSize || 13)) : 0;
    if (!c) return null;
    q = [Math.max(q.left - m, c[0]), Math.max(q.top - m, c[1]), Math.min(q.right + m, c[2]), Math.min(q.bottom + m, c[3])];
    return q[2] > q[0] && q[3] > q[1] ? q : null;
  }
  function wiping() { return WIPES.icon.left || WIPES.card.left || WIPES.spot.left; }
  function nudge(k, times, at) {
    if (WEB) return;                                             // browsers paint properly
    var w = WIPES[k], idle = !wiping(), s = el("em-wipe-" + k).style, b;
    b = w.box = join(w.box, at || boxOf(w));
    if (!b) return;
    b = [Math.floor(b[0]) - 8, Math.floor(b[1]) - 8, Math.ceil(b[2]) + 8, Math.ceil(b[3]) + 8];
    s.left = b[0] + "px"; s.top = b[1] + "px"; s.width = b[2] - b[0] + "px"; s.height = b[3] - b[1] + "px";
    w.left = Math.max(w.left, k === "icon" ? 4 : times || 8);
    if (idle) requestAnimationFrame(paint);
  }
  function paint() {
    for (var k in WIPES) if (WIPES.hasOwnProperty(k) && WIPES[k].left) {
      var n = --WIPES[k].left, s = el("em-wipe-" + k).style;
      s.backgroundColor = !n ? "" : n % 2 ? "rgba(0, 0, 0, 0.004)" : "rgba(0, 0, 0, 0.008)";
      if (!n) { WIPES[k].box = boxOf(WIPES[k]); s.width = s.height = "0px"; }
    }
    if (wiping()) requestAnimationFrame(paint);
  }
  var LIGHTS = / em-(btn|chip|step|tab|icon-btn|sec|more|x) /, under = null, mouseAt = [-1, -1];       // what looks different under the mouse
  function lights(t) {
    for (; t && t !== document && t.id !== "em-root"; t = t.parentNode)
      if (t.id === "em-bubble" || typeof t.className === "string" && LIGHTS.test(" " + t.className + " ") || t.tagName === "SPAN" && t.parentNode && / em-links /.test(" " + t.parentNode.className + " ")) return t;
    return null;
  }
  function mouse(e) {
    var n = lights(e.type === "mouseover" ? e.target : e.relatedTarget), old = under, still = e.clientX === mouseAt[0] && e.clientY === mouseAt[1], i, t, q;
    mouseAt = [e.clientX, e.clientY];
    if (n === old || !n && still) return;                        // another part of the same button; or the simulator says it again, without any movement
    under = n;
    for (i = 0; i < 2; i++) {
      t = i ? n : old;
      if (!t) continue;
      if (t.id === "em-bubble") nudge("icon"); else if ((q = spotOf(t))) nudge("spot", 8, q);
    }
  }
  function moves(s) { return (String(s || "").match(/\b(hidden|em-gone|open)\b/g) || []).join(); }     // classes that make room for something, or take it away
  function changed(m, n) {                                       // n: how often the icon and the card have to be painted as a whole
    var t = m.target.nodeType === 3 ? m.target.parentNode : m.target, root = el("em-root"), now, q;
    if (!t || /^em-(wipe|capture)/.test(t.id || "") || t.tagName === "CANVAS") return;             // the map brings its own pictures to the screen
    if (m.type === "attributes") {
      now = t.getAttribute(m.attributeName);
      if (m.oldValue === now) return;                            // written again as it was: nothing to paint
      if (t === root) { n.icon = n.card = 8; return; }
    }
    if (up2(t, "em-bubble")) { n.icon = 4; return; }
    if (m.type === "attributes" && (t.id === "em-card" || t.id === "em-peek" || t.id === "em-scroll" || up2(t, "em-sbar") || moves(m.oldValue) !== moves(now))) { n.card = 8; return; }
    if (n.card === 8) return;
    if (t.tagName === "SPAN" && t.parentNode && /^em-veh(?! plane)/.test(t.parentNode.className)) {          // the whole row: its name and its x are painted anew too
      if ((q = spotOf(t.parentNode))) nudge("spot", 4, q);
      return;
    }
    if (t.id === "em-around" || up2(t, "em-around")) {           // up to 75 lines that all change at once: looked at as one
      if (n.list) return;
      n.list = 1; t = el("em-around");
    }
    if (/^(SPAN|B|I)$/.test(t.tagName) && t.parentNode) t = t.parentNode;                    // with its neighbours in the same line
    q = t.offsetWidth + "x" + t.offsetHeight;
    if (t._size !== q) { t._size = q; n.card = Math.max(n.card, 4); }                         // larger or smaller than before: what is below it has moved
    else if ((q = spotOf(t))) nudge("spot", m.type === "attributes" ? 8 : 4, q);
  }
  function watchPaint() {
    var root = el("em-root");
    if (typeof MutationObserver === "function") new MutationObserver(function (list) {
      for (var i = 0, n = { icon: 0, card: 0 }; i < list.length; i++) changed(list[i], n);
      if (n.icon) nudge("icon");
      if (n.card) nudge("card", n.card);
    }).observe(root, { childList: true, characterData: true, attributes: true, attributeOldValue: true, subtree: true });
    root.addEventListener("mouseover", mouse); root.addEventListener("mouseout", mouse);
  }

  // ------------------------------------------------------------ drawing the card
  function render() {
    var ok = !!(S && S.connected), a = ok && S.aircraft, ap = ok && (S.airport || S.rescue && { icao: "" }), n = S ? S.out === undefined ? S.units.length : S.out : 0, b = el("em-bubble");
    var ev = S && S.events.active, news = !!(ev && S.events.unseen);
    b.classList.toggle("idle", found && !open && !news && !(ev && !ev.end) && !n && !(S && S.rescue && S.rescue.boats.concat(S.rescue.search, S.rescue.medical).length) && !(S && S.evac && S.evac.stage));
    b.classList.toggle("busy", n > 0);
    b.classList.toggle("error", !S && found);
    b.classList.toggle("alert", news);
    b.classList.toggle("s3", news && ev.sev === 3);
    show(el("em-tabdot"), !!ev);
    var hush = !!(S && S.events.paused);
    if (el("em-hush")._on !== hush) { el("em-hush")._on = hush; el("em-hush").classList.toggle("on", hush); el("em-hush").title = hush ? "Events are paused. Click: they go on" : "Pause events: nothing new happens until you click again"; }
    renderPeek(ev, news);
    b.classList.toggle("at-peek", !!peek && !open); b.classList.toggle("at-card", open);
    blur();
    show(el("em-count"), n > 0 && !open);
    text("em-count", String(n));
    applyLook();
    if (full() !== render.full) {
      render.full = full();
      for (var q = el("em-tabs").children, w = 0; w < q.length; w++) show(q[w], render.full || q[w].getAttribute("data-tab") === "events");
      show(el("em-sirens"), render.full); show(el("em-instant"), render.full); show(el("em-clear").parentNode, render.full); show(el("em-fit"), render.full);
      if (!render.full && tab !== "settings" && tab !== "events") { setTab("events"); return; }
    }
    if (S && S.program) {
      var asked = S.program.panel_reset, seen = load("MSFSEM_RESET", null);
      if (seen !== asked) { save("MSFSEM_RESET", asked); if (seen !== null) { save("MSFSEM_POS", { x: 0.03, y: 0.36 }); scale(); } }
    }
    if (WEB) document.title = (news && (tab !== "events" || document.hidden) ? "(1) " : "") + "MSFS Emergency";
    if (!open) return;
    el("em-dot").classList.toggle("on", !!(ok && ap)); el("em-dot").classList.toggle("err", !S);
    if (S && (S.who ? S.who.id : 0) !== render.who) {              // orders go to another aircraft now: its runway and its stand are not known yet
      render.who = S.who ? S.who.id : 0; runway = stand = group = null; medExit = "";
    }
    renderWho();
    text("em-where", ok && S.who ? S.who.name + ": " + ((around(S.who.id) || {}).how || S.who.how) : !S ? "Companion not running" : !ok ? "Waiting for the simulator" : !ap && !S.rescue ? "No airport nearby" :
      (S.water ? "On the water" : S.wild ? "Away from any airport" : ap.icao) + (a && a.stand && a.stopped && !S.water && !S.wild ? ", " + a.stand : "") + (a && a.ground && !a.stopped ? ", taxiing" : a && !a.ground ? ", in flight" : "") + (S.standby ? ", services waiting for you" : ""));
    renderRemake();
    for (var moving = false, j = 0; S && j < S.units.length; j++) if (S.units[j].left > 5) moving = true;
    text("em-phase", S && S.mission ? (S.mission.label ? S.mission.label.charAt(0).toUpperCase() + S.mission.label.slice(1) + ": " : "") + (S.mission.says || (S.mission.phase === "onscene" && moving ? "Moving in" : S.who && S.mission.phase === "following" ? "Following it" : PHASES[S.mission.phase] || "")) : S && S.connected && S.aircraft && !full() ? S.events.place_name : "");
    var no = notice(), msg = !S ? "Start MSFS Emergency.exe, then wait a few seconds." : no && !(steering() && (tab === "dispatch" || tab === "map")) ? no.text : "";
    show(el("em-notice"), !!msg);
    text("em-notice", msg);
    el("em-notice").classList.toggle("warn", !S || !!(no && no.kind === "warn"));
    if (!S) return;
    if (tab === "dispatch") renderDispatch();
    if (tab === "water") renderWater();
    if (tab === "medical") renderMedical();
    if (tab === "events") renderEvents();
    if (tab === "map") { renderAround(); renderCar(); renderMapTug(); renderGate(); renderPut(); drawMap(); }
    if (tab === "settings") renderSettings();
    renderFolds();
    var card = el("em-card");
    if (card.offsetHeight !== card._h) { card._h = card.offsetHeight; replace(); }
    scrollBar();
  }

  // ------------------------------------------------------------ other aircraft
  function around(id) { for (var i = 0, l = S.others ? S.others.list : []; i < l.length; i++) if (l[i].id === id) return l[i]; return null; }
  var CROSS = '<svg viewBox="0 0 24 24"><path d="M6 6l12 12M18 6L6 18"/></svg>';
  function renderWho() {                                          // whom the orders go to, once others were picked
    var O = S && S.others, h = "", i, q, n = 0, on = O && full() && tab !== "events" && tab !== "settings";
    for (i = 0; O && i < O.list.length; i++) if ((q = O.list[i]).picked) {
      n++;
      h += '<div class="em-chip' + (O.at === q.id ? " on" : "") + '" data-other="' + q.id + '">' + esc(q.name) + (q.n ? "<b>" + q.n + "</b>" : "") + '<span class="em-x" data-drop="' + q.id + '" title="Let it go: its vehicles disappear">' + CROSS + "</span></div>";
    }
    on = !!(on && n);
    if (on) html(el("em-who"), '<div class="em-chip' + (O.at ? "" : " on") + '" data-other="0">My aircraft' + (O.own && O.own.n ? "<b>" + O.own.n + "</b>" : "") + "</div>" + h);
    if (renderWho.on !== on) { renderWho.on = on; show(el("em-who"), on); replace(); }
  }
  function renderAround() {                                       // the list under the map: a tap picks one
    var O = S.others || { list: [] }, l = [], i, q, no = !full() || S.water || S.wild;
    show(el("em-around-box"), !no);
    if (no || folded("around")) { renderAround.key = ""; return; }
    for (q = O.at + "|" + O.list.length, i = 0; i < O.list.length; i++) if (O.list[i].picked) q += "|" + O.list[i].id;
    if (renderAround.key === q && Date.now() - renderAround.when < 2000) return;             // somebody always moves: that is no reason to write the whole list four times a second
    renderAround.key = q; renderAround.when = Date.now();
    for (i = 0; i < O.list.length; i++) {
      q = O.list[i];
      l.push(['<div class="em-veh plane' + (q.picked ? " on" : q.why ? " no" : "") + '" data-other="' + q.id + '"' + (q.why ? ' title="' + esc(q.why) + '"' : "") + '><i></i><div class="grow">' + esc(q.name) + (q.type && q.type !== q.name ? ", " + esc(q.type) : "") + "</div>",
        esc(q.how) + (/^On final/.test(q.how) ? "" : ", " + (q.nm < 0.3 ? "close by" : q.nm.toFixed(1) + " nm")), "<em>" + (O.at === q.id ? "Chosen" : q.picked ? "Choose" : q.why ? "" : "Pick") + "</em></div>"]);
    }
    rows(el("em-around"), l);
    text("em-around-hint", !O.list.length ? "Nobody within 10 miles." : "Pick one, here or on the map, and Dispatch, PAX and Fire / Water work for it. Up to three besides your own; they share the vehicles and people that there are for one.");
  }
  /* a vehicle that was tapped on the map: marked there and in the list, with what it does below the map */
  var sel = 0, selWhen = 0, tapped = [-99, -99];
  function carsAt(x, y) {                                         // those that can be meant, the nearest first
    var out = [], l = S.units.concat(S.others ? S.others.units : []), i, d;
    for (i = 0; i < l.length; i++) {
      d = Math.sqrt(Math.pow(view.w / 2 + (l[i].x - view.x) * view.s - x, 2) + Math.pow(view.h / 2 - (l[i].y - view.y) * view.s - y, 2));
      if (d < Math.max(11, 5 * view.s)) out.push([d, l[i]]);
    }
    out.sort(function (a, b) { return a[0] - b[0] || a[1].id - b[1].id; });
    return out;
  }
  function selectAt(x, y) {                                       // the same place tapped again: the next one there
    var l = carsAt(x, y), i = 0, k, q;
    if (Math.abs(x - tapped[0]) + Math.abs(y - tapped[1]) < 5) for (k = 0; k < l.length; k++) if (l[k][1].id === sel) i = (k + 1) % l.length;
    tapped = [x, y];
    if (!l.length) return false;
    q = l[i][1]; sel = q.id; selWhen = Date.now(); kinds_[q.kind] = true;
    if (q.at !== undefined) act({ cmd: "other", id: q.at });     // it is there for another aircraft: that one is chosen with it
    return true;
  }
  function selected() {
    for (var i = 0; i < S.units.length; i++) if (S.units[i].id === sel) return S.units[i];
    if (sel && Date.now() - selWhen > 4000) sel = 0;             // it has gone home
    return null;
  }
  var REACH = 100;                                               // metres around the aircraft: as far as a vehicle can be moved from the map
  var missed = false;                                            // the last tap was outside that ring
  var aiming = 0;                                                // the vehicle that waits for a place on the map
  function renderCar() {
    var u = tab === "map" ? selected() : null, h = [], b = el("em-map-do").querySelectorAll("[data-one]"), i, k, a = S.aircraft || {};
    if (!u || u.leaving || u.id !== aiming) aiming = 0;
    if (u) vehicle(h, u, false, false, true);
    show(el("em-map-car"), !!u); rows(el("em-map-car"), h);
    show(el("em-map-do"), !!u && u.kind !== "tug");
    for (i = 0; u && i < b.length; i++) {
      k = b[i].getAttribute("data-one");
      b[i].classList.toggle("off", k !== "remove" && (u.leaving || k !== "recall" && (u.kind === "stairs" || !a.stopped && !(k === "line" && S.mission && S.mission.phase === "following"))));
      if (k === "move") { b[i].classList.toggle("primary", !!aiming); if (b[i]._text !== !!aiming) { b[i]._text = !!aiming; b[i].textContent = aiming ? "Cancel" : "Move to..."; } }
    }
  }
  function order(k) {                                             // what the selected vehicle does
    var u = selected();
    if (!u || u.leaving && k !== "remove" || u.kind === "stairs" && k !== "remove" && k !== "recall" || k !== "remove" && k !== "recall" && !(S.aircraft && S.aircraft.stopped) && !(k === "line" && S.mission && S.mission.phase === "following")) return;
    if (k === "move") { aiming = aiming ? 0 : u.id; if (aiming) { zoom = SPANS.indexOf(400); pan = null; missed = false; } }
    else { aiming = 0; act(k === "recall" ? { cmd: "dismiss", id: u.id } : { cmd: "unit", id: u.id, "do": k }); if ((k === "recall" || k === "remove") && add[u.kind] < 0) add[u.kind]++; }
    render();
  }
  var PUT = { salute: "Tap a straight taxiway for the salute", hand: "Tap a straight taxiway for the salute", closed: "Tap the runway to close", dark: "Tap the runway whose lights go out" };
  function renderMapTug() {                                       // the tug's controls below the map as well, to see where it goes (user, 2026-12-29)
    var on = steering(), w;
    show(el("em-map-tug"), on);
    if (!on) return;
    w = tugWords(); text("em-mt-1", w[0]); text("em-mt-2", w[1]);
    el("em-map-tug").classList.toggle("off", !!S.tug.brake);
    html(el("em-mt-pad"), el("em-tug-pad").innerHTML.replace(/ id="[^"]*"/g, ""));
  }
  /* one thing on the map: its name, what it does, a slider to turn it, and what else it can be told */
  var turning = null, turnAt = 0;                                // { id, to, box }: the slider that is being moved
  function putRow(q, i) {
    var to = turning && turning.id === q.id ? turning.to : q.hdg, w = "", k = 'data-id="' + q.id + '"';
    if (q.plane) w = (q.air ? "" : '<div class="em-btn grow' + (picking === "taxi:" + q.id ? " primary" : "") + '" data-order="taxi" ' + k + ">Taxi to...</div>" + '<div class="em-btn grow" data-order="takeoff" ' + k + ">Take off</div>") +
      (q.go && !q.air ? '<div class="em-btn grow ' + (q.halt ? "primary" : "rose") + '" data-order="' + (q.halt ? "go" : "stop") + '" ' + k + ">" + (q.halt ? "Go on" : "Stop") + "</div>" : "");
    else if (q.help) w = '<div class="em-btn grow" data-order="help" ' + k + ">" + ({ fire: "Send firefighters", smoke: "Send firefighters", fuel: "Send the hazmat crew", runner: "Send the police", bag: "Send airport ops" }[q.kind] || "Send help") + "</div>";
    return '<div class="em-put"><div class="em-line"><span class="grow">' + (i + 1) + ". " + esc(q.what) + (q.does ? "<small>" + esc(q.does) + "</small>" : "") + '</span><div class="em-btn em-small" data-unput="' + q.id + '">Remove</div></div>' +
      (q.turn ? '<div class="em-line"><span class="em-dim">Turn</span><div class="em-slide" data-turn="' + q.id + '"><i style="left:' + (to / 3.6).toFixed(1) + '%"></i></div><span class="em-num">' + Math.round(to) % 360 + "\u00b0</span></div>" : "") + (w ? '<div class="em-row">' + w + "</div>" : "") + "</div>";
  }
  function turnStart(e) {
    var n = e.target, id;
    while (n && n !== this && !(n.getAttribute && n.getAttribute("data-turn"))) n = n.parentNode;
    if (!n || n === this || e.button) return;
    id = +n.getAttribute("data-turn");
    turning = { id: id, to: 0, box: n.getBoundingClientRect() };
    function move(ev) {
      var a = Math.max(0, Math.min(359, Math.round((ev.clientX - turning.box.left) / turning.box.width * 360)));
      if (ev.shiftKey) a = Math.round(a / 15) * 15 % 360;
      if (a === turning.to && ev.type === "mousemove") return;
      turning.to = a; renderPut(); drawMap();
      if (Date.now() - turnAt > 180) { turnAt = Date.now(); act({ cmd: "works", turn: id, to: a, done: false }); }
    }
    function up() {
      document.removeEventListener("mousemove", move); document.removeEventListener("mouseup", up);
      act({ cmd: "works", turn: id, to: turning.to, done: true });
      var mine = turning; setTimeout(function () { if (turning === mine) { turning = null; render(); } }, 700);         // until the program has said the same
    }
    document.addEventListener("mousemove", move); document.addEventListener("mouseup", up);
    move(e); e.preventDefault();
  }
  /* a stand that was tapped on the map */
  var gate = "";
  function gateAt(x, y) {
    var best = null, i, q, d, most = Math.max(16, 14 * view.s);
    for (i = 0; view.w / view.s <= 750 && i < MAP.stands.length; i++) {
      q = MAP.stands[i]; d = Math.sqrt(Math.pow(view.w / 2 + (q.x - view.x) * view.s - x, 2) + Math.pow(view.h / 2 - (q.y - view.y) * view.s - y, 2));
      if (d < most && (!best || d < best.d)) best = { d: d, name: q.name };
    }
    return best ? best.name : "";
  }
  function renderGate() {
    var on = !!gate && gate === stand && !!S.airport && full() && !S.water, T = S.tug || {}, a = S.aircraft || {}, tow = !S.who && !!a.ground && (T.step === "on" || !T.step && !T.no);
    show(el("em-map-gate"), on);
    if (!on) return;
    text("em-mg-name", gate + (gate === a.stand ? ": you are here" : ""));
    el("em-mg-tow").classList.toggle("off", !tow || !!T.nosed || gate === a.stand);
    el("em-mg-tow").title = T.nosed ? "Push back first" : !tow && T.no ? T.no : "";
  }
  function renderPut() {
    var l = S.placed || [], b = document.querySelectorAll("[data-put]"), i, k, h = "", on;
    show(el("em-put-box"), full() && !!S.airport && !S.wild && !S.water);
    text("em-v-put", [l.length ? l.length + (l.length > 1 ? " things" : " thing") : "", S.salute && S.salute_hand ? "salute" : ""].filter(Boolean).join(", "));
    for (i = 0; i < b.length; i++) {
      k = b[i].getAttribute("data-put"); on = picking === k;
      b[i].classList.toggle("on", on);
      if (k === "dark") b[i].classList.toggle("dim", !S.dark);
    }
    for (i = 0; i < l.length; i++) h += putRow(l[i], i);
    if (S.salute && S.salute_hand) h += '<div class="em-line"><span class="grow">Water salute' + (S.salute === "moving" ? ": the trucks are on the way" : "") + '</span></div><div class="em-row"><div class="em-btn grow ' + (S.salute === "on" ? "wet" : "primary") + (S.salute === "moving" ? " off" : "") + '" data-spray="' + (S.salute === "on" ? 0 : 1) + '">' + (S.salute === "on" ? "Stop the spray" : "Start the spray") + '</div><div class="em-btn grow rose" data-spray="home">Send the trucks home</div></div>';
    html(el("em-put-list"), h);
  }
  function planeAt(x, y) {                                        // the one that was tapped on the map
    var best = null, i, q, d, l = S.others ? S.others.list : [], me = S.who ? S.others.own : null;
    for (i = -1; i < l.length; i++) {
      q = i < 0 ? me : l[i];
      if (!q) continue;
      d = Math.sqrt(Math.pow(view.w / 2 + (q.x - view.x) * view.s - x, 2) + Math.pow(view.h / 2 - (q.y - view.y) * view.s - y, 2));
      if (d < Math.max(14, q.len * 0.5 * view.s) && (!best || d < best.d)) best = { d: d, id: i < 0 ? 0 : q.id };
    }
    return best;
  }
  /* writing is the slowest thing on a map: every name is written once, on a sheet of its own, and copied from there */
  var tags = { cv: null, key: "", at: {}, x: 0, y: 0 };
  function tag(name, colour, size) {
    var key = size + PAL.text + PAL.muted, k = colour + name, q = tags.key === key && tags.at[k], f, w, H = Math.ceil(size * 1.5), full;
    if (q) return q;
    if (!tags.cv) { tags.cv = document.createElement("canvas"); tags.cv.width = 1024; tags.cv.height = 512; }
    f = tags.cv.getContext("2d"); f.font = "normal " + size + "px Selawik, Roboto, sans-serif"; f.textAlign = "left"; f.textBaseline = "middle";
    w = Math.min(1024, Math.ceil(f.measureText(name).width) + 2);
    if (tags.x + w > 1024) { tags.x = 0; tags.y += H; }
    full = tags.y + H > 512;
    if (full || tags.key !== key) { f.clearRect(0, 0, 1024, 512); tags.key = key; tags.at = {}; tags.x = tags.y = 0; }
    f.fillStyle = colour; f.fillText(name, tags.x + 1, tags.y + H / 2);
    q = tags.at[k] = { x: tags.x, y: tags.y, w: w, h: H };
    tags.x += w + 1;
    return q;
  }
  /* half an aircraft from its nose to its tail: along it in half lengths, across it in half spans and in half widths of its body. The short one is for those of a few pixels */
  var SHAPE = [[1, 0, 0], [0.8, 0, 1], [0.2, 0, 1], [-0.25, 1, 0], [-0.42, 1, 0], [-0.2, 0, 1], [-0.75, 0, 1], [-0.95, 0.36, 0], [-1, 0.36, 0], [-0.9, 0, 0]],
    SMALL = [[1, 0, 0], [0.2, 0, 1], [-0.36, 1, 0], [-0.22, 0, 1], [-1, 0.4, 0], [-0.9, 0, 0]];
  function outline(g, q) {
    var p = q.w * q.L > 9 ? SHAPE : SMALL, n = p.length, j, m, f, r;
    for (j = 0; j < 2 * n - 2; j++) {
      m = p[j < n ? j : 2 * n - 2 - j]; f = m[0] * q.L * q.w; r = (m[1] * q.W + m[2] * q.L * 0.1) * q.w * (j < n ? 1 : -1);
      if (j) g.lineTo(q.x + q.sn * f + q.cs * r, q.y - q.cs * f + q.sn * r); else g.moveTo(q.x + q.sn * f, q.y - q.cs * f);
    }
    g.closePath();
  }
  function drawOthers(g, X, Y, s, light) {
    var O = S.others, l = O ? O.list.slice() : [], i, j, p, q, k, used = [], x, y, r, t, size = Math.round(view.h / 26), box, heaps = [[], [], []], seen = [];
    if (!O) return;
    if (S.who && O.own) l.unshift({ id: 0, name: "You", x: O.own.x, y: O.own.y, hdg: O.own.hdg, len: O.own.len, span: O.own.span, picked: true });
    for (i = 0; i < l.length; i++) {
      q = l[i]; x = X(q.x); y = Y(q.y);
      if (x < -20 || y < -20 || x > view.w + 20 || y > view.h + 20) continue;
      r = q.hdg * Math.PI / 180;
      p = { q: q, x: x, y: y, sn: Math.sin(r), cs: Math.cos(r), w: Math.max(s, 13 / q.len), L: q.len / 2, W: q.span / 2 };        // never too small to be tapped
      seen.push(p);
      if (!S.who || q.id !== S.who.id) heaps[q.picked ? 2 : q.why ? 0 : 1].push(p);          // the chosen one is drawn already
    }
    g.strokeStyle = light ? "#39435a" : "#05101a"; g.lineWidth = 1;
    k = [PAL.taxi, PAL.text, light ? "#c27a10" : "#f5b14c"];
    for (i = 0; i < 3; i++) if (heaps[i].length) {               // all of one colour in one go
      g.beginPath();
      for (j = 0; j < heaps[i].length; j++) outline(g, heaps[i][j]);
      g.fillStyle = k[i]; g.fill(); g.stroke();
    }
    for (i = 0; i < seen.length; i++) {
      p = seen[i]; q = p.q;
      x = Math.round(p.x + 5 + p.w * Math.max(Math.abs(p.sn) * p.L, Math.abs(p.cs) * p.W)); y = Math.round(p.y);
      if (x > view.w) continue;
      t = tag(q.name, q.picked ? (light ? "#8a5200" : "#f5b14c") : q.why ? PAL.muted : PAL.text, size);
      box = [x, y - size * 0.6, x + t.w, y + size * 0.6];
      for (j = 0, r = false; j < used.length && !r; j++) r = box[0] < used[j][2] && box[2] > used[j][0] && box[1] < used[j][3] && box[3] > used[j][1];
      if (r && !q.picked) continue;                               // names never on top of each other: closer in there is room
      used.push(box);
      g.drawImage(tags.cv, t.x, t.y, t.w, t.h, x - 1, y - Math.round(t.h / 2), t.w, t.h);
    }
    for (i = 0; i < O.units.length; i++) { q = O.units[i]; g.beginPath(); g.arc(X(q.x), Y(q.y), Math.max(2.5, 1.8 * s), 0, 6.3); g.fillStyle = COLOURS[q.kind]; g.fill(); }
  }

  // ------------------------------------------------------------ events
  function since(t) { var m = Math.round((Date.now() / 1000 - t) / 60); return m < 1 ? "just now" : m < 60 ? m + " min ago" : m < 2880 ? Math.round(m / 60) + " h ago" : Math.round(m / 1440) + " days ago"; }
  function talkKey(a) { return a ? a.n + ":" + a.talk.length + (a.end ? "e" : "") : ""; }
  function armPeek() {                                           // closes by itself: later for news than after a right click
    clearTimeout(peekTimer);
    var a = S && S.events.active;
    if (a && !a.end) return;                                     // it does not close by itself while something is going on (user, 2026-12-29)
    if (peek && peek.mode !== "ask" && !peekHover && !(steering() && peek.mode === "hand")) peekTimer = setTimeout(function () {         // the tug's arrows stay until a right click
      if (peek && peek.mode === "news") peekSeen = peek.key;
      peek = peek && peek.keep && steering() ? { mode: "hand", key: peek.key } : null; render();             // a question about a runway comes up again by itself
    }, peek.mode === "news" ? 15000 : 8000);
  }
  function closePeek(read) {
    if (peek && peek.mode === "news") peekSeen = peek.key;
    askOff = askKey();
    peek = null; peekHover = false; clearTimeout(peekTimer);
    if (read && S && S.events.unseen) act({ cmd: "event", do: "seen" });
    render();
  }
  function rightClick(e, fn) {                                   // mousedown, contextmenu and mouseup can all come for one click, or only one of them
    if (e.type !== "contextmenu" && e.button !== 2) return;
    e.preventDefault(); e.stopPropagation();
    var now = Date.now();
    if (now - lastRight < 350) return;
    lastRight = now;
    fn();
  }
  function iconRight() {
    if (open) { toggle(); return; }
    if (peek) { closePeek(true); return; }
    peek = { mode: "hand", key: "" }; armPeek(); render(); poll();
  }
  var TREND = { worse: "getting worse", better: "improving", same: "no change" };
  function pill(a, name) { return '<span class="em-pill s' + a.sev + '">' + esc(name) + (a.trend && !a.end ? ", " + TREND[a.trend] : "") + "</span>"; }
  function calmText(E) {
    if (E.paused) return "Paused: nothing new happens until you press the pause button in the panel again.";
    var q = E.quiet;
    return !q ? "" : "Quiet after \"" + q.title + "\": nothing new comes by chance " + (q.rest ? "until your next flight." : "for " + q.min + (q.min > 1 ? " more minutes." : " more minute."));
  }
  function why(v) {                                              // the answer to "what is unrealistic": null if it was something else
    if (v === null) return false;
    asking = null;
    if (v) act({ cmd: "event", do: "report", why: v });
    render();
    return true;
  }
  function doing(a) { return a.checking ? "Somebody is having a look" : a.waiting ? "Waiting for news" : a.answers.length && a.answers[0][2] ? "Take your time" : "Your decision" + (a.soon ? ", within " + a.soon + (a.soon > 1 ? " minutes" : " minute") : ""); }
  var WHY = [["moment", "Wrong moment"], ["flight", "Wrong aircraft or flight"], ["much", "Too much"], ["answer", "Bad answer"], ["never", "Could never happen"], ["other", "Something else"]], asking = null;
  function small(a) {                                            // always there: ask, cancel, report
    var i, h = "";
    if (asking === a.n && !a.reported) {
      for (i = 0; i < WHY.length; i++) h += '<span data-why="' + WHY[i][0] + '">' + WHY[i][1] + "</span>";
      return '<div class="em-sub">What is unrealistic about it?</div><div class="em-links">' + h + '<span data-why="">Back</span></div>';
    }
    return '<div class="em-links">' + (S.voice && S.voice.again ? '<span data-ev="again">Say again</span>' : "") + (a.can_ask ? '<span data-ev="news">Ask for news</span>' : "") + (a.can_skip === null || a.can_skip === undefined ? "" : '<span data-ev="skip"' + (a.can_skip ? "" : ' class="dim"') + '>Next response</span>') + (a.end ? "" : '<span class="em-stop" data-ev="stop">Cancel this event</span>') +
      (a.reported ? "<i>Reported, thank you</i>" : '<span class="em-odd" data-ev="report">Report as unrealistic</span>') + "</div>";
  }
  function answer(q) {                                           // one that opens a web page looks different: the question stays open
    return '<div class="em-btn em-answer' + (q[2] ? " primary" : "") + '" data-answer="' + q[0] + '">' + esc(q[1]) + (q[2] ? " (in the browser)" : "") + "</div>";
  }
  /* What was said: the new line comes in at the bottom, those before it move up and fade away. The box keeps its height, so that nothing below it moves (user, 2026-12-29).
     Moved here picture by picture: with CSS animations the text had to be written again at the end, and the simulator showed that for one picture twice as dark */
  var AGES = [1, 0.5, 0.22, 0.08], RISE = 550, lastLine = { key: "", at: 0, on: false };
  function hear(a) {                                             // has something new been said?
    var k = a.n + ":" + a.talk.length;
    if (k === lastLine.key) return;
    if (lastLine.key.split(":")[0] === String(a.n)) { lastLine.at = Date.now(); if (!lastLine.on) { lastLine.on = true; requestAnimationFrame(rise); } }
    lastLine.key = k; back.want = back.now = 0;                    // something new: back to the latest line
  }
  /* The mouse wheel over what was said goes back to the older lines, without a scroll bar (user, 2026-12-29). now, want: pixels above the latest line */
  var back = { now: 0, want: 0, on: false };
  function reach(t) { return t._full ? Math.max(0, t.firstChild.offsetHeight - t.offsetHeight) : 0; }
  function wheel(e) {
    var t = e.target, d = e.deltaY < 0 ? 1 : -1, most, want;
    while (t && t !== this && !(t.classList && t.classList.contains("em-talk"))) t = t.parentNode;
    if (!t || t === this || !e.deltaY || !(most = reach(t))) return;
    want = Math.max(0, Math.min(most, back.want + d * Math.round(2.6 * parseFloat(getComputedStyle(t).fontSize))));
    if (want === back.want && back.now === want) { if (this.id === "em-peek") { e.preventDefault(); e.stopPropagation(); } return; }     // at its end: in the panel the page moves on
    e.preventDefault(); e.stopPropagation();
    back.want = want; back.box = t;
    if (!back.on) { back.on = true; requestAnimationFrame(windBack); }
  }
  function windBack() {
    var d = back.want - back.now;
    back.now = Math.abs(d) < 1.5 ? back.want : back.now + d * 0.3;
    if (back.box && back.box.offsetHeight) stage(back.box, 1);
    back.on = back.now !== back.want;
    if (back.on) requestAnimationFrame(windBack);
  }
  function rise() {
    var u = Math.min(1, (Date.now() - lastLine.at) / RISE), i, t, l = ["em-peek", "em-event"];
    for (i = 0; i < 2; i++) if ((t = el(l[i]).querySelector(".em-talk")) && t.offsetHeight) stage(t, u);
    lastLine.on = u < 1;
    if (lastLine.on) requestAnimationFrame(rise);
  }
  function stage(t, u) {                                         // u: 0 the new line is still below, 1 everything is in its place
    var i = t.firstChild, l = i.children, k = 1 - Math.pow(1 - u, 3), n, age, was, css = u < 1 && t._full ? "translateY(" + (l[l.length - 1].offsetHeight * (1 - k)).toFixed(1) + "px)" : back.now > 0 ? "translateY(" + Math.min(back.now, reach(t)).toFixed(1) + "px)" : "";
    if (i.style.transform !== css) i.style.transform = css;
    for (n = 0; n < l.length; n++) {
      age = Math.min(3, l.length - 1 - n); was = age ? AGES[age - 1] : 0;
      css = u < 1 ? (was + (AGES[age] - was) * k).toFixed(3) : "";
      if (u >= 1 && back.now > 0) css = (AGES[age] + (1 - AGES[age]) * Math.min(1, back.now / 30)).toFixed(3);        // while somebody reads, the old lines are as clear as the new one
      if (l[n].style.opacity !== css) l[n].style.opacity = css;
    }
    edges(t);
  }
  function edges(t) {                                            // where lines go on above or below, the edge is soft, but never over the new line
    var h = t.offsetHeight, last = t.firstChild.lastChild, up = !t._full || back.now >= reach(t) - 1 ? 0 : back.now > 0 ? h * 0.22 : Math.min(h * 0.3, h - last.offsetHeight), down = back.now > 1 ? h * 0.18 : 0, css;
    up = up > 4 ? up : 0;
    css = up || down ? "linear-gradient(180deg, rgba(0, 0, 0, " + (up ? 0 : 1) + ") 0px, #000 " + up.toFixed(0) + "px, #000 " + (h - down).toFixed(0) + "px, rgba(0, 0, 0, " + (down ? 0 : 1) + ") " + h + "px)" : "";
    if (t._edge !== css) { t._edge = css; t.style.webkitMaskImage = t.style.maskImage = css; }
  }
  function lines(a, l, one) {                                    // l: everything that was said, oldest first. one: how a line is drawn
    for (var i = 0, h = ""; i < l.length; i++) h += '<div class="em-said age' + Math.min(3, l.length - 1 - i) + '">' + one(l[i]) + "</div>";
    hear(a);
    return '<div class="em-talk"><div class="em-lines">' + h + "</div></div>";
  }
  function fitTalk(box) {                                        // a long last line is always shown as a whole
    var t = box.querySelector(".em-talk"), i, last, h;
    if (!t || !t.offsetHeight) return;
    i = t.firstChild; last = i.lastChild;
    if (t._least === undefined) t._least = t.offsetHeight;
    h = last.offsetHeight > t._least ? last.offsetHeight : 0;
    if (t._tall !== h) { t._tall = h; t.style.height = h ? h + "px" : ""; }
    h = i.offsetHeight > t.offsetHeight + 1;
    if (t._full !== h) { t._full = h; t.classList.toggle("full", h); }
    if (!lastLine.on) stage(t, 1);
    if (lastLine.on) stage(t, Math.min(1, (Date.now() - lastLine.at) / RISE));
  }
  function words(s) { return '<span class="em-t">' + s + "</span>"; }       // only the letters take a click, the gaps beside them leave it to the cockpit
  function peekBody(a) {
    var h, i, l, u, way = 0, b = [];
    if (!S) return { c: "s1", h: '<div class="em-peek-title">' + words("Companion not running") + '</div><div class="em-peek-text">' + words("Start MSFS Emergency.exe.") + "</div>" };
    var tow = S.tug && S.tug.step && (a ? steering() : true) ? '<div class="em-tugpad' + (S.tug.brake ? " off" : "") + '"><div class="em-peek-title" id="em-pk-1"></div><div class="em-peek-text" id="em-pk-2"></div>' +
      (steering() ? el("em-tug-pad").innerHTML : "") + "</div>" : "";
    if (a) {
      l = a.talk.length ? a.talk[a.talk.length - 1] : null;
      b = [tow, '<div class="em-peek-head">' + pill(a, a.kind) + '<span class="grow">' + since(l ? l.time : a.time) + "</span></div>",
        '<div class="em-peek-title">' + words(esc(a.title)) + "</div>",
        '<div class="em-peek-text">' + lines(a, [{ by: a.from, text: a.text }].concat(a.talk), function (q) { return words("<b>" + esc(q.by) + ":</b> " + esc(q.text)); }) + "</div>",
        a.end ? '<div class="em-peek-text">' + words(esc(a.end) + ". " + esc(a.note)) + "</div>" : ""];
      for (h = "", i = 0; i < a.answers.length && !a.end; i++) h += answer(a.answers[i]);
      b.push(h, a.end ? "" : '<div class="em-sub' + (a.sev === 3 && a.soon ? " hot" : "") + '">' + doing(a) + "</div>", small(a));
      return { c: "s" + a.sev, h: b };
    }
    for (i = 0; i < S.units.length; i++) if (S.units[i].left > 5) way++;
    u = S.units.length;
    if (!full()) return { c: "s1", h: '<div class="em-peek-title">' + words("Nothing going on") + '</div><div class="em-peek-text">' + words(S.events.planned.length ? "Planned: " + esc(planText(S.events.planned)) : esc(calmText(S.events)) || RATE[S.events.rate]) +
      '</div><div class="em-row"><div class="em-btn primary grow" data-pk="event">Start an event</div></div>' };
    if (tow && !S.medical) return { c: "s1", h: tow + (S.tug.ending || S.tug.step === "down" ? "" : '<div class="em-row"><div class="em-btn rose grow" data-pk="away">Send the tug away</div></div>') };
    h = S.medical ? S.medical.stage + (S.medical.how === "ground" || !S.medical.count ? "" : ", " + S.medical.left + " of " + S.medical.count + " still on board") : S.salute ? { on: "Water salute", ready: "Salute ready: taxi slowly ahead", moving: "Salute trucks on their way" }[S.salute] :
      u ? (S.mission && (S.mission.says ? S.mission.label.charAt(0).toUpperCase() + S.mission.label.slice(1) + ": " + S.mission.says : PHASES[S.mission.phase]) || "Vehicles out") : S.standby ? "Meeting you after landing" : "Nothing going on";
    h = '<div class="em-peek-title">' + words(esc(h)) + '</div><div class="em-peek-text">' + words(u ? u + (u > 1 ? " vehicles" : " vehicle") + " out" + (way ? ", " + way + " on the way" : "") :
      S.standby ? esc(names(S.standby)) : helping() ? esc(helpText()) : S.water ? "On the water: boats and a helicopter can come" : S.airport ? (S.wild ? "Away from any airport. " : "At " + esc(S.airport.icao) + ". ") + esc(names(chosen())) : "No airport nearby") + "</div>";
    if (S.medical && S.medical.door) b.push('<div class="em-btn primary grow" data-pk="door">Open the ' + esc(S.medical.name) + "</div>");
    if (u) b.push('<div class="em-btn grow" data-pk="follow">Follow me</div>', '<div class="em-btn rose grow" data-pk="dismiss">Dismiss</div>');
    else if (S.water) b.push(helping() ? '<div class="em-btn rose grow" data-pk="home">Send them all home</div>' : '<div class="em-btn primary grow" data-pk="rescue">Call them</div>');
    else if (S.airport) b.push(wanted() ? '<div class="em-btn primary grow" data-pk="now">Dispatch now</div>' : '<div class="em-btn primary grow" data-pk="choose">Dispatch vehicles</div>');
    if (!u) b.push('<div class="em-btn grow" data-pk="event">Start an event</div>');
    return { c: "s1", h: tow + h + '<div class="em-row">' + b.join("") + "</div>" + (S.tug && !S.who && !S.tug.step && !S.tug.no && !S.medical ? '<div class="em-row"><div class="em-btn primary grow" data-pk="call">Request tug</div></div>' : "") };
  }
  /* MSFS 2024 blurs what lies behind a panel, but only where the panel is more than 9 % opaque (measured on 2026-12-29). Behind shadows and gradients that makes patches with hard edges.
     So it is switched off while there is no box: for the transparent window and the symbol alone. The simulator's own function, for this panel only */
  var blurred = null;
  function blur() {
    var p = popLook(), on = !!open || (peek ? p.window === "classic" : p.icon === "round");
    if (on === blurred || WEB || typeof SetBlurredBackground !== "function") return;
    blurred = on;
    SetBlurredBackground(on);
  }
  function parts(p, l) {                                         // each part is only written again when it has changed: everything else stays untouched on the screen
    while (p.children.length > l.length) p.removeChild(p.lastChild);
    for (var i = 0; i < l.length; i++) {
      if (!p.children[i]) { p.appendChild(document.createElement("div")).className = "em-part"; }
      html(p.children[i], l[i]);
    }
  }
  function renderPeek(a, news) {
    var p = el("em-peek"), key = talkKey(a), v;
    if (open) peek = null;
    else if (news && key !== peekSeen && (!peek || peek.key !== key)) { peek = { mode: "news", key: key, keep: !!peek && (peek.keep || peek.mode === "hand") }; armPeek(); }
    else if (peek && peek.mode === "hand" && peek.key !== key) { peek.key = key; armPeek(); }       // an answer was given, or the story went on
    var l = askers(), k = askKey();
    if (!k) askOff = "";
    if (peek && peek.mode === "ask" && !k) { peek = peek.keep ? { mode: "hand", key: key, keep: true } : null; armPeek(); }
    if (!open && !peek && k && k !== askOff) peek = { mode: "ask", key: key };
    if (renderPeek.tow !== steering()) { renderPeek.tow = steering(); armPeek(); }
    show(p, !!peek);
    if (!peek) return;
    v = peek.mode === "ask" ? { c: "s2", h: askBody(l) } : peekBody(a);
    if (typeof v.h === "string") v.h = [v.h];
    if (l.length && peek.mode !== "ask") v.h.unshift(askBody(l));
    if (p.className !== v.c) p.className = v.c;
    parts(p, v.h); fitTalk(p);
    if (el("em-pk-1")) { v = tugWords(); text("em-pk-1", v[0]); text("em-pk-2", v[1]); }
    placePeek();
  }
  function placePeek() {                                         // beside the icon, also while that is dragged
    var p = el("em-peek"), b = el("em-bubble"), w = p.offsetWidth, x = b.offsetLeft + b.offsetWidth + 12;
    if (x + w > window.innerWidth - 6 || locked && !locked.right && b.offsetLeft - w - 12 >= 6) x = b.offsetLeft - w - 12;
    p.style.left = Math.max(6, x) + "px";
    var side = x < b.offsetLeft ? "left" : "right";              // the coloured line is always beside the icon
    if (p.getAttribute("data-side") !== side) p.setAttribute("data-side", side);
    p.style.top = Math.max(6, Math.min(window.innerHeight - p.offsetHeight - 6, b.offsetTop)) + "px";
  }
  function names(units) {
    var out = [], i, k;
    for (i = 0; i < KINDS.length; i++) { k = units[KINDS[i][0]]; if (k) out.push((k > 1 ? k + " x " : "") + KINDS[i][1].toLowerCase()); }
    return out.join(", ");
  }
  /* services asked for in the air: where will they wait? */
  function loadArrival() {
    var key = arrAt || S.events.dest || "";
    if (ARR && ARR.key === key && (ARR.runways.length || Date.now() - arrTime < 20000)) return;
    if (loadArrival.busy) return;
    loadArrival.busy = true; arrTime = Date.now();
    request("GET", "/api/arrival" + (arrAt ? "?icao=" + arrAt : ""), null, function (r) {
      loadArrival.busy = false;
      if (r) { r.key = key; if (!ARR || ARR.key !== key) { arrGroup = ""; arrPage = 0; } ARR = r; render(); replace(); }
    });
  }
  function waitAt(k, v) {
    var w = S.wait_at && S.wait_at.icao === ARR.icao ? S.wait_at : {}, q = { cmd: "wait", icao: ARR.icao, runway: w.runway || "", stand: w.stand || "" };
    if (typeof w.stop === "boolean") q.stop = w.stop;
    q[k] = v; S.wait_at = q; act(q); render();
  }
  function chip(attr, value, label, on) { return '<div class="em-chip' + (on ? " on" : "") + '" ' + attr + '="' + esc(value) + '">' + esc(label) + "</div>"; }
  function renderWait(a) {
    var on = !!S.standby && full(), h, i, w, g, list, per = 12, seen = {}, apts = [], n;
    show(el("em-wait"), on);
    if (!on) return;
    loadArrival();
    if (!ARR) { html(el("em-wait"), ""); return; }
    w = S.wait_at && S.wait_at.icao === ARR.icao ? S.wait_at : {};
    h = '<div class="em-sub">Where should they wait?</div>';
    if (ARR.dest) apts.push(ARR.dest);
    for (i = 0; a && i < a.alternates.length; i++) apts.push(a.alternates[i].icao);
    if (ARR.icao) apts.push(ARR.icao);
    for (n = "", i = 0; i < apts.length; i++) if (!seen[apts[i]]) { seen[apts[i]] = 1; n += chip("data-arr", apts[i], apts[i], apts[i] === ARR.icao); }
    if (n) h += '<div class="em-chips">' + n + "</div>";
    if (!ARR.runways.length) h += '<div class="em-hint">' + (ARR.icao ? "The runways of " + esc(ARR.icao) + " are not known yet. " : "") + "They look for the runway that you line up with.</div>";
    else {
      h += '<div class="em-hint">Runway</div><div class="em-chips">' + chip("data-wrwy", "", "Not known yet", !w.runway);
      for (i = 0; i < ARR.runways.length; i++) h += chip("data-wrwy", ARR.runways[i], ARR.runways[i], ARR.runways[i] === w.runway);
      h += '</div><div class="em-hint">Gate</div><div class="em-chips">' + chip("data-wgate", "", "Not known yet", !w.stand && !arrGroup);
      g = groups(ARR.stands);
      if (!arrGroup && w.stand) arrGroup = w.stand.split(" ").slice(0, -1).join(" ") || "Stand";
      for (i = 0; i < g.order.length; i++) h += chip("data-wgroup", g.order[i], g.order[i], g.order[i] === arrGroup);
      h += "</div>";
      list = g.by[arrGroup] || [];
      if (list.length) {
        n = Math.ceil(list.length / per); arrPage = (arrPage + n) % n;
        h += '<div class="em-chips">';
        for (i = arrPage * per; i < Math.min(list.length, (arrPage + 1) * per); i++) h += chip("data-wgate", list[i], list[i].split(" ").pop(), list[i] === w.stand);
        if (n > 1) h += '<div class="em-pager"><div class="em-chip" data-wpage="-1">Back</div><span>' + (arrPage + 1) + " of " + n + '</span><div class="em-chip" data-wpage="1">Next</div></div>';
        h += "</div>";
      }
      h += '<div class="em-hint">' + (w.runway && w.stand ? (a && a.sev === 3 ? "An emergency: everybody waits at the runway and follows you to the gate." : "The fire truck and airport ops wait at the runway, ambulance and police at the gate.") : w.stand ? "Everybody waits beside the gate." : w.runway ? "Everybody waits at the runway." : "Without an answer they wait at the runway that you line up with.") + "</div>";
      if (w.runway || !w.stand) h += tick("data-wstop", typeof w.stop === "boolean" ? w.stop : S.config.runway_entry);
    }
    html(el("em-wait"), h);
  }
  var WHEN = [["now", "Now"], ["10", "10 min"], ["30", "30 min"], ["60", "1 hour"], ["180", "3 hours"], ["own", "Custom"]];
  var PARTS = [["g", "At the gate"], ["o", "Taxiing out"], ["h", "On the runway"], ["c", "Climb"], ["r", "Cruise"], ["d", "Descent"], ["i", "Taxiing in"], ["p", "Parked"]];
  var SEVS = [[1, "Minor"], [2, "Urgent"], [3, "Emergency"]];
  function offAll() { return (S.events.off_sev || []).length > 2; }              // nothing by chance: what is planned here may be anything then
  function planText(p) { return p.length > 1 ? p.length + " events" : p.length ? p[0].what + ", " + p[0].label.toLowerCase() : ""; }
  /* the stories that can come: of this kind (or any), as serious as the pilot wants them. A story picked by its name always can. */
  function stories(cat, id) {
    var out = [], k, n, i, l, off = S && !offAll() && S.events.off_sev || [];
    for (k = 0; STORIES && k < STORIES.length; k++) {              // [group, name, [[subgroup, name, [story, ...]], ...]]; the newest ones are in there twice
      if (cat ? cat.split("/")[0] + "/" !== STORIES[k][0] : STORIES[k][0] === "new/") continue;
      for (n = 0; n < STORIES[k][2].length; n++) {
        if (cat && cat !== STORIES[k][0] && cat !== STORIES[k][2][n][0]) continue;
        for (l = STORIES[k][2][n][2], i = 0; i < l.length; i++) if (id ? l[i][0] === id : off.indexOf(l[i][3]) < 0) out.push(l[i]);
      }
    }
    return out.sort(function (a, b) { a = a[1].toLowerCase(); b = b[1].toLowerCase(); return a < b ? -1 : a > b ? 1 : 0; });
  }
  /* The words are looked up by the program: it also knows what an event is about (companion/groups.py). */
  function look(q) {
    evFind = q; evId = ""; evPage = 0; clearTimeout(finding);
    if (q === null || !/\S/.test(q)) { finding = 0; FOUND = []; render(); replace(); return; }
    finding = setTimeout(function () {
      request("GET", "/api/find?q=" + encodeURIComponent(q), null, function (r) { if (evFind !== q) return; finding = 0; FOUND = r || []; render(); replace(); });
    }, 180);
    render();
  }
  function partsOf(l) { for (var o = "", i = 0; i < PARTS.length; i++) for (var j = 0; j < l.length; j++) if (l[j][2].indexOf(PARTS[i][0]) >= 0) { o += PARTS[i][0]; break; } return o; }
  var LADDER = [1, 2, 3, 4, 5, 6, 8, 10, 12, 15, 20, 25, 33, 40, 50, 66, 80, 100];
  function every(p) { var h = 100 / p; return h <= 1.05 ? "about one every hour" : "about one every " + (h < 10 ? (Math.round(h * 10) / 10) : Math.round(h)) + " hours"; }
  var RATE = { off: "Only the events you plan.", rare: "About one every 20 hours of running time.", normal: "About one every 8 hours of running time.",
               often: "About one every 3 hours of running time.", busy: "About one every hour of running time." };
  /* after an update that changed what is made: on every tab, until made again or put off for this version */
  function renderRemake() {
    var V = S && S.vehicles, i, old = false, lacks = false;
    for (i = 0; V && i < V.sims.length; i++) { if (V.sims[i].remake) old = true; if (V.sims[i].lacks) lacks = true; }
    var on = (old || lacks) && !V.busy && prefs.remade !== S.version;
    show(el("em-remake"), on);
    if (on) html(el("em-remake"), '<div class="em-steps">Make the extras again<span>' + (old ? "The vehicles are part of the download now. To have the stairs and the airport fire truck back, close" : "There are new walking, stair and slide movements for GSX\'s passengers. Everything still works without them. To get them, close") + ' the simulator and press "Make them again" at the top of the settings.' +
      '</span><div class="em-row"><div class="em-btn primary grow" data-cars="show">Open the settings</div><div class="em-btn" data-cars="later">Not now</div></div></div>');
  }
  /* the vehicles are switched off: say so once */
  function renderNoCars(a) {
    var on = !full() && !!S.vehicles && !a && !prefs.nocars;
    show(el("em-nocars"), on);
    if (!on) return;
    html(el("em-nocars"), '<div class="em-steps">Vehicles are switched off<span>Fire trucks, ambulances and police are there, but switched off in the settings.' +
      '</span><div class="em-row"><div class="em-btn primary grow" data-cars="show">Open the settings</div><div class="em-btn" data-cars="no">Not now</div></div></div>');
  }
  /* a circle on the map: to stay out of, or where GPS does not work */
  function zoneCard(z) {
    var far = z.dist + " NM, " + ("00" + z.brg).slice(-3) + " deg", v = z.kind === "volcano";
    return '<div class="em-zone' + (v && z.inside ? " hot" : "") + '"><div class="grow">' + (v ? z.inside ? "You are inside the circle around " + esc(z.icao) : "Stay " + z.nm + " NM away from " + esc(z.icao) : z.inside ? "GPS trouble over " + esc(z.name) : "Out of the GPS trouble") +
      "<span>" + (v ? esc(z.name) + (z.inside ? ". Its edge is " + Math.max(1, z.nm - z.dist) + " NM from here" : ". The circle begins " + Math.max(0, z.dist - z.nm) + " NM from here") : "About " + z.nm + " NM around its middle") + "</span></div><b>" + far + "</b></div>";
  }
  function renderEvents() {
    var E = S.events, a = E.active, h = "", i, k, on, l, p;
    renderWait(a);
    renderNoCars(a);
    show(el("em-event"), !!a || !!S.standby); show(el("em-event-off"), !a);
    if (!a && S.standby) html(el("em-event"), '<div class="em-hint">Meeting you after landing: ' + esc(names(S.standby)) + '</div><div class="em-row"><div class="em-btn grow" data-ev="unhelp">Cancel the services on arrival</div></div>');
    if (a) {
      h = '<div class="em-peek-head">' + pill(a, ["", "Minor", "Urgent", "Emergency"][a.sev]) + esc(a.kind) + ", " + esc(a.from) + ", " + since(a.time) + "</div>" +
        '<div class="em-ev-title">' + esc(a.title) + '</div><div class="em-ev-text">' + esc(a.text) + "</div>";
      if (a.held) h += '<div class="em-hint">On hold until this is over: ' + esc(a.held) + "</div>";
      if (a.zone) h += zoneCard(a.zone);
      k = Math.max(0, a.talk.length - 2);
      if (k) h += '<div class="em-more" data-older="1">' + (allTalk ? "Show the latest only" : k + (k > 1 ? " earlier messages" : " earlier message")) + "</div>";
      l = function (q) { return '<div class="em-ev-up' + (q.me ? " me" : q.worse > 0 ? " worse" : q.worse < 0 ? " better" : "") + '"><span>' + esc(q.by) + "</span>" + esc(q.text) + "</div>"; };
      if (allTalk) for (i = 0; i < a.talk.length; i++) h += l(a.talk[i]);
      else if (a.talk.length) h += lines(a, a.talk, l);
      if (a.end) h += '<div class="em-sub">' + esc(a.end) + ". " + esc(a.note) + "</div>";
      else h += '<div class="em-sub' + (a.sev === 3 && a.soon ? " hot" : "") + '">' + doing(a) + ". " + esc(a.advice) + "</div>";
      for (i = 0; i < a.answers.length; i++) h += answer(a.answers[i]);
      if (a.alternates.length) {
        h += '<div class="em-sub">Airports to consider</div>';
        for (i = 0; i < a.alternates.length; i++) {
          k = a.alternates[i];
          h += '<div class="em-alt"><div class="grow">' + esc(k.icao) + " <span>" + esc(k.name) + "</span></div><span>" + ("00" + k.brg).slice(-3) + " deg, " + k.nm + " NM" + (k.rwy ? ", " + k.rwy + " m" : "") + "</span></div>";
        }
      }
      var plane = S.aircraft || {}, n = full() ? names(a.units) : "";
      if (n) h += '<div class="em-row"><div class="em-btn primary grow' + (a.asked && !S.standby ? " off" : "") + '" data-ev="' + (S.standby ? "unhelp" : "help") + '">' +
        (a.asked ? (S.standby ? "Cancel the services on arrival" : "Services called") : (plane.ground ? (a.spot ? "Send them there: " : "Call now: ") : "Meet me on arrival: ") + esc(n)) + "</div></div>";
      k = (full() && a.off.who && plane.stopped ? '<div class="em-btn grow" data-ev="fetch">' + (a.off.how === "ground" ? "Look after them" : (a.off.who === "police" ? "Arrange escort" : "Arrange transfer")) + "</div>" : "") + (a.end ? '<div class="em-btn grow" data-ev="close">Close this event</div>' : "");
      h += (k ? '<div class="em-row">' + k + "</div>" : "") + small(a);
      html(el("em-event"), h); fitTalk(el("em-event"));
      return;
    }
    if (!STORIES) { STORIES = []; request("GET", "/api/groups", null, function (r) { STORIES = r || null; render(); }); }
    text("em-ev-state", "Nothing going on. " + E.count + (E.count === 1 ? " event" : " events") + " in " + E.hours.toFixed(1) + " hours of running time. " + E.total + " stories in the library." + (E.quiet ? " " + calmText(E) : ""));
    html(el("em-ev-later"), E.later ? (E.later > 1 ? E.later + " things" : "Something") + ' from earlier events may come back.<div class="em-links"><span data-ev="no_more">No follow-ups, please</span></div>' : "");
    show(el("em-ev-later"), !!E.later);
    seg("em-rate", "data-rate", E.rate);
    show(el("em-rate-custom"), E.rate === "custom"); show(el("em-pct-row"), E.rate !== "off"); text("em-pct", E.pct + "%");
    var off = E.off_sev || [], P = E.planned;
    text("em-rate-hint", offAll() ? "Minor, urgent and emergency are all switched off, so only the events you plan come." : E.rate === "off" ? RATE.off : "A " + E.pct + "% chance per hour of running time: " + every(E.pct) + "." + (E.possible ? E.possible.left ? " With what is switched off, " + E.possible.left + " of " + E.total + " stories are left." : " But with what is switched off no story is left, so nothing comes by chance." : "") +
      (off.indexOf(1) >= 0 && off.indexOf(3) < 0 && E.max3 !== null && E.possible && E.possible.left ? " Emergencies by chance: " + (E.max3 ? "at most " + E.max3 : "none") + " in one flight, see the settings page." : ""));
    for (h = "", i = 0; i < SEVS.length; i++) h += '<div class="em-chip' + (off.indexOf(SEVS[i][0]) < 0 ? " on" : "") + '" data-evsev="' + SEVS[i][0] + '">' + SEVS[i][1] + "</div>";
    html(el("em-ev-sev"), h);
    var top = evCat ? evCat.split("/")[0] + "/" : "", G = null, SUB = null;       // step by step: the groups, then the subgroups of one, then its stories. The way there stays on top and leads back
    for (i = 0; i < STORIES.length; i++) if (STORIES[i][0] === top) G = STORIES[i];
    for (i = 0; G && i < G[2].length; i++) if (G[2][i][0] === evCat) SUB = G[2][i];
    if (!SUB && evAll) SUB = [top, "All"];                       // every story of the group, or of all of them, in one list (user, 2026-12-26)
    if (G) html(el("em-ev-path"), '<span data-evcat="">All events</span><i></i>' + (SUB && (evCat !== top || evAll) ? '<span data-evcat="' + top + '">' + esc(G[1]) + "</span><i></i><b>" + esc(SUB[1]) + "</b>" : "<b>" + esc(G[1]) + "</b>"));
    else html(el("em-ev-path"), SUB ? '<span data-evcat="">All events</span><i></i><b>All</b>' : "<b>All events</b>");
    var F = evFind !== null;                                     // searching: the words, the keys to click in the simulator, and what fits
    show(el("em-ev-find"), F); el("em-ev-glass").classList.toggle("on", F);
    show(el("em-ev-path"), !F); show(el("em-ev-cats"), !SUB && !F);
    if (!SUB && !F) {
      l = G ? G[2] : STORIES;
      h = '<div class="em-chip on" data-evcat="' + top + '">' + (G ? "Surprise me" : "Anything") + "</div>";
      h += '<div class="em-chip" data-evcat="' + top + '" data-evall="1">All<b>' + stories(top).length + "</b></div>";
      for (i = 0; i < l.length; i++) { k = stories(l[i][0]).length; h += '<div class="em-chip' + (k ? "" : " dim") + '" data-evcat="' + l[i][0] + '">' + esc(l[i][1]) + "<b>" + k + "</b></div>"; }
      html(el("em-ev-cats"), h);
    }
    l = F ? FOUND : SUB ? stories(evCat) : [];
    if (SUB && evAll) l.sort(function (x, y) { x = x[1].toLowerCase(); y = y[1].toLowerCase(); return x < y ? -1 : x > y ? 1 : 0; });
    show(el("em-ev-none"), F && !!evFind && !l.length && !finding); text("em-ev-none", "Nothing fits \"" + evFind + "\". Try another word.");
    for (k = false, i = 0; i < l.length; i++) if (l[i][0] === evId) k = true;
    if (!k) evId = "";                                           // it is not in the list any more
    evPage = Math.max(0, Math.min(evPage, Math.ceil(l.length / 9) - 1));
    show(el("em-ev-list"), !!l.length);
    if (l.length) {
      h = F ? "" : '<div class="em-chip' + (evId ? "" : " on") + '" data-evid="">Surprise me</div>';
      for (i = evPage * 9; i < Math.min(l.length, evPage * 9 + 9); i++) h += '<div class="em-chip' + (l[i][0] === evId ? " on" : "") + '" data-evid="' + esc(l[i][0]) + '">' + esc(l[i][1]) + (F ? "<b>" + esc(l[i][4]) + "</b>" : "") + "</div>";
      k = Math.ceil(l.length / 9);
      if (k > 1) h += '<div class="em-pager">' + (k > 20 ? '<div class="em-chip" data-evmore="-10">-10</div>' : "") + '<div class="em-chip" data-evmore="-1">Back</div><span>' + (evPage + 1) + " of " + k + '</span><div class="em-chip" data-evmore="1">Next</div>' + (k > 20 ? '<div class="em-chip" data-evmore="10">+10</div>' : "") + "</div>";
      html(el("em-ev-list"), h);
    }
    for (h = "", i = 0; i < WHEN.length; i++) h += '<div class="em-chip' + (WHEN[i][0] === evWhen ? " on" : "") + '" data-evwhen="' + WHEN[i][0] + '">' + WHEN[i][1] + "</div>";
    html(el("em-ev-when"), h);
    show(el("em-ev-own"), evWhen === "own"); text("em-ev-min", String(evMin));
    var can = partsOf(stories(evCat, evId));
    for (h = "", k = "", i = 0; i < PARTS.length; i++) {
      p = PARTS[i][0];
      if (evParts.indexOf(p) >= 0 && can.indexOf(p) >= 0) k += p;
      h += '<div class="em-chip' + (k.indexOf(p) >= 0 ? " on" : "") + (can.indexOf(p) >= 0 ? "" : " dim") + '" data-evpart="' + p + '">' + PARTS[i][1] + "</div>";
    }
    evParts = k;
    html(el("em-ev-parts"), h);
    show(el("em-ev-many-row"), !!evParts && !evId); text("em-ev-many", String(evMany));      // one that was picked by its name comes once
    k = evParts.length * (evId ? 1 : evMany);
    text("em-ev-go", evWhen === "now" ? "Start it now" : evWhen === "own" ? "Plan it in " + evMin + (evMin > 1 ? " minutes" : " minute") : evWhen ? "Plan it" : k > 1 ? "Plan " + k + " events" : k ? "Plan it" : "Choose when");
    el("em-ev-go").classList.toggle("off", !evWhen && !evParts);
    for (h = "", i = 0; i < P.length; i++) {                      // the same several times in one part: one line, and the cross takes one of them away
      for (k = 1; i + 1 < P.length && P[i + 1].what === P[i].what && P[i + 1].label === P[i].label; i++) k++;
      h += '<div class="em-alt"><div class="grow">' + esc(P[i].what) + (k > 1 ? ", " + k + " times" : "") + "</div><span>" + esc(P[i].label.charAt(0).toUpperCase() + P[i].label.slice(1)) + '</span><b class="em-x" data-unplan="' + P[i].n + '" title="Cancel ' + (k > 1 ? "one of them" : "this one") + '">' + CROSS + "</b></div>";
    }
    html(el("em-ev-plans"), h + (P.length > 1 ? '<div class="em-links"><span data-unplan="0">Cancel all of them</span></div>' : ""));
    for (h = "", i = 0; i < Math.min(4, E.log.length); i++)
      h += '<div class="em-alt"><div class="grow">' + esc(E.log[i].title) + "</div><span>" + since(E.log[i].time) + "</span></div>";
    html(el("em-ev-log"), h + '<div class="em-more" data-hist="1">All of them, with the conversations' + (WEB ? "" : " (in the browser)") + '</div>');
  }

  /* parts that fold away: the title line then shows the current choice */
  function folded(k) { return fold[k] === undefined ? true : fold[k]; }        // all of them, until one is opened
  function burning() {                                           // how many fires burn
    var n = 0, k, f = S.fires || {};
    for (k in f) if (f.hasOwnProperty(k) && !f[k].out) n++;
    return n;
  }
  function count(o) { var n = Object.keys(o || {}).length; return n ? n + " moved" : ""; }
  function renderFolds() {
    var t = S.stairs, E = S.events, n = 0, k, i, f, s = document.querySelectorAll(".em-sec");
    for (k in S.hoses) if (S.hoses.hasOwnProperty(k)) n++;
    var ev = S.evac;
    var v = { air: [S.who ? "" : jetsText(), S.rescue && helping() ? helpText() : ""].filter(Boolean).join(", ") || "none called", jets: S.who ? "only for your aircraft" : jetsText() || "none called", heli: S.rescue ? helping() ? helpText() : "none called" : "", med: S.jobs && S.jobs.length ? S.jobs.length + (S.jobs.length > 1 ? " crews at work" : " crew at work") : "", fire: burning() ? burning() + " burning" : "", evac: !ev ? "" : ev.stage === "waiting" ? "waiting" : ev.stage === "packing" ? "packing up" : ev.out + " of " + ev.count + " out",
              units: names(chosen()) || "none", look: S.survey ? S.survey.of ? S.survey.seen + " of " + S.survey.of + " places" : "in the cockpit" : "", hoses: n ? n + " on" : "off", salute: S.salute ? { on: "water on", ready: "ready", moving: "trucks on the way" }[S.salute] : "",
              stairs: t.h.toFixed(1) + " / " + t.d.toFixed(1) + " / " + t.f.toFixed(1), rate: E.rate === "custom" ? E.pct + "% per hour" : E.rate.charAt(0).toUpperCase() + E.rate.slice(1),
              spots: count(S.spots), slides: count(S.slides), plan: planText(E.planned), around: S.others && S.others.list.length ? S.others.list.length + (S.others.list.length > 74 ? " or more" : "") : "nobody within 10 miles", past: E.log.length ? "" : "none yet" };
    for (i = 0; i < s.length; i++) {
      k = s[i].getAttribute("data-sec"); f = folded(k);
      s[i].classList.toggle("open", !f);
      show(document.querySelector('[data-body="' + k + '"]'), !f);
      text("em-v-" + k, f || k === "past" ? v[k] : "");
    }
  }
  function scrollBar() {
    var p = el("em-scroll"), b = el("em-sbar"), over = p.scrollHeight - p.clientHeight;
    show(b, over > 2);
    if (over <= 2) return;
    var h = p.clientHeight, t = Math.max(24, h * h / p.scrollHeight);
    b.style.top = p.offsetTop + "px"; b.style.height = h + "px";
    b.firstChild.style.height = t + "px"; b.firstChild.style.top = (h - t) * p.scrollTop / over + "px";
  }

  function seg(id, attr, value) {
    var c = el(id).children;
    for (var i = 0; i < c.length; i++) c[i].classList.toggle("on", c[i].getAttribute(attr) === value);
  }

  function nearestRunway() {      // the one we are lined up with, if any
    var a = S.aircraft, best = null, i, r, off, h, dx, dy, x;
    if (S.hint.runway && MAP) return S.hint.runway;
    if (!a || !MAP || a.ground) return null;
    for (i = 0; i < MAP.runways.length; i++) {
      r = MAP.runways[i];
      off = Math.abs(((r.hdg - a.hdg + 540) % 360) - 180);
      if (off > 40) continue;
      h = r.hdg * Math.PI / 180; dx = a.x - r.x; dy = a.y - r.y;
      x = Math.abs(dx * Math.cos(h) - dy * Math.sin(h)) + off * 30;
      if (!best || x < best[0]) best = [x, r.name];
    }
    return best && best[1];
  }

  function groups(names) {        // stands by letter or area, so a big airport stays tappable
    var g = {}, order = [], i, m, k;
    if (!names) for (names = [], i = 0; i < MAP.stands.length; i++) names.push(MAP.stands[i].name);
    for (i = 0; i < names.length; i++) {
      m = names[i].split(" ");
      k = m.length > 1 ? m.slice(0, -1).join(" ") : "Stand";
      if (!g[k]) { g[k] = []; order.push(k); }
      g[k].push(names[i]);
    }
    return { by: g, order: order };
  }

  var CROSS = '<svg viewBox="0 0 24 24"><path d="M6 6l12 12M18 6L6 18"/></svg>';
  var SEND = '<svg viewBox="0 0 24 24"><path d="M4 12h15M13 6l6 6-6 6"/></svg>', BACK = '<svg viewBox="0 0 24 24"><path d="M9 4L4 9l5 5M4 9h10a5.500 5.500 0 0 1 0 11H8"/></svg>';
  // boats and helicopters: on the water, or on land away from an airport
  var resc = { boats: null, search: 1, medical: 1 };         // how many to call; until something was chosen: as many as this aircraft needs
  function helping() {                          // somebody is here or on the way, not only going home
    var R = S && S.rescue;
    return !!R && R.boats.concat(R.search, R.medical).some(function (x) { return !x.leaving; });
  }
  function helpText() {
    var R = S.rescue, out = [];
    if (R.boats.length) out.push(R.boats.length + (R.boats.length > 1 ? " rescue boats" : " rescue boat") + (R.saved ? ", " + R.saved + " people rescued" : ""));
    if (R.search.length) out.push(R.search.length > 1 ? R.search.length + " helicopters with searchlights" : "helicopter with a searchlight");
    if (R.medical.length) out.push(R.medical.length > 1 ? R.medical.length + " medical helicopters" : "medical helicopter");
    return out.join(", ");
  }
  function renderRescue() {
    var R = S.rescue, h = "", rows = [], i, k, n, list = [];
    show(el("em-rescue"), !!R && !!S.aircraft && (S.aircraft.ground || helping()));
    show(el("em-rescue-row"), !!R && !!S.aircraft && (S.aircraft.ground || helping()) && (!!S.water || !!S.wild || !folded("air") && !folded("heli")));         // on the water and in open country always at hand
    show(el("em-units-sec"), !S.water);
    el("em-units-body").classList.toggle("em-gone", !!S.water);
    show(el("em-mode"), !S.water && !S.wild); show(el("em-mode-hint"), !S.water && !S.wild);
    if (!R) return;
    if (S.water) rows.push(["boats", "Rescue boats", 3]);
    rows.push(["search", "Search helicopters", 2]);
    if (!S.water) rows.push(["medical", "Medical helicopters", 2]);
    if (resc.boats === null) { resc.boats = R.usual; resc.search = resc.medical = R.pair; }
    for (i = 0; i < rows.length; i++) {
      k = rows[i][0]; n = resc[k];
      h += '<div class="em-unit' + (n ? " on" : "") + '"><span class="grow">' + rows[i][1] + '</span><div class="em-step" data-resc="' + k + ':-1:' + rows[i][2] + '">-</div><span class="em-num">' + n +
        '</span><div class="em-step" data-resc="' + k + ':1:' + rows[i][2] + '">+</div></div>';
    }
    html(el("em-rescue-units"), h);
    text("em-rescue-hint", S.water ? "Boats wait nearby and take people off the slides, the wings and out of the water. The helicopters circle with their searchlights on you. Medical helicopters only come on land." + (R.left ? " " + R.left + " people are still waiting." : "") :
      !S.wild ? "The fire chief or a paramedic at the aircraft calls them in when you ask. At night on a taxiway or runway, the one with the searchlight comes by itself. Search helicopters circle with their light on " + (S.who ? "it" : "you") + ", medical ones winch injured people up." : "You are away from any airport. Search helicopters circle with their light on you, medical ones winch injured people up. Vehicles come across the fields.");
    text("em-rescue-go", R.asked ? "They are being called in" : S.water || S.wild ? helping() ? "Call more" : "Call them" : helping() ? "Ask for more" : "Have them called in");
    el("em-rescue-go").classList.toggle("off", !!R.asked || !(S.water && resc.boats || resc.search || !S.water && resc.medical));
    show(el("em-rescue-home"), helping());
    for (i = 0; i < R.boats.length; i++) list.push(["#ff8a3c", "Rescue boat" + (R.boats.length > 1 ? " " + (i + 1) : ""), R.boats[i], "boat:" + i]);
    for (i = 0; i < R.search.length; i++) list.push(["#f5c542", "Search helicopter" + (R.search.length > 1 ? " " + (i + 1) : ""), R.search[i], "search:" + i]);
    for (i = 0; i < R.medical.length; i++) list.push(["#f4f4f4", "Medical helicopter" + (R.medical.length > 1 ? " " + (i + 1) : ""), R.medical[i], "medical:" + i]);
    for (h = "", i = 0; i < list.length; i++) h += '<div class="em-veh"><i style="background-color:' + list[i][0] + '"></i><div class="grow">' + list[i][1] + "</div><span>" + esc(list[i][2].label) + "</span>" +
      (list[i][2].leaving ? '<b class="em-x none"></b>' : '<b class="em-x" data-rhome="' + list[i][3] + '" title="Send this one home">' + CROSS + "</b>") + "</div>";
    html(el("em-rescue-list"), h);
  }
  /* fighter jets: an intercept behind the wings, or a friendly escort around the aircraft, each with smoke in its own colour */
  var FORMS = [["vic", "Vic / delta"], ["left", "Parade left"], ["right", "Parade right"], ["trail", "Trail"], ["spread", "Combat spread"], ["diamond", "Diamond"], ["show", "Aerial show"]];
  var SMOKES = [["White", "#eef0f3"], ["Red", "#dc2323"], ["Blue", "#1f5fe0"], ["Green", "#1f9a43"], ["Orange", "#ff7a14"], ["Yellow", "#f7ce1b"], ["Purple", "#7d2fc0"]];
  /* a hundred more: the same list as GRID in escort.py, and each has a texture of its own in the package */
  var GRID = "FFC7C7 FFD8C7 FFE9C7 FFF8C7 E8FFC7 C7FFD5 C7FFFD C7E1FF DBC7FF FFC7EA FF9494 FFB494 FFD494 FFF194 D2FF94 94FFAF 94FFFB 94C6FF BB94FF FF94D8 FC6060 FC8F60 FCBE60 FCE860 BBFC60 60FC87 60FCF7 60A9FC 9960FC FC60C3 F53131 F56C31 F5A631 F5DB31 A3F531 31F562 31F5EE 318CF5 7931F5 F531AD E60B0B E64D0B E68E0B E6C80B 8BE60B 0BE642 0BE6DE 0B71E6 5B0BE6 E60B96 BF0606 BF3D06 BF7506 BFA706 72BF06 06BF34 06BFB9 065CBF 4A06BF BF067B 990505 993105 995E05 998505 5B9905 05992A 059994 054A99 3B0599 990563 730303 732503 734603 736403 447303 03731F 03736F 033773 2C0373 73034A 4C0404 4C1A04 4C2F04 4C4304 2E4C04 044C16 044C4A 04264C 1E044C 4C0432 FFFFFF E8E8E8 D1D1D1 BABABA A1A1A1 878787 6E6E6E 525252 333333 141414".split(" "), box = "", gridOpen = false;        // box: whose colours are open: own, all, or the number of a jet
  var jets = { n: 2, form: "", last: "vic", smoke: "" }, jetsWere = null;          // what the pilot has chosen; form "": an intercept
  function most() { return jets.form ? 4 : 2; }
  function hue(c) { for (var i = 0; i < SMOKES.length; i++) if (SMOKES[i][0] === c) return SMOKES[i][1]; return c ? "#" + c : ""; }
  /* one line: who, what they do, and the circle with the colour of their smoke; below it the colours, while they are open */
  function smokeLine(key, name, does, c, mixed) {
    var h = '<div class="em-veh em-smoke"><div class="grow">' + name + "</div><span>" + esc(does) + '</span><b class="em-tint' + (c || mixed ? "" : " none") + (box === key ? " open" : "") + '" data-tint="' + key + '" title="Colour of the smoke"' +
      (c ? ' style="background-color:' + hue(c) + '"' : "") + ">" + (mixed ? "..." : "") + "</b></div>", i, own = GRID.indexOf(c) >= 0;
    if (box !== key) return h;
    h += '<div class="em-colours"><div class="em-chips">' + chip("data-shade", "off", "Off", !c && !mixed);
    for (i = 0; i < SMOKES.length; i++) h += '<div class="em-chip em-paint' + (c === SMOKES[i][0] ? " on" : "") + '" data-shade="' + SMOKES[i][0] + '"><i style="background-color:' + SMOKES[i][1] + '"></i>' + SMOKES[i][0] + "</div>";
    h += '<div class="em-chip em-paint' + (gridOpen || own ? " on" : "") + '" data-palette="1">' + (own ? '<i style="background-color:#' + c + '"></i>' : "") + "Color grid</div></div>";
    if (gridOpen) {
      h += '<div class="em-grid">';
      for (i = 0; i < GRID.length; i++) h += '<div class="em-shade' + (c === GRID[i] ? " on" : "") + '" data-shade="' + GRID[i] + '" style="background-color:#' + GRID[i] + '"></div>';
      h += "</div>";
    }
    return h + "</div>";
  }
  function jetsText() {
    var Q = S.escort, i, n = 0;
    if (!Q) return "";
    if (Q.min !== null) return Q.many + (Q.many > 1 ? " jets" : " jet") + " on the way";
    for (i = 0; i < Q.jets.length; i++) if (!Q.jets[i].leaving) n++;
    return n ? n + (n > 1 ? " jets" : " jet") + " with you" : Q.jets.length ? "jets going home" : Q.own ? "smoke on" : "";
  }
  function renderAir() {
    var Q = !S.who && full() && S.escort, i, h = "", on, q, more, mixed = false;
    show(el("em-air"), !!S.aircraft);
    show(el("em-heli-no"), !S.rescue);
    text("em-heli-no", S.who ? "They come during an evacuation of " + S.who.name + "." : "They come when you are on the water or away from an airport, and during an evacuation at an airport.");
    text("em-heli-name", S.water ? "Boats and helicopters" : "Helicopters");
    show(el("em-jets"), !!Q || !!S.who && full());
    show(el("em-jets-all"), !!Q);
    if (!Q) { text("em-jets-hint", "They only come to your own aircraft, in flight. Choose \"My aircraft\" at the top to call them."); return; }
    on = Q.on;
    if (on && jetsWere !== Q.many + Q.form) { jets.n = Q.many; jets.form = Q.form === "escort" ? "" : Q.form; if (jets.form) { jets.last = jets.form; jets.smoke = Q.colour || ""; } }        // they changed without the pilot: a story called them
    jetsWere = on ? Q.many + Q.form : null;
    jets.n = Math.min(jets.n, most());
    text("em-jets-hint", Q.min !== null ? (Q.many > 1 ? "They are" : "It is") + " on the way, about " + Q.min + (Q.min > 1 ? " minutes" : " minute") + "." : !on && Q.no ? Q.no + "." : jets.form === "show" ? "One of them rolls over you, circles around you and flies upside down. The others watch from behind." :
      on ? "They leave you 3 nm before the runway" + (Q.event ? ", or when everything is clear." : ".") : jets.form ? "They fly a formation around you, with coloured smoke if you like." :
      "One or two come from behind and stay behind your wings. Some events bring them by themselves.");
    text("em-jets-num", jets.n); el("em-jets-n").classList.toggle("on", on);
    seg("em-jets-how", "data-jhow", jets.form ? "friendly" : "escort");
    show(el("em-jets-fun"), !!jets.form);
    for (i = 0; i < FORMS.length; i++) h += chip("data-jform", FORMS[i][0], FORMS[i][1], jets.form === FORMS[i][0]);
    html(el("em-jets-form"), h);
    more = jets.n - Q.many;
    text("em-jets-go", !on ? "Dispatch " + jets.n + (jets.n > 1 ? " jets" : " jet") : more > 0 ? "Call " + more + " more" : more < 0 ? "Send " + -more + " home" : "They are " + (Q.min !== null ? "on the way" : "here"));
    el("em-jets-go").classList.toggle("off", on ? !more || Q.min !== null : !Q.can);
    show(el("em-jets-row"), on); show(el("em-jets-look"), !jets.form);
    el("em-jets-look").classList.toggle("off", !Q.look);
    for (i = 0; i < Q.jets.length; i++) if (!Q.jets[i].leaving && Q.jets[i].colour !== Q.colour) mixed = true;
    if (!jets.form && box !== "own") box = "";                       // an intercept has no smoke
    h = smokeLine("own", "My aircraft", Q.own ? "" : "off", Q.own);
    if (jets.form) h += on ? smokeLine("all", "All jets", mixed ? "mixed" : Q.colour ? "" : "off", mixed ? null : Q.colour, mixed) : smokeLine("all", "All jets", jets.smoke ? "" : "off", jets.smoke);
    for (i = 0; i < Q.jets.length; i++) {
      q = Q.jets[i];
      h += jets.form && !q.leaving ? smokeLine(String(q.id), "Jet " + (q.id + 1), q.label, q.colour) : '<div class="em-veh em-smoke"><div class="grow">Jet ' + (q.id + 1) + "</div><span>" + esc(q.label) + '</span><b class="em-tint gone"></b></div>';
    }
    html(el("em-jets-smoke"), h);
  }
  /* a wish for those who are there: at once. Otherwise it goes along with the dispatch. */
  function flyJets() { if (S.escort && S.escort.on) act({ cmd: "escort", "do": "fly", form: jets.form || "escort" }); jetsWere = S.escort && S.escort.on ? S.escort.many + (jets.form || "escort") : null; render(); }
  function paintSmoke(c) {
    c = c === "off" ? null : c;
    if (box === "own") act({ cmd: "escort", "do": "own", colour: c });
    else if (box === "all") { jets.smoke = c || ""; if (S.escort && S.escort.on) act({ cmd: "escort", "do": "fly", colour: c }); render(); }
    else act({ cmd: "escort", "do": "tint", jet: +box, colour: c });
  }
  function callRescue() { act(S.water ? { cmd: "rescue", boats: resc.boats, search: resc.search } : { cmd: "rescue", search: resc.search, medical: resc.medical }); }

  function renderDispatch() {
    renderAir();
    renderRescue();
    var M = S.who && S.others.may, cap = S.others ? S.others.most : MOST, B = el("em-mode").children, HAVE = M && M.kinds;
    if (S.wild || S.water) mode = "now";
    if (M && M.where.indexOf(mode) < 0) mode = M.where[0];
    for (var z = 0; z < B.length; z++) show(B[z], !M || M.where.indexOf(B[z].getAttribute("data-mode")) >= 0);
    if (!stand && S.hint.stand) { stand = S.hint.stand; group = null; }
    var i, h, r, g, list, per = 15, total = 0, O = soon(), real = there(), any = false, ready;
    seg("em-mode", "data-mode", mode);
    text("em-mode-hint", (S.who ? THEIRS : HINTS)[mode] + (S.least && !S.wild ? " Away from a stand or with the engines running, a fire truck and airport ops always come along." : ""));
    show(el("em-going"), S.going !== null && S.going !== undefined);
    if (S.going !== null && S.going !== undefined) html(el("em-going"), "The event is over<span>The services leave in " + (S.going > 90 ? Math.ceil(S.going / 60) + " minutes" : S.going > 60 ? "about a minute" : "less than a minute") +
      '</span><div class="em-row"><div class="em-btn grow" data-keep="1">Keep them here</div></div>');
    show(el("em-runways"), mode === "runway");
    var L = S.mission && S.mission.where === "runway" ? S.mission : null;
    if (landing && !L) stopHere = null;                           // that landing is over: the next one begins with the settings again
    landing = !!L;
    show(el("em-stop"), mode === "runway" && !S.who);
    if (mode === "runway" && !S.who) html(el("em-stop"), tick("data-stop", stopHere !== null ? stopHere : L ? L.stop : S.config.runway_entry));
    show(el("em-stand-row"), mode === "gate");
    show(el("em-groups"), mode === "gate");
    if (mode === "runway") {
      r = runway || nearestRunway(); h = "";
      if (MAP) for (i = 0; i < MAP.runways.length; i++)
        h += '<div class="em-chip' + (MAP.runways[i].name === r ? " on" : "") + '" data-runway="' + esc(MAP.runways[i].name) + '">' + esc(MAP.runways[i].name) + "</div>";
      html(el("em-runways"), h);
    }
    if (mode === "gate" && MAP) {
      g = groups();
      if (!group || !g.by[group]) group = stand && stand.indexOf(" ") > 0 ? stand.split(" ").slice(0, -1).join(" ") : g.order[0];
      list = g.by[group] || [];
      page = Math.max(0, Math.min(page, Math.ceil(list.length / per) - 1));
      for (h = "", i = page * per; i < Math.min(list.length, (page + 1) * per); i++)
        h += '<div class="em-chip' + (list[i] === stand ? " on" : "") + '" data-stand="' + esc(list[i]) + '">' + esc(list[i].split(" ").pop()) + "</div>";
      html(el("em-stands"), h);
      for (h = "", i = 0; i < g.order.length; i++)
        h += '<div class="em-chip' + (g.order[i] === group ? " on" : "") + '" data-group="' + esc(g.order[i]) + '">' + esc(g.order[i]) + "</div>";
      html(el("em-groups"), h);
    }
    var what = mode === "runway" ? (runway || nearestRunway()) : mode === "gate" ? stand : "";
    for (i in real) if (i !== "stairs" && i !== "tug") any = true;
    ready = !!S.airport && !S.water && (any || mode === "now" || !!what);               // more of them go where the others are, the first ones where the top of the page says
    for (h = "", i = 0; i < KINDS.length; i++) {
      var k = KINDS[i][0], o = O[k] || 0, c, less, back = homing(k);
      if (add[k] < -o) add[k] = -o;                               // some have left in the meantime
      c = o + (add[k] || 0); less = Math.max(0, -(add[k] || 0));
      if (HAVE && HAVE[mode].indexOf(k) < 0) continue;                                     // cannot keep up with it
      if (S.wild && (k === "ops" || k === "engineer" || k === "crash")) continue;            // they do not leave the airport
      total += c;
      h += '<div class="em-unit two' + (o ? " out" : "") + (add[k] ? " on" : "") + '"><div class="em-unit-top"><span>' + KINDS[i][1] + "</span><em>" + (o ? o + " out" : "") + (back ? (o ? ", " : "") + "<b>" + (o ? back + " recalling" : back > 1 ? "recalling all" : "recalling") + "</b>" : "") + '</em></div>' +
        '<div class="em-unit-row"><div class="em-step' + (c ? "" : " dim") + '" data-unit="' + k + ':-1">-</div><span class="em-num">' + c + '</span><div class="em-step' + (wanted() >= MOST ? " dim" : "") + '" data-unit="' + k + ':1">+</div><span class="grow"></span>' +
        '<div class="em-do send' + (add[k] > 0 && ready ? " lit" : "") + '" data-more="' + k + '" title="' + (add[k] > 0 ? "Send " + add[k] + " more" : "Send more: choose how many with +") + '">' + SEND + "</div>" +
        '<div class="em-do back' + (o ? less && less < o ? " lit" : " lit every" : "") + '" data-recall="' + k + '" title="' + (less && less < o ? "Send " + less + " of " + o + " home" : o > 1 ? "Send all " + o + " home" : o ? "Send it home" : "Nobody to send home") + '">' + BACK + "</div></div></div>";
    }
    html(el("em-units"), h);
    show(el("em-all"), !!S.airport && !S.water); show(el("em-zero"), !!S.airport && !S.water);
    el("em-all").classList.toggle("off", same(everyone(HAVE && HAVE[mode]))); el("em-zero").classList.toggle("off", !total && same(none()));
    text("em-total", cap < MOST ? cap + " vehicles at once here, shared with the other aircraft." + (total > cap ? " The rest comes when one of them is finished." : "") : total >= MOST ? "That is the most: " + MOST + " vehicles at once." : total ? total + " of " + MOST + " vehicles, in any mix." : "Up to " + MOST + " vehicles, in any mix.");
    text("em-go", mode === "now" ? "Dispatch now" : what ? (S.aircraft && !S.aircraft.ground ? "Have them ready at " : "Send them to ") + (mode === "runway" ? "runway " : "") + what :
      mode === "runway" ? "Choose the runway above" : "Choose " + (S.who ? "its" : "your") + " stand above");
    show(el("em-go-row"), !S.water && total > 0);                // nothing chosen: nothing to send
    el("em-go").classList.toggle("off", !S.airport || mode !== "now" && !what);
    show(el("em-scene-row"), S.units.length > 0);
    show(el("em-follow"), !M || !!S.aircraft && S.aircraft.ground); show(el("em-form"), !M || M.still); text("em-follow", M ? "Follow it" : "Follow me");
    renderVehicles();
    renderLook(); renderTug();
  }

  /* the vehicles that are out: several of one kind are one line, which opens */
  var kinds_ = {};
  function carDoes(u) { return u.failed ? "Not found in the sim" : u.label; }
  function together(l) {                                          // what several of them do: [how many, what, at work], those at work at the aircraft first, then those that are most
    var out = [], i, k, s, near = 0, same, TALK = "Talking to each other", calm = "";
    for (i = 0; i < l.length; i++) if (!calm && l[i].where && carDoes(l[i]) !== TALK) calm = carDoes(l[i]);
    for (i = 0; i < l.length; i++) {
      s = carDoes(l[i]); if (s === TALK && calm) s = calm;         // that comes and goes: only in their own lines
      near = l[i].left > 25 ? Math.min(near || 1e9, l[i].left) : near;
      for (k = 0; k < out.length; k++) if (out[k][1] === s) { out[k][0]++; out[k][2] = out[k][2] || l[i].work; break; }
      if (k === out.length) out.push([1, s, l[i].work]);
    }
    out.sort(function (a, b) { return !!b[2] - !!a[2] || b[0] - a[0]; });
    if (out.length === 1) {
      for (same = l[0].where, i = 1; i < l.length; i++) if (l[i].where !== same) same = "";
      return esc(out[0][1]) + (near ? ", " + roughly(near) + " m" : "") + (same ? "<small>" + esc(same) + "</small>" : "");
    }
    return out[0][0] + " x " + esc(low(out[0][1])) + "<small>" + (out.length === 2 ? out[1][0] + " x " + esc(low(out[1][1])) : "and " + (l.length - out[0][0]) + " others") + "</small>";
  }
  function low(s) { return s.charAt(0).toLowerCase() + s.slice(1); }
  function plain(u) { return u.name.replace(/ \d+$/, ""); }
  function asksOf(l) { for (var i = 0, n = 0; i < l.length; i++) if (l[i].asks) n++; return n ? '<b class="em-allow" data-allow="k:' + l[0].kind + '">Allow ' + (n > 1 ? n + " " : "") + "on runway</b>" : ""; }
  /* no other way than over a runway: they stop before it and ask */
  var askOff = "";                                               // what was asked when the pilot said not now
  function askers() { return S && S.asks || []; }             // for your aircraft and for those nearby
  function askKey() { return askers().map(function (u) { return u.id + ":" + u.runway; }).sort().join(","); }
  function askBody(l) {
    for (var i = 0, by = {}, ways = [], h = "", k; i < l.length; i++) { k = l[i].runway; if (!by[k]) { by[k] = []; ways.push(k); } by[k].push(l[i].name + (l[i].who ? " for " + l[i].who : "")); }
    for (i = 0; i < ways.length; i++) h += '<div class="em-peek-title">' + words("Runway " + esc(ways[i]) + ": may they use it?") + '</div><div class="em-peek-text">' + words(esc(by[ways[i]].slice(0, 4).join(", ")) + (by[ways[i]].length > 4 ? " and " + (by[ways[i]].length - 4) + " more" : "") + " cannot get there any other way.") + "</div>";
    return '<div class="em-ask">' + h + '<div class="em-row"><div class="em-btn primary grow" data-pk="allow">Allow on runway</div><div class="em-btn grow" data-pk="notnow">Not now</div></div></div>';
  }
  function renderVehicles() {
    var by = {}, order = [], h = [], i, n, k, u, one;
    for (i = 0; i < S.units.length; i++) { k = S.units[i].kind; if (!by[k]) { by[k] = []; order.push(k); } by[k].push(S.units[i]); }
    for (n = 0; n < order.length; n++) {
      k = order[n]; one = by[k].length === 1;
      if (!one) h.push(['<div class="em-veh em-many' + (kinds_[k] ? " open" : "") + '" data-vehs="' + k + '"><i style="background-color:' + COLOURS[k] + '"></i><div class="grow">' + esc(plain(by[k][0])) + "<em>" + by[k].length + "</em></div>", asksOf(by[k]) + together(by[k]), (homing(k) >= by[k].length ? "" : '<b class="em-x" data-offkind="' + k + '" title="Dismiss all ' + by[k].length + '"><svg viewBox="0 0 24 24"><path d="M5 5l14 14M19 5L5 19"/></svg></b>') + '<b class="em-turn"></b></div>']);
      for (i = 0; (one || kinds_[k]) && i < by[k].length; i++) vehicle(h, by[k][i], !one, by[k][i].id === sel);
    }
    rows(el("em-list"), h);
  }
  function vehicle(h, u, among, on, bare) {                       // among: below the line of its kind; on: selected on the map; bare: without the x, there are buttons
      h.push(['<div class="em-veh' + (among ? " em-one" : "") + (on ? " sel" : "") + '"><i style="background-color:' + COLOURS[u.kind] + '"></i><div class="grow">' + (among ? "No. " + u.no : esc(plain(u)) + (u.kind === "stairs" || u.kind === "tug" ? "" : "<em>No. " + u.no + "</em>")) + "</div>",
        (u.asks ? '<b class="em-allow" data-allow="' + u.id + '" title="There is no other way for it than over runway ' + esc(u.asks) + '">Allow on runway</b>' : "") + esc(carDoes(u)) + (u.left > 25 && !u.failed ? ", " + roughly(u.left) + " m" : "") + (u.where ? "<small>" + esc(u.where) + "</small>" : ""), (bare ? "" : u.leaving ? '<b class="em-x none"></b>' : '<b class="em-x' + (u.busy ? " busy" : "") + '" data-off="' + u.id + '" title="' + (u.busy ? "At work at the aircraft" : "Dismiss this one") + '"><svg viewBox="0 0 24 24"><path d="M6 6l12 12M18 6L6 18"/></svg></b>') + "</div>"]);
  }

  /* how many engineers and people of airport ops look at it: what was asked for a moment ago, else what the program says */
  function people() {
    if (crew && Date.now() - crew.at > 2500) crew = null;
    return crew || { engineer: S.survey ? S.survey.men : 0, ops: S.survey ? S.survey.ops : 0 };
  }
  function nobody(k) { return !(soon()[k] || 0) && !(S.survey && S.survey[k === "ops" ? "ops" : "men"]); }          // none of their vehicles is out
  function asked() { var n = 0, k; for (k in ask) { if (!nobody(k)) ask[k] = 0; n += Math.ceil(ask[k] / FIT); } return n; }        // vehicles that wait for the word
  function inspect(P, all) {                                      // so many people from now on, at the parts that are chosen. all: with every vehicle they need
    var out = [], kinds = ["engineer", "ops"], i, k, need, have, n;
    for (k in looks) if (looks.hasOwnProperty(k) && looks[k]) out.push(k);
    crew = { engineer: P.engineer, ops: P.ops, at: Date.now() };
    act({ cmd: "inspect", what: out.join(",") || "all", engineers: P.engineer, ops: P.ops, send: !!all });
    for (i = 0; i < 2 && !all; i++) {                                      // the first vehicle comes by itself. Are more of them needed, their number goes up, and the pilot sends them
      k = kinds[i]; need = Math.ceil(P[k] / FIT); have = Math.max(1, soon()[k] || 0) + (add[k] || 0);
      if (need > have) { add[k] = (add[k] || 0) + need - have; added[k] = (added[k] || 0) + need - have; }
      else if (need < have && added[k]) { n = Math.min(added[k], have - Math.max(1, need), add[k] || 0); add[k] -= n; added[k] -= n; }
    }
  }
  function renderLook() {                                         // engineers and airport ops round the aircraft
    var a = S.aircraft || {}, L = S.survey, h = "", i, k, can = !!a.ground && !S.water && !S.wild, P = people(), n = asked(), go = !!a.stopped && !!S.airport, W = L && L.wait || [0, 0], w;
    show(el("em-look-sec"), can); el("em-look-body").classList.toggle("em-gone", !can);
    for (i = 0; i < LOOKS.length; i++) h += chip("data-look", LOOKS[i][0], LOOKS[i][1], !!looks[LOOKS[i][0]]);
    html(el("em-looks"), h);
    text("em-look-hint", go ? "Engineers look closely at the parts below, airport ops walk round the aircraft. " + FIT + " fit into one vehicle. " + (nobody("engineer") && nobody("ops") ? "Choose how many come, then confirm." : "Those who are here follow a new number at once.") : (S.airport ? halt() : "No airport nearby") + ". Engineers and airport ops come to an aircraft that stands at an airport.");
    for (h = "", i = 0; i < 2; i++) {
      k = i ? "ops" : "engineer"; if (nobody(k)) P[k] = ask[k];
      h += '<div class="em-unit' + (ask[k] ? " on" : P[k] ? " out" : "") + (go ? "" : " asleep") + '"><span class="grow">' + (i ? "Airport ops" : "Engineers") + '</span><div class="em-step' + (P[k] ? "" : " dim") + '" data-crew="' + k + ':-1">-</div><span class="em-num">' + P[k] +
        '</span><div class="em-step' + (P[k] < PEOPLE ? "" : " dim") + '" data-crew="' + k + ':1">+</div></div>';
    }
    html(el("em-lookers"), h);
    show(el("em-look-ask"), n > 0 && go); text("em-look-yes", "Confirm dispatch: " + n + (n > 1 ? " vehicles" : " vehicle"));
    w = (W[0] ? W[0] + (W[0] > 1 ? " engineers" : " engineer") : "") + (W[0] && W[1] ? " and " : "") + (W[1] ? W[1] + " of airport ops" : "");
    show(el("em-look-wait"), !!w);
    text("em-look-wait", w ? w + " did not fit in. A vehicle was added for them under Vehicles: send it with the green arrow." : "");
    show(el("em-look-now"), !!L);
    if (L) html(el("em-look-now"), esc(L.stage) + "<span>" + (L.of ? Math.min(L.seen, L.of) + " of " + L.of + " places seen" : "") + (L.cockpit ? (L.of ? ", and " : "") + "somebody goes up to the cockpit" : "") + "</span>");
    show(el("em-look-row"), !!L);
  }

  function pace(kt, deg) {
    return (kt ? (kt > 0 ? "Forward " : "Back ") + Math.abs(kt) + " kt" : "Standing") + ", " + (deg ? Math.abs(deg) + "\u00b0 " + (deg > 0 ? "right" : "left") : "straight");
  }
  function steering() { return !!(S && S.tug && S.tug.step === "on" && !S.tug.ending); }       // the arrows are there, in the card or beside the icon: nothing may move under the mouse then
  function notice() {                                            // the latest message while it is new
    var no = S && S.notices.length ? S.notices[S.notices.length - 1] : null;
    return no && Date.now() / 1000 - no.t < 12 ? no : null;
  }
  function tugWords() {                                          // [what the tug does, more about it]
    var T = S.tug, ready = steering() && !T.brake, no = steering() && notice();
    if (T.homing && steering()) return [T.label + (T.left > 30 && !T.brake ? ", " + (T.left > 950 ? (T.left / 1000).toFixed(1) + " km" : Math.round(T.left / 10) * 10 + " m") : ""), T.brake ? "" : no && Date.now() / 1000 - no.t < 5 ? no.text : T.held ? "Forward to go on" : "Left, right or forward: the way at the next turn. Back: wait"];
    return [ready ? pace(T.kt, T.want) : T.label, no && no.kind === "warn" ? no.text : ready ? T.why || (T.kt || T.v || T.angle !== T.want ? "Now: " + pace(T.v, T.angle).toLowerCase() : "Forward starts with 5 knots, and so does back") :
      T.ending ? T.brake ? "" : "Set the parking brake, then it lets go" : T.step === "on" ? "Release the parking brake to be moved" : T.step === "coming" ? "It takes up the nose wheel: parking brake set, engines off" : ""];
  }
  var tugAsk = { to: "", at: 0 };                                // the gate that was just asked for, and when
  function renderTug() {                                          // it holds the nose wheel and drives as the arrows say
    var T = S.tug || {}, a = S.aircraft || {}, w;
    show(el("em-tug"), !S.who && !!T.step || !S.who && !!a.ground && !S.water && !S.wild && !!S.airport);
    show(el("em-tug-now"), !!T.step);
    if (T.step) { w = tugWords(); text("em-tug-1", w[0]); text("em-tug-2", w[1]); }
    show(el("em-tug-pad"), steering()); el("em-tug-pad").classList.toggle("off", !!T.brake);
    text("em-tug-go", T.step ? T.ending || T.step === "down" ? "The tug lets go" : "Send the tug away" : T.no ? "Request tug: " + T.no.charAt(0).toLowerCase() + T.no.slice(1) : "Request tug");
    el("em-tug-go").classList.toggle("off", !!T.no || !!T.ending || T.step === "down");
    show(el("em-tug-back"), !!T.home && !T.step);                  // with the tug at the nose wheel it is Auto-drive, on the pad
    text("em-tug-home", "Bring me to " + T.home);
    var M = el("em-tug-mode"), to = T.resume || T.home;
    M.setAttribute("data-tug", T.homing ? "hand" : "auto"); M.title = T.homing ? "You steer it with the arrows" : to ? "The tug drives to " + to + " by itself" : "";
    text("em-tug-mode", T.homing ? "Take manual control" : "Auto-drive"); M.classList.toggle("hand", !!T.homing); M.classList.toggle("none", !T.homing && !to);
    el("em-tug-even").classList.toggle("off", !!T.homing);
    var may = !!(S.airport && a.ground && !S.water && !S.wild) && !T.ending && T.step !== "down" && !(T.no && !T.step);
    var there = mode === "gate" && stand && stand !== a.stand ? stand : "", going = there && T.homing && T.label.slice(-there.length - 1) === " " + there;          // picked in the list at the top (user, 2026-12-28)
    show(el("em-tug-pick"), may);
    el("em-tug-other").classList.toggle("off", !!T.nosed || !!going); el("em-tug-other").classList.toggle("primary", !!there && !T.nosed && !going);
    var asked = there && tugAsk.to === there && Date.now() - tugAsk.at < 9000, no = asked && notice();          // what came of it is said on the button itself
    if (no && (no.kind !== "warn" || no.t * 1000 < tugAsk.at - 1500)) no = null;
    text("em-tug-other", no ? no.text : asked && !going && Date.now() - tugAsk.at < 4000 ? "Asking the tug to go to " + there : T.nosed ? "Drive to another gate: push back first" : going ? "On the way to " + there : there ? "Tug to " + there : mode === "gate" ? "Pick a gate in the list at the top" : T.homing ? "Another gate: pick it under Gate" : "Pick a gate under Gate");
    el("em-tug-home").classList.toggle("off", !T.step && !!T.no);
    el("em-tug-go").classList.toggle("rose", !!T.step); el("em-tug-go").classList.toggle("primary", !T.step);
  }
  var tugTimer = 0;
  function tugOff() { clearTimeout(tugTimer); tugTimer = 0; }
  function tugKey(e) {                                            // each press counts; held down it repeats
    var k = pick(e.target, "data-tug");
    if (!k || e.button) return;
    tugOff();
    act({ cmd: "tug", "do": k });
    if (/^(straight|stop|hand|auto)$/.test(k) || S && S.tug && S.tug.homing) return;
    tugTimer = setTimeout(function again() { act({ cmd: "tug", "do": k, hold: true }); tugTimer = setTimeout(again, 220); }, 550);
  }

  function renderFire() {
    var a = S.aircraft || {}, t, f, h = "", C = MAP && MAP.craft, T = {}, F = S.fires || {}, air = !a.ground && S.config.air;
    if (C) { for (t in C.targets) if (!air || /^(eng|wing|apu)/.test(t)) T[t] = C.targets[t]; for (t in C.leaks || {}) T[t] = C.leaks[t]; if (a.ground) { T.cabin = { name: S.cargo ? "Smoke on the main deck" : "Smoke in the cabin" }; T.hold = { name: "Smoke in the cargo hold" }; } }
    text("em-fire-hint", air ? "A test: fire, smoke and fuel behind the aircraft in flight." : !a.ground ? "Only on the ground." : "Tap a part to light it or to let fuel leak, tap again to end it. Fire trucks that are here attack it by themselves.");
    renderHold(); renderSmoke();
    var inside = null, J = S.jobs || [];
    for (f = 0; f < J.length; f++) if (J[f].who === "board") inside = J[f];
    show(el("em-board-row"), !!a.ground && !S.water); el("em-board").classList.toggle("off", !a.stopped);
    el("em-board").classList.toggle("primary", !inside && (!!F.cabin && !F.cabin.out || !!F.hold && !F.hold.out && !!S.hold && S.hold.door === "none"));
    text("em-board", inside ? inside.stage : !a.stopped ? halt("firefighters on board") : "Send firefighters on board");
    var ways = !inside && a.stopped && a.ground && !S.water ? exitChips("Usual door") : "";
    show(el("em-board-exit"), !!ways); html(el("em-board-exit"), ways);
    for (t in T) if (T.hasOwnProperty(t)) {
      f = F[t];
      h += '<div class="em-chip' + (!f ? "" : f.out ? " go" : f.wet ? " wet" : " hot") + '" data-fire="' + t + '">' + esc(T[t].name) + (f ? f.out ? f.kind === "fuel" ? ", closed" : ", out" : f.wet ? f.foam ? ", foam on" : ", water on" : f.kind === "smoke" ? ", smoke" : "" : "") + "</div>";
    }
    if (F.spot) h += '<div class="em-chip ' + (F.spot.out ? "go" : F.spot.wet ? "wet" : "hot") + '" data-fire="spot">' + esc(F.spot.name) + "</div>";
    html(el("em-fires"), h);
    show(el("em-fire-row"), burning() > 0);
    renderFight(T);
  }
  function fightRow(t, name) {                                   // a fire: who is at it, or a button to send somebody
    var H = S.hoses || {}, f = S.fires[t], u = H[t];
    if (u === true || f.wet) return '<div class="em-fightrow wet"><i></i>' + esc(name) + ": " + (f.foam ? "foam is on it" : "water is on it") + "</div>";
    if (u === false || f.called) return '<div class="em-fightrow go"><i></i>' + esc(name) + ": firefighters are on their way</div>";
    return '<div class="em-row"><div class="em-btn rose grow" data-fight="' + t + '">Send firefighters: ' + esc(name) + "</div></div>";
  }
  function renderFight(T) {
    var h = "", t, F = S.fires || {}, a = S.aircraft || {};
    for (t in F) if (T[t] && !F[t].out && a.ground && !S.water && full()) h += fightRow(t, T[t].name);
    html(el("em-fight"), h);
  }
  var WHERE = { front: "Front", middle: "Middle", rear: "Rear" };
  function part_(k, what, v, name, on) { return '<div class="em-seg-btn' + (on ? " on" : "") + '" data-smoke="' + k + ":" + what + ":" + v + '">' + name + "</div>"; }
  function renderSmoke() {                                       // smoke on board: how thick, and where. Thick smoke means that everybody gets off, by the doors that are away from it
    var F = S.fires || {}, a = S.aircraft || {}, v = S.evac, keys = ["cabin", "hold"], shut = S.smoky || [], thick = false, any = false, h = "", i, k, f, p;
    for (i = 0; i < 2; i++) {
      k = keys[i]; f = F[k];
      if (!f || f.out) continue;
      any = true; thick = thick || f.thick;
      if (!f.mine) continue;                                     // a story decides that by itself
      h += '<div class="em-sub">' + esc(f.name) + '</div><div class="em-seg">' + part_(k, "thick", 0, "Light", !f.thick) + part_(k, "thick", 1, "Thick", f.thick) + '</div><div class="em-seg">';
      for (p in WHERE) if (k === "cabin" || p !== "middle") h += part_(k, "part", p, WHERE[p], f.part === p);
      h += "</div>";
    }
    show(el("em-smoke"), any && !!a.ground);
    if (any) html(el("em-smoke"), h + '<div class="em-hint">' + esc(v ? "Evacuation: " + v.text : thick ? "Thick smoke: everybody has to get off." + (shut.length ? " Doors that stay shut: " + shut.join(", ") + "." : "") : "Light smoke: people can stay on board while the firefighters look for it.") + "</div>");
    show(el("em-smoke-row"), any && thick && !v && !!a.ground);
  }
  function renderHold() {                                        // a fire in the hold: can the firefighters get at it?
    var H = S.hold, a = S.aircraft || {}, door = H ? H.door : "";
    show(el("em-hold-hint"), !!H);
    text("em-hold-hint", !H ? "" : !a.stopped ? "The firefighters go to the cargo door once the aircraft stands still." : a.engines ? "The firefighters go to the cargo door once the engines are off." :
      door === "open" ? "A cargo door is open: fire trucks that are here put the fire in the hold out from there." : door === "none" ? "No cargo door is known on this aircraft: send the firefighters on board." :
      S.who ? "The firefighters open the cargo door as soon as they are there." : "Open a cargo door, then the firefighters get at the hold. If the button does nothing, use the tablet of your aircraft.");
    show(el("em-hold-row"), !!H && door === "shut" && !S.who && !!a.stopped && !a.engines);
  }
  /* where the fires and the slides sit on this aircraft: moved by hand, remembered by the program */
  var spot_ = "", door_ = "all", lit_ = {};
  function signed(v) { return (v > 0 ? "+" : "") + (Math.round(v * 100) / 100); }
  function spotKey(t) {                                          // left and right, and engines of the same distance, share their correction: see pair() in companion/aircraft.py
    var n = (S.aircraft || {}).n_engines || 0, i;
    if (/_[lr]$/.test(t)) return t.slice(0, -2);
    if (/^eng_/.test(t)) { i = +t.slice(4); return "eng_" + Math.min(i, n + 1 - i); }
    return t;
  }
  function renderSpots() {
    var C = MAP && MAP.craft, T = {}, t, k, h = "", F = S.fires || {}, own = S.spots || {}, v;
    if (C) { for (t in C.targets) if (!/^gnd/.test(t)) T[t] = C.targets[t].name; for (t in C.leaks || {}) T[t] = C.leaks[t].name; }
    if (!T[spot_]) spot_ = "";
    for (t in F) if (T[t] && !F[t].out && !lit_[t]) spot_ = t;     // the one that has just been lit
    for (lit_ = {}, t = 0, k = Object.keys(F); t < k.length; t++) if (!F[k[t]].out) lit_[k[t]] = 1;
    if (!spot_) for (t in T) { spot_ = t; break; }
    for (t in T) h += '<div class="em-chip' + (t === spot_ ? " on" : "") + '" data-spotkey="' + t + '">' + esc(T[t]) + (own[spotKey(t)] ? ", moved" : "") + "</div>";
    html(el("em-spots"), h);
    v = own[spotKey(spot_)] || { f: 0, r: 0, h: 0 };
    text("em-s-show", burns(spot_) ? "Put it out" : "Light it to see it"); el("em-s-show").classList.toggle("off", !(S.aircraft && S.aircraft.ground));
    text("em-s-f", signed(v.f)); text("em-s-r", signed(v.r)); text("em-s-h", signed(v.h));
    text("em-s-out", /^(apu|gear_n|gear_c)/.test(spot_) ? "To the right" : "Outwards");
    show(el("em-s-row"), !!own[spotKey(spot_)]);
  }
  function renderSlides() {
    var D = S.slides || {}, all = ["all"].concat(S.exits_all || []), h, k, v;
    if (all.indexOf(door_) < 0) door_ = "all";
    for (h = "", k = 0; k < all.length; k++) h += '<div class="em-chip' + (all[k] === door_ ? " on" : "") + '" data-door="' + esc(all[k]) + '">' + esc(all[k] === "all" ? "All doors" : all[k].charAt(0).toUpperCase() + all[k].slice(1)) + (D[all[k]] ? ", moved" : "") + "</div>";
    html(el("em-doors"), h);
    v = D[door_] || { f: 0, r: 0, h: 0 };
    text("em-d-f", signed(v.f)); text("em-d-r", signed(v.r)); text("em-d-h", signed(v.h));
    show(el("em-d-row"), !!D[door_]);
  }
  var evSide = "auto";
  function renderEvac() {
    var v = S.evac, a = S.aircraft || {}, go = el("em-evac-go"), n = S.seats || 0;
    show(el("em-evac-opts"), !v);
    text("em-evac-hint", (S.cargo ? "Cargo flight: only the crew leaves. " : "") + (S.water ? "You are on the water: a slide opens at every door above it. Once everybody is out, the slides come off and float as rafts, with people on them, on the wings and in the water." : "Slides come out at every door that is safe, and people run to a meeting point. " + (S.cargo ? "" : S.wild || S.config && S.config.buses === false ? "A bus takes them away if you call one in Dispatch. " : "Buses fetch them once every fire is out. ")) +
      (a.engines && S.who ? "While its engines run, everybody leaves at the end of the aircraft that is away from them." : a.engines ? "Shut the engines down first. If they cannot be shut down, everybody leaves at the end of the aircraft that is away from them." : ""));
    seg("em-evac-side", "data-eside", evSide);
    show(el("em-evac-steps"), !!v);
    if (v) html(el("em-evac-steps"), esc(v.text) + (v.exits ? "<span>" + esc("Doors: " + v.exits.join(", ") + (v.closed.length ? ". Not used: " + v.closed.join(", ") : "")) + "</span>" : "") +
      (v.count ? '<div class="em-bar"><i style="width:' + Math.round(v.out / v.count * 100) + '%"></i></div>' : ""));
    var B = S.plain, bare = !v && !!B && !S.water;                // without slides: over what is connected to the aircraft
    show(el("em-evac-bare"), bare); el("em-evac-bare").classList.toggle("off", !bare || !B.how);
    show(el("em-evac-how"), bare);
    if (bare) text("em-evac-how", "Without slides: " + (B.how === "jump" ? "nothing is connected, so they jump. The lowest door is " + B.why + " m up." : B.how ? "everybody leaves by the " + B.how + "." : "not possible now. Nothing is connected, and the doors are " + B.why + " m up: too high to jump."));
    text("em-evac-go", !v ? "Evacuate" : v.stage === "waiting" ? "Cancel the evacuation" : v.stage === "packing" ? (v.bare ? "Ending" : "Packing up") : v.water ? "Take the rafts and the people away" : v.bare ? "End the evacuation" : "Pack the slides up");
    show(el("em-evac-rear"), !!v && !!v.rear);
    go.classList.toggle("primary", !v); go.classList.toggle("off", !v && !a.ground || !!v && v.stage === "packing");
  }
  var armed = null;                                              // a place where nothing burns: water only after a second tap { t, at }
  function burns(t) { var f = S.fires && S.fires[t === "hold" && !S.fires.hold ? "cabin" : t]; return !!f && !f.out; }
  function renderWater() {
    renderFire();
    var a = S.aircraft, c = MAP && MAP.craft, h = "", i, p, k, t, st, chips = "", aims = {}, busy_ = [];
    if (S.who && S.others.may.salute.indexOf(place_) < 0) place_ = S.others.may.salute[0];
    text("em-water-hint", !a ? "" : a.stopped ? "Tap a place to spray it, tap again to stop. Where nothing burns, tap twice." :
      (S.who ? "Hoses can be aimed once it stands still." : "Stop the aircraft to aim hoses.") + " A salute can be set up at any time.");
    for (i = 0; i < el("em-places").children.length; i++) { t = el("em-places").children[i]; t.classList.toggle("on", t.getAttribute("data-place") === place_); show(t, !S.who || S.others.may.salute.indexOf(t.getAttribute("data-place")) >= 0); }
    text("em-place-gate", S.who ? "Before its stand" : "Before my stand");
    if (c) {
      if (armed && Date.now() - armed.at > 5000) armed = null;
      for (t in c.targets) if (c.targets.hasOwnProperty(t) && (!/^gnd/.test(t) || burns(t) || S.hoses.hasOwnProperty(t))) aims[t] = c.targets[t];       // the ground only while it burns there
      if (S.hold && S.hold.door === "open") aims.hold = { name: "Cargo hold", fwd: S.hold.fwd, right: S.hold.right };
      /* nose up: x = right, y = -forward */
      var y0 = -c.nose - 3, hh = c.length + 6, w = c.span + 8;
      h = '<svg viewBox="' + (-w / 2) + " " + y0 + " " + w + " " + hh + '">';
      for (i = 0; i < c.hull.length; i++) {
        for (p = "", k = 0; k < c.hull[i].length; k++) p += c.hull[i][k][1] + "," + (-c.hull[i][k][0]) + " ";
        h += '<polygon class="em-hull" points="' + p + '"/>';
      }
      var small_ = function (id) {                              // circles never touch, also with five legs close together
        var o = aims[id], m = c.length / 27, q, d;
        for (q in aims) if (q !== id && aims.hasOwnProperty(q)) { d = Math.sqrt(Math.pow(o.fwd - aims[q].fwd, 2) + Math.pow(o.right - aims[q].right, 2)); if (d * 0.46 < m) m = d * 0.46; }
        return Math.max(m, c.length / 75);
      };
      for (t in aims) if (aims.hasOwnProperty(t)) {
        st = (burns(t) ? " hot" : "") + (S.hoses[t] === true ? " on" : S.hoses[t] === false ? " go" : armed && armed.t === t ? " arm" : "");
        if (S.hoses.hasOwnProperty(t) || armed && armed.t === t) h += '<circle class="em-ring' + st + '" fill="none" stroke-width="' + (c.length / 90) + '" cx="' + aims[t].right + '" cy="' + (-aims[t].fwd) + '" r="' + small_(t) * 1.55 + '"/>';
        h += '<circle class="em-aim' + st + '" data-aim="' + t + '" stroke-width="' + (c.length / 110) + '" cx="' + aims[t].right + '" cy="' + (-aims[t].fwd) + '" r="' + small_(t) + '"/>';
        chips += '<div class="em-chip' + st + '" data-aim="' + t + '">' + esc(aims[t].name) + (S.hoses[t] === true ? ": water on" : S.hoses[t] === false ? ": on the way" : armed && armed.t === t ? ": tap again" : burns(t) ? ": burning" : "") + "</div>";
        if (S.hoses.hasOwnProperty(t)) busy_.push(esc(aims[t].name) + (S.hoses[t] ? ": water is on it" : ": firefighters are on their way"));
      }
      h += '</svg><div class="em-aims">' + chips + "</div>";
    }
    html(el("em-plane"), h);
    show(el("em-water-now"), busy_.length > 0 || !!armed); el("em-water-now").classList.toggle("go", !Object.keys(S.hoses).some(function (k) { return S.hoses[k]; })); html(el("em-water-now"), busy_.length ? busy_.join("<br>") : armed && aims[armed.t] ? "Nothing burns there. Tap " + esc(aims[armed.t].name) + " again to spray it" : "");
    show(el("em-off-row"), Object.keys(S.hoses).length > 0);
    text("em-salute", S.salute ? "Stop the salute" : place_ === "map" ? "Choose the place on the map" : "Water salute");
    text("em-salute-hint", S.salute && S.salute_hand ? "Placed on the map. Its button for the water is there, under Place on the map." : S.salute === "moving" ? "Two fire trucks are driving to either side of the taxiway." : S.salute === "ready" ? S.who ? "Trucks in place. The water starts as it gets near." : "Trucks in place. Taxi slowly straight ahead; the water starts as you get near." :
      S.salute === "on" ? "Water on. It stops when " + (S.who ? "its" : "your") + " tail has passed." : "For the salute, two fire trucks wait on both sides of the taxiway and " + (S.who ? "it rolls" : "you roll") + " under the arch.");
  }

  var CARS = { medic: ["ambulance", "ambulance", "ambulances"], fire: ["engine", "fire truck", "fire trucks"], police: ["police", "police car", "police cars"], board: ["engine", "fire truck", "fire trucks"], tech: ["engineer", "service van", "service vans"] };
  var CREWS = { medic: "Paramedics", fire: "Firefighters", police: "Police", board: "Firefighters on board", tech: "Engineers" };
  function cabinEvent() {                                        // the open event, if it has somebody to take off
    var a = S.events.active;
    return a && a.off && a.off.who ? a : null;
  }
  var EXITS = { rear: "Rear left", rear_r: "Rear right", front_l: "Front left", front_r: "Front right", jetway: "Jetway" };
  function full() { return !S || S.full !== false; }              // with vehicles and people, or only the events
  function exitChips(usual) {                                     // which door they use: "" if there is only one. Doors that cannot be used say why
    var can = S.exits || [], shut = S.shut || {}, J = S.jobs || [], i, u, busy, h = chip("data-exit", "", usual, !medExit), n = 0;
    if (medExit && can.indexOf(medExit) < 0) { medExit = ""; h = chip("data-exit", "", usual, true); }
    for (i = 0; i < can.length; i++) {
      for (busy = false, u = 0; u < J.length; u++) if (J[u].exit === can[i]) busy = true;
      if (busy && medExit === can[i]) { medExit = ""; return exitChips(usual); }
      h += busy ? '<div class="em-chip dim">' + esc(EXITS[can[i]] || can[i]) + ": in use</div>" : chip("data-exit", can[i], EXITS[can[i]] || can[i], medExit === can[i]);
      n++;
    }
    for (i in shut) if (shut.hasOwnProperty(i)) { h += '<div class="em-chip dim">' + esc(EXITS[i] || i) + ": " + esc(shut[i]) + "</div>"; n++; }
    return n > 1 ? h : "";
  }
  var JET = { "in": ["retracted", "Dock"], docking: ["docking...", ""], docked: ["docked", "Retract"], leaving: ["retracting...", ""] };
  function renderJetway() {                                      // the simulator tells how far it is; if it does not, the button only says that it moves
    var j = !S.who && S.jetway, q = j && (JET[j.state] || ["", "Move"]);
    show(el("em-jet"), !!j);
    if (!j) return;
    text("em-jet-is", q[0]); text("em-jet-go", q[1] || "Moving"); el("em-jet-go").classList.toggle("off", !q[1]);
  }
  function renderMedical() {
    renderJetway();
    var J = S.jobs || [], a = cabinEvent(), key = a ? [a.n, a.off.who, a.off.count, a.off.remaining, a.off.how, a.off.cuffs].join(":") : "", plane = S.aircraft || {}, i, car, here = 0, way = 0, s, h = "", u, open_ = 0;
    if (a && key !== medKey) { medWho = a.off.who; medN = Math.max(1, a.off.count); medHow = a.off.how; medCuffs = a.off.cuffs ? 1 : 0; }       // once per change: the pilot can still choose otherwise
    medKey = key;
    var lame = !!(a && a.off.carry && a.off.who === "medic");                  // fainted, or worse
    if (lame && medWho !== "police") { medWho = "medic"; if (medHow !== "ground") medHow = "stretcher"; }
    var chairOK = (S.exits || []).indexOf("jetway") >= 0;
    show(el("em-med-chair"),chairOK);
    if (!chairOK && medHow === "wheelchair") medHow = "walk";
    if (medWho === "medic" && medHow === "wheelchair") medExit="jetway";
    car = CARS[medWho];
    for (i = 0; i < S.units.length; i++) { u = S.units[i]; if (u.kind === car[0] && !u.busy && !u.leaving) { if (u.left > 5 || u.label === "Getting ready") way++; else here++; } }
    show(el("em-med-ev"), !!a);
    if (a) {
      s = here + way ? (here + way) + " " + (here + way > 1 ? car[2] : car[1]) + (way ? " on the way" : " in place") : S.standby ? "Services are waiting for your landing" : a.asked ? "Services called" : "Nobody called yet";
      if (a.off.total > 1) s += " · " + a.off.remaining + " of " + a.off.total + " awaiting transfer";
      html(el("em-med-ev"), esc(a.title) + "<span>" + esc(s) + "</span>");
    }
    for (i = 0; i < J.length; i++) {
      u = J[i];
      h += '<div class="em-steps">' + esc(CREWS[u.who]) + (u.name && u.how !== "ground" ? ", " + esc(u.name) : "") + ": " + esc(u.stage) + "<span>" + (u.how === "ground" ? "Beside the aircraft" : u.who === "board" ? "They bring extinguishers and come back out by themselves" : u.who === "tech" ? "They look at the cockpit and come back out by themselves" : u.left + " of " + u.count + " still on board") +
        '</span><div class="em-bar"><i style="width:' + Math.round((u.step + 1) / 8 * 100) + '%"></i></div></div><div class="em-row">' +
        (u.door ? '<div class="em-btn grow primary" data-jdoor="' + u.id + '">Open the ' + esc(u.name) + '</div><div class="em-btn grow" data-jgo="' + u.id + '">It is open</div>' : "") + '<div class="em-btn grow rose" data-jstop="' + u.id + '">Stop</div></div>';
    }
    if (S.queue && S.queue.length) { for (s = [], i = 0; i < S.queue.length; i++) s.push(CREWS[S.queue[i]].toLowerCase()); h += '<div class="em-hint">Waiting for a free door: ' + esc(s.join(", ")) + ".</div>"; }
    html(el("em-jobs"), h);
    text("em-med-n", String(medN)); text("em-item-n", String(medItems));
    s = medWho === "medic" && medHow === "ground";
    var can = S.exits || [], pol = medWho === "police" && can.length > 1, ways = exitChips(medWho === "police" ? "By chance" : "Usual door");
    show(el("em-exit"), !!ways && !s); show(el("em-exit-title"), !!ways && !s);
    html(el("em-exit"), ways);
    text("em-med-hint", pol ? "Police take passengers off at the front, or through the jetway if there is one. The engines can keep running." : s ? "Somebody lies hurt beside the aircraft. A paramedic looks after them, then the stretcher takes them to the ambulance." : lame && medWho === "medic" ? "They cannot walk: paramedics carry them down on a stretcher, by the rear left door unless you choose another one." : !medN ? "Something smokes in the cabin: a phone, a laptop, a suitcase ... Firefighters go in with masks and an extinguisher and bring it out." : "Passengers leave by the rear left door unless you choose another one. The engines can keep running.");
    show(el("em-med-count"), !s); show(el("em-item-count"), !s); text("em-med-whose", s ? "Who comes" : "Who brings the passengers out");
    show(el("em-med-whose"), s || medN > 0); show(el("em-med-who"), s || medN > 0);
    if (medWho === "medic" && medHow === "wheelchair") text("em-med-hint","Wheelchair transfer at the jetway exit. The chair stays on level ground.");
    if (medWho === "medic" && medHow === "assisted") text("em-med-hint","A medic supports one passenger on the apron when there is room. Groups use a slower walk.");
    seg("em-med-how", "data-how", medHow);
    seg("em-med-who", "data-who", medWho);
    show(el("em-med-how"), medWho === "medic" && medN > 0 && !(lame && medHow === "stretcher"));
    show(el("em-med-cuffs"), medWho === "police" && medN > 0 && S.cuffs > 0); seg("em-med-cuffs", "data-cuffs", String(medCuffs));
    for (i = 0; i < can.length; i++) { for (u = 0; u < J.length; u++) if (J[u].exit === can[i]) break; if (u === J.length) open_++; }
    text("em-med-go", S.water ? "Only boats get to you on the water" : a && !plane.ground ? "Ready after landing" : !plane.stopped ? halt() : s ? (way ? "Look after them, the ambulance is on the way" : here ? "Look after them" : "Send an ambulance") : !open_ ? "Send them next, when a door is free" : medItems && !s ? (medN ? "Send " + { medic: "paramedics", fire: "firefighters", police: "police" }[medWho] + (medWho === "fire" ? "" : " and firefighters") : "Send firefighters for " + (medItems > 1 ? medItems + " items" : "the item")) : medExit === "jetway" ? "Take them off by the jetway" : way ? "Send the stairs, the " + car[1] + " is on the way" :
      here ? "Send the stairs, the " + car[1] + " is here" : "Send stairs and " + (medWho === "medic" ? "an " : "a ") + car[1]);
    el("em-med-go").classList.toggle("off", !plane.stopped || !!S.water);
    renderEvac();
  }

  function renderSettings() {
    var t = S.stairs;
    renderSpots(); renderSlides(); text("em-t-h", t.h.toFixed(1)); text("em-t-d", t.d.toFixed(1)); text("em-t-f", t.f.toFixed(1));
    var c = S.config, sw = document.querySelectorAll(".em-switch");
    seg("em-theme", "data-v", LOOK.theme); text("em-scale", String(LOOK.scale));
    for (var i = 0; i < sw.length; i++) sw[i].classList.toggle("on", !!c[sw[i].getAttribute("data-sw")]);
    text("em-vol", String(c.volume)); text("em-siren", c.siren ? String(c.siren) : "Off"); text("em-talk", String(c.talk));
    text("em-about", "MSFS Emergency " + S.version + (S.airport && !S.wild ? ". Taxiways of " + S.airport.icao + " from " + (S.airport.source === "simulator" ? "the simulator" : S.airport.source) : "") +
      (!full() ? ". Vehicles and people are switched off in the settings page" : ""));
  }

  // ------------------------------------------------------------ map
  var view = null, SPANS = [40000, 15000, 6000, 2400, 1200, 700, 400, 220, 130];
  function zoomBy(n) {
    if (view && view.fit && !pan) { pan = { x: view.x, y: view.y }; for (zoom = SPANS.length - 1; zoom > 0 && SPANS[zoom] * view.s < view.w; ) zoom--; }      // from what is shown now
    zoom = Math.max(0, Math.min(SPANS.length - 1, zoom + n)); moving = Date.now();
    if (view) slide(view.x, view.y, view.w / SPANS[zoom]);
  }
  function halt(what) { return S.who ? "Once it stands still" + (what ? ": " + what : "") : (what ? what.charAt(0).toUpperCase() + what.slice(1) + ": stop" : "Stop") + " the aircraft first"; }
  /* runways, taxiways and roads: thousands of pieces that never change. They are drawn once on a sheet larger than the map, which is then laid under everything else.
     Only another scale, or a place near the edge of the sheet, needs a new one. While the map is moved or zoomed the old sheet is shown, larger or smaller: a new one for
     every step of the wheel made the whole map stop at big airports (user, 2026-12-27) */
  var sheet = { cv: null, look: "", map: null, x: 0, y: 0, s: 0, at: 0 }, moving = 0, settling = 0;
  /* pieces that follow each other become one line: at Paris 6000 pieces are some hundred lines, each with two round ends instead of 12000 */
  function chains(map) {
    var by = {}, out = [], used = [], i, k, q, e, l, end, n, w, box, j;
    if (map.chains) return map.chains;
    function ends(q, a) { return q[4] + "|" + q[5] + "|" + q[a] + "," + q[a + 1]; }
    for (i = 0; i < map.lines.length; i++) if (map.lines[i][4] !== 2) for (k = 0; k < 4; k += 2) { e = ends(map.lines[i], k); (by[e] = by[e] || []).push(i); }
    function next(e) { var l = by[e] || [], i; for (i = 0; i < l.length; i++) if (!used[l[i]]) return l[i]; return -1; }
    for (i = 0; i < map.lines.length; i++) {
      q = map.lines[i];
      if (q[4] === 2 || used[i]) continue;
      used[i] = true; l = [[q[0], q[1]], [q[2], q[3]]];
      for (w = 0; w < 2; w++) {                                   // on from its end, then from its beginning
        for (;;) {
          end = l[l.length - 1]; e = q[4] + "|" + q[5] + "|" + end[0] + "," + end[1]; n = next(e);
          if (n < 0) break;
          used[n] = true; k = map.lines[n];
          l.push(k[0] === end[0] && k[1] === end[1] ? [k[2], k[3]] : [k[0], k[1]]);
        }
        l.reverse();
      }
      box = [1e9, 1e9, -1e9, -1e9];
      for (j = 0; j < l.length; j++) { box[0] = Math.min(box[0], l[j][0]); box[1] = Math.min(box[1], l[j][1]); box[2] = Math.max(box[2], l[j][0]); box[3] = Math.max(box[3], l[j][1]); }
      out.push({ kind: q[4], wide: q[5], pts: l, box: box });
    }
    map.chains = out;
    return out;
  }
  function drawGround(g, s, w, h) {
    var W = Math.ceil(w * 1.8), H = Math.ceil(h * 1.8), mine = stand || S.hint.stand, look = [PAL.runway, PAL.taxi, PAL.stand, PAL.road, PAL.text, PAL.muted, mine].join(), t = Date.now(), i, j, q, k, f, way, ways = {}, order = [], c, L, x, y, px, py, z;
    if (!sheet.cv) sheet.cv = document.createElement("canvas");
    var must = sheet.map !== MAP || sheet.look !== look || sheet.cv.width !== W || sheet.cv.height !== H;
    var off = Math.abs(view.x - sheet.x) * s > (W - w) / 2 - 2 || Math.abs(view.y - sheet.y) * s > (H - h) / 2 - 2, other = sheet.s !== s;
    if (!must && (other || off) && t - moving < 180 && (other || t - sheet.at < 600)) {          // still being moved: the new one comes when the hand rests
      clearTimeout(settling); settling = setTimeout(drawSoon, 200);
    } else if (must || other || off) {
      sheet.look = look; sheet.map = MAP; sheet.x = view.x; sheet.y = view.y; sheet.s = s; sheet.at = t;
      if (sheet.cv.width !== W || sheet.cv.height !== H) { sheet.cv.width = W; sheet.cv.height = H; }
      f = sheet.cv.getContext("2d"); f.clearRect(0, 0, W, H);
      var X = function (x) { return W / 2 + (x - sheet.x) * s; }, Y = function (y) { return H / 2 - (y - sheet.y) * s; };
      f.lineCap = "butt";
      for (i = 0; i < MAP.runways.length; i += 2) {
        q = MAP.runways[i]; k = q.hdg * Math.PI / 180;
        f.strokeStyle = PAL.runway; f.lineWidth = Math.max(3, q.w * s);
        f.beginPath(); f.moveTo(X(q.x), Y(q.y)); f.lineTo(X(q.x + Math.sin(k) * q.len), Y(q.y + Math.cos(k) * q.len)); f.stroke();
      }
      f.lineCap = f.lineJoin = "round";
      L = chains(MAP);
      for (i = 0; i < L.length; i++) {                          // all of one colour and width in one go
        q = L[i];
        if (X(q.box[2]) < -20 || X(q.box[0]) > W + 20 || Y(q.box[1]) < -20 || Y(q.box[3]) > H + 20) continue;
        c = q.kind === 3 ? PAL.stand : q.kind === 6 || q.kind === 7 ? PAL.road : PAL.taxi;
        k = c + "|" + Math.max(1, Math.min(14, (q.kind === 3 ? 4 : q.wide * 0.55) * s)).toFixed(1);
        if (!ways[k]) { ways[k] = []; order.push(k); }
        ways[k].push(q.pts);
      }
      for (i = 0; i < order.length; i++) {
        k = order[i]; way = ways[k]; c = k.split("|"); f.strokeStyle = c[0]; f.lineWidth = +c[1]; f.beginPath();
        for (j = 0; j < way.length; j++) {
          q = way[j]; px = X(q[0][0]); py = Y(q[0][1]); f.moveTo(px, py);
          for (z = 1; z < q.length; z++) {
            x = X(q[z][0]); y = Y(q[z][1]);
            if (z < q.length - 1 && Math.abs(x - px) < 1 && Math.abs(y - py) < 1) continue;       // nobody sees less than a pixel
            f.lineTo(x, y); px = x; py = y;
          }
        }
        f.stroke();
      }
      f.font = "normal " + Math.round(h / 24) + "px Selawik, Roboto, sans-serif"; f.textAlign = "center"; f.textBaseline = "middle"; f.fillStyle = PAL.text;
      for (i = 0; w / s < 20000 && i < MAP.runways.length; i++) {        // further out they would be on top of each other
        q = MAP.runways[i]; k = q.hdg * Math.PI / 180;
        f.fillText(q.name, X(q.x - Math.sin(k) * 14 / s), Y(q.y - Math.cos(k) * 14 / s));
      }
      for (i = 0; w / s <= 450 && i < MAP.stands.length; i++) {
        q = MAP.stands[i]; way = [X(q.x), Y(q.y)];
        if (way[0] < -30 || way[1] < -10 || way[0] > W + 30 || way[1] > H + 10) continue;
        f.fillStyle = q.name === mine ? (PAL.light ? "#1f8a62" : "#4fd1a1") : PAL.muted; f.fillText(q.name.split(" ").pop(), way[0], way[1]);
      }
    }
    k = s / sheet.s;
    if (k === 1) g.drawImage(sheet.cv, Math.round((w - W) / 2 + (sheet.x - view.x) * s), Math.round((h - H) / 2 - (sheet.y - view.y) * s));
    else g.drawImage(sheet.cv, w / 2 - W * k / 2 + (sheet.x - view.x) * s, h / 2 - H * k / 2 - (sheet.y - view.y) * s, W * k, H * k);
  }
  /* the program tells four times a second where everything is. In between it is moved on in small steps, from where it is shown to where it is now */
  var trips = [], tripsAt = 0, tripsFor = 250, tripsEvery = 45, heard = 0, shown = 0;
  function spots(s) {
    var o = {}, O = s && s.others, i;
    if (!s) return o;
    if (s.aircraft) o["me" + (s.who ? s.who.id : 0)] = s.aircraft;
    for (i = 0; i < s.units.length; i++) o["u" + s.units[i].id] = s.units[i];
    for (i = 0; O && i < O.list.length; i++) o["o" + O.list[i].id] = O.list[i];
    if (O && O.own) o.own = O.own;
    if (s.walker) o.walker = s.walker;
    for (i = 0; s.strangers && i < s.strangers.length; i++) o["s" + s.strangers[i].id] = s.strangers[i];
    for (i = 0; O && i < O.units.length; i++) o["x" + O.units.length + O.units[i].kind + i] = O.units[i];
    return o;
  }
  function glide(old, now) {
    var t = Date.now(), going = trips.length, a, b, k, dx, dy, dh, far, most = 0.1;
    tripsFor = Math.max(200, Math.min(700, t - heard)) * 1.1; heard = t; trips = [];
    if (!open || tab !== "map" || !view || !old || !now || old.map !== now.map) return;
    a = spots(old); b = spots(now);
    for (k in b) if (b.hasOwnProperty(k) && a[k] && a[k].x !== undefined && b[k].x !== undefined) {
      dx = b[k].x - a[k].x; dy = b[k].y - a[k].y; far = Math.sqrt(dx * dx + dy * dy);
      if (far * view.s < 0.3 || far > 150) continue;             // too little to be seen, or put somewhere else
      dh = ((b[k].hdg - a[k].hdg + 540) % 360) - 180 || 0;       // some things have no heading: never let that stop the pictures
      most = Math.max(most, far * view.s, Math.abs(dh) * 0.35 * view.s);       // the tip of a wing in a turn
      trips.push({ o: b[k], x: a[k].x, y: a[k].y, h: a[k].hdg, dx: dx, dy: dy, dh: dh });
      b[k].x = a[k].x; b[k].y = a[k].y; b[k].hdg = a[k].hdg;
    }
    tripsAt = t; tripsEvery = Math.max(80, Math.min(tripsFor, tripsFor / most / 3));          // a third of a pixel at a time, at most 12 pictures a second: with 20 the map lagged while an aircraft of an event was moving
    if (trips.length && !going) requestAnimationFrame(step);
  }
  function step() {
    var t = Date.now(), f = Math.min(1, (t - tripsAt) / tripsFor), i, m;
    if (!trips.length) return;
    if (!open || tab !== "map" || !S) { f = 1; }
    if (t - shown >= tripsEvery || f === 1) {
      for (i = 0; i < trips.length; i++) { m = trips[i]; m.o.x = m.x + m.dx * f; m.o.y = m.y + m.dy * f; m.o.hdg = m.h + m.dh * f; }
      shown = t;
      if (open && tab === "map" && S && t - moving > 180) drawMap(true);         // while the hand moves the map, that draws it
    }
    if (f === 1) trips = []; else requestAnimationFrame(step);
  }
  var drawing = false;
  function drawSoon() {                                           // the mouse tells more often than there are pictures
    if (drawing) return;
    drawing = true; requestAnimationFrame(function () { drawing = false; if (open && tab === "map" && S) drawMap(); });
  }
  /* MSFS 2024 shows what was painted on a canvas some pictures late, and the last one often never: the map seemed to hang (user, 2026-12-28). So there are two of them.
     The new picture is painted on the one behind, which comes to the front three pictures later; and while the hand moves or zooms the map, the one in front is only pushed
     and stretched, which is shown at once */
  var PIC = { front: null, back: null, left: 0, at: 0, again: false, shows: "", late: false, wiped: 0, drawn: 0 };
  function slide(x, y, s) {                                      // what is in front, as it has to be for this view
    var p = PIC.front && PIC.front._view, k;
    view = { x: x, y: y, s: s, w: view.w, h: view.h, fit: false };
    if (!p) return;
    k = s / p.s;
    PIC.front.style.transform = "translate(" + (view.w / 2 * (1 - k) + (p.x - x) * s).toFixed(1) + "px, " + (view.h / 2 * (1 - k) - (p.y - y) * s).toFixed(1) + "px) scale(" + k.toFixed(4) + ")";
    clearTimeout(settling); settling = setTimeout(drawSoon, 200);          // painted anew when the hand rests
  }
  function swapped() {
    var old = PIC.front, now = PIC.back, v = now._view;
    PIC.left = 0; PIC.front = now; PIC.back = old;
    now.style.zIndex = 1; old.style.zIndex = 0; old.style.visibility = "hidden"; old.style.transform = "";
    if (v && view && (v.x !== view.x || v.y !== view.y || v.s !== view.s)) slide(view.x, view.y, view.s);       // moved on in the meantime
    if (PIC.again) { PIC.again = false; if (open && tab === "map" && S) drawMap(true); }
  }
  function waits() {
    if (!PIC.left) return;
    if (--PIC.left) requestAnimationFrame(waits); else swapped();
  }
  function drawMap(quick) {                                       // quick: one of the steps in between
    var box = el("em-mapbox"), w = box.offsetWidth, h = box.offsetHeight, a = S.aircraft, cv, g, k, q;
    if (!PIC.front) { PIC.front = el("em-map"); PIC.back = el("em-map-b"); }
    var fresh = PIC.front.width !== w || PIC.front.height !== h, m1 = Math.min(0.25, view ? view.s : 1);
    if (!quick) {
      k = spotOf(box);
      q = JSON.stringify([S.tug && S.tug.road && [S.tug.road.length, S.tug.road[S.tug.road.length - 1]], a && [Math.round(a.x * m1 * 2), Math.round(a.y * m1 * 2), Math.round(a.hdg)], zoom, pan, w, h, mapKey, S.units.length, sel, aiming, S.salute_at, S.placed, turning && turning.to, S.tug && S.tug.trace, stand, S.scene, S.others && [S.others.at, S.others.list.map(function (q) { return [q.id, q.picked, Math.round(q.x * m1), Math.round(q.y * m1)]; })]]);
      var other = q !== PIC.shows;
      PIC.shows = q; PIC.late = PIC.late || other;
      if (k && PIC.late && !trips.length && !other) { PIC.late = false; nudge("spot", 4, k); }             // once more when all is still
      if (told && !fresh && (trips.length || !other && Date.now() - PIC.drawn < 1000)) return;         // the next step draws it, or it would be the same picture again
    }
    if (PIC.left && Date.now() - PIC.at < 1000) { PIC.again = true; return; }         // one is on its way: the next one after it
    PIC.drawn = PIC.at = Date.now();
    cv = PIC.back; cv.style.visibility = "visible"; cv.style.transform = "";
    if (cv.width !== w || cv.height !== h) { cv.width = w; cv.height = h; }
    g = cv.getContext("2d"); g.globalAlpha = 1; g.fillStyle = PAL.box; g.fillRect(0, 0, w, h);        // nothing of the one behind shines through
    cv._view = paintMap(g, w, h, a) ? view : null;
    if (WEB) { swapped(); return; }
    k = PIC.left; PIC.left = 3;
    if (!k) requestAnimationFrame(waits);
  }
  function paintMap(g, w, h, a) {
    var i, k, q;
    if (!MAP || !a) return false;
    var own = a, bare = MAP.bare, far0 = !bare && a.x * a.x + a.y * a.y > 6e7;
    if (pan || far0) a = { x: pan ? pan.x : 0, y: pan ? pan.y : 0, hdg: own.hdg };       // moved by hand, or the aircraft is still far out
    var span = SPANS[zoom], fit = !!S.who && !own.ground && !pan;
    if (fit) {                                                  // another one on its way in: it and its runway in one picture
      q = { x: 0, y: 0 };
      for (i = 0; i < MAP.runways.length; i++) if (MAP.runways[i].name === (runway || S.hint.runway)) q = MAP.runways[i];
      a = { x: (own.x + q.x) / 2, y: (own.y + q.y) / 2, hdg: own.hdg };
      span = Math.max(span, Math.abs(own.x - q.x) * 1.4, Math.abs(own.y - q.y) * 1.4 * w / h);
      if (span > SPANS[zoom]) span = Math.pow(1.1, Math.ceil(Math.log(span) / Math.log(1.1)));         // in steps: the ground is only drawn again when they change
    }
    view = { x: a.x, y: a.y, s: w / span, w: w, h: h, fit: fit };
    var light = PAL.light, s = w / span, X = function (x) { return w / 2 + (x - view.x) * s; }, Y = function (y) { return h / 2 - (y - view.y) * s; };
    var STEP = [5000, 2000, 1000, 500, 200, 100, 100, 50, 20][zoom];
    if (bare) {                                                 // no airport: squares to see how far everything is
      g.strokeStyle = PAL.stand; g.lineWidth = 1; g.beginPath();
      for (i = Math.ceil((view.x - w / 2 / s) / STEP) * STEP; X(i) < w; i += STEP) { g.moveTo(X(i), 0); g.lineTo(X(i), h); }
      for (i = Math.ceil((view.y - h / 2 / s) / STEP) * STEP; Y(i) > 0; i += STEP) { g.moveTo(0, Y(i)); g.lineTo(w, Y(i)); }
      g.stroke();
    }
    drawGround(g, s, w, h);
    g.lineCap = "round";
    g.font = "normal " + Math.round(h / 24) + "px Selawik, Roboto, sans-serif"; g.textAlign = "center"; g.textBaseline = "middle";
    var road = S.tug && S.tug.road;
    if (road && road.length > 1) {                              // where the tug is taking the aircraft
      g.strokeStyle = PAL.accent; g.lineWidth = 4; g.beginPath();
      for (i = 0; i < road.length; i++) if (i) g.lineTo(X(road[i][0]), Y(road[i][1])); else g.moveTo(X(road[i][0]), Y(road[i][1]));
      g.stroke(); q = road[road.length - 1]; g.fillStyle = PAL.accent; g.beginPath(); g.arc(X(q[0]), Y(q[1]), 6, 0, 6.3); g.fill();
    }
    var ahead = S.tug && S.tug.trace;
    if (ahead && ahead.length > 1) {                            // where the arrows would take it from here
      g.save(); g.strokeStyle = PAL.accent; g.lineWidth = 2.5; if (g.setLineDash) g.setLineDash([6, 4]); g.beginPath();
      for (i = 0; i < ahead.length; i++) if (i) g.lineTo(X(ahead[i][0]), Y(ahead[i][1])); else g.moveTo(X(ahead[i][0]), Y(ahead[i][1]));
      g.stroke(); g.restore(); q = ahead[ahead.length - 1]; g.fillStyle = PAL.accent; g.beginPath(); g.arc(X(q[0]), Y(q[1]), 3.5, 0, 6.3); g.fill();
    }
    if (MAP.route && MAP.route.length > 1) {                    // GateFinder's taxi route
      g.strokeStyle = light ? "#1f8a62" : "#4fd1a1"; g.lineWidth = 3; g.beginPath();
      for (i = 0; i < MAP.route.length; i++) { q = MAP.route[i]; if (i) g.lineTo(X(q[0]), Y(q[1])); else g.moveTo(X(q[0]), Y(q[1])); }
      g.stroke();
    }
    for (i = 0, k = stand || S.hint.stand; k && span > 450 && i < MAP.stands.length; i++) if (MAP.stands[i].name === k) {       // closer in its name is green
      q = MAP.stands[i]; g.fillStyle = light ? "#1f8a62" : "#4fd1a1"; g.beginPath(); g.arc(X(q.x), Y(q.y), 4, 0, 6.3); g.fill();
    }
    if (aiming) {                                               // as far as it may go
      g.save(); g.strokeStyle = PAL.accent; g.lineWidth = 2; g.globalAlpha = 0.8; if (g.setLineDash) g.setLineDash([7, 5]);
      g.beginPath(); g.arc(X(own.x), Y(own.y), REACH * s, 0, 6.3); g.stroke(); g.globalAlpha = 0.07; g.fillStyle = PAL.accent; g.fill(); g.restore();
    }
    if (S.salute_at) {
      g.strokeStyle = light ? "#1479b0" : "#5cc8f5"; g.lineWidth = 2; g.beginPath(); g.arc(X(S.salute_at[0]), Y(S.salute_at[1]), Math.max(7, 25 * s), 0, 6.3); g.stroke();
    }
    if (S.scene && !S.walker) {                                 // an event with a place of its own
      g.strokeStyle = PAL.light ? "#c0392b" : "#ff7b6b"; g.lineWidth = 2; g.beginPath(); g.arc(X(S.scene.at[0]), Y(S.scene.at[1]), Math.max(7, 14 * s), 0, 6.3); g.stroke();
    }
    if (S.closed) for (i = 0; i < S.closed.length; i++) {        // closed by a real NOTAM: a small cross
      q = [X(S.closed[i].x), Y(S.closed[i].y), Math.max(4, 7 * s)];
      g.strokeStyle = light ? "#c46a00" : "#ffa53d"; g.lineWidth = 2.5; g.beginPath(); g.moveTo(q[0] - q[2], q[1] - q[2]); g.lineTo(q[0] + q[2], q[1] + q[2]); g.moveTo(q[0] + q[2], q[1] - q[2]); g.lineTo(q[0] - q[2], q[1] + q[2]); g.stroke();
    }
    if (S.placed) for (i = 0; i < S.placed.length; i++) {        // those that the pilot has put there, with their numbers
      q = S.placed[i]; k = turning && turning.id === q.id ? turning.to : q.hdg;
      if (q.turn) { k = k * Math.PI / 180; g.strokeStyle = light ? "#c46a00" : "#ffa53d"; g.lineWidth = 3; g.beginPath(); g.moveTo(X(q.x), Y(q.y)); g.lineTo(X(q.x) + Math.sin(k) * (Math.max(9, 16 * s) + 9), Y(q.y) - Math.cos(k) * (Math.max(9, 16 * s) + 9)); g.stroke(); }
      g.strokeStyle = light ? "#c46a00" : "#ffa53d"; g.lineWidth = 3; g.beginPath(); g.arc(X(q.x), Y(q.y), Math.max(9, 16 * s), 0, 6.3); g.stroke();
      g.fillStyle = g.strokeStyle; g.font = "bold 12px Selawik, sans-serif"; g.textAlign = "center"; g.textBaseline = "middle"; g.fillText(String(i + 1), X(q.x) + (/^(airliner|bizjet|prop)$/.test(q.kind) ? Math.max(9, 16 * s) + 8 : 0), Y(q.y)); g.textAlign = "left"; g.textBaseline = "alphabetic";
    }
    if (S.works) {                                              // a building site
      g.strokeStyle = light ? "#c46a00" : "#ffa53d"; g.lineWidth = 3; g.beginPath(); g.arc(X(S.works.x), Y(S.works.y), Math.max(7, 16 * s), 0, 6.3); g.stroke();
    }
    if (bare) for (i = 0; i < MAP.near.length; i++) {            // which way the nearest airports are
      q = MAP.near[i]; k = q.brg * Math.PI / 180;
      if (i && Math.cos(k - MAP.near[0].brg * Math.PI / 180) > 0.86 || i > 1 && Math.cos(k - MAP.near[1].brg * Math.PI / 180) > 0.86) continue;       // the same way as a nearer one
      var ex = Math.sin(k), ey = -Math.cos(k), m = Math.min((w / 2 - h / 9) / Math.max(0.01, Math.abs(ex)), (h / 2 - h / 16) / Math.max(0.01, Math.abs(ey)));
      g.fillStyle = PAL.muted; g.fillText(q.icao + " " + Math.max(1, Math.round(q.nm * 1.852)) + " km", w / 2 + ex * m, h / 2 + ey * m);
      m -= h / 9;
      g.beginPath(); g.moveTo(w / 2 + ex * (m + 7), h / 2 + ey * (m + 7)); g.lineTo(w / 2 + ex * m - ey * 5, h / 2 + ey * m + ex * 5); g.lineTo(w / 2 + ex * m + ey * 5, h / 2 + ey * m - ex * 5); g.closePath(); g.fill();
    }
    var E = S.evac && S.evac.at || [];                          // where the passengers wait
    g.fillStyle = light ? "#1f8a62" : "#4fd1a1";
    for (i = 0; i < E.length; i++) { g.beginPath(); g.arc(X(E[i][0]), Y(E[i][1]), Math.max(4, 5 * s), 0, 6.3); g.fill(); }
    a = own;
    var r = a.hdg * Math.PI / 180, P = function (f, rt) { return [X(a.x + Math.sin(r) * f + Math.cos(r) * rt), Y(a.y + Math.cos(r) * f - Math.sin(r) * rt)]; }, c = MAP.craft;
    g.fillStyle = PAL.accent;
    if (c.length * s > 12) {
      for (i = 0; i < 3; i++) {
        g.beginPath();
        for (k = 0; k < c.hull[i].length; k++) { q = P(c.hull[i][k][0], c.hull[i][k][1]); if (k) g.lineTo(q[0], q[1]); else g.moveTo(q[0], q[1]); }
        g.closePath(); g.fill();
      }
    } else { g.beginPath(); g.arc(X(a.x), Y(a.y), 5, 0, 6.3); g.fill(); }
    for (i = 0, k = S.strangers || [], g.beginPath(); i < k.length; i++) {       // the other aircraft of an event, in its red
      r = k[i].hdg * Math.PI / 180;
      outline(g, { x: X(k[i].x), y: Y(k[i].y), sn: Math.sin(r), cs: Math.cos(r), w: Math.max(s, 13 / k[i].len), L: k[i].len / 2, W: k[i].span / 2 });
    }
    if (k.length) { g.fillStyle = light ? "#c0392b" : "#ff7b6b"; g.strokeStyle = light ? "#39435a" : "#05101a"; g.lineWidth = 1; g.fill(); g.stroke(); }
    if (S.walker) {                                             // the passenger on the apron
      g.fillStyle = g.strokeStyle = light ? "#c0392b" : "#ff7b6b"; g.lineWidth = 2;
      g.beginPath(); g.arc(X(S.walker.x), Y(S.walker.y), 3, 0, 6.3); g.fill(); g.beginPath(); g.arc(X(S.walker.x), Y(S.walker.y), 9, 0, 6.3); g.stroke();
    }
    drawOthers(g, X, Y, s, light);
    var H = S.rescue ? S.rescue.boats.concat(S.rescue.search, S.rescue.medical) : [];
    if (S.others && S.others.fly) H = H.concat(S.others.fly);      // and those at another aircraft
    for (i = 0; i < H.length; i++) if (H[i].x !== undefined) {
      g.beginPath(); g.arc(X(H[i].x), Y(H[i].y), 5, 0, 7); g.fillStyle = S.rescue && i < S.rescue.boats.length ? "#ff8a3c" : "#f5c542"; g.strokeStyle = light ? "#39435a" : "#05101a"; g.lineWidth = 1.5; g.fill(); g.stroke();
    }
    for (i = 0; i < S.units.length; i++) {
      q = S.units[i]; k = q.hdg * Math.PI / 180;
      var L = Math.max(5, 4.5 * s), W = Math.max(3, 1.5 * s), x = X(q.x), y = Y(q.y), sn = Math.sin(k), cs = Math.cos(k);
      g.fillStyle = COLOURS[q.kind]; g.strokeStyle = light ? "#39435a" : "#05101a"; g.lineWidth = 1;
      if (q.id === sel && q.to) {                                 // where it is going
        g.save(); g.strokeStyle = PAL.accent; g.lineWidth = 1.5; g.globalAlpha = 0.6; g.beginPath(); g.moveTo(x, y); g.lineTo(X(q.to[0]), Y(q.to[1])); g.stroke();
        g.beginPath(); g.arc(X(q.to[0]), Y(q.to[1]), 4, 0, 6.3); g.stroke(); g.restore();
      }
      if (q.id === sel) { g.save(); g.strokeStyle = PAL.accent; g.lineWidth = 2.5; g.beginPath(); g.arc(x, y, L + 6, 0, 6.3); g.stroke(); g.restore(); }
      g.beginPath();
      g.moveTo(x + sn * L, y - cs * L); g.lineTo(x + cs * W - sn * L, y + sn * W + cs * L); g.lineTo(x - cs * W - sn * L, y - sn * W + cs * L);
      g.closePath(); g.fill(); g.stroke();
    }
    text("em-map-hint", aiming ? (missed ? "Too far: tap inside the ring" : "Tap a place inside the ring") : picking ? (/^taxi:/.test(picking) ? "Tap a taxiway or a stand to taxi to" : PUT[picking] || "Tap where it should be") : road && road.length > 1 ? "Thick line: the way of the tug" : MAP.route && MAP.route.length > 1 ? "Green: your route from GateFinder" : S.walker ? "Red: a passenger on the apron. " + S.walker.what : S.works ? "Orange ring: " + S.works.what : S.scene ? "Red ring: " + S.scene.what : E.length ? "Green: where the passengers wait" :
      (bare ? "One square: " + STEP + " m" + (S.units.length ? ", " : "") : "") + (S.units.length ? S.units.length + (S.units.length > 1 ? " vehicles" : " vehicle") + (bare || sel ? "" : S.units.length > 1 ? ": tap one to select it" : ": tap it to select it") : ""));
    return true;
  }

  // ------------------------------------------------------------ layout: icon and card
  /* the card opens towards the side that has room for it. Locked, it stays on the side where it is now, wherever the icon goes (as in Clearway) */
  var locked = null;                                             // null, or { right: bool, down: bool }
  function direction() {
    if (locked) return locked;
    var b = el("em-bubble"), s = b.offsetWidth || 48;
    return { right: b.offsetLeft + s + 12 + el("em-card").offsetWidth <= window.innerWidth - 6, down: b.offsetTop + s / 2 <= window.innerHeight / 2 };
  }
  function lockShown() { el("em-lock").classList.toggle("on", !!locked); el("em-lock").title = locked ? "It always opens on this side of the icon (click to unlock)" : "Lock where the card opens"; }
  function place(x, y, persist) {
    if (WEB) return;
    var b = el("em-bubble"), c = el("em-card"), W = window.innerWidth, H = window.innerHeight, s = b.offsetWidth || 48;
    x = Math.max(0, Math.min(W - s, x)); y = Math.max(0, Math.min(H - s, y));
    b.style.left = x + "px"; b.style.top = y + "px";
    if (persist) save("MSFSEM_POS", { x: x / W, y: y / H });
    if (peek && !open) placePeek();
    if (!open) return;
    var cw = c.offsetWidth, ch = c.offsetHeight, d = direction();
    c.style.left = Math.max(6, Math.min(W - cw - 6, d.right ? x + s + 12 : x - cw - 12)) + "px";
    c.style.top = Math.max(6, Math.min(H - ch - 6, d.down ? y : y + s - ch)) + "px";      // icon low on the screen: the card grows upwards from it
  }
  function replace() { var b = el("em-bubble"); place(b.offsetLeft, b.offsetTop, false); }
  function scale() {
    if (WEB) { el("em-root").style.fontSize = 15 * (LOOK && LOOK.scale || 100) / 100 + "px"; return; }
    el("em-root").style.fontSize = (13 * (LOOK && LOOK.scale || 100) / 100 * (window.innerHeight || 1080) / 1080) + "px";
    el("em-scroll").style.maxHeight = Math.round(window.innerHeight * 0.6 - 6 * parseFloat(el("em-root").style.fontSize)) + "px";
    var p = load("MSFSEM_POS", null) || { x: 0.03, y: 0.36 };
    place(p.x * window.innerWidth, p.y * window.innerHeight, false);
  }
  function openPage(view) { if (WEB) location.href = "/settings" + (view ? "#" + view : ""); else act({ cmd: "page", view: view }); }
  function toggle() {
    if (WEB) return;
    open = !open;
    if (!found) { found = true; save("MSFSEM_FOUND", 1); }
    if (!open) fold = {};                                        // everything folded again the next time
    show(el("em-card"), open);
    careful("toggle", render); careful("place", replace); poll();
    if (open) setTimeout(function () { if (open) seeCard(); }, 500); else tell("card closed", "");
  }
  function seeCard() {                                           // is it really in front of the user?
    var c = el("em-card"), q = c.getBoundingClientRect(), s = getComputedStyle(c), W = window.innerWidth, H = window.innerHeight, frame = document.querySelector("ingame-ui");
    var good = q.width > 50 && q.height > 50 && q.left < W - 40 && q.right > 40 && q.top < H - 40 && q.bottom > 40 && s.display !== "none" && s.visibility !== "hidden" && +s.opacity > 0.05;
    tell(good ? "card visible" : "card NOT visible", Math.round(q.width) + "x" + Math.round(q.height) + " at " + Math.round(q.left) + "," + Math.round(q.top) + " in " + W + "x" + H + ", " + s.display + ", " + s.visibility + ", opacity " + s.opacity +
      ", letters " + s.fontSize + ", frame " + (frame ? frame.offsetWidth + "x" + frame.offsetHeight + " " + frame.className : "none") + ", tab " + tab + ", program " + (S ? "answers" : "does not answer"));
  }
  function setTab(t) {
    if (t !== tab && document.activeElement === el("em-ev-in")) el("em-ev-in").blur();
    if (t !== tab) { el("em-scroll").scrollTop = 0; if (WEB) window.scrollTo(0, 0); }
    tab = t;
    if (t !== "map") picking = false, aiming = 0;
    if (t === "events" && S && S.events.unseen) act({ cmd: "event", do: "seen" });
    var p = document.querySelectorAll(".em-pane"), b = el("em-tabs").children, i;
    for (i = 0; i < p.length; i++) show(p[i], p[i].getAttribute("data-pane") === t);
    for (i = 0; i < b.length; i++) b[i].classList.toggle("on", b[i].getAttribute("data-tab") === t);
    el("em-gear").classList.toggle("on", t === "settings");
    render(); replace(); poll();
  }
  function drag(handle, click) {
    handle.addEventListener("mousedown", function (e) {
      if (e.button !== 0 || handle.id === "em-head" && (pick(e.target, "data-tab") || /em-icon-btn/.test((e.target.className && e.target.className.baseVal === undefined ? e.target.className : "svg") + " " + ((e.target.parentNode || {}).className || "")))) return;
      var b = el("em-bubble"), x0 = e.clientX, y0 = e.clientY, bx = b.offsetLeft, by = b.offsetTop, moved = false, cap = el("em-capture");
      cap.classList.add("on");
      if (click) tell("icon pressed", x0 + "," + y0);
      function move(ev) {
        if (!moved && Math.abs(ev.clientX - x0) + Math.abs(ev.clientY - y0) < 5) return;
        moved = true;
        place(bx + ev.clientX - x0, by + ev.clientY - y0, false);
      }
      function up() {
        cap.classList.remove("on");
        document.removeEventListener("mousemove", move); document.removeEventListener("mouseup", up);
        if (moved) { place(b.offsetLeft, b.offsetTop, true); if (click) tell("icon moved", "to " + b.offsetLeft + "," + b.offsetTop); } else if (click) click();
      }
      document.addEventListener("mousemove", move); document.addEventListener("mouseup", up);
      e.preventDefault();
    });
  }

  function mapMouse() {                                          // drag to move, wheel to zoom, tap to pick a place
    var box = el("em-mapbox");
    box.addEventListener("mousedown", function (e) {
      if (e.button !== 0 || !view) return;
      var x0 = e.clientX, y0 = e.clientY, v = view, moved = false, b = box.getBoundingClientRect();
      function move(ev) {
        if (!moved && Math.abs(ev.clientX - x0) + Math.abs(ev.clientY - y0) < 5) return;
        moved = true;
        pan = { x: v.x - (ev.clientX - x0) / v.s, y: v.y + (ev.clientY - y0) / v.s }; moving = Date.now();
        slide(pan.x, pan.y, v.s);
      }
      function up() {
        document.removeEventListener("mousemove", move); document.removeEventListener("mouseup", up);
        if (moved) return;
        if (aiming) {
          var px = v.x + (x0 - b.left - v.w / 2) / v.s, py = v.y - (y0 - b.top - v.h / 2) / v.s, dx = px - S.aircraft.x, dy = py - S.aircraft.y;
          missed = dx * dx + dy * dy > REACH * REACH;
          if (!missed) { act({ cmd: "unit", id: aiming, "do": "move", at: [px, py] }); aiming = 0; }
          render(); return;
        }
        var car = !picking && selectAt(x0 - b.left, y0 - b.top), hit = picking || car ? null : planeAt(x0 - b.left, y0 - b.top);
        if (!picking) { if (!car) sel = 0; render(); replace(); }
        if (hit) act({ cmd: "other", id: hit.id });
        if (!picking) { gate = car || hit ? "" : gateAt(x0 - b.left, y0 - b.top); if (gate) { stand = gate; group = null; } render(); return; }
        var at = [v.x + (x0 - b.left - v.w / 2) / v.s, v.y - (y0 - b.top - v.h / 2) / v.s];
        if (/^taxi:/.test(picking)) act({ cmd: "works", order: +picking.slice(5), "do": "taxi", at: at });
        else act(picking === "salute" || picking === "hand" ? { cmd: "salute", at: at, hand: picking === "hand" } : { cmd: "works", at: at, kind: picking });
        picking = false; render();
      }
      document.addEventListener("mousemove", move); document.addEventListener("mouseup", up);
      e.preventDefault();
    });
    box.addEventListener("wheel", function (e) {
      zoomBy(e.deltaY < 0 ? 1 : -1);
      remember(); e.preventDefault(); e.stopPropagation();
    });
  }

  // ------------------------------------------------------------ start
  var started = false;
  function start() {
    if (started) return;
    started = true;
    if (!found) el("em-bubble").classList.remove("idle");
    if (WEB) {
      document.documentElement.classList.add("em-web"); open = true; show(el("em-card"), true); applyLook();
      text("em-page", "Open all settings");
      document.addEventListener("visibilitychange", function () { if (!document.hidden) poll(); });
    } else { drag(el("em-bubble"), toggle); drag(el("em-head"), null); }
    tap(el("em-close"), toggle);
    tap(el("em-gear"), function () { setTab(tab !== "settings" ? "settings" : full() ? "dispatch" : "events"); });
    tap(el("em-hush"), function () { if (S) act({ cmd: "event", do: "pause", on: !S.events.paused }); });
    tap(el("em-lock"), function () { locked = locked ? null : direction(); save("MSFSEM_LOCK", locked); lockShown(); replace(); });
    tap(el("em-tabs"), function (e) { var t = pick(e.target, "data-tab"); if (t) setTab(t); });
    tap(el("em-card"), function (e) {
      var v, p, t = e.target;
      if ((v = pick(t, "data-cars"))) { if (v === "show") openPage("setup"); else { if (v === "later") prefs.remade = S.version; else prefs.nocars = 1; remember(); render(); replace(); } }
      else if (pick(t, "data-all")) {
        p = pick(t, "data-all") === "0";                          // only the numbers: "Dispatch now" sends them, the arrows call them back
        if (el(p ? "em-zero" : "em-all").classList.contains("off")) return;
        add = p ? none() : everyone(S.who && S.others.may && S.others.may.kinds && S.others.may.kinds[mode]); added = {};
        fold.units = false; render(); replace();
      }
      else if ((v = pick(t, "data-one"))) order(v);
      else if ((v = pick(t, "data-put"))) { picking = picking === v ? false : v; aiming = 0; if (picking) zoom = Math.min(zoom, 4); render(); }
      else if ((v = pick(t, "data-order"))) {
      p = +pick(t, "data-id");
      if (v === "taxi") { picking = picking === "taxi:" + p ? false : "taxi:" + p; aiming = 0; render(); }
      else act({ cmd: "works", order: p, "do": v });
    }
    else if ((v = pick(t, "data-fight"))) act({ cmd: "fire", send: v });
      else if ((v = pick(t, "data-unput")) !== null && v !== undefined && v !== "") act({ cmd: "works", remove: +v });
      else if ((v = pick(t, "data-spray"))) act(v === "home" ? { cmd: "salute", home: true } : { cmd: "salute", spray: v === "1" });
      else if ((v = pick(t, "data-sec"))) { fold[v] = !folded(v); render(); replace(); }
      else if ((v = pick(t, "data-drop"))) act({ cmd: "other", do: "drop", id: +v });
      else if ((v = pick(t, "data-other"))) { p = around(+v); if (!p || !p.why) { pan = null; act({ cmd: "other", id: +v }); } }
      else if ((v = pick(t, "data-allow"))) act(v.slice(0, 2) === "k:" ? { cmd: "allow", kind: v.slice(2) } : { cmd: "allow", id: +v });
    else if ((v = pick(t, "data-offkind"))) { if (add[v] < 0) add[v] = 0; act({ cmd: "dismiss", kind: v }); late[v] = [0, Date.now(), true]; render(); }
    else if ((v = pick(t, "data-vehs"))) { kinds_[v] = !kinds_[v]; render(); replace(); }
else if ((v = pick(t, "data-off"))) {
        for (p = 0; p < S.units.length; p++) if (S.units[p].id === +v && add[S.units[p].kind] < 0) add[S.units[p].kind]++;          // one of those that were to go
        act({ cmd: "dismiss", id: +v });
      }
      else if ((v = pick(t, "data-rhome"))) { p = v.split(":"); act({ cmd: "rescue", go: "home", who: p[0], i: p.length > 1 ? +p[1] : null }); }
      else if ((v = pick(t, "data-jstop"))) act({ cmd: "medical_stop", id: +v });
      else if ((v = pick(t, "data-jdoor"))) act({ cmd: "door" });
      else if ((v = pick(t, "data-jgo"))) act({ cmd: "door_go", id: +v });
      else if (pick(t, "data-keep")) act({ cmd: "keep" });
      else if ((v = pick(t, "data-exit")) !== null) { medExit = v; render(); }
      else if ((v = pick(t, "data-crew"))) {
        if (!S.aircraft || !S.aircraft.stopped || !S.airport) return;
        v = v.split(":");
        if (nobody(v[0])) { ask[v[0]] = Math.max(0, Math.min(PEOPLE, ask[v[0]] + +v[1])); render(); replace(); return; }        // nobody is out: first the word
        p = people(); p = { engineer: p.engineer, ops: p.ops };
        v[1] = Math.max(0, Math.min(PEOPLE, p[v[0]] + +v[1]));
        if (v[1] !== p[v[0]]) { p[v[0]] = v[1]; inspect(p); render(); replace(); }
      }
      else if ((v = pick(t, "data-look"))) {
        if (v === "all") looks = { all: looks.all ? 0 : 1, cockpit: looks.cockpit };
        else { looks[v] = looks[v] ? 0 : 1; if (v !== "cockpit") looks.all = 0; }
        if (S.survey && people().engineer) inspect(people());      // they are at it: these parts from now on
        render();
      }
      else if ((v = pick(t, "data-arr"))) { arrAt = v; arrTime = 0; render(); }
      else if ((v = pick(t, "data-wrwy")) !== null) waitAt("runway", v);
      else if ((v = pick(t, "data-wgate")) !== null) { if (!v) arrGroup = ""; waitAt("stand", v); }
      else if ((v = pick(t, "data-wgroup"))) { arrGroup = v; arrPage = 0; render(); replace(); }
      else if ((v = pick(t, "data-wpage"))) { arrPage += +v; render(); replace(); }
      else if (pick(t, "data-older")) { allTalk = !allTalk; render(); replace(); }
      else if (pick(t, "data-hist")) openPage("history");
      else if ((v = pick(t, "data-mode"))) { mode = v; remember(); render(); replace(); }
      else if ((v = pick(t, "data-runway"))) { runway = v; render(); }
      else if ((v = pick(t, "data-stop"))) { stopHere = v === "1"; if (landing) act({ cmd: "stopping", on: stopHere }); render(); replace(); }
      else if ((v = pick(t, "data-wstop"))) { waitAt("stop", v === "1"); replace(); }
      else if ((v = pick(t, "data-stand"))) { stand = v; render(); }
      else if ((v = pick(t, "data-group"))) { group = v; page = 0; render(); replace(); }
      else if ((v = pick(t, "data-stand-page"))) { page += +v; render(); }
      else if ((v = pick(t, "data-unit"))) { p = v.split(":"); add[p[0]] = Math.max(-(soon()[p[0]] || 0), (add[p[0]] || 0) + (+p[1] > 0 && wanted() >= MOST ? 0 : +p[1])); render(); }
      else if ((v = pick(t, "data-more"))) {
        if (!lit(t)) return;
        p = {}; p[v] = add[v];
        act({ cmd: "more", where: mode, runway: runway || nearestRunway(), stand: stand, units: p, stop: mode === "runway" && !S.who ? stopHere : null });
        p = {}; p[v] = (soon()[v] || 0) + add[v]; sent(p); render();
      }
      else if ((v = pick(t, "data-recall"))) {                  // the number was lowered: as many as it was lowered by; else all of them
        if (!lit(t)) return;
        var out_ = soon()[v] || 0, less = add[v] < 0 ? Math.min(out_, -add[v]) : out_;
        act(less < out_ ? { cmd: "dismiss", kind: v, count: less } : { cmd: "dismiss", kind: v });
        late[v] = [out_ - less, Date.now(), true]; add[v] = added[v] = 0; render();
      }
      else if ((v = pick(t, "data-aim"))) {
        p = S.hoses.hasOwnProperty(v);
        if (p || burns(v) || armed && armed.t === v && Date.now() - armed.at < 5000) { armed = null; act({ cmd: "hose", target: v, on: !p }); }
        else armed = { t: v, at: Date.now() };
        render();
      }
      else if ((v = pick(t, "data-smoke"))) { v = v.split(":"); p = { cmd: "fire", target: v[0], on: true }; if (v[1] === "thick") p.thick = v[2] === "1"; else p.part = v[2]; act(p); }
      else if ((v = pick(t, "data-fire"))) act({ cmd: "fire", target: v, on: !(S && S.fires && S.fires[v] && !S.fires[v].out) });
      else if ((v = pick(t, "data-eside"))) { evSide = v; render(); }
      else if ((v = pick(t, "data-place"))) { place_ = v; render(); }
      else if ((v = pick(t, "data-who"))) { medWho = v; render(); replace(); }
      else if ((v = pick(t, "data-cuffs"))) { medCuffs = +v; render(); }
      else if ((v = pick(t, "data-vol"))) act({ cmd: "config", volume: S.config.volume + +v });
      else if ((v = pick(t, "data-siren"))) act({ cmd: "config", siren: S.config.siren + +v });
      else if ((v = pick(t, "data-talk"))) act({ cmd: "config", talk: S.config.talk + +v });
      else if ((v = pick(t, "data-rate"))) { if (v !== "custom") act({ cmd: "event", do: "rate", rate: v }); }
      else if ((v = pick(t, "data-pct"))) act({ cmd: "event", do: "rate", pct: LADDER[Math.max(0, Math.min(LADDER.length - 1, LADDER.indexOf(S.events.pct) + +v))] });
      else if ((v = pick(t, "data-evglass"))) { evCat = ""; evAll = false; el("em-ev-in").value = ""; look(evFind === null ? "" : null); if (evFind !== null) el("em-ev-in").focus(); else el("em-ev-in").blur(); }
      else if ((v = pick(t, "data-evcat")) !== null) { if (!v || stories(v).length) { evCat = v; evAll = pick(t, "data-evall") !== null; evId = ""; evPage = 0; render(); replace(); } }
      else if ((v = pick(t, "data-evsev"))) {
        p = (S.events.off_sev || []).slice(); v = +v;
        if (p.indexOf(v) >= 0) p.splice(p.indexOf(v), 1); else p.push(v);         // without any of the three the rate goes to "off", see set_off() in events.py
        act({ cmd: "event", do: "pick", sev: p }); S.events.off_sev = p; if (p.length > 2) S.events.rate = "off"; render(); replace();
      }
      else if ((v = pick(t, "data-evpart"))) {
        if (evParts.indexOf(v) >= 0) evParts = evParts.replace(v, ""); else if (partsOf(stories(evCat, evId)).indexOf(v) >= 0) { evParts += v; evWhen = ""; }
        render(); replace();
      }
      else if ((v = pick(t, "data-unplan"))) { act({ cmd: "event", do: "cancel", n: +v || null }); S.events.planned = +v ? S.events.planned.filter(function (q) { return q.n !== +v; }) : []; render(); replace(); }
      else if ((v = pick(t, "data-evid")) !== null) { evId = v; render(); }
      else if ((v = pick(t, "data-evmore"))) { p = Math.ceil((evFind !== null ? FOUND : stories(evCat)).length / 9); evPage = (evPage + +v + p) % p; render(); replace(); }
      else if ((v = pick(t, "data-evwhen"))) { evWhen = v; evParts = ""; render(); replace(); }
      else if ((v = pick(t, "data-evmin"))) { evMin = Math.max(1, Math.min(600, evMin === 1 && +v === 10 ? 10 : evMin + +v)); render(); }
      else if ((v = pick(t, "data-evmany"))) { evMany = Math.max(1, Math.min(5, evMany + +v)); render(); }
      else if (why(pick(t, "data-why"))) return;
      else if ((v = pick(t, "data-answer"))) act({ cmd: "event", do: "answer", i: +v });
      else if ((v = pick(t, "data-ev"))) {
        if (v === "report") { asking = S.events.active.n; render(); }
        else if (v === "again") act({ cmd: "voice", do: "again" });
        else if (v === "fetch") { medKey = ""; fold.med = false; setTab("medical"); }
        else if (v !== "help" || !S.events.active.asked) act({ cmd: "event", do: v });
      }
  else if ((v = pick(t, "data-jets"))) { jets.n = Math.max(1, Math.min(most(), jets.n + +v)); render(); }
      else if ((v = pick(t, "data-jhow"))) { jets.form = v === "friendly" ? jets.form || jets.last : ""; jets.n = Math.min(jets.n, most()); flyJets(); }
      else if ((v = pick(t, "data-jform"))) { jets.form = jets.last = v; flyJets(); }
      else if ((v = pick(t, "data-tint"))) { gridOpen = box !== v && gridOpen; box = box === v ? "" : v; render(); replace(); }
      else if ((v = pick(t, "data-palette"))) { gridOpen = !gridOpen; render(); replace(); }
      else if ((v = pick(t, "data-shade"))) paintSmoke(v);
      else if ((v = pick(t, "data-resc"))) { p = v.split(":"); resc[p[0]] = Math.max(0, Math.min(+p[2], resc[p[0]] + +p[1])); render(); }
      else if ((v = pick(t, "data-med"))) { medN = Math.max(medItems ? 0 : 1, Math.min(4, medN + +v)); render(); }
    else if ((v = pick(t, "data-item"))) { medItems = Math.max(0, Math.min(3, medItems + +v)); if (!medItems && !medN) medN = 1; render(); }
      else if ((v = pick(t, "data-how"))) { medHow = v; render(); replace(); }
      else if ((v = pick(t, "data-spotkey"))) { spot_ = v; renderSpots(); }
    else if ((v = pick(t, "data-door"))) { door_ = v; renderSlides(); }
    else if ((v = pick(t, "data-spot"))) { p = v.split(":"); v = { cmd: "spot", target: spot_ }; v[p[0]] = +p[1]; act(v); }
    else if ((v = pick(t, "data-slide"))) { p = v.split(":"); v = { cmd: "slide", door: door_ }; v[p[0]] = +p[1]; act(v); }
    else if ((v = pick(t, "data-tune"))) { p = v.split(":"); v = { cmd: "tune" }; v[p[0]] = +p[1]; act(v); }
      else if ((v = pick(t, "data-zoom"))) { zoomBy(+v); remember(); render(); }
      else if ((v = pick(t, "data-sw"))) { p = { cmd: "config" }; p[v] = !S.config[v]; act(p); }
      else if ((v = pick(t, "data-scale"))) sendLook({ scale: LOOK.scale + +v });
    });
    tap(el("em-theme"), function (e) { var v = pick(e.target, "data-v"); if (v) sendLook({ theme: v }); });
    tap(el("em-page"), function () { openPage(""); });
    tap(el("em-go"), function () {
      if (!S || el("em-go").classList.contains("off")) return;
      act({ cmd: "dispatch", where: mode, runway: runway || nearestRunway(), stand: stand, units: chosen(true), stop: mode === "runway" && !S.who ? stopHere : null });
      sent(chosen(true)); render();
    });
    tap(el("em-rescue-go"), function () { if (S && !el("em-rescue-go").classList.contains("off")) callRescue(); });
    tap(el("em-rescue-home"), function () { act({ cmd: "rescue", go: "home" }); });
    tap(el("em-follow"), function () { act({ cmd: "follow" }); });
    tap(el("em-form"), function () { act({ cmd: "form" }); });
    tap(el("em-jet-go"), function () { if (S && S.jetway && !el("em-jet-go").classList.contains("off")) act({ cmd: "jetway" }); });
    tap(el("em-dismiss"), function () { act({ cmd: "dismiss" }); });
  el("em-put-list").addEventListener("mousedown", turnStart);
  tap(el("em-mg-send"), function () { mode = "gate"; remember(); setTab("dispatch"); });
  tap(el("em-mg-tow"), function () { if (!el("em-mg-tow").classList.contains("off")) act({ cmd: "tug", "do": "home", to: gate }); });
  tap(el("em-s-show"), function () { act({ cmd: "fire", target: spot_, on: !burns(spot_) }); });
    tap(el("em-clear"), function () { act({ cmd: "clear" }); });
    tap(el("em-salute"), function () {
      if (S && S.salute) act({ cmd: "water_off" });
      else if (place_ === "map") { setTab("map"); picking = "salute"; zoom = Math.min(zoom, 4); render(); }
      else act({ cmd: "salute", where: place_ });
    });
    tap(el("em-center"), function () { pan = null; render(); });
    tap(el("em-ev-go"), function () {
      if (!S || !evWhen && !evParts) return;
      act({ cmd: "event", do: "plan", when: evWhen === "own" ? evMin : evWhen || evParts, exact: evWhen === "own", many: evMany, cat: evCat, id: evId || null });
      if (evWhen !== "now") { evWhen = evParts = ""; evMany = 1; render(); replace(); }         // a second tap does not plan it twice, nor start one now
    });
    el("em-peek").addEventListener("wheel", wheel); el("em-event").addEventListener("wheel", wheel);
    tap(el("em-peek"), function (e) {
      if (/^em-(talk|lines|said)\b/.test(String(e.target.className))) return;            // beside the letters: there the box is only for the mouse wheel
      var v = pick(e.target, "data-answer"), a = S && S.events.active, t = e.target;
      if (steering()) while (t && t !== this) { if (t.classList.contains("em-tugpad")) return; t = t.parentNode; }          // an arrow, or just beside one
      if (v !== null) { peek = { mode: "hand", key: talkKey(a) }; peekSeen = peek.key; armPeek(); act({ cmd: "event", do: "answer", i: +v }); return; }
      if (pick(e.target, "data-why") !== null) { armPeek(); why(pick(e.target, "data-why")); return; }
      if ((v = pick(e.target, "data-ev"))) {
        if (v === "again") { armPeek(); act({ cmd: "voice", do: "again" }); return; }
        if (v === "report") { asking = a.n; peek = { mode: "hand", key: talkKey(a) }; peekSeen = peek.key; armPeek(); render(); return; }
        if (v === "stop") { peekSeen = talkKey(a); peek = null; peekHover = false; clearTimeout(peekTimer); } else { peek = { mode: "hand", key: talkKey(a) }; peekSeen = peek.key; armPeek(); }
        act({ cmd: "event", do: v }); render(); return;
      }
      if ((v = pick(e.target, "data-pk"))) {
        if (v === "choose") { closePeek(false); toggle(); fold.units = false; setTab("dispatch"); return; }
        if (v === "notnow") { closePeek(false); return; }
        if (v === "now") { act({ cmd: "dispatch", where: "now", units: chosen(true) }); sent(chosen(true)); }
        else if (v === "event") act({ cmd: "event", do: "plan", when: "now", cat: "", id: null });
        else if (v === "home") act({ cmd: "rescue", go: "home" });
        else if (v === "away" || v === "call") act({ cmd: "tug", "do": v });
        else act({ cmd: v });
        armPeek(); return;
      }
      closePeek(false); toggle();
      setTab(a || !full() ? "events" : S && S.medical ? "medical" : "dispatch");
    });
    for (var x = ["em-tug-pad", "em-peek", "em-map-tug"], y = 0; y < 3; y++) { el(x[y]).addEventListener("mousedown", tugKey); el(x[y]).addEventListener("mouseleave", tugOff); }
    document.addEventListener("mouseup", tugOff);
    tap(el("em-jets-go"), function () { if (S && S.escort && !el("em-jets-go").classList.contains("off")) act({ cmd: "escort", many: jets.n, form: jets.form || "escort", colour: jets.form && jets.smoke || null }); });
  tap(el("em-jets-look"), function () { if (S && S.escort && S.escort.look) act({ cmd: "escort", "do": "look" }); });
  tap(el("em-jets-home"), function () { act({ cmd: "escort", "do": "home" }); });
  /* The keyboard, as in Clearway: while the search field has the cursor, the program keeps the letters from the simulator and hands them over (companion/keyhook.py). The simulator's own way (FOCUS_INPUT_FIELD) would pause
     the controllers. Outside the simulator the field gets its keys as usual. It lets go after 15 seconds without a key, with Esc, and when it is not on screen any more */
  var IN = el("em-ev-in"), keysOn = false, keysSeq = 0, keysIdle = 0, keysRun = 0;
  function letGo() { clearTimeout(keysIdle); if (document.activeElement === IN) IN.blur(); }
  function typing() { clearTimeout(keysIdle); keysIdle = setTimeout(letGo, 15000); }
  var fixed = null;                                              // where a selection with Shift began
  function wordLeft(v, p) { while (p > 0 && v.charAt(p - 1) === " ") p--; while (p > 0 && v.charAt(p - 1) !== " ") p--; return p; }
  function wordRight(v, p) { while (p < v.length && v.charAt(p) !== " ") p++; while (p < v.length && v.charAt(p) === " ") p++; return p; }
  function typed(e) {
    var v = IN.value, a = IN.selectionStart, b = IN.selectionEnd, t = null, p, f;
    if (e.k === "Escape" || e.k === "Enter") return letGo();
    typing();
    if (e.t === "text") t = e.s.replace(/[\r\n\t]+/g, " ");
    else if (e.k === "Backspace") { t = ""; if (a === b) a = e.ctrl ? wordLeft(v, a) : Math.max(0, a - 1); }
    else if (e.k === "Delete") { t = ""; if (a === b) b = e.ctrl ? wordRight(v, b) : Math.min(v.length, b + 1); }
    if (t !== null) {
      IN.value = (v.slice(0, a) + t + v.slice(b)).slice(0, 40); fixed = null;
      p = Math.min(a + t.length, IN.value.length); IN.setSelectionRange(p, p);
      if (IN.value !== v) look(IN.value);
      return;
    }
    if (e.k === "SelectAll") { fixed = null; return IN.setSelectionRange(0, v.length); }
    f = a;
    if (e.shift) { if (fixed !== null) f = fixed === a ? b : a; else { fixed = a; f = b; } }
    if (e.k === "ArrowLeft") p = !e.shift && a !== b ? a : e.ctrl ? wordLeft(v, f) : Math.max(0, f - 1);
    else if (e.k === "ArrowRight") p = !e.shift && a !== b ? b : e.ctrl ? wordRight(v, e.shift ? f : b) : Math.min(v.length, (e.shift ? f : b) + 1);
    else if (e.k === "Home") p = 0; else if (e.k === "End") p = v.length; else return;
    if (e.shift) IN.setSelectionRange(Math.min(fixed, p), Math.max(fixed, p)); else { fixed = null; IN.setSelectionRange(p, p); }
  }
  function keysNext(n) {
    if (n !== keysRun) return;
    if (document.activeElement !== IN || !IN.offsetWidth) { letGo(); return keys(false); }
    request("GET", "/api/keys?since=" + keysSeq, null, function (r) {
      if (n !== keysRun) return;
      if (!r) { keysOn = false; return; }                          // the program is gone: the simulator gives the keys to the field itself
      keysSeq = r.seq;
      for (var i = 0; i < r.events.length; i++) if (document.activeElement === IN) typed(r.events[i]);
      if (r.active) keysNext(n); else if (document.activeElement === IN) keys(true);
    });
  }
  function keys(on) {
    var n = ++keysRun;
    keysOn = on;
    request("POST", "/api/keys", { on: on }, function (r) { if (n === keysRun && r && r.active) { keysSeq = r.seq; keysNext(n); } });
  }
  /* a click anywhere else gives the keyboard back: beside the field, on another page, or in the cockpit. The simulator tells that one by itself, also for clicks in the panel, so those are left out */
  var pressed = 0, ui = document.querySelector("ingame-ui");
  document.addEventListener("mousedown", function (e) { pressed = Date.now(); if (e.target !== IN && !pick(e.target, "data-evglass")) letGo(); }, true);
  window.addEventListener("blur", letGo);
  document.addEventListener("visibilitychange", function () { if (document.hidden) letGo(); });
  if (ui) ui.addEventListener("panelInactive", letGo);
  if (window.Coherent && Coherent.on) try { Coherent.on("mousePressOutsideView", function () { setTimeout(function () { if (Date.now() - pressed > 250) letGo(); }, 30); }); } catch (e) { /* then after 15 seconds */ }
  var off = 0;
  IN.addEventListener("focus", function () { fixed = null; typing(); clearTimeout(off); if (!keysOn) keys(true); });
  IN.addEventListener("blur", function () { clearTimeout(keysIdle); clearTimeout(off); off = setTimeout(function () { if (document.activeElement !== IN && keysOn) keys(false); }, 120); });
  IN.addEventListener("input", function () { look(IN.value); typing(); });
  function own(e) {                                               // keys that reach the field itself: nobody else in the panel or the toolbar may act on them
    if (e.type === "keydown" && (e.key === "Escape" || e.key === "Enter" || e.keyCode === 27 || e.keyCode === 13)) { e.preventDefault(); letGo(); } else typing();
    e.stopPropagation();
  }
  IN.addEventListener("keydown", own); IN.addEventListener("keypress", own); IN.addEventListener("keyup", function (e) { e.stopPropagation(); });
  tap(el("em-tug-home"), function () { if (!el("em-tug-home").classList.contains("off")) act({ cmd: "tug", "do": "home" }); });
  function tugOther(e) {                                          // pressing it is enough: when the card is drawn again before the button is let go, there is no click (user, 2026-12-28: "make sure it registers")
    if (e.button || Date.now() - tugAsk.at < 700) return;
    if (el("em-tug-other").classList.contains("off")) return;
    tugAsk.at = Date.now(); tugAsk.to = "";
    if (mode === "gate" && stand && stand !== (S.aircraft || {}).stand) { tugAsk.to = stand; act({ cmd: "tug", "do": "home", to: stand }); render(); }
    else { mode = "gate"; remember(); render(); el("em-scroll").scrollTop = 0; replace(); }          // to the list
  }
  el("em-tug-other").addEventListener("mousedown", tugOther); tap(el("em-tug-other"), tugOther);
  tap(el("em-mt-away"), function () { act({ cmd: "tug", "do": "away" }); });
  tap(el("em-tug-go"), function () { act({ cmd: "tug", "do": S && S.tug && S.tug.step ? "away" : "call" }); });
    el("em-peek").addEventListener("mouseover", function () { peekHover = true; clearTimeout(peekTimer); });
    el("em-peek").addEventListener("mouseleave", function () { peekHover = false; armPeek(); });
    var kinds = ["mousedown", "mouseup", "contextmenu"], q;
    for (q = 0; q < 3; q++) {
      el("em-bubble").addEventListener(kinds[q], function (e) { rightClick(e, iconRight); });
      el("em-peek").addEventListener(kinds[q], function (e) { rightClick(e, function () { closePeek(true); }); });
    }
    el("em-scroll").addEventListener("wheel", function (e) {
      var p = el("em-scroll");
      if (p.scrollHeight - p.clientHeight < 3) return;
      p.scrollTop += (e.deltaY < 0 ? -1 : 1) * p.clientHeight * 0.18;
      scrollBar(); e.preventDefault();
    });
    mapMouse();
    tap(el("em-water-off"), function () { act({ cmd: "water_off" }); });
    tap(el("em-fire-off"), function () { act({ cmd: "fire", on: false }); });
  tap(el("em-s-back"), function () { act({ cmd: "spot", target: spot_, back: true }); });
  tap(el("em-d-back"), function () { act({ cmd: "slide", door: door_, back: true }); });
  tap(el("em-evac-rear-go"), function () { act({ cmd: "evacuate", rear: true }); });
    tap(el("em-smoke-go"), function () { act({ cmd: "evacuate", side: "auto" }); });
    tap(el("em-hold"), function () { act({ cmd: "door", cargo: true }); });
  tap(el("em-board"), function () {
      if (!S || el("em-board").classList.contains("off")) return;
      var J = S.jobs || [], i;
      for (i = 0; i < J.length; i++) if (J[i].who === "board") { setTab("medical"); return; }
      act({ cmd: "board", exit: medExit || null });
    });
    tap(el("em-look-yes"), function () {
      if (!S || !asked()) return;
      var P = people(), k, n = {};
      P = { engineer: P.engineer, ops: P.ops };
      for (k in ask) if (ask[k]) { P[k] = ask[k]; n[k] = Math.ceil(ask[k] / FIT); ask[k] = 0; }
      inspect(P, true); sent(n); render(); replace();
    });
    tap(el("em-look-go"), function () { crew = null; act({ cmd: "inspect", what: "stop" }); });
    tap(el("em-evac-go"), function () {
      if (!S || el("em-evac-go").classList.contains("off")) return;
      act(S.evac ? { cmd: "pack" } : { cmd: "evacuate", side: evSide });
    });
    tap(el("em-evac-bare"), function () {
      if (!S || S.evac || el("em-evac-bare").classList.contains("off")) return;
      act({ cmd: "evacuate", side: evSide, bare: true });
    });
    tap(el("em-med-go"), function () {
      if (!S || el("em-med-go").classList.contains("off")) return;
      act({ cmd: "medical", count: medN, items: medHow === "ground" && medWho === "medic" ? 0 : medItems, how: medHow, who: medWho, cuffs: medWho === "police" && !!medCuffs, exit: medExit || null });
      medItems = 0; medN = medN || 1;
    });
    window.addEventListener("resize", scale);
    locked = load("MSFSEM_LOCK", null); lockShown();
    document.addEventListener("dataStorageReady", function () { careful("settings", recall); });
    watchPaint(); scale(); setTimeout(function () { careful("settings", recall); scale(); }, 500); poll();
    /* MSFS 2024 forgets that it was open. When it was opened and closed is noted for MEOpener.js, which brings it back on the next flight. */
    var frame = document.querySelector("ingame-ui"), up = function () { save("MSFSEM_UP", Date.now()); };
    up();
    if (frame) {
      frame.addEventListener("panelActive", function () { up(); tell("shown by the toolbar", ""); });
      frame.addEventListener("panelInactive", function () { save("MSFSEM_SHUT", Date.now()); tell("hidden by the toolbar", ""); });
    }
    var bub = el("em-bubble"), first = function () { bub.removeEventListener("mouseover", first); tell("mouse on the icon", ""); };
    bub.addEventListener("mouseover", first);
    tell("started", "icon at " + bub.offsetLeft + "," + bub.offsetTop + ", size " + bub.offsetWidth + ", screen " + window.innerWidth + "x" + window.innerHeight + ", " + (found ? "clicked before" : "no saved settings so far"));
  }

  if (typeof TemplateElement !== "undefined" && window.customElements) {
    class MEPanel extends TemplateElement {
      connectedCallback() { var up = super.connectedCallback, me = this; careful("template", function () { up.call(me); }); careful("start", start); }
    }
    window.customElements.define("ingamepanel-msfs-emergency", MEPanel);
    if (typeof checkAutoload === "function") checkAutoload();
    setTimeout(function () { if (!started && el("em-root")) { tell("late start", "the simulator did not start it by itself"); careful("late start", start); } }, 8000);
  } else if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start);
  else start();
})();
