"use strict";
const $ = id => document.getElementById(id);
const MODES = ["static", "shift", "pulse", "wave", "marquee", "gradient"];
const SOURCES = ["rainbow", "random", "colour", "list", "gradient"];
const DIRS = ["right", "left", "down", "up", "radial", "radial_in"];
const KINDS = ["ripple", "fade", "line"], TRIGS = ["press", "release"];
const MEDIA = ["Volume up", "Volume down", "Play/pause", "Stop", "Mute", "Next track", "Previous track"];
const MEDIA_SHORT = ["Vol +", "Vol −", "Play", "Stop", "Mute", "Next", "Prev"];
const BADGE = { shift: "shift", pulse: "pulse", wave: "wave", marquee: "march" };
const COPILOT = 95, CAPS = 0x30, FN = 90, MAX_LAYERS = 10;
const TABS = ["Lighting", "Live", "Reactive", "Performance", "Keys", "Settings"];
const PICK = new Set(["Lighting", "Reactive", "Performance", "Keys"]);   // tabs that select keys
const COOL = [34, 92, 150], WARM = [214, 150, 40], DARK = [20, 22, 30];

let L = {}, R = {}, RING = {}, GROUPS = {}, NAMES = {}, DISP = {}, B = [0, 0, 1, 1];
let tab = "Lighting", editZone = "keys", P = 0, state = null, glob = {}, presets = {}, fx = {}, loading = false;
const sets = { Lighting: new Set(), Reactive: new Set(), Performance: new Set(), Keys: new Set() };   // one selection per tab
const ledSel = new Set();                                  // Lighting, when editing the perimeter
const work = { keys: [], perimeter: [] };                  // layers being edited
let lcols = [[255, 255, 255]], rcols = [[255, 255, 255]], snapRows = [[0, 0, 0], [0, 0, 0], [0, 0, 0]];
let TARGETS = [], targetPick = null;
const keyEl = {}, ledEl = {};

// ---- small helpers ----
const hex = c => typeof c === "string" ? c : "#" + c.map(v => Math.round(v).toString(16).padStart(2, "0")).join("");
const rgb = h => [1, 3, 5].map(i => parseInt(h.slice(i, i + 2), 16));
const lum = c => (0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]) / 255;
const mix = (a, b, t) => a.map((v, i) => Math.round(v + (b[i] - v) * Math.max(0, Math.min(1, t))));
const hue = h => { const f = n => { const k = (n + h / 30) % 12; return Math.round(255 * (0.5 - 0.5 * Math.max(-1, Math.min(k - 3, 9 - k, 1)))); }; return [f(0), f(8), f(4)]; };
const name = bit => DISP[bit] || NAMES[bit] || String(bit);
const fill = (el, items, fmt = x => x) => { el.innerHTML = ""; items.forEach(x => { const o = document.createElement("option"); o.value = Array.isArray(x) ? x[0] : x; o.textContent = Array.isArray(x) ? x[1] : fmt(x); el.append(o); }); };
const zoneWord = z => z === "keys" ? "keys" : "LEDs";

function toast(msg, cls = "", details = "") {
  const t = document.createElement("div"); t.className = "toast " + cls;
  const m = document.createElement("span"); m.textContent = msg; t.append(m);
  if (details) {
    const b = document.createElement("button"), pre = document.createElement("pre");
    b.textContent = "details"; b.setAttribute("aria-expanded", "false"); pre.hidden = true; pre.textContent = details;
    b.onclick = () => { pre.hidden = !pre.hidden; b.textContent = pre.hidden ? "details" : "hide"; b.setAttribute("aria-expanded", String(!pre.hidden)); };
    t.append(b, pre);
  }
  $("toasts").append(t); setTimeout(() => t.remove(), details ? 15000 : 5000);
}
async function api(path, body) {
  try {
    const r = await fetch("/api/" + path, body === undefined ? {} :
      { method: "POST", headers: { "X-Panel": "1", "Content-Type": "application/json" }, body: JSON.stringify(body) });
    return await r.json();
  } catch (e) { return { ok: false, message: String(e) }; }
}
// What a result means for a person: one short line, the bytes / error text behind "details".
function verdict(r) {
  const det = [r.message, r.details].filter(Boolean).join("\n"), m = r.message || "";
  if (r.ok === false) {
    if (/^bad value:/.test(m)) return ["Not saved: " + m.replace(/^bad value:\s*/, ""), "bad", ""];
    if (/fetch|NetworkError/i.test(m)) return ["The panel did not answer", "bad", det];
    if (!m || /no reply|not found|disconnected|did not confirm|timed? ?out/i.test(m)) return ["The keyboard did not answer", "bad", det];
    return ["Something went wrong", "bad", det];
  }
  if (r.verified === true) return ["Saved and verified", "", r.details || ""];
  if (r.verified === false) return ["Saved, but the read-back differs", "warn", det];
  return [m && m.length < 50 ? m : "Done", "", ""];
}
async function act(path, body, label) {
  const r = await api(path, body), [msg, cls, det] = verdict(r);
  toast(label + " · " + msg, cls, det);
  return r;
}

