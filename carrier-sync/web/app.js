import {draw, receivers} from "./scope.js";

const $ = selector => document.querySelector(selector);
const canvas = $("canvas");
const tabs = document.querySelectorAll("[data-view]");
const presets = {default:{}, step:{step:20}, noisy:{snr:6}, high:{carrier:50}};
const zoom = [1, 2, 3, 6, 12, 24, 48, 64];
const defaults = {}, fields = {};
let settings = {}, view = "waveform", cycles = 12, start = 0;
let current, timer, revision = 0, readPoint;

function fill(slider) {
  const fraction = (slider.value - slider.min) / (slider.max - slider.min || 1);
  slider.style.setProperty("--fill", `${fraction*100}%`);
}

function setField(key, value) {
  const {number, slider} = fields[key];
  number.value = slider.value = value;
  settings[key] = value;
  fill(slider);
}

function addControl(key, [label, unit, min, max, step, initial]) {
  const block = document.createElement("div");
  block.className = "control";
  block.innerHTML = `<div class="row">
      <label for="${key}">${label}</label>
      <div class="entry"><input id="${key}" type="number" min="${min}" max="${max}"
        step="${unit ? "any" : 1}" required>${unit}</div>
    </div>
    <input type="range" aria-label="${label} slider" min="${min}" max="${max}" step="${step}">
    <small>Enter ${unit ? "a value" : "an integer"} from ${min} to ${max} ${unit}.</small>`;
  $(unit ? "#basic" : "#advanced").append(block);
  const [number, slider] = block.querySelectorAll("input");
  fields[key] = {number, slider};
  defaults[key] = initial;
  slider.oninput = () => {
    setField(key, slider.valueAsNumber);
    changed();
  };
  number.oninput = () => {
    if (!number.validity.valid) {
      update();
      return;
    }
    settings[key] = slider.value = number.valueAsNumber;
    fill(slider);
    changed();
  };
}

function changed() {
  const match = Object.keys(presets).find(name =>
    Object.keys(defaults).every(key => settings[key] === (presets[name][key] ?? defaults[key]))
  );
  $("#preset").value = match ?? "custom";
  update(160);
}

function preset(name) {
  $("#preset").value = name;
  for (const [key,value] of Object.entries({...defaults,...presets[name]})) setField(key, value);
  $("#jump").value = name === "step" ? "step" : "payload";
  $("#noise").checked = name === "noisy";
  $("#reference").checked = true;
  cycles = 12;
  update();
}

function update(delay = 0) {
  const id = ++revision;
  clearTimeout(timer);
  $("#error").hidden = true;
  $("#status").textContent = "Computing";
  $("#status").className = "busy";
  $("#save").disabled = true;
  if (!$("#controls").checkValidity()) {
    $("#status").textContent = "Paused";
    $("#error").hidden = false;
    $("#error").textContent = "Display paused. Check the highlighted signal controls.";
    return;
  }
  const visibleCycles = Math.min(cycles, (settings.bits + settings.preamble) * settings.carrier / settings.rate);
  const width = visibleCycles * settings.rate / settings.carrier;
  const midpoint = settings.preamble + Math.floor(settings.bits / 2);
  const max = Math.max(0, settings.bits + settings.preamble - width);
  const target = {start:0, payload:settings.preamble, step:midpoint-width/2, manual:start};
  start = Math.max(0, Math.min(max, target[$("#jump").value]));
  $("#position").max = max;
  $("#position").value = start;
  fill($("#position"));
  $("#scale").textContent = `${+visibleCycles.toFixed(1)} ${cycles === 1 ? "cycle" : "cycles"}`;
  $("#in").disabled = cycles <= 1;
  $("#out").disabled = cycles >= 64 || max === 0;
  const request = {settings:{...settings}, view, cycles, start};
  timer = setTimeout(async () => {
    try {
      const response = await fetch("/simulate", {
        method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify(request)
      });
      const result = await response.json();
      if (id !== revision) return;
      if (!response.ok) throw Error(result.error);
      current = {...request,...result};
      render();
      $("#status").textContent = "Live";
      $("#status").className = "";
      $("#save").disabled = false;
    } catch (error) {
      if (id !== revision) return;
      $("#status").textContent = "Paused";
      $("#error").hidden = false;
      $("#error").textContent = `${error.message} Display paused until settings are valid.`;
    }
  }, delay);
}

