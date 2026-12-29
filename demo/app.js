// Replays outages recorded on a real cluster by scripts/outage.py (data.json).
// A backlog really empties in a fraction of a second. It is drawn slower, one
// reading after another, so that it can be seen.

const SPEED = 4; // recorded seconds per second on screen
const COLOURS = ["#2a78d6", "#c26a00", "#1f8f6b"];
const INK = "#14304d";
const NAMES = { mosquitto: "broker", ingestor: "ingestor", influxdb: "database", grafana: "dashboard" };
const LATE = 1; // seconds: a reading that took longer was held somewhere
const APART = 0.012; // seconds on screen between two readings of a backlog
// Seconds on screen for each stretch: to the gauge, through it to the ingestor, to the database.
const LEGS = [0.75, 0.45, 0.4];

const $ = (id) => document.getElementById(id);
const parts = Object.fromEntries([...document.querySelectorAll(".part")].map((e) => [e.dataset.part, e]));
const calm = matchMedia("(prefers-reduced-motion: reduce)").matches;

let runs = {};
let run = null;
let now = 0;
let playing = false;
let last = 0;
let place = null; // where things are on the page

function prepare(raw) {
  const readings = raw.readings.map(([station, taken, temperature, humidity, delay]) => ({
    s: Number(station.split("-")[1]),
    taken,
    stored: delay === null ? Infinity : taken + delay / 1000,
    temperature,
    humidity,
  }));
  for (const r of readings) {
    r.held = r.stored - r.taken > LATE;
    r.shown = r.stored;
  }
  const backlog = readings.filter((r) => r.held).sort((a, b) => a.stored - b.stored || a.taken - b.taken);
  backlog.forEach((r, i) => { r.shown = Math.max(r.stored, backlog[0].stored + i * APART * SPEED); });
  const off = raw.states.find(([, state]) => state === "off");
  const back = raw.states.find(([t, state]) => state === "running" && off && t > off[0]);
  const all = readings.map((r) => r.temperature);
  return {
    ...raw,
    readings,
    off: off[0],
    back: back[0],
    low: Math.floor((Math.min(...all) - 2) / 5) * 5, // room for the label below the lines
    high: Math.ceil(Math.max(...all) / 5) * 5,
  };
}

// The slider moves in steps, so its last position can fall just short of the end.
const ended = () => now >= run.length_s - 0.06;
const stateAt = (t) => run.states.reduce((s, [at, state]) => (at <= t ? state : s), "running");

// Where everything is

function measure() {
  const canvas = $("beads");
  const box = $("stage").getBoundingClientRect();
  const rect = (el) => {
    const r = el.getBoundingClientRect();
    return { x: r.left - box.left, y: r.top - box.top, w: r.width, h: r.height };
  };
  const scale = window.devicePixelRatio || 1;
  canvas.width = Math.round(box.width * scale);
  canvas.height = Math.round(box.height * scale);
  const ctx = canvas.getContext("2d");
  ctx.setTransform(scale, 0, 0, scale, 0, 0);

  const gauge = rect($("gauge"));
  const [ingestor, database, dashboard] = ["ingestor", "influxdb", "grafana"].map((id) => rect($(id)));
  const pitch = 13;
  const columns = Math.floor((gauge.w - 8) / pitch);
  const narrow = ingestor.y > gauge.y + gauge.h;
  const floor = gauge.y + gauge.h - 2;
  const tubes = [0, 1, 2].map((i) => rect($(`tube-${i}`)));
  // Each station's pipe ends above the gauge, a little apart from the others.
  const pour = [0, 1, 2].map((i) => gauge.x + gauge.w * (0.72 - 0.22 * i));
  const down = narrow
    ? [[gauge.x + gauge.w / 2, floor], [gauge.x + gauge.w / 2, floor + 13], [ingestor.x + ingestor.w / 2, floor + 13], [ingestor.x + ingestor.w / 2, ingestor.y]]
    : [[gauge.x + gauge.w - 2, floor - 14], [ingestor.x, floor - 14]];
  const level = (a) => a.y + (narrow ? 22 : floor - 14 - a.y);
  place = {
    ctx, box, gauge, pitch, columns, tubes, down,
    pipes: tubes.map((t, i) => [[t.x + t.w, t.y + t.h / 2], [pour[i], t.y + t.h / 2], [pour[i], gauge.y - 4]]),
    inner: [[ingestor.x, level(ingestor)], [ingestor.x + ingestor.w, level(ingestor)]],
    toDatabase: [[ingestor.x + ingestor.w, level(ingestor)], [database.x, level(database)]],
    toDashboard: [[database.x + database.w, level(database)], [dashboard.x, level(dashboard)]],
  };
  // 40, 80 and 120 readings on the glass
  for (const mark of $("gauge").children) {
    mark.style.bottom = `${(Number(mark.textContent) / columns) * pitch * 0.92 + 4}px`;
  }
}

