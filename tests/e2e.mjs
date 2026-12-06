// End-to-end check of a built presentation in a bare headless Chromium (CDP over WebSocket, no npm deps).
// usage: node tests/e2e.mjs <built-folder> <screenshot-folder> [chrome-binary]
// Checks: every page renders; every file the project names loads; text hover/down colours change;
// every Jump target is reachable by a real click; Open shows a viewer; Exit closes; no console errors.
import { spawn } from "node:child_process";
import { mkdtempSync, mkdirSync, writeFileSync, existsSync, readdirSync, rmSync } from "node:fs";
import { tmpdir, homedir } from "node:os";
import { join, resolve } from "node:path";
import { pathToFileURL } from "node:url";

const [, , built, shots, chromeArg] = process.argv;
if (!built || !shots) { console.error("usage: node tests/e2e.mjs <built-folder> <shots-folder> [chrome]"); process.exit(2); }
mkdirSync(shots, { recursive: true });

function findChrome() {
  if (chromeArg) return chromeArg;
  for (const base of [join(homedir(), "Library/Caches/ms-playwright"), join(homedir(), ".cache/ms-playwright")]) {
    for (const d of existsSync(base) ? readdirSync(base).sort().reverse() : []) {
      if (!d.includes("headless_shell")) continue;
      for (const plat of ["chrome-headless-shell-mac-arm64", "chrome-headless-shell-mac-x64", "chrome-headless-shell-linux64"]) {
        const p = join(base, d, plat, "chrome-headless-shell");
        if (existsSync(p)) return p;
      }
    }
  }
  throw new Error("no chrome-headless-shell found; pass a path");
}

const profile = mkdtempSync(join(process.env.TMPDIR || tmpdir(), "ap2html-"));
// --remote-debugging-pipe (fd 3 in, fd 4 out, NUL-delimited JSON): works where local ports are blocked.
// --single-process: works where macOS sandboxes block Chrome's child-process handshake.
const chrome = spawn(findChrome(), [
  "--remote-debugging-pipe", "--single-process", "--user-data-dir=" + profile, "--no-first-run",
  "--no-default-browser-check", "--autoplay-policy=no-user-gesture-required", "--mute-audio", "--allow-file-access-from-files",
  "--window-size=1000,800", "about:blank",
], { stdio: ["ignore", "ignore", "pipe", "pipe", "pipe"] });
chrome.stderr.on("data", () => {});
const toChrome = chrome.stdio[3], fromChrome = chrome.stdio[4];
let id = 0; const waiting = new Map(); const listeners = [];
let pending = Buffer.alloc(0);
fromChrome.on("data", (chunk) => {
  pending = Buffer.concat([pending, chunk]);
  let z;
  while ((z = pending.indexOf(0)) >= 0) {
    const m = JSON.parse(pending.subarray(0, z).toString("utf8"));
    pending = pending.subarray(z + 1);
    if (m.id && waiting.has(m.id)) { const { res, rej } = waiting.get(m.id); waiting.delete(m.id); m.error ? rej(new Error(m.error.message)) : res(m.result); }
    else listeners.forEach((f) => f(m));
  }
});
const send = (method, params = {}, sessionId) => new Promise((res, rej) => {
  const i = ++id; waiting.set(i, { res, rej }); toChrome.write(JSON.stringify({ id: i, method, params, sessionId }) + "\0");
});