// ---- keyboard drawing ----
function drawKb() {
  const kb = $("kb"); kb.innerHTML = "";
  for (const bit of Object.keys(R)) {
    const [l, t, w, h] = R[bit], k = document.createElement("button");
    k.type = "button"; k.className = "key"; k.dataset.bit = bit; k.dataset.kind = "key";
    k.style.cssText = `--x:${l - B[0]};--y:${t - B[1]};--w:${w};--h:${h}`;
    const a = document.createElement("span"), b = document.createElement("span");
    a.className = "kl"; a.textContent = name(bit); b.className = "kx"; k.append(a, b);
    k.setAttribute("aria-label", name(bit)); kb.append(k); keyEl[bit] = k;
  }
  for (const bit of Object.keys(RING)) {
    const k = document.createElement("button");
    k.type = "button"; k.className = "led"; k.dataset.bit = bit; k.dataset.kind = "led";
    k.style.cssText = `--x:${RING[bit][0] - B[0]};--y:${RING[bit][1] - B[1]}`;
    k.setAttribute("aria-label", "LED " + (+bit + 1)); kb.append(k); ledEl[bit] = k;
  }
  kb.addEventListener("pointerdown", onDown);
  kb.addEventListener("pointermove", onMove);
  kb.addEventListener("pointerup", () => drag = null);
  kb.addEventListener("pointercancel", () => drag = null);
  kb.addEventListener("click", e => { if (e.detail === 0) onDown(e); });   // keyboard: Enter / Space
}
function fit() {
  const kb = $("kb"), bw = B[2] - B[0], bh = B[3] - B[1];
  const u = Math.max(18, Math.min(($("kbwrap").clientWidth - 40) / bw, innerHeight * 0.46 / bh, 72));
  kb.style.setProperty("--u", u + "px"); kb.style.width = bw * u + "px"; kb.style.height = bh * u + "px";
}
new ResizeObserver(() => fit()).observe(document.documentElement);

