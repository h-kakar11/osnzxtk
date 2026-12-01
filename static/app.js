const $ = id => document.getElementById(id);
const MODES = ["static", "shift", "pulse", "wave", "marquee", "gradient"];
const SOURCES = ["rainbow", "random", "colour", "list", "gradient"];
const DIRS = ["right", "left", "down", "up", "radial", "radial_in"];
const KINDS = ["ripple", "fade", "line"], TRIGS = ["press", "release"];
const MEDIA = ["volume up", "volume down", "play/pause", "stop", "mute", "next track", "previous track"], COPILOT = 95, CAPS = 0x30;
const TABS = ["Lighting", "Live", "Reactive", "Performance", "Keys", "Settings"];
let L = {}, names = {}, sel = new Set(), P = 0, state = null, glob = {}, presets = {}, fx = {};
let lcols = [[255, 255, 255]], rcols = [[255, 255, 255]], layers = [], snapPairs = [];

function toast(msg, cls = "") {
  const t = document.createElement("div"); t.className = "toast " + cls; t.textContent = msg;
  $("toasts").append(t); setTimeout(() => t.remove(), 5000);
}
async function api(path, body) {
  try {
    const r = await fetch("/api/" + path, body === undefined ? {} :
      { method: "POST", headers: { "X-Panel": "1", "Content-Type": "application/json" }, body: JSON.stringify(body) });
    return await r.json();
  } catch (e) { return { ok: false, message: String(e) }; }
}
async function act(path, body, label) {
  const r = await api(path, body);
  if (r.ok === false) toast((label || path) + " FAILED: " + (r.message || r.error || "error"), "bad");
  else if (r.verified === false) toast((label || path) + ": written but MISMATCH on read-back", "warn");
  else toast((label || path) + (r.verified ? ": verified" : ": ok"));
  return r;
}
const hex = c => "#" + c.map(v => v.toString(16).padStart(2, "0")).join("");
const rgb = h => [1, 3, 5].map(i => parseInt(h.slice(i, i + 2), 16));
const fill = (el, items, fmt = x => x) => { el.innerHTML = ""; items.forEach(x => { const o = document.createElement("option"); o.value = Array.isArray(x) ? x[0] : x; o.textContent = Array.isArray(x) ? x[1] : fmt(x); el.append(o); }); };

function cols(box, arr) {
  box.innerHTML = "";
  arr.forEach((c, i) => { const e = document.createElement("input"); e.type = "color"; e.value = hex(c); e.oninput = () => arr[i] = rgb(e.value); box.append(e); });
}
function bitsArg() { return sel.size ? [...sel].sort((a, b) => a - b) : undefined; }

// ---- keyboard ----
function drawKb() {
  const kb = $("kb"); kb.innerHTML = "";
  for (const [bit, [x, row]] of Object.entries(L)) {
    const k = document.createElement("div"); k.className = "key"; k.dataset.bit = bit;
    k.style.left = x * 40 + "px"; k.style.top = row * 40 + "px";
    k.textContent = (names[bit] || bit).replace(/^key_/, "").slice(0, 7); kb.append(k);
  }
  let drag = null;
  const toggle = (k, on) => { const b = +k.dataset.bit; on ? sel.add(b) : sel.delete(b); k.classList.toggle("sel", on); info(); };
  kb.onpointerdown = e => { const k = e.target.closest(".key"); if (!k) return; drag = !k.classList.contains("sel"); toggle(k, drag); kb.setPointerCapture(e.pointerId); };
  kb.onpointermove = e => { if (drag === null) return; const k = document.elementFromPoint(e.clientX, e.clientY)?.closest(".key"); k && toggle(k, drag); };
  kb.onpointerup = () => drag = null;
}
function info() {
  $("selinfo").textContent = sel.size + " selected";
  const one = sel.size === 1 ? [...sel][0] : null;
  $("k-from").textContent = one === null ? "–" : (names[one] || one);
}
$("selall").onclick = () => { sel = new Set(Object.keys(L).map(Number)); document.querySelectorAll(".key").forEach(k => k.classList.add("sel")); info(); };
$("selnone").onclick = () => { sel.clear(); document.querySelectorAll(".key").forEach(k => k.classList.remove("sel")); info(); };

// ---- status ----
async function poll() {
  const s = await api("status");
  const pill = $("status");
  if (s.connected === undefined) { pill.textContent = "panel unreachable"; pill.className = "pill bad"; return; }
  pill.textContent = s.connected ? "connected" + (s.effect ? " · live: " + s.effect + (s.paused ? " (paused)" : "") : "") : "keyboard not found";
  pill.className = "pill " + (s.connected ? "ok" : "bad");
  $("cam").hidden = !s.cam;
}
$("camclose").onclick = async () => { await act("cam/close", {}, "Close CAM"); poll(); };