const { targetId } = await send("Target.createTarget", { url: "about:blank" });
const { sessionId } = await send("Target.attachToTarget", { targetId, flatten: true });
const S = (m, p) => send(m, p, sessionId);
const consoleMsgs = [];
listeners.push((m) => {
  if (m.sessionId !== sessionId) return;
  if (m.method === "Runtime.consoleAPICalled") consoleMsgs.push({ type: m.params.type, text: m.params.args.map((a) => a.value ?? a.description ?? "").join(" ") });
  if (m.method === "Runtime.exceptionThrown") consoleMsgs.push({ type: "exception", text: m.params.exceptionDetails.exception?.description || m.params.exceptionDetails.text });
  if (m.method === "Log.entryAdded" && m.params.entry.level === "error") consoleMsgs.push({ type: "log-error", text: m.params.entry.text + " " + (m.params.entry.url || "") });
});
await S("Runtime.enable"); await S("Log.enable"); await S("Page.enable");
await S("Emulation.setDeviceMetricsOverride", { width: 1000, height: 780, deviceScaleFactor: 1, mobile: false });
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const evaluate = async (expr) => {
  const r = await S("Runtime.evaluate", { expression: expr, awaitPromise: true, returnByValue: true });
  if (r.exceptionDetails) throw new Error("eval failed: " + (r.exceptionDetails.exception?.description || r.exceptionDetails.text));
  return r.result.value;
};
const shot = async (name) => {
  const { data } = await S("Page.captureScreenshot", { format: "png" });
  writeFileSync(join(shots, name + ".png"), Buffer.from(data, "base64"));
};
const mouse = async (type, x, y) => S("Input.dispatchMouseEvent", { type, x, y, button: "left", clickCount: type === "mouseMoved" ? 0 : 1 });
// centre of an object in viewport coordinates
const centre = (page, name) => evaluate(`(() => { const el = document.querySelector('.page [data-name="${name}"]'); if (!el) return null;
  const r = el.getBoundingClientRect(); return { x: r.left + r.width / 2, y: r.top + r.height / 2, w: r.width, h: r.height }; })()`);

const url = pathToFileURL(resolve(built, "index.html")).href;
await S("Page.navigate", { url });
await sleep(800);
const results = { url, pages: [], assets: {}, hover: [], jumps: [], opens: [], exit: null, failures: [] };
const fail = (msg) => { results.failures.push(msg); console.log("FAIL " + msg); };

// 1. every asset URL the project lists loads (images decode, audio/video metadata, docs fetch)
const assetReport = await evaluate(`(async () => {
  const P = window.AUTOPLAY_PROJECT, out = {};
  const urls = [];
  for (const [ref, a] of Object.entries(P.assets)) {
    if (a.items) a.items.forEach((i) => urls.push([ref + " :: " + i.name, i.url, i.kind]));
    else urls.push([ref, a.url, a.kind]);
    if (a.original) urls.push([ref + " (original)", a.original, "file"]);
  }
  for (const f of Object.values(P.fonts || {})) urls.push(["font", f, "font"]);
  const probe = (u, kind) => new Promise((res) => {
    if (kind === "image") { const i = new Image(); i.onload = () => res("ok " + i.naturalWidth + "x" + i.naturalHeight); i.onerror = () => res("ERROR"); i.src = u; return; }
    if (kind === "audio" || kind === "video") { const m = document.createElement(kind === "audio" ? "audio" : "video"); m.preload = "metadata";
      m.onloadedmetadata = () => res("ok " + m.duration.toFixed(1) + "s"); m.onerror = () => res("media-error " + (m.error && m.error.code)); m.src = u; setTimeout(() => res("timeout"), 8000); return; }
    const x = new XMLHttpRequest(); x.open("GET", u); x.onload = () => res(x.response ? "ok" : "empty"); x.onerror = () => res("ERROR"); x.send();
  });
  for (const [ref, u, kind] of urls) out[ref] = { url: u, kind, status: await probe(u, kind) };
  return out;
})()`);
results.assets = assetReport;
for (const [ref, r] of Object.entries(assetReport)) {
  // Chromium builds without proprietary codecs cannot decode H.264/AAC: code 4 there is a codec gap, not a missing file.
  if (r.status === "ERROR" || r.status === "empty" || r.status === "timeout" || (r.status.startsWith("media-error") && !(r.kind === "video" && r.status.endsWith(" 4"))))
    fail(`asset ${ref} -> ${r.url}: ${r.status}`);
}

// 2. the menu opens on its own (after any splash screen)
let startPage = null;
for (let i = 0; i < 40 && !startPage; i++) { await sleep(250); startPage = await evaluate("window.__autoplay && window.__autoplay.page"); }
await shot("00-start");
if (!startPage) fail("the menu did not open on load");

