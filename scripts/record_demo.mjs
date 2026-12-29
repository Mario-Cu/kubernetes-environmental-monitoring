// Records demo/ with headless Chrome: the real page, a visible cursor, a fixed script.
//   node scripts/record_demo.mjs            (or: make gif)
// Needs Chrome, ffmpeg and gifsicle. The page is stepped frame by frame, so the
// result does not depend on how fast this machine is.
import { spawnSync } from "node:child_process";
import { createReadStream, existsSync, mkdirSync, rmSync, statSync } from "node:fs";
import { createServer } from "node:http";
import { createRequire } from "node:module";
import path from "node:path";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const { chromium } = createRequire(path.join(here, "package.json"))("playwright-core");

const DEMO = path.join(here, "..", "demo");
const SHOTS = path.join(here, "..", "out", "gif");
const TARGET = path.join(DEMO, "demo.gif");
const CHROME = process.env.CHROME_PATH ?? "/usr/bin/google-chrome";
const FPS = 15;
const SPEED = 4; // as in demo/app.js
const FROM = 3; // seconds into each recording
const VIEW = { width: 960, height: 640 };
const WIDTH = Number(process.env.GIF_WIDTH ?? 960);

const TYPES = { ".html": "text/html", ".css": "text/css", ".js": "text/javascript", ".json": "application/json",
  ".svg": "image/svg+xml", ".woff2": "font/woff2" };

function serve() {
  const server = createServer((req, res) => {
    const file = path.join(DEMO, path.normalize(new URL(req.url, "http://x").pathname).replace(/\/$/, "/index.html"));
    if (!file.startsWith(DEMO) || !existsSync(file)) return res.writeHead(404).end();
    res.writeHead(200, { "Content-Type": TYPES[path.extname(file)] ?? "application/octet-stream" });
    createReadStream(file).pipe(res);
  });
  return new Promise((ok) => server.listen(0, "127.0.0.1", () => ok(server)));
}

const ease = (x) => (x < 0.5 ? 4 * x ** 3 : 1 - (-2 * x + 2) ** 3 / 2);

async function main() {
  rmSync(SHOTS, { recursive: true, force: true });
  mkdirSync(SHOTS, { recursive: true });
  const server = await serve();
  const browser = await chromium.launch({ executablePath: CHROME, args: ["--no-sandbox", "--hide-scrollbars"] });
  // More pixels than needed, scaled down later: sharper text and beads.
  const page = await browser.newPage({ viewport: VIEW, reducedMotion: "reduce", deviceScaleFactor: 2 });
  await page.goto(`http://127.0.0.1:${server.address().port}/`);
  await page.waitForSelector('#platform[data-ready="true"]');
  await page.addStyleTag({
    content: `body{padding:0!important}.top,.notes,.controls{display:none!important}main{max-width:none}
      .stage,.view{border-radius:0;border:0}:focus-visible{outline:none!important}.view{padding-bottom:1.5rem}
      #cursor{position:fixed;left:0;top:0;width:28px;height:28px;z-index:99;pointer-events:none;filter:drop-shadow(0 1px 1px rgba(0,0,0,.35))}`,
  });
  await page.evaluate(() => {
    const c = document.createElement("div");
    c.id = "cursor";
    c.innerHTML = '<svg viewBox="0 0 26 26"><path d="M4 2v18l4.6-4.3 3 7 3.4-1.5-3-6.8H18z" fill="#14304d" stroke="#fff" stroke-width="1.6" stroke-linejoin="round"/></svg>';
    document.body.append(c);
  });

  let shot = 0;
  let cursor = { x: 640, y: 300 };
  const centre = async (part) => {
    const b = await page.locator(`[data-part="${part}"] button`).boundingBox();
    return { x: b.x + 20, y: b.y + b.height / 2 + 2 };
  };
  // Play one recording between two moments while the cursor travels to `target`.
  const play = async (component, from, to, target, rest = 0) => {
    const frames = Math.round(((to - from) / SPEED) * FPS);
    const origin = { ...cursor };
    for (let i = 0; i < frames; i++) {
      if (target) {
        const k = ease(Math.min(1, Math.max(0, (i - rest * frames) / (frames * (0.88 - rest)))));
        cursor = { x: origin.x + (target.x - origin.x) * k, y: origin.y + (target.y - origin.y) * k };
      }
      await page.evaluate(([c, t, p]) => {
        window.demo.show(c, t);
        document.getElementById("cursor").style.transform = `translate(${p.x - 4}px,${p.y - 2}px)`;
      }, [component, from + (i / FPS) * SPEED, cursor]);
      await page.screenshot({ path: path.join(SHOTS, `${String(shot++).padStart(4, "0")}.png`) });
    }
  };
  const when = await page.evaluate(() => Object.fromEntries(Object.entries(window.demo.runs).map(([name, r]) => [name, { off: r.off, back: r.back }])));

  // The story: two parts go off, one after the other, and the backlog goes to a different place.
  const { ingestor, mosquitto } = when;
  await play("ingestor", FROM, ingestor.off, await centre("ingestor"));
  await play("ingestor", ingestor.off, ingestor.back + 8, { x: 640, y: 300 }, 0.1);
  await play("mosquitto", FROM, mosquitto.off, await centre("mosquitto"));
  await play("mosquitto", mosquitto.off, mosquitto.back + 8, { x: 640, y: 300 }, 0.1);
  await browser.close();
  server.close();

  const palette = path.join(SHOTS, "palette.png");
  const raw = path.join(SHOTS, "raw.gif");
  const input = ["-v", "error", "-y", "-framerate", String(FPS), "-i", path.join(SHOTS, "%04d.png")];
  const scale = `scale=${WIDTH}:-1:flags=lanczos`;
  run("ffmpeg", [...input, "-vf", `${scale},palettegen=max_colors=256:stats_mode=full`, palette]);
  run("ffmpeg", [...input, "-i", palette, "-lavfi", `${scale}[v];[v][1:v]paletteuse=dither=none:diff_mode=rectangle`, "-loop", "0", raw]);
  run("gifsicle", ["-O3", "--lossy=20", raw, "-o", TARGET]);
  // The same recording as WebP, for pages that can use it, and one still for people who prefer no motion.
  run("ffmpeg", [...input, "-vf", scale, "-c:v", "libwebp_anim", "-q:v", "75", "-compression_level", "5", "-loop", "0", TARGET.replace(".gif", ".webp")]);
  const still = Math.round(((ingestor.back - 1 - FROM) / SPEED) * FPS);
  run("ffmpeg", ["-v", "error", "-y", "-i", path.join(SHOTS, `${String(still).padStart(4, "0")}.png`), "-vf", scale, "-quality", "85", path.join(DEMO, "poster.webp")]);
  for (const f of ["demo.gif", "demo.webp", "poster.webp"]) console.log(`${f}: ${(statSync(path.join(DEMO, f)).size / 1e6).toFixed(2)} MB`);
  console.log(`${shot} frames, ${(shot / FPS).toFixed(1)} s`);
}

function run(command, args) {
  const r = spawnSync(command, args, { stdio: ["ignore", "inherit", "inherit"] });
  if (r.status !== 0) throw new Error(`${command} failed`);
}

await main();