// ---- selection (each tab has its own) ----
const mode = () => !PICK.has(tab) ? "none" : tab === "Lighting" && editZone === "perimeter" ? "leds" : "keys";
const NOSEL = new Set();
const curSet = () => mode() === "leds" ? ledSel : sets[tab] || NOSEL;
let drag = null;
function onDown(e) {
  const el = e.target.closest("[data-bit]"), m = mode();
  if (!el || m === "none" || el.dataset.kind !== (m === "leds" ? "led" : "key")) return;
  const bit = +el.dataset.bit, S = curSet();
  if (tab === "Keys") {                                    // one key at a time
    const had = S.has(bit); S.clear(); if (!had) S.add(bit); selChanged(); return;
  }
  if (e.type === "click") { toggle(bit, !S.has(bit)); return; }
  drag = !S.has(bit); toggle(bit, drag); $("kb").setPointerCapture(e.pointerId);
}
function onMove(e) {
  if (drag === null) return;
  const el = document.elementFromPoint(e.clientX, e.clientY)?.closest("[data-bit]");
  if (el && el.dataset.kind === (mode() === "leds" ? "led" : "key")) toggle(+el.dataset.bit, drag);
}
function toggle(bit, on) { const S = curSet(); const had = S.has(bit); on ? S.add(bit) : S.delete(bit); if (had !== on) selChanged(); }
function selChanged() {
  paint(); info();
  if (tab === "Performance" && sets.Performance.size === 1) loadPerfKey([...sets.Performance][0]);
  if (tab === "Keys") keysPanel();
}
const bitsArg = () => curSet().size ? [...curSet()].sort((a, b) => a - b) : undefined;
function info() {
  const n = curSet().size, m = mode();
  $("selinfo").textContent = m === "none" ? "" : n + " selected" + (n || tab === "Keys" ? "" : " (none = all)");
  const w = n ? `${n} selected ${zoneWord(editZone)}` : `all ${zoneWord(editZone)}`;
  $("l-add").textContent = `Add layer for ${w}`;
  $("l-add").disabled = work[editZone].length >= MAX_LAYERS;
  $("r-apply").textContent = `Apply to ${sets.Reactive.size ? sets.Reactive.size + " selected keys" : "all keys"}`;
  $("p-apply").textContent = `Apply to ${sets.Performance.size} selected key${sets.Performance.size === 1 ? "" : "s"}`;
  $("p-apply").disabled = !sets.Performance.size;
  document.querySelectorAll("#quickbtns button").forEach(b => {
    const n = b.dataset.q;
    b.disabled = m === "none" || (tab === "Keys" && n !== "None") || (m === "leds" && n !== "All" && n !== "None");
  });
  Object.values(keyEl).forEach(k => k.tabIndex = m === "keys" ? 0 : -1);
  Object.values(ledEl).forEach(k => k.tabIndex = m === "leds" ? 0 : -1);
  $("kb").dataset.mode = m;
}
function quickButtons() {
  const box = $("quickbtns"); box.innerHTML = "";
  ["All", "None", "Letters", "WASD", "F-row", "Numbers", "Arrows"].forEach(n => {
    const b = document.createElement("button"); b.textContent = n; b.dataset.q = n;
    b.onclick = () => {
      const S = curSet(), led = mode() === "leds";
      const bits = n === "All" ? Object.keys(led ? RING : L).map(Number) : n === "None" ? [] : GROUPS[n] || [];
      S.clear(); bits.forEach(x => S.add(x)); selChanged();
    };
    box.append(b);
  });
}