// ---- state ----
async function load(refresh) {
  const r = await api("state?profile=" + P + (refresh ? "&refresh=true" : ""));
  if (!r.state) { toast("Read keyboard FAILED: " + (r.message || "unknown"), "bad"); return; }
  state = r.state; glob = r.global || {};
  $("b-keys").value = glob.brightness?.keys ?? 100; $("b-perimeter").value = glob.brightness?.perimeter ?? 100;
  $("s-serial").textContent = glob.serial || "–"; $("s-fw").textContent = glob.firmware || "–"; $("s-idle").value = state.idle ?? 0;
  $("s-poll").value = state.polling; $("s-win").checked = !!state.win_lock; $("s-fn").checked = !!state.fn_lock;
  const z = $("l-zone").value; layers = (state[z] || []).filter(x => x.exact).map(x => ({ ...x }));
  drawLayers();
  const rx = state.reactive; if (rx?.exact) { $("r-kind").value = rx.kind; $("r-speed").value = rx.speed; }
  $("p-cur").textContent = "Keyboard reports " + state.perf.length + " key performance entries.";
  snapPairs = (state.snap || []).map(x => [...x]); drawSnap(); drawRemaps();
}
function drawLayers() {
  const box = $("l-list"); box.innerHTML = "";
  layers.forEach((x, i) => {
    const d = document.createElement("div"); d.className = "layer";
    d.innerHTML = `<b>${x.mode}</b> ${x.bits ? x.bits.length + " keys" : "all"} ` +
      (x.colours || []).map(c => `<span class="sw" style="background:${hex(c)}"></span>`).join("");
    const b = document.createElement("button"); b.textContent = "✕"; b.onclick = () => { layers.splice(i, 1); drawLayers(); };
    d.append(b); box.append(d);
  });
}
function drawSnap() {
  const box = $("snap"); box.innerHTML = "";
  snapPairs.forEach((x, i) => {
    const d = document.createElement("div"); d.className = "layer";
    d.innerHTML = `<label><input type="checkbox" ${x[0] ? "checked" : ""}> ${names[x[1]] || x[1]} ↔ ${names[x[2]] || x[2]}</label>`;
    d.querySelector("input").onchange = e => x[0] = e.target.checked ? 1 : 0;
    const b = document.createElement("button"); b.textContent = "✕"; b.onclick = () => { snapPairs.splice(i, 1); drawSnap(); };
    d.append(b); box.append(d);
  });
  const add = document.createElement("button"); add.textContent = "Add pair from 2 selected keys";
  add.onclick = () => { if (sel.size !== 2) return toast("Select exactly 2 keys", "warn"); snapPairs.push([1, ...[...sel]]); drawSnap(); };
  box.append(add);
}
function drawRemaps() {
  const box = $("k-list"); box.innerHTML = "";
  (state.remaps || []).forEach(r => {
    const d = document.createElement("div"); d.className = "layer";
    d.textContent = (names[r.key] || r.key) + " → " + (r.read_type === 3 ? MEDIA[r.target] || r.target : r.target === COPILOT ? "copilot" : names[r.target] || r.target) +
      (r.second ? " (+2nd: " + (names[r.second[r.second.length - 1]] || "?") + ")" : "");
    box.append(d);
  });
}

// ---- lighting ----
$("l-addcol").onclick = () => { lcols.push([255, 255, 255]); cols($("l-cols"), lcols); };
$("l-delcol").onclick = () => { lcols.length > 1 && lcols.pop(); cols($("l-cols"), lcols); };
$("l-add").onclick = () => {
  layers.push({ mode: $("l-mode").value, source: $("l-source").value, speed: +$("l-speed").value, size: +$("l-size").value,
    direction: $("l-dir").value, colours: lcols.map(c => [...c]), bits: $("l-zone").value === "keys" ? bitsArg() : undefined });
  drawLayers();
};
$("l-clear").onclick = () => { layers = []; drawLayers(); };
$("l-zone").onchange = () => load();
$("l-apply").onclick = () => act("lighting", { profile: P, zone: $("l-zone").value, layers }, "Lighting");
$("l-off").onclick = () => act("lighting", { profile: P, zone: $("l-zone").value, layers: [] }, "Zone off");
["keys", "perimeter"].forEach(z => $("b-" + z).onchange = e => act("brightness", { zone: z, value: +e.target.value }, "Brightness " + z));

// ---- live ----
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

