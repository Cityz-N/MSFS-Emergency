/* MSFS 2020 remembers which toolbar panels were open. MSFS 2024 does not: there the icon had to be called from the toolbar on every flight.
   But MSFS 2024 runs the scripts in this folder together with its tablet. So this one opens the panel again once a flight runs, if the pilot had it open.
   It is no app of the tablet: nothing appears there. MSFS 2020 has no tablet and never reads it.
   The panel notes when it was opened (MSFSEM_UP) and closed (MSFSEM_SHUT); how the pilot left it (MSFSEM_OPEN) is decided here. */
(function () {
  "use strict";
  var PANEL = "PANEL_MSFS_EMERGENCY", EVENT = "MSFSEM_SHOW";             // the panel's definition says that this event opens it (build/package.py)
  var MENUS = { 11: 1, 12: 1, 13: 1, 14: 1, 15: 1, 21: 1, 32: 1 };       // CAMERA STATE while loading and in menus, as in companion/simlink.py
  var STEP = 2000, SETTLE = 3, PAUSE = 4, TRIES = 3, SURE = 3;    // a look every two seconds; the others count looks: before the first try, between tries, until "closed" is believed
  var flight = false, clock = -1, looks, tries, wait, gone, done, up, shut;

  function get(key) { try { return JSON.parse(GetStoredData(key) || "null"); } catch (e) { return null; } }
  function put(key, value) { try { SetStoredData(key, JSON.stringify(value)); } catch (e) { /* ignore */ } }
  function read(name, unit) { try { return SimVar.GetSimVarValue(name, unit) || 0; } catch (e) { return 0; } }

  /* Whoever used the panel before it could be remembered had it open. A new pilot calls it from the toolbar once. */
  function wanted() {
    var left = get("MSFSEM_OPEN");
    return left === null ? get("MSFSEM_PREFS") !== null || get("MSFSEM_POS") !== null : left === 1;
  }

  function look() {
    var camera = Math.round(read("CAMERA STATE", "number")), t = read("E:SIMULATION TIME", "seconds"), moved = t !== clock, u, s;
    if (camera <= 0 || MENUS[camera] || t < clock) { flight = false; clock = t; return; }
    clock = t;
    if (!moved) return;                                          // paused: a panel that goes away now was not closed by the pilot
    u = get("MSFSEM_UP"); s = get("MSFSEM_SHUT");
    if (!flight) { flight = true; looks = tries = wait = gone = 0; done = false; up = u; shut = s; }
    looks++;
    if (u !== up) { up = u; done = true; put("MSFSEM_OPEN", 1); }                  // opened, from here or by the pilot
    if (s === shut) gone = 0;
    else if (++gone >= SURE) { shut = s; gone = 0; done = true; if (s > (up || 0)) put("MSFSEM_OPEN", 0); }     // closed, and the flight goes on
    if (done || looks < SETTLE) return;
    if (tries >= TRIES || !wanted()) { done = true; return; }
    if (wait > 0) { wait--; return; }
    wait = PAUSE;
    if (tries++ % 2) Coherent.call("TOOLBAR_BUTTON_TOGGLE", PANEL, true);          // the way the toolbar itself does it
    else Coherent.trigger("LAUNCH_FLOW_EVENT_TO_GLOBAL_FLOW_FROM_VIEW", EVENT);
  }

  if (window.meOpener) return;                               // once is enough
  window.meOpener = true;
  setInterval(function () { try { look(); } catch (e) { /* never a reason to disturb the tablet */ } }, STEP);
})();