// ---- painting: each tab paints the real state of the keyboard ----
function layerColours(layers, bits, xOf) {
  const out = {};
  for (const l of layers) {
    const have = l.bits ? new Set(l.bits) : null, mine = have ? bits.filter(b => have.has(b)) : bits;
    if (!mine.length) continue;
    const xs = mine.map(xOf), lo = Math.min(...xs), hi = Math.max(...xs);
    for (const b of mine) out[b] = colourOf(l, xOf(b), lo, hi);
  }
  return out;
}
function colourOf(l, x, lo, hi) {
  const cs = l.colours || [], t = hi > lo ? (x - lo) / (hi - lo) : 0;
  if (l.mode === "static") return { c: cs[0] || [255, 255, 255] };
  if (l.mode === "gradient" && cs.length) {                // stops are spread evenly, by x
    const f = t * (cs.length - 1), i = Math.min(cs.length - 2, Math.floor(f));
    return { c: cs.length === 1 ? cs[0] : mix(cs[i], cs[i + 1], f - i) };
  }
  const badge = BADGE[l.mode] || "?";                      // animated: first colour + a badge
  if (l.source === "rainbow") return { c: hue(t * 300), x: badge };
  if (cs.length && l.source !== "random") return { c: cs[0], x: badge };
  return { c: [128, 128, 128], x: badge };
}
function remapText(r) {
  const lines = [];
  if (!(r.read_type === 4 && r.target === r.key)) {        // a key bound to itself is not bound
    lines.push(r.read_type === 3 ? (MEDIA_SHORT[r.target] || "media") : r.target === COPILOT ? "Copilot"
      : r.read_type === 4 ? "→ " + name(r.target) : "bound");
  }
  if (r.second) lines.push("hold → " + name(r.second[r.second.length - 1]));
  return lines;
}
function paintLight() {
  const keys = Object.keys(L).map(Number), leds = Object.keys(RING).map(Number);
  const kc = layerColours(work.keys, keys, b => L[b][0]);
  const lc = layerColours(work.perimeter, leds, b => RING[b][0]);
  return { keys: b => kc[b] || { c: DARK }, leds: b => lc[b] || { c: DARK } };
}
function paintPerf() {
  const pi = state?.perf_info || {};
  return { keys: b => {
    const i = pi[b]; if (!i) return {};
    return { c: mix(COOL, WARM, (i.act - 0.6) / 3.4), x: i.act.toFixed(1), cls: i.rt ? "rt" : "",
      title: `Actuation ${i.act} mm` + (i.rt ? `, rapid trigger on, release ${i.release} mm` : ", rapid trigger off") };
  }, leds: () => ({ c: DARK }) };
}
function paintKeys() {
  const map = {};
  (state?.remaps || []).forEach(r => { const t = remapText(r); if (t.length) map[r.key] = t.join("\n"); });
  return { keys: b => map[b] ? { x: map[b], cls: "bound" } : {}, leds: () => ({ c: DARK }) };
}
function paint() {
  const p = tab === "Performance" ? paintPerf() : tab === "Keys" ? paintKeys() : paintLight();
  const m = mode();
  const one = (el, d, sel) => {
    el.className = el.dataset.kind + (d.cls ? " " + d.cls : "") + (sel ? " sel" : "");
    el.style.background = d.c ? `rgb(${d.c})` : ""; el.style.color = d.c ? (lum(d.c) > 0.55 ? "#111" : "#fff") : "";
    el.setAttribute("aria-pressed", String(!!sel)); el.title = d.title || name(el.dataset.bit);
  };
  for (const [bit, el] of Object.entries(keyEl)) {
    const d = p.keys(+bit); one(el, d, m === "keys" && curSet().has(+bit));
    el.children[1].textContent = d.x || "";
  }
  for (const [bit, el] of Object.entries(ledEl)) { one(el, p.leds(+bit), m === "leds" && ledSel.has(+bit)); el.title = "LED " + (+bit + 1); }
  const lg = $("legend");
  lg.innerHTML = tab === "Performance" ? 'actuation <span class="legend-bar"></span> 0.6 → 4.0 mm &nbsp; <span class="dot"></span> rapid trigger' : "";
}

// ---- status ----
async function poll() {
  const s = await api("status"), pill = $("status");
  if (s.connected === undefined) { pill.textContent = "panel unreachable"; pill.className = "pill bad"; return; }
  pill.textContent = s.connected ? "connected" + (s.effect ? " · live: " + s.effect + (s.paused ? " (paused)" : "") : "") : "keyboard not found";
  pill.className = "pill " + (s.connected ? "ok" : "bad");
  $("cam").hidden = !s.cam;
  if (s.connected && !state && !loading) boot();
}
$("camclose").onclick = async () => { await act("cam/close", {}, "Close CAM"); poll(); };

// ---- reading the keyboard ----
async function syncActive() {
  const s = await api("active");
  if (s.ok) P = s.profile;
  $("profile").value = P;
  $("profnote").textContent = s.ok ? "" : "(the keyboard did not say; showing the saved value)";
}
async function boot() { loading = true; await syncActive(); await load(true); loading = false; }
const fromState = a => (a || []).map(x => ({ ...x, kept: !x.exact, fromKb: true }));
async function load(refresh, keepWork) {
  const r = await api("state?profile=" + P + (refresh ? "&refresh=true" : ""));
  if (!r.state) { toast("Read keyboard · " + verdict({ ...r, ok: false })[0], "bad", r.message || ""); return; }
  state = r.state; glob = r.global || {};
  $("g-err").textContent = r.error || "";
  $("b-keys").value = glob.brightness?.keys ?? 100; $("b-perimeter").value = glob.brightness?.perimeter ?? 100;
  $("s-serial").textContent = glob.serial || "–"; $("s-fw").textContent = glob.firmware || "–";
  $("s-idle").value = state.idle ?? 0; $("s-poll").value = state.polling;
  $("s-win").checked = !!state.win_lock; $("s-fn").checked = !!state.fn_lock;
  snapRows = [0, 1, 2].map(i => [...(state.snap?.[i] || [0, 0, 0])]); drawSnap();
  if (!keepWork) { work.keys = fromState(state.keys); work.perimeter = fromState(state.perimeter); loadReactive(); }
  drawLayers(); drawRemaps(); keysPanel();
  if (tab === "Performance" && sets.Performance.size === 1) loadPerfKey([...sets.Performance][0]);
}