function along(line, k) {
  const lengths = line.slice(1).map((p, i) => Math.hypot(p[0] - line[i][0], p[1] - line[i][1]));
  let left = Math.max(0, Math.min(1, k)) * lengths.reduce((a, b) => a + b, 0);
  for (let i = 0; i < lengths.length; i++) {
    if (left <= lengths[i] || i === lengths.length - 1) {
      const f = lengths[i] ? left / lengths[i] : 0;
      return [line[i][0] + (line[i + 1][0] - line[i][0]) * f, line[i][1] + (line[i + 1][1] - line[i][1]) * f];
    }
    left -= lengths[i];
  }
  return line[0];
}

function inGauge(rank) {
  const { gauge, pitch, columns } = place;
  const row = Math.floor(rank / columns);
  const shift = row % 2 ? pitch / 2 : 0;
  const left = gauge.x + (gauge.w - (columns - 0.5) * pitch) / 2 + pitch / 4;
  return [left + (rank % columns) * pitch + shift, gauge.y + gauge.h - 9 - row * pitch * 0.92];
}

function inTube(station, rank) {
  const t = place.tubes[station];
  const rows = t.w < 170 ? 3 : 2; // short tubes on a phone: three rows of smaller beads
  const step = rows === 3 ? 8 : Math.min(11.5, (t.w - 16) / 16.5);
  return [t.x + t.w - 9 - Math.floor(rank / rows) * step, t.y + t.h / 2 + ((rank % rows) - (rows - 1) / 2) * (rows === 3 ? -7.6 : -11), rows === 3 ? 3.5 : 5];
}

// Drawing

function drawPipes(ctx) {
  ctx.lineWidth = 2;
  ctx.lineJoin = "round";
  ctx.strokeStyle = "#9db4ca";
  const { pipes, down, toDatabase, toDashboard } = place;
  for (const line of [...pipes, down, toDatabase, toDashboard]) {
    ctx.setLineDash(line === toDashboard ? [5, 5] : []);
    ctx.beginPath();
    line.forEach(([x, y], i) => (i ? ctx.lineTo(x, y) : ctx.moveTo(x, y)));
    ctx.stroke();
  }
  ctx.setLineDash([]);
}

function drawBeads() {
  const { ctx, box, pipes, down, toDatabase } = place;
  ctx.clearRect(0, 0, box.width, box.height);
  drawPipes(ctx);
  const atStation = run.component === "mosquitto";
  const waitingIn = [0, 0, 0];
  let waiting = 0;
  const bead = ([x, y, radius = 5], colour) => {
    ctx.beginPath();
    ctx.arc(x, y, radius, 0, 7);
    ctx.fillStyle = colour;
    ctx.fill();
  };
  for (const r of run.readings) {
    if (r.taken > now) break;
    const colour = COLOURS[r.s];
    const age = (now - r.taken) / SPEED;
    const since = (now - (r.held ? r.shown : r.taken)) / SPEED;
    if (r.held && since < 0) {
      if (atStation) bead(inTube(r.s, waitingIn[r.s]++), colour);
      else {
        const slot = inGauge(waiting++);
        if (age >= LEGS[0]) bead(slot, colour);
        else {
          const [x, y] = along([...pipes[r.s], [pipes[r.s][2][0], slot[1]], slot], age / LEGS[0]);
          bead([x, Math.min(y, slot[1])], colour);
        }
      }
      continue;
    }
    // Stations measure almost at once: a small lag keeps their readings apart on the pipe.
    let k = r.held && !atStation ? since + LEGS[0] : since - r.s * 0.08;
    if (k < 0) continue;
    if (k < LEGS[0]) bead(along([...pipes[r.s], [pipes[r.s][2][0], down[0][1]], down[0]], k / LEGS[0]), colour);
    else if ((k -= LEGS[0]) < LEGS[1]) bead(along(down, k / LEGS[1]), colour);
    else if ((k -= LEGS[1]) < LEGS[2]) bead(along(toDatabase, k / LEGS[2]), colour);
  }
}