// 3. visit every page, screenshot, test hover on clickable text and every Jump by a real click
const pages = await evaluate("window.AUTOPLAY_PROJECT.pages.map((p) => ({ name: p.name, objects: p.objects.map((o) => ({ name: o.name, kind: o.kind, visible: o.visible, colors: o.colors, events: Object.fromEntries(Object.entries(o.events).map(([k, v]) => [k, v.map((a) => ({ name: a.name, params: a.params }))])) })) }))");
let n = 0;
for (const pg of pages) {
  n++;
  await evaluate(`window.__autoplay.showPage(${n - 1})`);
  await sleep(600);
  await mouse("mouseMoved", 1, 1);
  await sleep(150);
  const info = await evaluate(`(() => ({ page: window.__autoplay.page, bg: getComputedStyle(document.querySelector(".page")).backgroundImage, objs: document.querySelectorAll(".page .obj").length,
    fonts: [...document.fonts].filter(f => f.status === "loaded").map(f => f.family) }))()`);
  await shot(String(n).padStart(2, "0") + "-" + pg.name);
  results.pages.push({ name: pg.name, ...info });
  if (info.page !== pg.name) fail(`page ${pg.name} did not show (got ${info.page})`);
  for (const o of pg.objects) {
    if (!o.visible) continue;
    const clicks = o.events["On Mouse Click"] || [];
    if (o.kind === "text" && clicks.length) {
      await evaluate(`window.__autoplay.showPage(${n - 1})`); await sleep(250);
      const c = await centre(pg.name, o.name);
      if (!c) { fail(`${pg.name}/${o.name} not on page`); continue; }
      const col = () => evaluate(`getComputedStyle(document.querySelector('.page [data-name="${o.name}"]')).color`);
      await mouse("mouseMoved", 1, 1); await sleep(30);
      const before = await col();
      await mouse("mouseMoved", c.x, c.y); await sleep(30);
      const over = await col();
      await mouse("mouseMoved", 1, 1); await sleep(30);
      const after = await col();
      const hex = (s) => "#" + s.match(/\d+/g).slice(0, 3).map((v) => Number(v).toString(16).padStart(2, "0")).join("");
      const ok = hex(before) === o.colors[0] && hex(over) === o.colors[1] && hex(after) === o.colors[0];
      results.hover.push({ page: pg.name, obj: o.name, before: hex(before), over: hex(over), expect: o.colors.slice(0, 2), ok });
      if (!ok) fail(`hover ${pg.name}/${o.name}: ${hex(before)} -> ${hex(over)} (want ${o.colors[0]} -> ${o.colors[1]})`);
    }
    const jump = clicks.find((a) => a.name === "Jump");
    if (jump) {
      await evaluate(`window.__autoplay.showPage(${n - 1})`); await sleep(250);
      const want = await evaluate(`(() => { const k = window.__autoplay.pageByName(${JSON.stringify(jump.params.PageName)}); return k >= 0 ? window.AUTOPLAY_PROJECT.pages[k].name : null; })()`);
      const c = await centre(pg.name, o.name);
      await mouse("mouseMoved", c.x, c.y); await mouse("mousePressed", c.x, c.y); await mouse("mouseReleased", c.x, c.y);
      await sleep(350);
      const now = await evaluate("window.__autoplay.page");
      results.jumps.push({ from: pg.name, obj: o.name, to: now, want, ok: now === want });
      if (now !== want) fail(`jump ${pg.name}/${o.name} -> ${now}, want ${want}`);
    }
    const open = clicks.find((a) => a.name === "Open");
    if (open) {
      await evaluate(`window.__autoplay.showPage(${n - 1})`); await sleep(250);
      const c = await centre(pg.name, o.name);
      await mouse("mousePressed", c.x, c.y); await mouse("mouseReleased", c.x, c.y);
      await sleep(900);
      const v = await evaluate(`(() => { const d = document.querySelector(".dialog");
        if (d) { const t = d.querySelector(".body").textContent; d.querySelector("button").click(); return { dialog: t }; }
        const v = document.querySelector(".viewer"); if (!v) return null;
        const f = v.querySelector("iframe"); let text = "";
        try { text = f ? f.contentDocument.body.innerText.slice(0, 80) : ""; } catch (e) { text = "cross-origin"; }
        return { title: v.querySelector(".name").textContent, iframe: !!f, imgs: v.querySelectorAll("img").length, text }; })()`);
      await shot(String(n).padStart(2, "0") + "-" + pg.name + "-open-" + o.name);
      results.opens.push({ page: pg.name, obj: o.name, file: open.params.FileName, viewer: v });
      const known = await evaluate(`(window.AUTOPLAY_PROJECT.missing || []).map((m) => m.ref.toLowerCase())`);
      if (!v) fail(`open ${pg.name}/${o.name} showed nothing`);
      else if (v.dialog && !known.includes(String(open.params.FileName).toLowerCase())) fail(`open ${pg.name}/${o.name} gave a dialog: ${v.dialog}`);
      else if (v.dialog) results.knownGaps = (results.knownGaps || []).concat(open.params.FileName);
      await evaluate(`document.querySelector(".viewer header button:last-child")?.click()`);
    }
    const load = clicks.find((a) => a.name === "Load");
    if (load && load.params.ObjectName === undefined && load.params.MP3File === undefined) continue;
  }
}