// ---- lighting tab ----
function cols(box, arr, after) {
  box.innerHTML = "";
  arr.forEach((c, i) => {
    const e = document.createElement("input"); e.type = "color"; e.value = hex(c); e.setAttribute("aria-label", "Colour " + (i + 1));
    e.oninput = () => { arr[i] = rgb(e.value); after && after(); }; box.append(e);
  });
}
function syncLightingForm() {
  const m = $("l-mode").value, src = $("l-source").value, anim = !["static", "gradient"].includes(m);
  $("f-source").hidden = !anim; $("f-speed").hidden = !anim || ["gradient"].includes(m);
  $("f-dir").hidden = !["wave", "marquee"].includes(m); $("f-size").hidden = m !== "wave";
  $("f-cols").hidden = anim && !["colour", "list", "gradient"].includes(src);
  $("l-addcol").disabled = lcols.length >= 10; void src;
}
function drawLayers() {
  const arr = work[editZone], box = $("l-list"); box.innerHTML = "";
  $("l-count").textContent = `${arr.length} / ${MAX_LAYERS} layers`;
  if (!arr.length) { const e = document.createElement("p"); e.className = "note"; e.textContent = "No layers: the " + (editZone === "keys" ? "keys are" : "LEDs are") + " off."; box.append(e); }
  arr.forEach((x, i) => {
    const d = document.createElement("div"); d.className = "layer" + (x.kept ? " kept" : "");
    const txt = document.createElement("span"); txt.className = "grow";
    txt.textContent = `${i + 1}. ${x.mode} · ${x.bits ? x.bits.length : "all"} ${zoneWord(editZone)} `;
    (x.colours || []).slice(0, 6).forEach(c => { const s = document.createElement("span"); s.className = "sw"; s.style.background = hex(c); txt.append(s, " "); });
    if (x.kept) { const t = document.createElement("span"); t.className = "tag"; t.textContent = "kept"; t.title = "Kept as read: sent back unchanged. " + (x.hex || ""); txt.append(t); }
    d.append(txt);
    const btn = (label, aria, fn, off) => { const b = document.createElement("button"); b.textContent = label; b.setAttribute("aria-label", aria); b.disabled = !!off; b.onclick = fn; d.append(b); };
    const move = k => () => { [arr[i], arr[i + k]] = [arr[i + k], arr[i]]; drawLayers(); };
    btn("↑", `Move layer ${i + 1} up`, move(-1), i === 0);
    btn("↓", `Move layer ${i + 1} down`, move(1), i === arr.length - 1);
    btn("✕", `Delete layer ${i + 1}`, () => { arr.splice(i, 1); drawLayers(); });
    box.append(d);
  });
  paint(); info();
}
$("l-addcol").onclick = () => { lcols.push([255, 255, 255]); cols($("l-cols"), lcols); syncLightingForm(); };
$("l-delcol").onclick = () => { lcols.length > 1 && lcols.pop(); cols($("l-cols"), lcols); syncLightingForm(); };
$("l-mode").onchange = $("l-source").onchange = syncLightingForm;
$("l-add").onclick = () => {
  const arr = work[editZone]; if (arr.length >= MAX_LAYERS) return;
  const spec = { mode: $("l-mode").value, source: $("l-source").value, speed: +$("l-speed").value, size: +$("l-size").value,
    direction: $("l-dir").value, colours: lcols.map(c => [...c]) };
  const b = bitsArg(); if (b) spec.bits = b;
  arr.push(spec); drawLayers();
};
$("l-clear").onclick = () => { work[editZone] = []; drawLayers(); };
$("l-zone").onchange = e => { editZone = e.target.value; drawLayers(); };
const payload = () => work[editZone].map(x => x.fromKb ? { raw: x.hex } : x);   // loaded layers go back as read
$("l-apply").onclick = async () => {
  if (!work[editZone].length && !confirm(`There are no layers. This turns the ${editZone === "keys" ? "keys" : "perimeter LEDs"} off. Continue?`)) return;
  const r = await act("lighting", { profile: P, zone: editZone, layers: payload() }, "Lighting");
  if (r.ok) load(true);
};
$("l-off").onclick = async () => { const r = await act("lighting", { profile: P, zone: editZone, layers: [] }, "Zone off"); if (r.ok) load(true); };
["keys", "perimeter"].forEach(z => $("b-" + z).onchange = e => act("brightness", { zone: z, value: +e.target.value }, "Brightness"));