function paint() {
  if (!current) return;
  readPoint = draw(canvas, current, $("#noise").checked, $("#reference").checked);
  $("#cursor").hidden = $("#readout").hidden = true;
}

function render() {
  const {metrics, fs, data, settings, view} = current;
  $("#toolbar").hidden = $("#timeline").hidden = view !== "waveform";
  $("#note").hidden = view === "waveform";
  $("#note").textContent = view === "tracking"
    ? "Whole burst, including training. Phase error is wrapped to ±90°; check BER for polarity slips."
    : "Hann-windowed real RF spectra, each normalized to its own peak. Squaring reveals the tone at twice the carrier frequency.";
  $("#fs").textContent = `${+(fs / 1e6).toFixed(3)} MS/s`;
  if (view === "waveform") $("#time").textContent = `${(data.start / settings.rate).toFixed(4)} μs`;
  $("#payload").textContent = `${settings.bits} payload bits`;
  const tbody = $("tbody");
  tbody.replaceChildren();
  Object.entries(metrics).forEach(([method,m], i) => {
    const row = tbody.insertRow();
    const values = [method, `${(m.mean_offset_hz/1000).toFixed(3)} kHz`,
      `${m.frequency_rmse_hz.toFixed(2)} Hz`, `${m.phase_rmse_deg.toFixed(3)}°`,
      m.bit_errors, m.ber ? m.ber.toPrecision(3) : "0"];
    for (const value of values) row.insertCell().textContent = value;
    row.cells[0].style.color = receivers[i];
  });
  paint();
}

function pan(symbol) {
  $("#jump").value = "manual";
  start = symbol;
  update(35);
}

let drag;
canvas.onpointerdown = e => {
  if (view !== "waveform" || !current) return;
  drag = {x:e.clientX, start};
  canvas.setPointerCapture(e.pointerId);
};
canvas.onpointerup = canvas.onpointercancel = () => { drag = null; };
canvas.onpointermove = e => {
  if (!readPoint) return;
  if (drag) {
    const delta = (drag.x - e.clientX) / (canvas.clientWidth - 89);
    pan(drag.start + delta * cycles * settings.rate / settings.carrier);
    return;
  }
  const text = readPoint(e.offsetX);
  $("#cursor").hidden = $("#readout").hidden = !text;
  $("#cursor").style.left = e.offsetX + "px";
  $("#readout").textContent = text;
  const dx = e.offsetX > canvas.clientWidth/2 ? -$("#readout").offsetWidth-8 : 8;
  $("#readout").style.left = Math.max(0, e.offsetX + dx) + "px";
};
canvas.onpointerleave = () => { $("#cursor").hidden = $("#readout").hidden = true; };
new ResizeObserver(paint).observe(canvas);

let noticeTimer;
$("#save").onclick = () => {
  const link = document.createElement("a");
  link.download = `carrier-${current.settings.carrier}MHz-${current.view}.png`;
  link.href = canvas.toDataURL();
  link.click();
  $("#notice").hidden = false;
  clearTimeout(noticeTimer);
  noticeTimer = setTimeout(() => {$("#notice").hidden = true;}, 2200);
};
$("#noise").onchange = $("#reference").onchange = paint;
$("#position").oninput = e => pan(e.target.valueAsNumber);
$("#jump").onchange = () => update();
$("#in").onclick = () => {cycles = zoom[zoom.indexOf(cycles)-1]; update();};
$("#out").onclick = () => {cycles = zoom[zoom.indexOf(cycles)+1]; update();};
$("#reset").onclick = () => preset("default");
$("#preset").onchange = e => preset(e.target.value);
$("#controls").onsubmit = e => e.preventDefault();
for (const tab of tabs) tab.onclick = () => {
  view = tab.dataset.view;
  for (const other of tabs) other.setAttribute("aria-pressed", other === tab);
  update();
};

try {
  const controls = await (await fetch("/controls")).json();
  for (const [key,spec] of Object.entries(controls)) addControl(key,spec);
  preset("default");
} catch {
  $("#error").textContent = "Cannot load controls. Start python gui.py and refresh the page.";
  $("#error").hidden = false;
}
