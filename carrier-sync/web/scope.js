const mint = "#52e3c2", dim = "#98acc2", grid = "#263545";
export const receivers = ["#68aaff", "#ffbb65"];
const methods = ["Square-law", "Costas loop"];

function extent(traces, minimum) {
  let peak = minimum;
  for (const trace of traces) for (const value of trace) peak = Math.max(peak, Math.abs(value));
  return Math.ceil(peak * 10) / 10;
}

function roundedLimit(traces) {
  const peak = extent(traces, 1);
  const step = 10 ** Math.floor(Math.log10(peak));
  return Math.ceil(peak / step) * step;
}

function describe({view, settings, fs, data}, noise, reference) {
  const trace = (name, color, values, dashed = false) => ({name, color, values, dashed});
  const pair = arrays => arrays.map((a, i) => trace(methods[i], receivers[i], a));
  if (view === "spectrum") {
    const rows = ["Received RF", "Squared RF"].map((name, i) => ({
      traces: [trace(name, i ? receivers[0] : mint, data.traces[i])], low: -100, high: 0, unit: "dB"
    }));
    return {rows, x:data.mhz, unit:"MHz"};
  }
  if (view === "tracking") {
    const offset = roundedLimit(data.offset);
    const phase = roundedLimit(data.phase);
    const rows = [
      {title:"Offset", traces:[...pair(data.offset.slice(1)), trace("True", mint, data.offset[0], true)],
       low:-offset, high:offset, unit:"kHz"},
      {title:"Phase error", traces:pair(data.phase), low:-phase, high:phase, unit:"°"}
    ];
    return {rows, x:data.time, unit:"μs"};
  }
  const signal = noise ? data.rx : data.tx;
  const limit = extent([signal], 1);
  const rows = [{traces:[trace(noise ? "Received BPSK" : "Transmitted BPSK", mint, signal)],
                 low:-limit, high:limit, unit:""}];
  for (const recovered of pair(data.recovered)) {
    const traces = [recovered];
    if (reference) traces.push(trace("Reference", "#c6d2e4", data.reference, true));
    rows.push({traces, low:-1, high:1, unit:""});
  }
  const x = signal.map((_, i) => data.start / settings.rate + i * 1e6 / fs);
  return {rows, x, unit:"μs"};
}

export function draw(canvas, run, noise, reference) {
  const {rows, x, unit} = describe(run, noise, reference);
  const w = canvas.clientWidth, h = canvas.clientHeight;
  const scale = Math.max(window.devicePixelRatio, 2);
  canvas.width = w * scale;
  canvas.height = h * scale;
  const ctx = canvas.getContext("2d");
  ctx.scale(scale, scale);
  ctx.fillStyle = "#090f16";
  ctx.fillRect(0, 0, w, h);
  const small = w < 580;
  const left = run.view === "tracking" ? 65 : 55, right = w - 34;
  const width = right - left, tickCount = small ? 4 : 8;
  const rowHeight = (h - 32) / rows.length;
  const label = (text, x, y, color = dim, align = "left", bold = false) => {
    ctx.font = bold ? `600 ${small ? 11 : 13}px Arial` : `${small ? 10 : 11}px monospace`;
    ctx.fillStyle = color;
    ctx.textAlign = align;
    ctx.fillText(text, x, y);
    return ctx.measureText(text).width;
  };
  const line = (x1, y1, x2, y2, color, stroke = 1) => {
    ctx.beginPath();
    ctx.moveTo(x1,y1);
    ctx.lineTo(x2,y2);
    ctx.strokeStyle = color;
    ctx.lineWidth = stroke;
    ctx.stroke();
  };
  for (const [rowIndex, row] of rows.entries()) {
    const y = rowIndex * rowHeight;
    const top = y + 34, bottom = y + rowHeight - 10;
    let legend = left;
    if (row.title) legend = label(`${row.title} (${row.unit})`, 12, y+20, "#e4edf7", "left", true) + 24;
    for (const trace of row.traces) {
      ctx.setLineDash(trace.dashed ? [4, 3] : []);
      line(legend, y+16, legend+15, y+16, trace.color, 2);
      ctx.setLineDash([]);
      legend += 21 + label(trace.name, legend+21, y+20, trace.color, "left", true) + (small ? 10 : 22);
    }
    if (!row.title && row.unit) label(row.unit, left-10, y+20, dim, "right");
    for (let i=0; i<=tickCount*4; i++) {
      const px = left + width * i / (tickCount * 4);
      line(px, top, px, bottom, i % 4 ? "#15202d" : grid);
    }
    for (let i=0; i<=4; i++) {
      const py = top + (bottom - top) * i / 4;
      const value = row.high - (row.high - row.low) * i / 4;
      line(left, py, right, py, value === 0 ? "#3b4c5e" : grid);
      if (!(i%2)) label(Number(value.toFixed(2)), left-9, py+4, dim, "right");
    }
    for (const trace of row.traces) {
      ctx.strokeStyle = trace.color;
      ctx.setLineDash(trace.dashed ? [4, 5] : []);
      ctx.lineWidth = trace.dashed ? 1.15 : run.view === "waveform" && x.length < 650 ? 2 : 1.25;
      ctx.lineJoin = "round";
      ctx.beginPath();
      // At deep zoom show the actual samples rather than smoothing over BPSK transitions.
      const markSamples = run.view === "waveform" && !trace.dashed && width / x.length > 13;
      ctx.fillStyle = trace.color;
      trace.values.forEach((v, i) => {
        const py = top + (row.high - v) * (bottom - top) / (row.high - row.low);
        const px = left + width * i / (x.length-1);
        ctx.lineTo(px, py);
        if (markSamples) ctx.fillRect(px-2, py-2, 4, 4);
      });
      ctx.stroke();
      ctx.setLineDash([]);
    }
  }
  const span = x.at(-1) - x[0];
  const precision = Math.max(1, Math.ceil(-Math.log10(span/tickCount)) + 1);
  for (let i=0; i<=tickCount; i++) {
    const value = x[0] + span * i / tickCount;
    label(value.toFixed(precision), left + width * i / tickCount, h-15, dim, "center");
  }
  label(unit, 11, h-15);
  return px => {
    const i = Math.round((px - left) / width * (x.length - 1));
    if (i < 0 || i >= x.length) return "";
    const values = [x[i].toFixed(precision+2) + " " + unit];
    for (const row of rows) for (const trace of row.traces) {
      if (trace.name === "Reference" && row !== rows[1]) continue;
      values.push(`${trace.name}: ${trace.values[i].toFixed(3)} ${row.unit}`);
    }
    return values.join("\n");
  };
}