// ---- live tab ----
async function loadFx() {
  const r = await api("effects"); fx = r.effects || {};
  fill($("fx"), Object.entries(fx).map(([k, v]) => [k, v.name])); fxOpts();
}
function fxOpts() {
  const box = $("fx-opts"); box.innerHTML = ""; const o = fx[$("fx").value]?.options || {};
  for (const [k, v] of Object.entries(o)) {
    const l = document.createElement("label"), i = document.createElement("input"); l.append((v.label || k) + " "); l.append(i); l.className = "row"; i.dataset.k = k;
    if (v.type === "colour") { i.type = "color"; i.value = hex(v.default); i.dataset.t = "c"; }
    else { i.type = "range"; i.min = v.min; i.max = v.max; i.step = v.step || 1; i.value = v.default; }
    box.append(l);
  }
}
$("fx").onchange = fxOpts;
$("fx-start").onclick = async () => {
  const o = {}; $("fx-opts").querySelectorAll("input").forEach(i => o[i.dataset.k] = i.dataset.t ? rgb(i.value) : +i.value);
  await act("effects/start", { name: $("fx").value, options: o }, "Live effect"); poll();
};
$("fx-pause").onclick = async () => { await act("effects/pause", {}, "Pause"); poll(); };
$("fx-stop").onclick = async () => { await act("effects/stop", {}, "Stop effect"); poll(); };

// ---- reactive tab ----
function syncReactiveForm() {
  $("f-rsize").hidden = $("r-kind").value === "fade";
  $("f-rcols").hidden = !["colour", "list", "gradient"].includes($("r-source").value);
}
function loadReactive() {                                  // every field comes from the keyboard
  const rx = state?.reactive, note = $("r-note");
  sets.Reactive.clear();
  if (!rx) note.textContent = "Reactive lighting is off on this profile.";
  else if (!rx.exact) note.textContent = "The keyboard has a reactive setting this panel cannot edit. Applying a new one replaces it.";
  else {
    note.textContent = "Loaded from the keyboard.";
    $("r-kind").value = rx.kind; $("r-trig").value = rx.trigger; $("r-source").value = rx.source;
    $("r-speed").value = rx.speed; if (rx.size) $("r-size").value = rx.size;
    rcols = rx.colours?.length ? rx.colours.map(c => [...c]) : [[255, 255, 255]]; cols($("r-cols"), rcols);
    rx.bits.forEach(b => sets.Reactive.add(b));
  }
  syncReactiveForm();
}
$("r-kind").onchange = $("r-source").onchange = syncReactiveForm;
$("r-addcol").onclick = () => { if (rcols.length < 10) rcols.push([255, 255, 255]); cols($("r-cols"), rcols); };
$("r-delcol").onclick = () => { rcols.length > 1 && rcols.pop(); cols($("r-cols"), rcols); };
$("r-apply").onclick = async () => {
  const r = await act("reactive", { profile: P, spec: { kind: $("r-kind").value, trigger: $("r-trig").value, source: $("r-source").value,
    speed: +$("r-speed").value, size: +$("r-size").value, colours: rcols, bits: bitsArgFor("Reactive") } }, "Reactive");
  if (r.ok) load(true, true);
};
$("r-off").onclick = async () => { const r = await act("reactive", { profile: P, spec: null }, "Reactive off"); if (r.ok) load(true, true); };
const bitsArgFor = t => sets[t].size ? [...sets[t]].sort((a, b) => a - b) : undefined;