// ---- reactive ----
$("r-addcol").onclick = () => { rcols.push([255, 255, 255]); cols($("r-cols"), rcols); };
$("r-delcol").onclick = () => { rcols.length > 1 && rcols.pop(); cols($("r-cols"), rcols); };
$("r-apply").onclick = () => act("reactive", { profile: P, spec: { kind: $("r-kind").value, trigger: $("r-trig").value, source: $("r-source").value,
  speed: +$("r-speed").value, size: +$("r-size").value, colours: rcols, bits: bitsArg() } }, "Reactive");
$("r-off").onclick = () => act("reactive", { profile: P, spec: null }, "Reactive off");

// ---- performance ----
const out = () => { $("p-relv").textContent = $("p-rel").value; $("p-actv").textContent = $("p-act").value; };
$("p-rel").oninput = $("p-act").oninput = out; out();
const perfVals = () => ({ rt: $("p-rt").checked, release: +$("p-rel").value, act: +$("p-act").value });
$("p-apply").onclick = () => {
  if (!sel.size) return toast("Select keys first", "warn");
  const v = perfVals(); act("perf", { profile: P, entries: [...sel].map(key => ({ key, ...v })) }, "Performance");
};
async function loadPresets() { presets = await api("presets"); fill($("p-presets"), Object.keys(presets)); }
$("p-save").onclick = async () => { const n = $("p-name").value.trim(); if (!n) return; await act("presets", { name: n, data: perfVals() }, "Save preset"); loadPresets(); };
$("p-del").onclick = async () => { await act("presets/delete", { name: $("p-presets").value }, "Delete preset"); loadPresets(); };
$("p-load").onclick = () => { const v = presets[$("p-presets").value]; if (!v) return; $("p-rt").checked = v.rt; $("p-rel").value = v.release; $("p-act").value = v.act; out(); };
$("snap-apply").onclick = () => act("snap", { profile: P, pairs: snapPairs }, "Snap pairs");

// ---- keys ----
function targets() {
  const o = [...MEDIA.map((n, i) => ["m:" + i, n]), ["k:" + COPILOT, "Copilot key"]];
  for (const [b] of Object.entries(L)) if (+b !== CAPS && +b !== COPILOT) o.push(["k:" + b, names[b] || b]);
  fill($("k-target"), o);
}
$("k-apply").onclick = async () => {
  if (sel.size !== 1) return toast("Select exactly one key", "warn");
  const [t, v] = $("k-target").value.split(":");
  await act("remap", { profile: P, key: [...sel][0], target: +v, media: t === "m", dual: $("k-dual").checked }, "Remap"); load(true);
};
$("k-reset").onclick = async () => {
  if (sel.size !== 1) return toast("Select exactly one key", "warn");
  await act("reset", { profile: P, key: [...sel][0] }, "Reset key"); load(true);
};

// ---- settings ----
$("s-poll-apply").onclick = () => act("polling", { profile: P, value: +$("s-poll").value }, "Polling rate");
$("s-idle-apply").onclick = () => act("idle", { profile: P, value: +$("s-idle").value }, "Idle dim");
$("s-win").onchange = e => act("win", { profile: P, value: e.target.checked }, "Windows key lock");
$("s-fn").onchange = e => act("fn", { profile: P, value: e.target.checked }, "Fn lock");
$("s-start").onchange = e => act("startup", { value: e.target.checked }, "Start with Windows");
$("s-restore").onclick = async () => { if (confirm("Restore defaults on this profile?")) { await act("restore", { profile: P }, "Restore defaults"); load(true); } };
$("profile").onchange = async e => { P = +e.target.value; await act("profile", { profile: P }, "Profile " + (P + 1)); load(); };
$("refresh").onclick = () => load(true);

// ---- init ----
(async function () {
  $("tabs").innerHTML = ""; TABS.forEach(t => {
    const b = document.createElement("button"); b.textContent = t;
    b.onclick = () => { document.querySelectorAll("section").forEach(s => s.classList.toggle("on", s.id === "t-" + t)); [...$("tabs").children].forEach(c => c.classList.toggle("on", c === b)); };
    $("tabs").append(b);
  });
  $("tabs").firstChild.click();
  fill($("l-mode"), MODES); fill($("l-source"), SOURCES); fill($("l-dir"), DIRS);
  fill($("r-kind"), KINDS); fill($("r-trig"), TRIGS); fill($("r-source"), SOURCES);
  cols($("l-cols"), lcols); cols($("r-cols"), rcols);
  const lay = await api("layout"); L = lay.layout || {}; names = lay.names || {};
  fill($("s-poll"), (lay.polling || []).map(h => [h, h + " Hz"]));
  drawKb(); targets(); info();
  const s = await api("active"); P = s.profile || 0; $("profile").value = P;
  poll(); setInterval(poll, 2000);
  $("s-start").checked = (await api("startup")).enabled;
  loadFx(); loadPresets(); load();
})();
