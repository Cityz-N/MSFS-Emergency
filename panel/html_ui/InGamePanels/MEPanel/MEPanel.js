/* MSFS Emergency panel. Talks to the companion on http://127.0.0.1:8802.
   ES5 on purpose: the sim's browser is old. No text fields, so the sim never loses its keyboard. */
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
  var HINTS = { runway: "Crews wait at the holding points along the runway, follow you when you land, and surround the aircraft when you stop.",
                gate: "Crews wait beside your stand and move in when you have parked.",
                now: "Taxiing: they catch up and follow you. Stopped: they surround the aircraft." };
  var THEIRS = { runway: "Crews wait at the holding points along the runway, follow it when it has landed, and surround it when it has parked.",
                 gate: "Crews wait beside its stand and move in when it has parked.",
                 now: "Taxiing: they catch up and follow it. Stopped: they surround it." };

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

  var S = null, MAP = null, mapKey = "", mapBusy = false, open = false, tab = "dispatch", lastError = 0, timer = null;
  var prefs = load("MSFSEM_PREFS", null) || {};
  var want = prefs.want || { crash: 1, engine: 1, ambulance: 1, police: 1, command: 0, ops: 0, bus: 0 };
  var mode = prefs.mode || "now", runway = null, stand = null, group = null, page = 0;
  var place_ = "ahead", picking = false, pan = null, medWho = "medic", medCuffs = 0, STORIES = null, evCat = "", evId = "", evPage = 0, evWhen = "now", evParts = "", allTalk = false, medKey = "";
  var found = !!(load("MSFSEM_FOUND", 0) || load("MSFSEM_POS", null) || load("MSFSEM_PREFS", null));     // the icon was clicked before: until then it does not fade, or new users miss it
  var peek = null, peekSeen = "", peekTimer = null, peekHover = false, lastRight = 0;     // peek: { mode: "news" or "hand", key }
  var LOOKS = [["all", "All the way round"], ["wheels", "Wheels"], ["brakes", "Brakes"], ["wing", "Wings"], ["flaps", "Flaps"], ["lights", "Lights"], ["doors", "Doors"], ["engine", "Engines"], ["belly", "Belly"], ["tail", "Tail"], ["cockpit", "Cockpit"]];
  var looks = { all: 1 }, lookers = { engineer: 1, ops: 1 };       // what is looked at, and who does it
  var medExit = "", ARR = null, arrAt = "", arrTime = 0, arrGroup = "", arrPage = 0;     // ARR: runways and stands where the services can wait
  var medN = 1, medItems = 0, medHow = "walk", zoom = prefs.zoom2 || 4, fold = {};                    // fold: the parts that were opened, until the panel is closed

  var MOST = 32;                              // vehicles at once, shared freely between the kinds
  /* those who can come here: airport vehicles do not leave the airport */
  function chosen() {
    var out = {}, i, k;
    for (i = 0; i < KINDS.length; i++) { k = KINDS[i][0]; if (want[k] && !(S && S.wild && (k === "ops" || k === "engineer" || k === "crash"))) out[k] = want[k]; }
    return out;
  }
  function wanted() { var n = 0, q = chosen(), k; for (k in q) n += q[k]; return n; }
  var known = found;                                              // the settings were there when the page was loaded
  /* MSFS 2020 only lets us read what was saved a moment after the page is loaded ("dataStorageReady"): then once more */
  function recall() {
    if (WEB || known) return;
    var p = load("MSFSEM_PREFS", null);
    if (!p && !load("MSFSEM_POS", null) && !load("MSFSEM_FOUND", 0)) return;
    known = found = true;
    if (p) { prefs = p; want = p.want || want; mode = p.mode || mode; zoom = p.zoom2 || zoom; }
    if (!S) LOOK = load("MSFSEM_LOOK", LOOK); else if (LOOK) save("MSFSEM_LOOK", LOOK);
    locked = load("MSFSEM_LOCK", null); lockShown();
    save("MSFSEM_UP", Date.now());
    tell("settings read", "a moment after the start");
    applyLook(); scale(); render();
  }
  function remember() { save("MSFSEM_PREFS", { want: want, mode: mode, zoom2: zoom, nocars: prefs.nocars, remade: prefs.remade }); }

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
  function applyLook() {
    if (S && S.look) LOOK = S.look;
    if (!LOOK || !LOOK.v) { el("em-root").className = "light"; if (WEB) document.body.style.backgroundColor = "#d9dfea"; return; }
    var c = LOOK.v, key = JSON.stringify(c) + LOOK.scale + LOOK.glass + LOOK.anim, tag = el("em-look-style"), back = c.grad ? mixHex(c.bg, c.bg2, 0.5) : c.bg;
    if (key === lookKey) return;
    var sized = lookKey && LOOK.scale !== applyLook.scale;
    lookKey = key; applyLook.scale = LOOK.scale;
    save("MSFSEM_LOOK", LOOK);
    if (!tag) { tag = document.createElement("style"); tag.id = "em-look-style"; document.head.appendChild(tag); }
    if (WEB) document.body.style.backgroundColor = mixHex(back, lum(back) > 0.4 ? "#6d7c99" : "#000000", lum(back) > 0.4 ? 0.16 : 0.35);
    var light = lum(back) > 0.4, soft = mixHex(c.box, c.text, 0.1), half = c.grad_size / 2, R = "#em-root.lk";
    PAL = { light: light, taxi: mixHex(c.box, c.text, 0.22), stand: mixHex(c.box, c.text, 0.1), road: mixHex(c.box, "#f5b14c", 0.3), runway: mixHex(c.box, c.text, 0.34),
            text: c.text, muted: mixHex(c.text, c.box, 0.35), accent: lum(c.accent) > lum(c.box) === lum(c.text) > lum(c.box) ? c.accent : c.text };
    tag.textContent = R + " { --bg: " + rgba(c.bg, c.alpha) + "; --surface: " + rgba(c.box, c.box_alpha) + "; --surface-2: " + rgba(soft, Math.max(0.12, c.box_alpha)) +
      "; --line: " + rgba(mixHex(c.box, c.text, 0.2), Math.max(0.3, c.box_alpha)) + "; --text: " + c.text + "; --muted: " + mixHex(mixHex(c.text, c.accent, 0.35), back, 0.05 + 0.2 * c.alpha) +
      "; --accent: " + c.accent + "; --accent-soft: " + rgba(c.accent, 0.18) + "; --on-accent: " + (lum(c.accent) > 0.3 ? "#0b1020" : "#ffffff") +
      "; --bubble: " + rgba(c.icon_bg, c.icon_alpha == null ? 1 : c.icon_alpha) + "; --bubble-line: " + mixHex(c.icon_bg, c.icon_fg, 0.35) + "; --glyph: " + c.icon_fg + "; --mapbg: " + rgba(c.box, Math.max(0.7, c.box_alpha)) + "; }\n" +
      R + " #em-bubble.idle { opacity: " + c.icon_idle + "; }\n" + R + " #em-bubble.idle:hover { opacity: 1; }\n" +
      (c.alpha < 0.6 ? R + " #em-card, " + R + " #em-peek { text-shadow: 0 0 0.25em " + back + ", 0 0 0.5em " + back + "; }\n" +
        R + " .em-btn.primary, " + R + " .em-seg-btn.on, " + R + " .em-chip.on { text-shadow: none; }\n" : "") +
      (c.grad ? R + " #em-card::before, " + R + " #em-peek::before { background-color: transparent; background-image: linear-gradient(" + c.grad_dir + "deg, " + rgba(c.bg, c.alpha) + " " + (50 - half) + "%, " +
        rgba(c.bg2, c.alpha) + " " + (50 + half) + "%); }\n" : "");
    el("em-root").className = (light ? "light" : "dark") + " lk" + (LOOK.glass ? " glass" : "") + (LOOK.anim ? " anim" : "");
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
  var began = false, run = 0;
  function poll() {
    clearTimeout(timer);
    request("GET", "/api/state" + (WEB ? "?by=web&see=" + (document.hidden ? 0 : 1) : "?see=" + (open || peek && peek.mode === "hand" ? 1 : 0)), null, function (r) {
      glide(S, r); S = r;
      if (r && r.run !== run) { if (run && window.rsLog) window.rsLog.again(); run = r.run; }
      if (!r) lastError = Date.now(); else checkMap();
      if (WEB && r && !began) { began = true; if (r.events.active) { setTab("events"); return; } }         // the page is often opened because somebody calls
      careful("render", render);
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
    var q = n.getBoundingClientRect(), c = boxOf(WIPES.card), m = q.right > q.left ? Math.ceil(0.6 * parseFloat(el("em-root").style.fontSize || 13)) : 0;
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
    if (!t || /^em-(wipe|capture)/.test(t.id || "")) return;
    if (m.type === "attributes") {
      now = t.getAttribute(m.attributeName);
      if (m.oldValue === now) return;                            // written again as it was: nothing to paint
      if (t === root) { n.icon = n.card = 8; return; }
    }
    if (up2(t, "em-bubble")) { n.icon = 4; return; }
    if (m.type === "attributes" && (t.id === "em-card" || t.id === "em-peek" || t.id === "em-scroll" || up2(t, "em-sbar") || moves(m.oldValue) !== moves(now))) { n.card = 8; return; }
    if (n.card === 8) return;
    if (t.tagName === "SPAN" && t.parentNode && t.parentNode.className === "em-veh") {          // the whole row: its name and its x are painted anew too
      if ((q = spotOf(t.parentNode))) nudge("spot", 4, q);
      return;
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
    b.classList.toggle("idle", found && !open && !news && !n && !(S && S.rescue && S.rescue.boats.concat(S.rescue.search, S.rescue.medical).length) && !(S && S.evac && S.evac.stage));
    b.classList.toggle("busy", n > 0);
    b.classList.toggle("error", !S && found);
    b.classList.toggle("alert", news);
    b.classList.toggle("s3", news && ev.sev === 3);
    show(el("em-tabdot"), !!ev);
    renderPeek(ev, news);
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
    text("em-phase", S && S.mission ? (S.mission.label ? S.mission.label + ": " : "") + (S.mission.says || (S.mission.phase === "onscene" && moving ? "Moving in" : S.who && S.mission.phase === "following" ? "Following it" : PHASES[S.mission.phase] || "")) : S && S.connected && S.aircraft && !full() ? S.events.place_name : "");
    var no = notice(), msg = !S ? "Start MSFS Emergency.exe, then wait a few seconds." : no && !(steering() && tab === "dispatch") ? no.text : "";
    show(el("em-notice"), !!msg);
    text("em-notice", msg);
    el("em-notice").classList.toggle("warn", !S || !!(no && no.kind === "warn"));
    if (!S) return;
    if (tab === "dispatch") renderDispatch();
    if (tab === "water") renderWater();
    if (tab === "medical") renderMedical();
    if (tab === "events") renderEvents();
    if (tab === "map") { renderAround(); drawMap(); }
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
    if (no || folded("around")) return;
    for (i = 0; i < O.list.length && l.length < 12; i++) {
      q = O.list[i];
      l.push(['<div class="em-veh plane' + (q.picked ? " on" : q.why ? " no" : "") + '" data-other="' + q.id + '"' + (q.why ? ' title="' + esc(q.why) + '"' : "") + '><i></i><div class="grow">' + esc(q.name) + (q.type && q.type !== q.name ? ", " + esc(q.type) : "") + "</div>",
        esc(q.how) + (/^On final/.test(q.how) ? "" : ", " + (q.nm < 0.3 ? "close by" : q.nm.toFixed(1) + " nm")), "<em>" + (O.at === q.id ? "Chosen" : q.picked ? "Choose" : q.why ? "" : "Pick") + "</em></div>"]);
    }
    rows(el("em-around"), l);
    text("em-around-hint", !O.list.length ? "Nobody within 5 miles." : "Pick one, here or on the map, and Dispatch, PAX and Fire / Water work for it. Up to three besides your own; they share the vehicles and people that there are for one.");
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
  function drawOthers(g, X, Y, s, light) {
    var O = S.others, l = O ? O.list.slice() : [], i, j, p, q, k, used = [], w, x, y, r, size = Math.round(view.h / 26), box, L, W, b, shape;
    if (!O) return;
    if (S.who && O.own) l.unshift({ id: 0, name: "You", x: O.own.x, y: O.own.y, hdg: O.own.hdg, len: O.own.len, span: O.own.span, picked: true });
    g.font = "normal " + size + "px Selawik, Roboto, sans-serif"; g.textAlign = "left"; g.textBaseline = "middle";
    for (i = 0; i < l.length; i++) {
      q = l[i]; x = X(q.x); y = Y(q.y);
      if (x < -20 || y < -20 || x > view.w + 20 || y > view.h + 20) continue;
      r = q.hdg * Math.PI / 180; w = Math.max(s, 13 / q.len);     // never too small to be tapped
      k = function (f, rt) { return [x + (Math.sin(r) * f + Math.cos(r) * rt) * w, y - (Math.cos(r) * f - Math.sin(r) * rt) * w]; };
      L = q.len / 2; W = q.span / 2; b = q.len * 0.05;
      shape = [[L, 0], [L * 0.8, b], [L * 0.2, b], [-L * 0.25, W], [-L * 0.42, W], [-L * 0.2, b], [-L * 0.75, b], [-L * 0.95, W * 0.36], [-L, W * 0.36], [-L * 0.9, 0]];
      g.beginPath();
      for (j = 0; j < shape.length; j++) { p = k(shape[j][0], shape[j][1]); if (j) g.lineTo(p[0], p[1]); else g.moveTo(p[0], p[1]); }
      for (j = shape.length - 1; j >= 0; j--) { p = k(shape[j][0], -shape[j][1]); g.lineTo(p[0], p[1]); }
      g.closePath();
      g.fillStyle = q.picked ? (light ? "#c27a10" : "#f5b14c") : q.why ? PAL.taxi : PAL.text; g.strokeStyle = light ? "#39435a" : "#05101a"; g.lineWidth = 1;
      if (!S.who || q.id !== S.who.id) { g.fill(); g.stroke(); }  // the chosen one is drawn already
      x += 5 + w * Math.max(Math.abs(Math.sin(r)) * L, Math.abs(Math.cos(r)) * W);
      box = [x, y - size * 0.6, x + q.name.length * size * 0.62, y + size * 0.6];
      for (j = 0, p = false; j < used.length; j++) if (box[0] < used[j][2] && box[2] > used[j][0] && box[1] < used[j][3] && box[3] > used[j][1]) p = true;
      if (p && !q.picked) continue;                               // names never on top of each other: closer in there is room
      used.push(box);
      g.fillStyle = q.picked ? (light ? "#8a5200" : "#f5b14c") : q.why ? PAL.muted : PAL.text; g.fillText(q.name, x, y);
    }
    for (i = 0; i < O.units.length; i++) { q = O.units[i]; g.beginPath(); g.arc(X(q.x), Y(q.y), Math.max(2.5, 1.8 * s), 0, 6.3); g.fillStyle = COLOURS[q.kind]; g.fill(); }
    g.textAlign = "center";
  }

  // ------------------------------------------------------------ events
  function since(t) { var m = Math.round((Date.now() / 1000 - t) / 60); return m < 1 ? "just now" : m < 60 ? m + " min ago" : m < 2880 ? Math.round(m / 60) + " h ago" : Math.round(m / 1440) + " days ago"; }
  function talkKey(a) { return a ? a.n + ":" + a.talk.length + (a.end ? "e" : "") : ""; }
  function armPeek() {                                           // closes by itself: later for news than after a right click
    clearTimeout(peekTimer);
    if (peek && !peekHover && !(steering() && peek.mode === "hand")) peekTimer = setTimeout(function () {         // the tug's arrows stay until a right click
      if (peek && peek.mode === "news") peekSeen = peek.key;
      peek = peek && peek.keep && steering() ? { mode: "hand", key: peek.key } : null; render();
    }, peek.mode === "news" ? 15000 : 8000);
  }
  function closePeek(read) {
    if (peek && peek.mode === "news") peekSeen = peek.key;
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
    return '<div class="em-links">' + (S.voice && S.voice.again ? '<span data-ev="again">Say again</span>' : "") + (a.can_ask ? '<span data-ev="news">Ask for news</span>' : "") + (a.end ? "" : '<span data-ev="stop">Cancel this event</span>') +
      (a.reported ? "<i>Reported, thank you</i>" : '<span data-ev="report">Report as unrealistic</span>') + "</div>";
  }
  function answer(q) {                                           // one that opens a web page looks different: the question stays open
    return '<div class="em-btn em-answer' + (q[2] ? " primary" : "") + '" data-answer="' + q[0] + '">' + esc(q[1]) + (q[2] ? " (in the browser)" : "") + "</div>";
  }
  function peekBody(a) {
    var h, i, l, u, way = 0, b = [];
    if (!S) return { c: "s1", h: '<div class="em-peek-title">Companion not running</div><div class="em-peek-text">Start MSFS Emergency.exe.</div>' };
    var tow = S.tug && S.tug.step && (a ? steering() : true) ? '<div class="em-tugpad' + (S.tug.brake ? " off" : "") + '"><div class="em-peek-title" id="em-pk-1"></div><div class="em-peek-text" id="em-pk-2"></div>' +
      (steering() ? el("em-tug-pad").innerHTML : "") + "</div>" : "";
    if (a) {
      l = a.talk.length ? a.talk[a.talk.length - 1] : null;
      h = '<div class="em-peek-head">' + pill(a, a.kind) + '<span class="grow">' + esc(l ? l.by : a.from) + ", " + since(l ? l.time : a.time) + "</span></div>" +
        '<div class="em-peek-title">' + esc(a.title) + '</div><div class="em-peek-text">' + esc(l ? l.text : a.text) + (a.end ? "<br>" + esc(a.end) + ". " + esc(a.note) : "") + "</div>";
      for (i = 0; i < a.answers.length && !a.end; i++) h += answer(a.answers[i]);
      if (!a.end) h += '<div class="em-sub' + (a.sev === 3 && a.soon ? " hot" : "") + '">' + doing(a) + "</div>";
      return { c: "s" + a.sev, h: tow + h + small(a) };
    }
    for (i = 0; i < S.units.length; i++) if (S.units[i].left > 5) way++;
    u = S.units.length;
    if (!full()) return { c: "s1", h: '<div class="em-peek-title">Nothing going on</div><div class="em-peek-text">' + (S.events.planned.length ? "Planned: " + esc(planText(S.events.planned)) : esc(calmText(S.events)) || RATE[S.events.rate]) +
      '</div><div class="em-row"><div class="em-btn primary grow" data-pk="event">Start an event</div></div>' };
    if (tow && !S.medical) return { c: "s1", h: tow + (S.tug.ending || S.tug.step === "down" ? "" : '<div class="em-row"><div class="em-btn rose grow" data-pk="away">Send the tug away</div></div>') };
    h = S.medical ? S.medical.stage + (S.medical.how === "ground" || !S.medical.count ? "" : ", " + S.medical.left + " of " + S.medical.count + " still on board") : S.salute ? { on: "Water salute", ready: "Salute ready: taxi slowly ahead", moving: "Salute trucks on their way" }[S.salute] :
      u ? (S.mission && (S.mission.says ? S.mission.label.charAt(0).toUpperCase() + S.mission.label.slice(1) + ": " + S.mission.says : PHASES[S.mission.phase]) || "Vehicles out") : S.standby ? "Meeting you after landing" : "Nothing going on";
    h = '<div class="em-peek-title">' + esc(h) + '</div><div class="em-peek-text">' + (u ? u + (u > 1 ? " vehicles" : " vehicle") + " out" + (way ? ", " + way + " on the way" : "") :
      S.standby ? esc(names(S.standby)) : helping() ? esc(helpText()) : S.water ? "On the water: boats and a helicopter can come" : S.airport ? (S.wild ? "Away from any airport. " : "At " + esc(S.airport.icao) + ". ") + esc(names(chosen()) || "No vehicles chosen") : "No airport nearby") + "</div>";
    if (S.medical && S.medical.door) b.push('<div class="em-btn primary grow" data-pk="door">Open the ' + esc(S.medical.name) + "</div>");
    if (u) b.push('<div class="em-btn grow" data-pk="follow">Follow me</div>', '<div class="em-btn rose grow" data-pk="dismiss">Dismiss</div>');
    else if (S.water) b.push(helping() ? '<div class="em-btn rose grow" data-pk="home">Send them all home</div>' : '<div class="em-btn primary grow" data-pk="rescue">Call them</div>');
    else if (S.airport) b.push('<div class="em-btn primary grow" data-pk="now">Dispatch now</div>');
    if (!u) b.push('<div class="em-btn grow" data-pk="event">Start an event</div>');
    return { c: "s1", h: tow + h + '<div class="em-row">' + b.join("") + "</div>" + (S.tug && !S.tug.step && !S.tug.no && !S.medical ? '<div class="em-row"><div class="em-btn primary grow" data-pk="call">Request tug</div></div>' : "") };
  }
  function renderPeek(a, news) {
    var p = el("em-peek"), key = talkKey(a), v;
    if (open) peek = null;
    else if (news && key !== peekSeen && (!peek || peek.key !== key)) { peek = { mode: "news", key: key, keep: !!peek && (peek.keep || peek.mode === "hand") }; armPeek(); }
    else if (peek && peek.mode === "hand" && peek.key !== key) { peek.key = key; armPeek(); }       // an answer was given, or the story went on
    if (renderPeek.tow !== steering()) { renderPeek.tow = steering(); armPeek(); }
    show(p, !!peek);
    if (!peek) return;
    v = peekBody(a);
    if (p.className !== v.c) p.className = v.c;
    html(p, v.h);
    if (el("em-pk-1")) { v = tugWords(); text("em-pk-1", v[0]); text("em-pk-2", v[1]); }
    placePeek();
  }
  function placePeek() {                                         // beside the icon, also while that is dragged
    var p = el("em-peek"), b = el("em-bubble"), w = p.offsetWidth, x = b.offsetLeft + b.offsetWidth + 12;
    if (x + w > window.innerWidth - 6 || locked && !locked.right && b.offsetLeft - w - 12 >= 6) x = b.offsetLeft - w - 12;
    p.style.left = Math.max(6, x) + "px";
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
    }
    html(el("em-wait"), h);
  }
  var WHEN = [["now", "Now"], ["10", "10 min"], ["30", "30 min"], ["60", "1 hour"], ["180", "3 hours"]];
  var PARTS = [["g", "At the gate"], ["o", "Taxiing out"], ["h", "On the runway"], ["c", "Climb"], ["r", "Cruise"], ["d", "Descent"], ["i", "Taxiing in"], ["p", "Parked"]];
  var SEVS = [[1, "Minor"], [2, "Urgent"], [3, "Emergency"]];
  function planText(p) { return p.length > 1 ? p.length + " events" : p.length ? p[0].what + ", " + p[0].label.toLowerCase() : ""; }
  /* the stories that can come: of this kind (or any), as serious as the pilot wants them. A story picked by its name always can. */
  function stories(cat, id) {
    var out = [], k, i, l, off = S && S.events.off_sev || [];
    for (k in STORIES) if (STORIES.hasOwnProperty(k) && (!cat || k === cat)) for (l = STORIES[k].list, i = 0; i < l.length; i++) if (id ? l[i][0] === id : off.indexOf(l[i][3]) < 0) out.push(l[i]);
    return out;
  }
  function partsOf(l) { for (var o = "", i = 0; i < PARTS.length; i++) for (var j = 0; j < l.length; j++) if (l[j][2].indexOf(PARTS[i][0]) >= 0) { o += PARTS[i][0]; break; } return o; }
  var LADDER = [1, 2, 3, 4, 5, 6, 8, 10, 12, 15, 20, 25, 33, 40, 50, 66, 80, 100];
  function every(p) { var h = 100 / p; return h <= 1.05 ? "about one every hour" : "about one every " + (h < 10 ? (Math.round(h * 10) / 10) : Math.round(h)) + " hours"; }
  var RATE = { off: "Only the events you plan.", rare: "About one every 20 hours of running time.", normal: "About one every 8 hours of running time.",
               often: "About one every 3 hours of running time.", busy: "About one every hour of running time." };
  /* after an update that changed what is made: on every tab, until made again or put off for this version */
  function renderRemake() {
    var V = S && S.vehicles, i, old = false;
    for (i = 0; V && i < V.sims.length; i++) if (V.sims[i].remake) old = true;
    var on = old && !V.busy && prefs.remade !== S.version;
    show(el("em-remake"), on);
    if (on) html(el("em-remake"), '<div class="em-steps">Make the extras again<span>The vehicles are part of the download now. To have the stairs and the airport fire truck back, close the simulator and press "Make them again" at the top of the settings.' +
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
  function renderEvents() {
    var E = S.events, a = E.active, h = "", i, k, on, l, p;
    renderWait(a);
    renderNoCars(a);
    show(el("em-event"), !!a || !!S.standby); show(el("em-event-off"), !a);
    if (!a && S.standby) html(el("em-event"), '<div class="em-hint">Meeting you after landing: ' + esc(names(S.standby)) + '</div><div class="em-row"><div class="em-btn grow" data-ev="unhelp">Cancel the services on arrival</div></div>');
    if (a) {
      h = '<div class="em-peek-head">' + pill(a, ["", "Minor", "Urgent", "Emergency"][a.sev]) + esc(a.kind) + ", " + esc(a.from) + ", " + since(a.time) + "</div>" +
        '<div class="em-ev-title">' + esc(a.title) + '</div><div class="em-ev-text">' + esc(a.text) + "</div>";
      k = allTalk ? 0 : Math.max(0, a.talk.length - 3);
      if (a.talk.length > 3) h += '<div class="em-more" data-talk="1">' + (allTalk ? "Show the latest only" : k + (k > 1 ? " earlier messages" : " earlier message")) + "</div>";
      for (i = k; i < a.talk.length; i++) {
        l = a.talk[i];
        h += '<div class="em-ev-up' + (l.me ? " me" : l.worse > 0 ? " worse" : l.worse < 0 ? " better" : "") + '"><span>' + esc(l.by) + "</span>" + esc(l.text) + "</div>";
      }
      if (a.end) h += '<div class="em-sub">' + esc(a.end) + ". " + esc(a.note) + "</div>";
      else h += '<div class="em-sub' + (a.sev === 3 && a.soon ? " hot" : "") + '">' + doing(a) + ". " + esc(a.advice) + "</div>";
      for (i = 0; i < a.answers.length; i++) h += answer(a.answers[i]);
      if (a.alternates.length) {
        h += '<div class="em-sub">Airports to consider</div>';
        for (i = 0; i < a.alternates.length; i++) {
          k = a.alternates[i];
          h += '<div class="em-alt"><div class="grow">' + esc(k.icao) + " <span>" + esc(k.name) + "</span></div><span>" + ("00" + k.brg).slice(-3) + " deg, " + k.nm + " NM, " + k.rwy + " m</span></div>";
        }
      }
      var plane = S.aircraft || {}, n = full() ? names(a.units) : "";
      if (n) h += '<div class="em-row"><div class="em-btn primary grow' + (a.asked && !S.standby ? " off" : "") + '" data-ev="' + (S.standby ? "unhelp" : "help") + '">' +
        (a.asked ? (S.standby ? "Cancel the services on arrival" : "Services called") : (plane.ground ? (a.spot ? "Send them there: " : "Call now: ") : "Meet me on arrival: ") + esc(n)) + "</div></div>";
      k = (full() && a.off.who && plane.stopped ? '<div class="em-btn grow" data-ev="fetch">' + (a.off.how === "ground" ? "Look after them" : "Bring the passenger off") + "</div>" : "") + (a.end ? '<div class="em-btn grow" data-ev="close">Close this event</div>' : "");
      h += (k ? '<div class="em-row">' + k + "</div>" : "") + small(a);
      html(el("em-event"), h);
      return;
    }
    if (!STORIES) { STORIES = {}; request("GET", "/api/scenarios", null, function (r) { STORIES = r || null; render(); }); }
    text("em-ev-state", "Nothing going on. " + E.count + (E.count === 1 ? " event" : " events") + " in " + E.hours.toFixed(1) + " hours of running time. " + E.total + " stories in the library." + (E.quiet ? " " + calmText(E) : ""));
    html(el("em-ev-later"), E.later ? (E.later > 1 ? E.later + " things" : "Something") + ' from earlier events may come back.<div class="em-links"><span data-ev="no_more">No follow-ups, please</span></div>' : "");
    show(el("em-ev-later"), !!E.later);
    seg("em-rate", "data-rate", E.rate);
    show(el("em-rate-custom"), E.rate === "custom"); show(el("em-pct-row"), E.rate !== "off"); text("em-pct", E.pct + "%");
    var off = E.off_sev || [], P = E.planned;
    text("em-rate-hint", E.rate === "off" ? RATE.off : "A " + E.pct + "% chance per hour of running time: " + every(E.pct) + "." + (E.possible ? E.possible.left ? " With what is switched off, " + E.possible.left + " of " + E.total + " stories are left." : " But with what is switched off no story is left, so nothing comes by chance." : "") +
      (off.indexOf(1) >= 0 && off.indexOf(3) < 0 && E.max3 !== null && E.possible && E.possible.left ? " Emergencies by chance: " + (E.max3 ? "at most " + E.max3 : "none") + " in one flight, see the settings page." : ""));
    for (h = "", i = 0; i < SEVS.length; i++) h += '<div class="em-chip' + (off.indexOf(SEVS[i][0]) < 0 ? " on" : "") + '" data-evsev="' + SEVS[i][0] + '">' + SEVS[i][1] + "</div>";
    html(el("em-ev-sev"), h);
    h = '<div class="em-chip' + (evCat ? "" : " on") + '" data-evcat="">Anything</div>';
    for (k in STORIES) if (STORIES.hasOwnProperty(k)) h += '<div class="em-chip' + (k === evCat ? " on" : "") + (stories(k).length ? "" : " dim") + '" data-evcat="' + k + '">' + esc(STORIES[k].name) + "</div>";
    html(el("em-ev-cats"), h);
    l = evCat ? stories(evCat) : [];
    for (k = false, i = 0; i < l.length; i++) if (l[i][0] === evId) k = true;
    if (!k) evId = "";                                           // it is not in the list any more
    evPage = Math.max(0, Math.min(evPage, Math.ceil(l.length / 9) - 1));
    show(el("em-ev-list"), !!l.length);
    if (l.length) {
      h = '<div class="em-chip' + (evId ? "" : " on") + '" data-evid="">Surprise me</div>';
      for (i = evPage * 9; i < Math.min(l.length, evPage * 9 + 9); i++) h += '<div class="em-chip' + (l[i][0] === evId ? " on" : "") + '" data-evid="' + esc(l[i][0]) + '">' + esc(l[i][1]) + "</div>";
      k = Math.ceil(l.length / 9);
      if (k > 1) h += '<div class="em-pager"><div class="em-chip" data-evmore="-1">Back</div><span>' + (evPage + 1) + " of " + k + '</span><div class="em-chip" data-evmore="1">Next</div></div>';
      html(el("em-ev-list"), h);
    }
    for (h = "", i = 0; i < WHEN.length; i++) h += '<div class="em-chip' + (WHEN[i][0] === evWhen ? " on" : "") + '" data-evwhen="' + WHEN[i][0] + '">' + WHEN[i][1] + "</div>";
    html(el("em-ev-when"), h);
    var can = partsOf(stories(evCat, evId));
    for (h = "", k = "", i = 0; i < PARTS.length; i++) {
      p = PARTS[i][0];
      if (evParts.indexOf(p) >= 0 && can.indexOf(p) >= 0) k += p;
      h += '<div class="em-chip' + (k.indexOf(p) >= 0 ? " on" : "") + (can.indexOf(p) >= 0 ? "" : " dim") + '" data-evpart="' + p + '">' + PARTS[i][1] + "</div>";
    }
    evParts = k;
    html(el("em-ev-parts"), h);
    text("em-ev-go", evWhen === "now" ? "Start it now" : evWhen ? "Plan it" : evParts.length > 1 ? "Plan " + evParts.length + " events" : evParts ? "Plan it" : "Choose when");
    el("em-ev-go").classList.toggle("off", !evWhen && !evParts);
    for (h = "", i = 0; i < P.length; i++)
      h += '<div class="em-alt"><div class="grow">' + esc(P[i].what) + "</div><span>" + esc(P[i].label.charAt(0).toUpperCase() + P[i].label.slice(1)) + '</span><b class="em-x" data-unplan="' + P[i].n + '" title="Cancel this one">' + CROSS + "</b></div>";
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
    var v = { rescue: S.rescue ? helping() ? helpText() : "none called" : "", med: S.jobs && S.jobs.length ? S.jobs.length + (S.jobs.length > 1 ? " crews at work" : " crew at work") : "", fire: burning() ? burning() + " burning" : "", evac: !ev ? "" : ev.stage === "waiting" ? "waiting" : ev.stage === "packing" ? "packing up" : ev.out + " of " + ev.count + " out",
              units: names(chosen()) || "none", look: S.survey ? S.survey.of ? S.survey.seen + " of " + S.survey.of + " places" : "in the cockpit" : "", hoses: n ? n + " on" : "off", salute: S.salute ? { on: "water on", ready: "ready", moving: "trucks on the way" }[S.salute] : "",
              stairs: t.h.toFixed(1) + " / " + t.d.toFixed(1) + " / " + t.f.toFixed(1), rate: E.rate === "custom" ? E.pct + "% per hour" : E.rate.charAt(0).toUpperCase() + E.rate.slice(1),
              spots: count(S.spots), slides: count(S.slides), plan: planText(E.planned), around: S.others && S.others.list.length ? S.others.list.length + (S.others.list.length > 24 ? " or more" : "") : "nobody within 5 miles", past: E.log.length ? "" : "none yet" };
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
    show(el("em-units-sec"), !S.water); show(el("em-go-row"), !S.water);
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
      "You are away from any airport. Search helicopters circle with their light on you, medical ones winch injured people up. Vehicles come across the fields.");
    text("em-rescue-go", helping() ? "Call more" : "Call them");
    el("em-rescue-go").classList.toggle("off", !(S.water && resc.boats || resc.search || !S.water && resc.medical));
    show(el("em-rescue-home"), helping());
    for (i = 0; i < R.boats.length; i++) list.push(["#ff8a3c", "Rescue boat" + (R.boats.length > 1 ? " " + (i + 1) : ""), R.boats[i], "boat:" + i]);
    for (i = 0; i < R.search.length; i++) list.push(["#f5c542", "Search helicopter" + (R.search.length > 1 ? " " + (i + 1) : ""), R.search[i], "search:" + i]);
    for (i = 0; i < R.medical.length; i++) list.push(["#f4f4f4", "Medical helicopter" + (R.medical.length > 1 ? " " + (i + 1) : ""), R.medical[i], "medical:" + i]);
    for (h = "", i = 0; i < list.length; i++) h += '<div class="em-veh"><i style="background-color:' + list[i][0] + '"></i><div class="grow">' + list[i][1] + "</div><span>" + esc(list[i][2].label) + "</span>" +
      (list[i][2].leaving ? '<b class="em-x none"></b>' : '<b class="em-x" data-rhome="' + list[i][3] + '" title="Send this one home">' + CROSS + "</b>") + "</div>";
    html(el("em-rescue-list"), h);
  }
  function callRescue() { act(S.water ? { cmd: "rescue", boats: resc.boats, search: resc.search } : { cmd: "rescue", search: resc.search, medical: resc.medical }); }

  function renderDispatch() {
    renderRescue();
    var M = S.who && S.others.may, cap = S.others ? S.others.most : MOST, B = el("em-mode").children, HAVE = M && M.kinds;
    if (S.wild || S.water) mode = "now";
    if (M && M.where.indexOf(mode) < 0) mode = M.where[0];
    for (var z = 0; z < B.length; z++) show(B[z], !M || M.where.indexOf(B[z].getAttribute("data-mode")) >= 0);
    if (!stand && S.hint.stand) { stand = S.hint.stand; group = null; }
    var i, h, r, g, list, per = 15, total = 0;
    seg("em-mode", "data-mode", mode);
    text("em-mode-hint", (S.who ? THEIRS : HINTS)[mode] + (S.least && !S.wild ? " Away from a stand or with the engines running, a fire truck and airport ops always come along." : ""));
    show(el("em-going"), S.going !== null && S.going !== undefined);
    if (S.going !== null && S.going !== undefined) html(el("em-going"), "The event is over<span>The services leave in " + (S.going > 90 ? Math.ceil(S.going / 60) + " minutes" : S.going > 60 ? "about a minute" : "less than a minute") +
      '</span><div class="em-row"><div class="em-btn grow" data-keep="1">Keep them here</div></div>');
    show(el("em-runways"), mode === "runway");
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
    for (h = "", i = 0; i < KINDS.length; i++) {
      var k = KINDS[i][0], c = want[k] || 0;
      if (HAVE && HAVE[mode].indexOf(k) < 0) continue;                                     // cannot keep up with it
      if (S.wild && (k === "ops" || k === "engineer" || k === "crash")) continue;            // they do not leave the airport
      total += c;
      h += '<div class="em-unit' + (c ? " on" : "") + '"><span class="grow">' + KINDS[i][1] + '</span><div class="em-step" data-unit="' + k + ':-1">-</div><span class="em-num">' + c +
        '</span><div class="em-step" data-unit="' + k + ':1">+</div></div>';
    }
    html(el("em-units"), h);
    text("em-total", cap < MOST ? cap + " vehicles at once here, shared with the other aircraft." + (total > cap ? " The rest comes when one of them is finished." : "") : total >= MOST ? "That is the most: " + MOST + " vehicles at once." : total ? total + " of " + MOST + " vehicles, in any mix." : "Up to " + MOST + " vehicles, in any mix.");
    var what = mode === "runway" ? (runway || nearestRunway()) : mode === "gate" ? stand : "";
    text("em-go", mode === "now" ? "Dispatch now" : what ? (S.aircraft && !S.aircraft.ground ? "Have them ready at " : "Send them to ") + (mode === "runway" ? "runway " : "") + what :
      mode === "runway" ? "Choose the runway above" : "Choose " + (S.who ? "its" : "your") + " stand above");
    el("em-go").classList.toggle("off", !S.airport || S.water || (mode !== "now" && !what) || (!total && !S.units.length));
    show(el("em-scene-row"), S.units.length > 0);
    show(el("em-follow"), !M || !!S.aircraft && S.aircraft.ground); show(el("em-form"), !M || M.still); text("em-follow", M ? "Follow it" : "Follow me");
    for (h = [], i = 0; i < S.units.length; i++) {
      var u = S.units[i];
      h.push(['<div class="em-veh"><i style="background-color:' + COLOURS[u.kind] + '"></i><div class="grow">' + esc(u.name) + "</div>",
        u.failed ? "Not found in the sim" : esc(u.label) + (u.left > 25 ? ", " + roughly(u.left) + " m" : ""), (u.leaving ? '<b class="em-x none"></b>' : '<b class="em-x' + (u.busy ? " busy" : "") + '" data-off="' + u.id + '" title="' + (u.busy ? "Needed for the passengers" : "Dismiss this one") + '"><svg viewBox="0 0 24 24"><path d="M6 6l12 12M18 6L6 18"/></svg></b>') + "</div>"]);
    }
    rows(el("em-list"), h);
    renderLook(); renderTug();
  }

  function renderLook() {                                         // engineers and airport ops round the aircraft
    var a = S.aircraft || {}, L = S.survey, h = "", i, can = !!a.ground && !S.water && !S.wild;
    show(el("em-look-sec"), can); el("em-look-body").classList.toggle("em-gone", !can);
    for (i = 0; i < LOOKS.length; i++) h += chip("data-look", LOOKS[i][0], LOOKS[i][1], !!looks[LOOKS[i][0]]);
    html(el("em-looks"), h);
    html(el("em-lookers"), chip("data-looker", "engineer", "Engineers", !!lookers.engineer) + chip("data-looker", "ops", "Airport ops", !!lookers.ops));
    show(el("em-looks"), !!lookers.engineer);
    show(el("em-look-now"), !!L);
    if (L) html(el("em-look-now"), esc(L.stage) + "<span>" + (L.of ? Math.min(L.seen, L.of) + " of " + L.of + " places seen" : "") + (L.cockpit ? (L.of ? ", and " : "") + "somebody goes up to the cockpit" : "") + "</span>");
    text("em-look-go", L ? "Stop, that is enough" : !a.stopped ? halt() : lookers.engineer && lookers.ops ? "Send engineers and airport ops" : lookers.ops ? "Send airport ops" : "Send engineers");
    el("em-look-go").classList.toggle("off", !L && (!a.stopped || !S.airport));
    el("em-look-go").classList.toggle("rose", !!L);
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
    return [ready ? pace(T.kt, T.want) : T.label, no && no.kind === "warn" ? no.text : ready ? T.why || (T.kt || T.v || T.angle !== T.want ? "Now: " + pace(T.v, T.angle).toLowerCase() : "Forward starts with 5 knots, and so does back") :
      T.ending ? T.brake ? "" : "Set the parking brake, then it lets go" : T.step === "on" ? "Release the parking brake to be moved" : T.step === "coming" ? "It takes up the nose wheel: parking brake set, engines off" : ""];
  }
  function renderTug() {                                          // it holds the nose wheel and drives as the arrows say
    var T = S.tug || {}, a = S.aircraft || {}, w;
    show(el("em-tug"), !S.who && !!T.step || !S.who && !!a.ground && !S.water && !S.wild && !!S.airport);
    show(el("em-tug-now"), !!T.step);
    if (T.step) { w = tugWords(); text("em-tug-1", w[0]); text("em-tug-2", w[1]); }
    show(el("em-tug-pad"), steering()); el("em-tug-pad").classList.toggle("off", !!T.brake);
    text("em-tug-go", T.step ? T.ending || T.step === "down" ? "The tug lets go" : "Send the tug away" : T.no ? "Request tug: " + T.no.charAt(0).toLowerCase() + T.no.slice(1) : "Request tug");
    el("em-tug-go").classList.toggle("off", !!T.no || !!T.ending || T.step === "down");
    el("em-tug-go").classList.toggle("rose", !!T.step); el("em-tug-go").classList.toggle("primary", !T.step);
  }
  var tugTimer = 0;
  function tugOff() { clearTimeout(tugTimer); tugTimer = 0; }
  function tugKey(e) {                                            // each press counts; held down it repeats
    var k = pick(e.target, "data-tug");
    if (!k || e.button) return;
    tugOff();
    act({ cmd: "tug", "do": k });
    if (k === "straight" || k === "stop") return;
    tugTimer = setTimeout(function again() { act({ cmd: "tug", "do": k, hold: true }); tugTimer = setTimeout(again, 220); }, 550);
  }

  function renderFire() {
    var a = S.aircraft || {}, t, f, h = "", C = MAP && MAP.craft, T = {}, F = S.fires || {}, air = !a.ground && S.config.air;
    if (C) { for (t in C.targets) if (!air || /^(eng|wing|apu)/.test(t)) T[t] = C.targets[t]; for (t in C.leaks || {}) T[t] = C.leaks[t]; if (a.ground) T.cabin = { name: "Smoke on board" }; }
    text("em-fire-hint", air ? "A test: fire, smoke and fuel behind the aircraft in flight." : !a.ground ? "Only on the ground." : "Tap a part to set it on fire or to let fuel leak, tap it again to end it at once. Fire trucks that are here attack it by themselves, with foam where fuel burns or leaks; without any, call one in Dispatch. Smoke on board comes out of open doors.");
    show(el("em-spots-box"), !S.who);
    var inside = null, J = S.jobs || [];
    for (f = 0; f < J.length; f++) if (J[f].who === "board") inside = J[f];
    show(el("em-board-row"), !!a.ground && !S.water); el("em-board").classList.toggle("off", !a.stopped);
    el("em-board").classList.toggle("primary", !!F.cabin && !F.cabin.out && !inside);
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
    renderSpots();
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
    text("em-evac-go", !v ? "Evacuate the aircraft" : v.stage === "waiting" ? "Cancel the evacuation" : v.stage === "packing" ? "Packing up" : v.water ? "Take the rafts and the people away" : "Pack the slides up");
    show(el("em-evac-rear"), !!v && !!v.rear);
    go.classList.toggle("primary", !v); go.classList.toggle("off", !v && !a.ground || !!v && v.stage === "packing");
  }
  function renderWater() {
    renderFire();
    var a = S.aircraft, c = MAP && MAP.craft, h = "", i, p, k, t, st, chips = "";
    if (S.who && S.others.may.salute.indexOf(place_) < 0) place_ = S.others.may.salute[0];
    text("em-water-hint", !a ? "" : a.stopped ? "Tap where the water should go. Each fire truck takes one target; a second tap stops it." :
      (S.who ? "Hoses can be aimed once it stands still." : "Stop the aircraft to aim hoses.") + " A salute can be set up at any time.");
    for (i = 0; i < el("em-places").children.length; i++) { t = el("em-places").children[i]; t.classList.toggle("on", t.getAttribute("data-place") === place_); show(t, !S.who || S.others.may.salute.indexOf(t.getAttribute("data-place")) >= 0); }
    text("em-place-gate", S.who ? "Before its stand" : "Before my stand");
    if (c) {
      /* nose up: x = right, y = -forward */
      var y0 = -c.nose - 3, hh = c.length + 6, w = c.span + 8;
      h = '<svg viewBox="' + (-w / 2) + " " + y0 + " " + w + " " + hh + '">';
      for (i = 0; i < c.hull.length; i++) {
        for (p = "", k = 0; k < c.hull[i].length; k++) p += c.hull[i][k][1] + "," + (-c.hull[i][k][0]) + " ";
        h += '<polygon class="em-hull" points="' + p + '"/>';
      }
      var small_ = function (id) {                              // circles never touch, also with five legs close together
        var o = c.targets[id], m = c.length / 27, q, d;
        for (q in c.targets) if (q !== id && c.targets.hasOwnProperty(q)) { d = Math.sqrt(Math.pow(o.fwd - c.targets[q].fwd, 2) + Math.pow(o.right - c.targets[q].right, 2)); if (d * 0.46 < m) m = d * 0.46; }
        return Math.max(m, c.length / 75);
      };
      for (t in c.targets) if (c.targets.hasOwnProperty(t)) {
        st = (S.fires && S.fires[t] && !S.fires[t].out ? " hot" : "") + (S.hoses[t] === true ? " on" : S.hoses[t] === false ? " go" : "");
        h += '<circle class="em-aim' + st + '" data-aim="' + t + '" stroke-width="' + (c.length / 110) + '" cx="' + c.targets[t].right + '" cy="' + (-c.targets[t].fwd) + '" r="' + small_(t) + '"/>';
        chips += '<div class="em-chip' + st + '" data-aim="' + t + '">' + esc(c.targets[t].name) + "</div>";
      }
      h += '</svg><div class="em-aims">' + chips + "</div>";
    }
    html(el("em-plane"), h);
    show(el("em-off-row"), Object.keys(S.hoses).length > 0);
    text("em-salute", S.salute ? "Stop the salute" : place_ === "map" ? "Choose the place on the map" : "Water salute");
    text("em-salute-hint", S.salute === "moving" ? "Two fire trucks are driving to either side of the taxiway." : S.salute === "ready" ? S.who ? "Trucks in place. The water starts as it gets near." : "Trucks in place. Taxi slowly straight ahead; the water starts as you get near." :
      S.salute === "on" ? "Water on. It stops when " + (S.who ? "its" : "your") + " tail has passed." : "For the salute, two fire trucks wait on both sides of the taxiway and " + (S.who ? "it rolls" : "you roll") + " under the arch.");
  }

  var CARS = { medic: ["ambulance", "ambulance", "ambulances"], fire: ["engine", "fire truck", "fire trucks"], police: ["police", "police car", "police cars"], board: ["engine", "fire truck", "fire trucks"], tech: ["engineer", "service van", "service vans"] };
  var CREWS = { medic: "Paramedics", fire: "Firefighters", police: "Police", board: "Firefighters on board", tech: "Engineers" };
  function cabinEvent() {                                        // the open event, if it has somebody to take off
    var a = S.events.active;
    return a && a.off && a.off.who ? a : null;
  }
  var EXITS = { rear: "Rear left", front_l: "Front left", front_r: "Front right", jetway: "Jetway" };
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
  function renderMedical() {
    var J = S.jobs || [], a = cabinEvent(), key = a ? [a.n, a.off.who, a.off.count, a.off.how, a.off.cuffs].join(":") : "", plane = S.aircraft || {}, i, car, here = 0, way = 0, s, h = "", u, open_ = 0;
    if (a && key !== medKey) { medWho = a.off.who; medN = Math.max(1, a.off.count); medHow = a.off.how; medCuffs = a.off.cuffs ? 1 : 0; }       // once per change: the pilot can still choose otherwise
    medKey = key;
    var lame = !!(a && a.off.carry && a.off.who === "medic");                  // fainted, or worse
    if (lame && medWho !== "police") { medWho = "medic"; if (medHow === "walk") medHow = "stretcher"; }
    car = CARS[medWho];
    for (i = 0; i < S.units.length; i++) { u = S.units[i]; if (u.kind === car[0] && !u.busy && !u.leaving) { if (u.left > 5 || u.label === "Getting ready") way++; else here++; } }
    show(el("em-med-ev"), !!a);
    if (a) {
      s = here + way ? (here + way) + " " + (here + way > 1 ? car[2] : car[1]) + (way ? " on the way" : " in place") : S.standby ? "Services are waiting for your landing" : a.asked ? "Services called" : "Nobody called yet";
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
    renderSlides(); text("em-t-h", t.h.toFixed(1)); text("em-t-d", t.d.toFixed(1)); text("em-t-f", t.f.toFixed(1));
    var c = S.config, sw = document.querySelectorAll(".em-switch");
    seg("em-theme", "data-v", LOOK.theme); text("em-scale", String(LOOK.scale));
    for (var i = 0; i < sw.length; i++) sw[i].classList.toggle("on", !!c[sw[i].getAttribute("data-sw")]);
    text("em-vol", String(c.volume)); text("em-talk", String(c.talk));
    text("em-about", "MSFS Emergency " + S.version + (S.airport && !S.wild ? ". Taxiways of " + S.airport.icao + " from " + (S.airport.source === "simulator" ? "the simulator" : S.airport.source) : "") +
      (!full() ? ". Vehicles and people are switched off in the settings page" : ""));
  }

  // ------------------------------------------------------------ map
  var view = null, SPANS = [6000, 2400, 1200, 700, 400, 220, 130];
  function zoomBy(n) {
    if (view && view.fit && !pan) { pan = { x: view.x, y: view.y }; for (zoom = SPANS.length - 1; zoom > 0 && SPANS[zoom] * view.s < view.w; ) zoom--; }      // from what is shown now
    zoom = Math.max(0, Math.min(SPANS.length - 1, zoom + n));
  }
  function halt(what) { return S.who ? "Once it stands still" + (what ? ": " + what : "") : (what ? what.charAt(0).toUpperCase() + what.slice(1) + ": stop" : "Stop") + " the aircraft first"; }
  /* runways, taxiways and roads: thousands of pieces that never change. They are drawn once on a sheet larger than the map, which is then laid under everything else.
     Only another scale, or a place near the edge of the sheet, needs a new one */
  var sheet = { cv: null, key: "", map: null, x: 0, y: 0 };
  function drawGround(g, s, w, h) {
    var W = Math.ceil(w * 1.8), H = Math.ceil(h * 1.8), key = [s, w, h, PAL.runway, PAL.taxi, PAL.stand, PAL.road].join(), i, j, q, k, f, way, ways = {}, order = [], c;
    if (!sheet.cv) sheet.cv = document.createElement("canvas");
    if (sheet.key !== key || sheet.map !== MAP || Math.abs(view.x - sheet.x) * s > (W - w) / 2 - 2 || Math.abs(view.y - sheet.y) * s > (H - h) / 2 - 2) {
      sheet.key = key; sheet.map = MAP; sheet.x = view.x; sheet.y = view.y;
      if (sheet.cv.width !== W || sheet.cv.height !== H) { sheet.cv.width = W; sheet.cv.height = H; }
      f = sheet.cv.getContext("2d"); f.clearRect(0, 0, W, H);
      var X = function (x) { return W / 2 + (x - sheet.x) * s; }, Y = function (y) { return H / 2 - (y - sheet.y) * s; };
      f.lineCap = "butt";
      for (i = 0; i < MAP.runways.length; i += 2) {
        q = MAP.runways[i]; k = q.hdg * Math.PI / 180;
        f.strokeStyle = PAL.runway; f.lineWidth = Math.max(3, q.w * s);
        f.beginPath(); f.moveTo(X(q.x), Y(q.y)); f.lineTo(X(q.x + Math.sin(k) * q.len), Y(q.y + Math.cos(k) * q.len)); f.stroke();
      }
      f.lineCap = "round";
      for (i = 0; i < MAP.lines.length; i++) {                  // all of one colour and width in one go
        q = MAP.lines[i];
        if (q[4] === 2) continue;
        way = [X(q[0]), Y(q[1]), X(q[2]), Y(q[3])];
        if (Math.max(way[0], way[2]) < -20 || Math.min(way[0], way[2]) > W + 20 || Math.max(way[1], way[3]) < -20 || Math.min(way[1], way[3]) > H + 20) continue;
        c = q[4] === 3 ? PAL.stand : q[4] === 6 || q[4] === 7 ? PAL.road : PAL.taxi;
        k = c + "|" + Math.max(1, Math.min(14, (q[4] === 3 ? 4 : q[5] * 0.55) * s)).toFixed(1);
        if (!ways[k]) { ways[k] = []; order.push(k); }
        ways[k].push(way);
      }
      for (i = 0; i < order.length; i++) {
        k = order[i]; way = ways[k]; c = k.split("|"); f.strokeStyle = c[0]; f.lineWidth = +c[1]; f.beginPath();
        for (j = 0; j < way.length; j++) { f.moveTo(way[j][0], way[j][1]); f.lineTo(way[j][2], way[j][3]); }
        f.stroke();
      }
    }
    g.drawImage(sheet.cv, Math.round((w - W) / 2 + (sheet.x - view.x) * s), Math.round((h - H) / 2 - (sheet.y - view.y) * s));
  }
  /* the program tells four times a second where everything is. In between it is moved on in small steps, from where it is shown to where it is now */
  var trips = [], tripsAt = 0, tripsFor = 250, heard = 0, shown = 0;
  function spots(s) {
    var o = {}, O = s && s.others, i;
    if (!s) return o;
    if (s.aircraft) o["me" + (s.who ? s.who.id : 0)] = s.aircraft;
    for (i = 0; i < s.units.length; i++) o["u" + s.units[i].id] = s.units[i];
    for (i = 0; O && i < O.list.length; i++) o["o" + O.list[i].id] = O.list[i];
    if (O && O.own) o.own = O.own;
    for (i = 0; O && i < O.units.length; i++) o["x" + O.units.length + O.units[i].kind + i] = O.units[i];
    return o;
  }
  function glide(old, now) {
    var t = Date.now(), going = trips.length, a, b, k, dx, dy, far;
    tripsFor = Math.max(200, Math.min(700, t - heard)) * 1.1; heard = t; trips = [];
    if (!open || tab !== "map" || !view || !old || !now || old.map !== now.map) return;
    a = spots(old); b = spots(now);
    for (k in b) if (b.hasOwnProperty(k) && a[k] && a[k].x !== undefined && b[k].x !== undefined) {
      dx = b[k].x - a[k].x; dy = b[k].y - a[k].y; far = Math.sqrt(dx * dx + dy * dy);
      if (far * view.s < 0.3 || far > 150) continue;             // too little to be seen, or put somewhere else
      trips.push({ o: b[k], x: a[k].x, y: a[k].y, h: a[k].hdg, dx: dx, dy: dy, dh: ((b[k].hdg - a[k].hdg + 540) % 360) - 180 });
      b[k].x = a[k].x; b[k].y = a[k].y; b[k].hdg = a[k].hdg;
    }
    tripsAt = t;
    if (trips.length && !going) requestAnimationFrame(step);
  }
  function step() {
    var t = Date.now(), f = Math.min(1, (t - tripsAt) / tripsFor), i, m;
    if (!trips.length) return;
    if (!open || tab !== "map" || !S) { f = 1; }
    if (t - shown >= 45 || f === 1) {                            // 20 pictures a second are enough
      for (i = 0; i < trips.length; i++) { m = trips[i]; m.o.x = m.x + m.dx * f; m.o.y = m.y + m.dy * f; m.o.hdg = m.h + m.dh * f; }
      shown = t;
      if (open && tab === "map" && S) drawMap(true);
    }
    if (f === 1) trips = []; else requestAnimationFrame(step);
  }
  var drawing = false;
  function drawSoon() {                                           // the mouse tells more often than there are pictures
    if (drawing) return;
    drawing = true; requestAnimationFrame(function () { drawing = false; if (open && tab === "map" && S) drawMap(); });
  }
  function drawMap(quick) {                                       // quick: one of the steps in between
    var box = el("em-mapbox"), cv = el("em-map"), w = box.offsetWidth, h = box.offsetHeight, g = cv.getContext("2d"), a = S.aircraft, i, k, q;
    if (cv.width !== w || cv.height !== h) { cv.width = w; cv.height = h; }
    if (!quick) {
      k = spotOf(cv);
      q = JSON.stringify([a && [Math.round(a.x * 2), Math.round(a.y * 2), Math.round(a.hdg)], zoom, pan, w, h, mapKey, S.units.length, S.salute_at, S.scene, S.others && S.others.list.map(function (q) { return [q.id, q.picked, Math.round(q.x / 4), Math.round(q.y / 4)]; })]);
      var other = q !== cv._shows;                                 // traffic moves all the time: painted again once a second, and once more when all is still
      cv._shows = q; cv._late = cv._late || other;
      if (k && cv._late && !trips.length && (!other || Date.now() - (cv._wiped || 0) > 1000)) { cv._late = other; cv._wiped = Date.now(); nudge("spot", 4, k); }
    }
    g.clearRect(0, 0, w, h);
    if (!MAP || !a) return;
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
    var STEP = [1000, 500, 200, 100, 100, 50, 20][zoom];
    if (bare) {                                                 // no airport: squares to see how far everything is
      g.strokeStyle = PAL.stand; g.lineWidth = 1; g.beginPath();
      for (i = Math.ceil((view.x - w / 2 / s) / STEP) * STEP; X(i) < w; i += STEP) { g.moveTo(X(i), 0); g.lineTo(X(i), h); }
      for (i = Math.ceil((view.y - h / 2 / s) / STEP) * STEP; Y(i) > 0; i += STEP) { g.moveTo(0, Y(i)); g.lineTo(w, Y(i)); }
      g.stroke();
    }
    drawGround(g, s, w, h);
    g.lineCap = "round";
    g.font = "normal " + Math.round(h / 24) + "px Selawik, Roboto, sans-serif"; g.textAlign = "center"; g.textBaseline = "middle";
    for (i = 0; i < MAP.runways.length; i++) {
      q = MAP.runways[i]; k = q.hdg * Math.PI / 180;
      g.fillStyle = PAL.text; g.fillText(q.name, X(q.x - Math.sin(k) * 14 / s), Y(q.y - Math.cos(k) * 14 / s));
    }
    if (MAP.route && MAP.route.length > 1) {                    // GateFinder's taxi route
      g.strokeStyle = light ? "#1f8a62" : "#4fd1a1"; g.lineWidth = 3; g.beginPath();
      for (i = 0; i < MAP.route.length; i++) { q = MAP.route[i]; if (i) g.lineTo(X(q[0]), Y(q[1])); else g.moveTo(X(q[0]), Y(q[1])); }
      g.stroke();
    }
    for (i = 0; i < MAP.stands.length; i++) {
      q = MAP.stands[i]; k = q.name === (stand || S.hint.stand);
      if (!k && span > 450) continue;
      g.fillStyle = k ? (light ? "#1f8a62" : "#4fd1a1") : PAL.muted;
      if (span > 450) { g.beginPath(); g.arc(X(q.x), Y(q.y), 4, 0, 6.3); g.fill(); } else g.fillText(q.name.split(" ").pop(), X(q.x), Y(q.y));
    }
    if (S.salute_at) {
      g.strokeStyle = light ? "#1479b0" : "#5cc8f5"; g.lineWidth = 2; g.beginPath(); g.arc(X(S.salute_at[0]), Y(S.salute_at[1]), Math.max(7, 25 * s), 0, 6.3); g.stroke();
    }
    if (S.scene) {                                              // an event with a place of its own
      g.strokeStyle = PAL.light ? "#c0392b" : "#ff7b6b"; g.lineWidth = 2; g.beginPath(); g.arc(X(S.scene.at[0]), Y(S.scene.at[1]), Math.max(7, 14 * s), 0, 6.3); g.stroke();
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
    drawOthers(g, X, Y, s, light);
    var H = S.rescue ? S.rescue.boats.concat(S.rescue.search, S.rescue.medical) : [];
    for (i = 0; i < H.length; i++) if (H[i].x !== undefined) {
      g.beginPath(); g.arc(X(H[i].x), Y(H[i].y), 5, 0, 7); g.fillStyle = i < S.rescue.boats.length ? "#ff8a3c" : "#f5c542"; g.strokeStyle = light ? "#39435a" : "#05101a"; g.lineWidth = 1.5; g.fill(); g.stroke();
    }
    for (i = 0; i < S.units.length; i++) {
      q = S.units[i]; k = q.hdg * Math.PI / 180;
      var L = Math.max(5, 4.5 * s), W = Math.max(3, 1.5 * s), x = X(q.x), y = Y(q.y), sn = Math.sin(k), cs = Math.cos(k);
      g.fillStyle = COLOURS[q.kind]; g.strokeStyle = light ? "#39435a" : "#05101a"; g.lineWidth = 1;
      g.beginPath();
      g.moveTo(x + sn * L, y - cs * L); g.lineTo(x + cs * W - sn * L, y + sn * W + cs * L); g.lineTo(x - cs * W - sn * L, y - sn * W + cs * L);
      g.closePath(); g.fill(); g.stroke();
    }
    text("em-map-hint", picking ? "Tap a straight taxiway for the salute" : MAP.route && MAP.route.length > 1 ? "Green: your route from GateFinder" : S.scene ? "Red ring: " + S.scene.what : E.length ? "Green: where the passengers wait" :
      (bare ? "One square: " + STEP + " m" + (S.units.length ? ", " : "") : "") + (S.units.length ? S.units.length + " vehicles" : ""));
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
    if (t !== tab) { el("em-scroll").scrollTop = 0; if (WEB) window.scrollTo(0, 0); }
    tab = t;
    if (t !== "map") picking = false;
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
        pan = { x: v.x - (ev.clientX - x0) / v.s, y: v.y + (ev.clientY - y0) / v.s };
        drawSoon();
      }
      function up() {
        document.removeEventListener("mousemove", move); document.removeEventListener("mouseup", up);
        if (moved) return;
        var hit = picking ? null : planeAt(x0 - b.left, y0 - b.top);
        if (hit) act({ cmd: "other", id: hit.id });
        if (!picking) return;
        picking = false;
        act({ cmd: "salute", at: [v.x + (x0 - b.left - v.w / 2) / v.s, v.y - (y0 - b.top - v.h / 2) / v.s] });
      }
      document.addEventListener("mousemove", move); document.addEventListener("mouseup", up);
      e.preventDefault();
    });
    box.addEventListener("wheel", function (e) {
      zoomBy(e.deltaY < 0 ? 1 : -1);
      remember(); drawSoon(); e.preventDefault(); e.stopPropagation();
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
    tap(el("em-lock"), function () { locked = locked ? null : direction(); save("MSFSEM_LOCK", locked); lockShown(); replace(); });
    tap(el("em-tabs"), function (e) { var t = pick(e.target, "data-tab"); if (t) setTab(t); });
    tap(el("em-card"), function (e) {
      var v, p, t = e.target;
      if ((v = pick(t, "data-cars"))) { if (v === "show") openPage("setup"); else { if (v === "later") prefs.remade = S.version; else prefs.nocars = 1; remember(); render(); replace(); } }
      else if ((v = pick(t, "data-sec"))) { fold[v] = !folded(v); render(); replace(); }
      else if ((v = pick(t, "data-drop"))) act({ cmd: "other", do: "drop", id: +v });
      else if ((v = pick(t, "data-other"))) { p = around(+v); if (!p || !p.why) { pan = null; act({ cmd: "other", id: +v }); } }
      else if ((v = pick(t, "data-off"))) act({ cmd: "dismiss", id: +v });
      else if ((v = pick(t, "data-rhome"))) { p = v.split(":"); act({ cmd: "rescue", go: "home", who: p[0], i: p.length > 1 ? +p[1] : null }); }
      else if ((v = pick(t, "data-jstop"))) act({ cmd: "medical_stop", id: +v });
      else if ((v = pick(t, "data-jdoor"))) act({ cmd: "door" });
      else if ((v = pick(t, "data-jgo"))) act({ cmd: "door_go", id: +v });
      else if (pick(t, "data-keep")) act({ cmd: "keep" });
      else if ((v = pick(t, "data-exit")) !== null) { medExit = v; render(); }
      else if ((v = pick(t, "data-looker"))) {                  // one of them has to stay chosen
        lookers[v] = lookers[v] ? 0 : 1;
        if (!lookers.engineer && !lookers.ops) lookers[v === "ops" ? "engineer" : "ops"] = 1;
        render(); replace();
      }
      else if ((v = pick(t, "data-look"))) {
        if (v === "all") looks = { all: looks.all ? 0 : 1, cockpit: looks.cockpit };
        else { looks[v] = looks[v] ? 0 : 1; if (v !== "cockpit") looks.all = 0; }
        render();
      }
      else if ((v = pick(t, "data-arr"))) { arrAt = v; arrTime = 0; render(); }
      else if ((v = pick(t, "data-wrwy")) !== null) waitAt("runway", v);
      else if ((v = pick(t, "data-wgate")) !== null) { if (!v) arrGroup = ""; waitAt("stand", v); }
      else if ((v = pick(t, "data-wgroup"))) { arrGroup = v; arrPage = 0; render(); replace(); }
      else if ((v = pick(t, "data-wpage"))) { arrPage += +v; render(); replace(); }
      else if (pick(t, "data-talk")) { allTalk = !allTalk; render(); replace(); }
      else if (pick(t, "data-hist")) openPage("history");
      else if ((v = pick(t, "data-mode"))) { mode = v; remember(); render(); replace(); }
      else if ((v = pick(t, "data-runway"))) { runway = v; render(); }
      else if ((v = pick(t, "data-stand"))) { stand = v; render(); }
      else if ((v = pick(t, "data-group"))) { group = v; page = 0; render(); replace(); }
      else if ((v = pick(t, "data-stand-page"))) { page += +v; render(); }
      else if ((v = pick(t, "data-unit"))) { p = v.split(":"); want[p[0]] = Math.max(0, (want[p[0]] || 0) + (+p[1] > 0 && wanted() >= MOST ? 0 : +p[1])); remember(); render(); }
      else if ((v = pick(t, "data-aim"))) act({ cmd: "hose", target: v, on: !(S && S.hoses.hasOwnProperty(v)) });
      else if ((v = pick(t, "data-fire"))) act({ cmd: "fire", target: v, on: !(S && S.fires && S.fires[v] && !S.fires[v].out) });
      else if ((v = pick(t, "data-eside"))) { evSide = v; render(); }
      else if ((v = pick(t, "data-place"))) { place_ = v; render(); }
      else if ((v = pick(t, "data-who"))) { medWho = v; render(); replace(); }
      else if ((v = pick(t, "data-cuffs"))) { medCuffs = +v; render(); }
      else if ((v = pick(t, "data-vol"))) act({ cmd: "config", volume: S.config.volume + +v });
      else if ((v = pick(t, "data-talk"))) act({ cmd: "config", talk: S.config.talk + +v });
      else if ((v = pick(t, "data-rate"))) { if (v !== "custom") act({ cmd: "event", do: "rate", rate: v }); }
      else if ((v = pick(t, "data-pct"))) act({ cmd: "event", do: "rate", pct: LADDER[Math.max(0, Math.min(LADDER.length - 1, LADDER.indexOf(S.events.pct) + +v))] });
      else if ((v = pick(t, "data-evcat")) !== null) { if (!v || stories(v).length) { evCat = v; evId = ""; evPage = 0; render(); replace(); } }
      else if ((v = pick(t, "data-evsev"))) {
        p = (S.events.off_sev || []).slice(); v = +v;
        if (p.indexOf(v) >= 0) p.splice(p.indexOf(v), 1); else if (p.length < 2) p.push(v);         // one stays on
        act({ cmd: "event", do: "pick", sev: p }); S.events.off_sev = p; render(); replace();
      }
      else if ((v = pick(t, "data-evpart"))) {
        if (evParts.indexOf(v) >= 0) evParts = evParts.replace(v, ""); else if (partsOf(stories(evCat, evId)).indexOf(v) >= 0) { evParts += v; evWhen = ""; }
        render();
      }
      else if ((v = pick(t, "data-unplan"))) { act({ cmd: "event", do: "cancel", n: +v || null }); S.events.planned = +v ? S.events.planned.filter(function (q) { return q.n !== +v; }) : []; render(); replace(); }
      else if ((v = pick(t, "data-evid")) !== null) { evId = v; render(); }
      else if ((v = pick(t, "data-evmore"))) { p = Math.ceil(stories(evCat).length / 9); evPage = (evPage + +v + p) % p; render(); replace(); }
      else if ((v = pick(t, "data-evwhen"))) { evWhen = v; evParts = ""; render(); }
      else if (why(pick(t, "data-why"))) return;
      else if ((v = pick(t, "data-answer"))) act({ cmd: "event", do: "answer", i: +v });
      else if ((v = pick(t, "data-ev"))) {
        if (v === "report") { asking = S.events.active.n; render(); }
        else if (v === "again") act({ cmd: "voice", do: "again" });
        else if (v === "fetch") { medKey = ""; fold.med = false; setTab("medical"); }
        else if (v !== "help" || !S.events.active.asked) act({ cmd: "event", do: v });
      }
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
      act({ cmd: "dispatch", where: mode, runway: runway || nearestRunway(), stand: stand, units: chosen() });
    });
    tap(el("em-rescue-go"), function () { if (S && !el("em-rescue-go").classList.contains("off")) callRescue(); });
    tap(el("em-rescue-home"), function () { act({ cmd: "rescue", go: "home" }); });
    tap(el("em-follow"), function () { act({ cmd: "follow" }); });
    tap(el("em-form"), function () { act({ cmd: "form" }); });
    tap(el("em-dismiss"), function () { act({ cmd: "dismiss" }); });
    tap(el("em-clear"), function () { act({ cmd: "clear" }); });
    tap(el("em-salute"), function () {
      if (S && S.salute) act({ cmd: "water_off" });
      else if (place_ === "map") { setTab("map"); picking = true; zoom = Math.min(zoom, 2); render(); }
      else act({ cmd: "salute", where: place_ });
    });
    tap(el("em-center"), function () { pan = null; render(); });
    tap(el("em-ev-go"), function () {
      if (!S || !evWhen && !evParts) return;
      act({ cmd: "event", do: "plan", when: evWhen || evParts, cat: evCat, id: evId || null });
      if (evWhen !== "now") { evWhen = evParts = ""; render(); }         // a second tap does not plan it twice, nor start one now
    });
    tap(el("em-peek"), function (e) {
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
        if (v === "now") act({ cmd: "dispatch", where: "now", units: chosen() });
        else if (v === "event") act({ cmd: "event", do: "plan", when: "now", cat: "", id: null });
        else if (v === "home") act({ cmd: "rescue", go: "home" });
        else if (v === "away" || v === "call") act({ cmd: "tug", "do": v });
        else act({ cmd: v });
        armPeek(); return;
      }
      closePeek(false); toggle();
      setTab(a || !full() ? "events" : S && S.medical ? "medical" : "dispatch");
    });
    for (var x = ["em-tug-pad", "em-peek"], y = 0; y < 2; y++) { el(x[y]).addEventListener("mousedown", tugKey); el(x[y]).addEventListener("mouseleave", tugOff); }
    document.addEventListener("mouseup", tugOff);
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
    tap(el("em-board"), function () {
      if (!S || el("em-board").classList.contains("off")) return;
      var J = S.jobs || [], i;
      for (i = 0; i < J.length; i++) if (J[i].who === "board") { setTab("medical"); return; }
      act({ cmd: "board", exit: medExit || null });
    });
    tap(el("em-look-go"), function () {
      if (!S || el("em-look-go").classList.contains("off")) return;
      var k, out = [];
      for (k in looks) if (looks.hasOwnProperty(k) && looks[k]) out.push(k);
      act({ cmd: "inspect", what: S.survey ? "stop" : out.join(",") || "all", who: lookers.engineer && lookers.ops ? "both" : lookers.ops ? "ops" : "engineer" });
    });
    tap(el("em-evac-go"), function () {
      if (!S || el("em-evac-go").classList.contains("off")) return;
      act(S.evac ? { cmd: "pack" } : { cmd: "evacuate", side: evSide });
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