// ---- performance tab ----
const out = () => { $("p-relv").textContent = $("p-rel").value; $("p-actv").textContent = $("p-act").value; };
$("p-rel").oninput = $("p-act").oninput = out; out();
const perfVals = () => ({ rt: $("p-rt").checked, release: +$("p-rel").value, act: +$("p-act").value });
function loadPerfKey(bit) {
  const i = state?.perf_info?.[bit]; if (!i) { $("p-cur").textContent = name(bit) + ": no values read for this key."; return; }
  $("p-rt").checked = i.rt; if (i.rt && i.release) $("p-rel").value = i.release; $("p-act").value = i.act; out();
  $("p-cur").textContent = `${name(bit)}: actuation ${i.act} mm, ` + (i.rt ? `rapid trigger on, release ${i.release} mm` : "rapid trigger off") + ".";
}
$("p-apply").onclick = async () => {
  const v = perfVals(), r = await act("perf", { profile: P, entries: [...sets.Performance].map(key => ({ key, ...v })) }, "Performance");
  if (r.ok) load(true, true);
};
async function loadPresets() { presets = await api("presets"); fill($("p-presets"), Object.keys(presets)); }
$("p-save").onclick = async () => { const n = $("p-name").value.trim(); if (!n) return; await act("presets", { name: n, data: perfVals() }, "Save preset"); loadPresets(); };
$("p-del").onclick = async () => { await act("presets/delete", { name: $("p-presets").value }, "Delete preset"); loadPresets(); };
$("p-load").onclick = () => { const v = presets[$("p-presets").value]; if (!v) return; $("p-rt").checked = v.rt; $("p-rel").value = v.release; $("p-act").value = v.act; out(); };

// ---- snap: 3 fixed slots ----
function keyOptions() {
  const keys = Object.keys(L).map(Number).sort((a, b) => L[a][1] - L[b][1] || L[a][0] - L[b][0]);
  return [[0, "—"], ...keys.map(b => [b, name(b)])];
}
function drawSnap() {
  const box = $("snap"); box.innerHTML = "";
  snapRows.forEach((x, i) => {
    const d = document.createElement("div"); d.className = "layer";
    const on = document.createElement("input"); on.type = "checkbox"; on.checked = !!x[0]; on.onchange = () => x[0] = on.checked ? 1 : 0;
    const lab = document.createElement("label"); lab.append(on, `Slot ${i + 1} on`);
    const mk = j => { const s = document.createElement("select"); s.setAttribute("aria-label", `Slot ${i + 1} key ${j}`); fill(s, keyOptions()); s.value = x[j]; s.onchange = () => x[j] = +s.value; return s; };
    d.append(lab, mk(1), "↔", mk(2)); box.append(d);
  });
}
$("snap-apply").onclick = async () => { const r = await act("snap", { profile: P, pairs: snapRows }, "Snap pairs"); if (r.ok) load(true, true); };

// ---- keys tab ----
function buildTargets() {
  TARGETS = [...MEDIA.map((n, i) => ({ id: "m:" + i, label: n, media: true, value: i, search: "media " + n.toLowerCase() })),
    { id: "k:" + COPILOT, label: "Copilot key", media: false, value: COPILOT, search: "copilot" }];
  const keys = Object.keys(L).map(Number).filter(b => b !== CAPS && b !== FN && b !== COPILOT).sort((a, b) => L[a][1] - L[b][1] || L[a][0] - L[b][0]);
  keys.forEach(b => TARGETS.push({ id: "k:" + b, label: name(b), media: false, value: b,
    search: (name(b) + " " + (NAMES[b] && NAMES[b].length < 30 ? NAMES[b] : "")).toLowerCase() }));
}
function drawTargets() {
  const q = $("k-search").value.toLowerCase().trim(), box = $("k-targets"); box.innerHTML = "";
  TARGETS.filter(t => !q || t.search.includes(q)).forEach(t => {
    const b = document.createElement("button"); b.type = "button"; b.textContent = t.label; b.setAttribute("role", "option");
    b.setAttribute("aria-selected", String(targetPick?.id === t.id));
    b.onclick = () => { targetPick = t; if (t.media) $("k-dual").checked = false; drawTargets(); keysPanel(); };
    box.append(b);
  });
  if (!box.children.length) box.textContent = "Nothing matches.";
}
function keysPanel() {
  const k = [...sets.Keys][0], blocked = k === FN;
  $("k-from").textContent = k === undefined ? "none: click a key on the keyboard" : name(k);
  $("k-warn").textContent = blocked ? "Fn cannot be remapped." : "";
  $("k-dual").disabled = !!targetPick?.media; if (targetPick?.media) $("k-dual").checked = false;
  $("k-apply").disabled = k === undefined || blocked || !targetPick;
  $("k-reset").disabled = k === undefined;
}
$("k-search").oninput = drawTargets;
$("k-apply").onclick = async () => {
  const key = [...sets.Keys][0], t = targetPick; if (key === undefined || !t) return;
  const r = await act("remap", { profile: P, key, target: t.value, media: t.media, dual: $("k-dual").checked && !t.media }, "Remap");
  if (r.ok) load(true, true);
};
$("k-reset").onclick = async () => {
  const key = [...sets.Keys][0]; if (key === undefined) return;
  const r = await act("reset", { profile: P, key }, "Reset key"); if (r.ok) load(true, true);
};
function drawRemaps() {
  const box = $("k-list"); box.innerHTML = "";
  const rows = (state?.remaps || []).map(r => [r, remapText(r)]).filter(([, t]) => t.length);
  if (!rows.length) box.textContent = "No keys are rebound.";
  rows.forEach(([r, t]) => { const d = document.createElement("div"); d.className = "layer"; d.textContent = name(r.key) + "  " + t.join("  ·  "); box.append(d); });
}