function sentence(state, waiting) {
  const name = NAMES[run.component];
  if (ended()) {
    const late = run.readings.filter((r) => r.held).length;
    return late ? `The ${name} is back. ${late} readings arrived late, none were lost.` : `The ${name} is back. Nothing had to wait.`;
  }
  if (state === "running") return now < run.off ? "Everything is running." : `The ${name} is back.`;
  const start = state === "starting" ? `The ${name} is starting.` : `The ${name} is off.`;
  if (run.component === "grafana") return `${start} Readings are stored as usual.`;
  return `${start} Readings wait in ${run.component === "mosquitto" ? "the stations" : "the broker"}.`;
}

const el = (name, attributes, text) => {
  const node = document.createElementNS("http://www.w3.org/2000/svg", name);
  for (const [key, value] of Object.entries(attributes)) node.setAttribute(key, value);
  if (text !== undefined) node.textContent = text;
  return node;
};

function axes() {
  const { width, height } = $("chart").getBoundingClientRect();
  const area = { left: 34, right: width - 78, top: 8, bottom: height - 26 };
  return {
    ...area,
    x: (t) => area.left + (t / run.length_s) * (area.right - area.left),
    y: (v) => area.bottom - ((v - run.low) / (run.high - run.low)) * (area.bottom - area.top),
  };
}

function drawChart(state) {
  const a = axes();
  const marks = [];
  if (now > run.off && run.component !== "grafana") {
    const end = Math.min(now, run.back);
    marks.push(el("rect", { class: "outage", x: a.x(run.off), y: a.top, width: Math.max(0, a.x(end) - a.x(run.off)), height: a.bottom - a.top }));
    if (now > run.off + 6) marks.push(el("text", { x: a.x(run.off) + 7, y: a.bottom - 9 }, `${NAMES[run.component][0].toUpperCase()}${NAMES[run.component].slice(1)} off`));
  }
  for (let v = run.low; v <= run.high; v += 5) {
    marks.push(el("line", { class: "grid", x1: a.left, x2: a.right, y1: a.y(v), y2: a.y(v) }));
    marks.push(el("text", { x: a.left - 8, y: a.y(v) + 5, "text-anchor": "end" }, `${v}°`));
  }
  for (let t = 0; t < run.length_s - 3; t += 10) {
    marks.push(el("text", { x: a.x(t), y: a.bottom + 20, "text-anchor": t ? "middle" : "start" }, `${t} s`));
  }
  COLOURS.forEach((colour, s) => {
    let d = "";
    let previous = null;
    for (const r of run.readings) {
      if (r.s !== s || r.shown > now) continue;
      d += `${previous && r.taken - previous.taken < 2.5 ? "L" : "M"}${a.x(r.taken).toFixed(1)} ${a.y(r.temperature).toFixed(1)}`;
      previous = r;
    }
    if (!previous) return;
    marks.push(el("path", { class: "series", d, stroke: colour }));
    marks.push(el("circle", { cx: a.x(previous.taken), cy: a.y(previous.temperature), r: 4, fill: colour, stroke: "#fff", "stroke-width": 2 }));
    marks.push(el("text", { class: "end", x: a.x(previous.taken) + 9, y: a.y(previous.temperature) + 5 }, `Station ${s}`));
  });
  $("plot").replaceChildren(...marks);
  $("blank").hidden = !(run.component === "grafana" && state !== "running");
}

function draw() {
  const state = stateAt(now);
  const taken = run.readings.filter((r) => r.taken <= now);
  const stored = taken.filter((r) => r.shown <= now).length;
  const lost = ended() ? taken.filter((r) => r.stored === Infinity).length : 0;
  $("n-taken").textContent = taken.length;
  $("n-stored").textContent = stored;
  $("n-waiting").textContent = taken.length - stored - lost;
  $("n-lost").textContent = lost;
  const text = sentence(state);
  if ($("status").textContent !== text) $("status").textContent = text;
  for (const [name, part] of Object.entries(parts)) {
    const own = name === run.component ? state : "running";
    part.classList.toggle("off", own === "off");
    part.classList.toggle("starting", own === "starting");
    const button = part.querySelector("button");
    button.setAttribute("aria-checked", String(own === "running"));
    button.firstElementChild.textContent = { running: "On", starting: "Starting", off: "Off" }[own];
  }
  $("platform").classList.toggle("playing", playing);
  $("play").setAttribute("aria-label", playing ? "Pause" : "Play");
  $("seek").value = now;
  $("seek").setAttribute("aria-valuetext", `${Math.round(now)} seconds`);
  drawBeads();
  drawChart(state);
}