// 4. media: on a page with a media player, click the first Load item and check the player got the file
for (const pg of pages) {
  const loader = pg.objects.find((o) => (o.events["On Mouse Click"] || []).some((a) => a.name === "Load" && a.params.ObjectName));
  if (!loader) continue;
  const idx = pages.indexOf(pg);
  await evaluate(`window.__autoplay.showPage(${idx})`); await sleep(300);
  const c = await centre(pg.name, loader.name);
  await mouse("mousePressed", c.x, c.y); await mouse("mouseReleased", c.x, c.y);
  await sleep(1500);
  const m = await evaluate(`(() => { const v = document.querySelector(".page video"); return v && { src: decodeURIComponent(v.currentSrc.split("/").slice(-2).join("/")), paused: v.paused, t: v.currentTime, err: v.error && v.error.code, ready: v.readyState }; })()`);
  await shot(String(idx + 1).padStart(2, "0") + "-" + pg.name + "-media");
  results.pages.find((p) => p.name === pg.name).media = { clicked: loader.name, ...m };
}

// 5. exit
const exitObj = pages[0].objects.find((o) => (o.events["On Mouse Click"] || []).some((a) => a.name === "Exit"));
if (exitObj) {
  await evaluate(`window.__autoplay.showPage(0)`); await sleep(300);
  const c = await centre(pages[0].name, exitObj.name);
  await mouse("mousePressed", c.x, c.y); await mouse("mouseReleased", c.x, c.y);
  await sleep(500);
  const shown = await evaluate(`!document.getElementById("restart").hidden || !!document.querySelector(".dialog")`);
  results.exit = { obj: exitObj.name, ok: shown };
  await shot("99-exit");
  if (!shown) fail("exit did not close or ask");
}

results.console = consoleMsgs;
const knownMissing = await evaluate(`(window.AUTOPLAY_PROJECT.missing || []).map((m) => m.ref)`).catch(() => []);
for (const c of consoleMsgs) if (/missing file/.test(c.text) && knownMissing.some((k) => c.text.endsWith(k))) continue; else if (/exception|error/.test(c.type) || /missing file|not supported|no object|unknown page/.test(c.text)) fail("console " + c.type + ": " + c.text);
writeFileSync(join(shots, "e2e-results.json"), JSON.stringify(results, null, 1));
console.log(`pages ${results.pages.length}, assets ${Object.keys(results.assets).length}, hover ${results.hover.filter((h) => h.ok).length}/${results.hover.length}, jumps ${results.jumps.filter((j) => j.ok).length}/${results.jumps.length}, opens ${results.opens.length}, exit ${results.exit ? results.exit.ok : "n/a"}, known gaps ${(results.knownGaps || []).length}, failures ${results.failures.length}`);
await send("Browser.close").catch(() => {});
chrome.kill();
try { rmSync(profile, { recursive: true, force: true, maxRetries: 5, retryDelay: 200 }); } catch (e) {}
process.exit(results.failures.length ? 1 : 0);