// ---- settings tab ----
$("s-poll-apply").onclick = () => act("polling", { profile: P, value: +$("s-poll").value }, "Polling rate");
$("s-idle-apply").onclick = () => act("idle", { profile: P, value: +$("s-idle").value }, "Idle dim");
$("s-win").onchange = e => act("win", { profile: P, value: e.target.checked }, "Windows key lock");
$("s-fn").onchange = e => act("fn", { profile: P, value: e.target.checked }, "Fn lock");
$("s-start").onchange = e => act("startup", { value: e.target.checked }, "Start with Windows");
$("s-restore").onclick = async () => {
  if (!confirm("Restore defaults on this profile?\n\nThis removes ALL key binds, including the media binds on End, PgUp, PgDn, Insert, Scroll Lock and Pause. " +
    "It also turns off the snap pairs and the Win and Fn locks, and sets static white, brightness 100, 8000 Hz and rapid trigger off.")) return;
  const r = await act("restore", { profile: P }, "Restore defaults"); load(true);
};
$("profile").onchange = async e => {
  const want = +e.target.value; await act("profile", { profile: want }, "Profile " + (want + 1));
  await syncActive(); await load(true);                    // show what the keyboard says is active
};
$("refresh").onclick = () => boot();

// ---- tabs / init ----
function setTab(t) {
  tab = t;
  document.querySelectorAll("main > section").forEach(s => s.classList.toggle("on", s.id === "t-" + t));
  [...$("tabs").children].forEach(c => { const on = c.textContent === t; c.setAttribute("aria-selected", String(on)); c.tabIndex = on ? 0 : -1; });
  paint(); info();
}
(async function () {
  TABS.forEach(t => {
    const b = document.createElement("button"); b.textContent = t; b.setAttribute("role", "tab"); b.onclick = () => setTab(t); $("tabs").append(b);
  });
  fill($("l-mode"), MODES); fill($("l-source"), SOURCES); fill($("l-dir"), DIRS);
  fill($("r-kind"), KINDS); fill($("r-trig"), TRIGS); fill($("r-source"), SOURCES);
  cols($("l-cols"), lcols); cols($("r-cols"), rcols); syncLightingForm(); syncReactiveForm();
  const lay = await api("layout");
  if (!lay.layout) { toast("The panel did not answer", "bad", lay.message || ""); return; }
  L = lay.layout; R = lay.rects; RING = lay.ring; GROUPS = lay.groups; NAMES = lay.names; DISP = lay.display; B = lay.bounds;
  fill($("s-poll"), (lay.polling || []).map(h => [h, h + " Hz"]));
  drawKb(); fit(); quickButtons(); buildTargets(); drawTargets(); drawSnap(); setTab("Lighting");
  poll(); setInterval(poll, 2000);
  $("s-start").checked = (await api("startup")).enabled;
  loadFx(); loadPresets();
  if (!state && !loading) await boot();
})();