// Playing

function tick(time) {
  if (!playing) return;
  now = Math.min(run.length_s, now + Math.min(0.1, (time - last) / 1000) * SPEED);
  last = time;
  if (now >= run.length_s) playing = false;
  draw();
  if (playing) requestAnimationFrame(tick);
}

function play() {
  if (ended()) now = 0;
  playing = true;
  last = performance.now();
  requestAnimationFrame(tick);
}

function choose(component, at) {
  run = runs[component];
  now = at;
  $("seek").max = run.length_s;
  $("tip").hidden = true;
}

function flip(component) {
  const off = component === run.component && stateAt(now) !== "running";
  // Switching it back on jumps to the moment it was ready again in the recording.
  choose(component, off ? runs[component].back : runs[component].off);
  if (calm) {
    playing = false;
    if (!off) now = run.off + 25;
    draw();
  } else play();
}

function hover(event) {
  const a = axes();
  const t = ((event.offsetX - a.left) / (a.right - a.left)) * run.length_s;
  const near = [0, 1, 2].map((s) =>
    run.readings.filter((r) => r.s === s && r.shown <= now).reduce((best, r) => (!best || Math.abs(r.taken - t) < Math.abs(best.taken - t) ? r : best), null),
  );
  const tip = $("tip");
  tip.hidden = !near[0] || !$("blank").hidden || Math.abs(near[0].taken - t) > 2;
  if (tip.hidden) return;
  tip.textContent = [`${near[0].taken.toFixed(0)} s`, ...near.map((r, s) => (r ? `Station ${s}: ${r.temperature.toFixed(1)} °C, ${r.humidity.toFixed(0)} %` : ""))].join("\n");
  tip.style.left = `${Math.max(0, Math.min(event.offsetX + 14, $("chart").clientWidth - tip.offsetWidth))}px`;
}

function table(data) {
  const title = (name) => name[0].toUpperCase() + name.slice(1);
  $("runs").replaceChildren(
    ...data.runs.map((r) => {
      const row = document.createElement("tr");
      const head = document.createElement("th");
      head.scope = "row";
      head.textContent = title(NAMES[r.component]);
      row.append(head);
      for (const value of [r.taken, r.late, r.late ? `${r.longest_wait_s.toFixed(1)} s` : "none", r.lost]) {
        const cell = document.createElement("td");
        cell.textContent = value;
        row.append(cell);
      }
      return row;
    }),
  );
  const day = new Date(`${data.recorded}T12:00:00Z`).toLocaleDateString("en-GB", { day: "numeric", month: "long", year: "numeric" });
  $("source").textContent = `Each switch replays a real outage, recorded on a Kubernetes cluster on ${day} and shown at ${SPEED} times its speed. The backlog is drawn emptying more slowly than it did. Every reading in the stations' logs was compared with the database.`;
}

async function main() {
  const data = await (await fetch("data.json")).json();
  runs = Object.fromEntries(data.runs.map((r) => [r.component, prepare(r)]));
  table(data);
  await document.fonts.ready;
  measure();
  choose("ingestor", calm ? runs.ingestor.off + 25 : 0);
  draw();
  for (const [name, part] of Object.entries(parts)) part.querySelector("button").addEventListener("click", () => flip(name));
  $("play").addEventListener("click", () => { if (playing) { playing = false; draw(); } else play(); });
  $("seek").addEventListener("input", (e) => { playing = false; now = Number(e.target.value); draw(); });
  $("plot").addEventListener("pointermove", hover);
  $("plot").addEventListener("pointerleave", () => { $("tip").hidden = true; });
  new ResizeObserver(() => { measure(); draw(); }).observe($("stage"));
  // For scripts/record_demo.mjs, which steps through the recording frame by frame.
  window.demo = { runs, show: (component, at) => { playing = false; choose(component, at); draw(); } };
  $("platform").dataset.ready = "true";
  if (!calm) play();
}

main();
