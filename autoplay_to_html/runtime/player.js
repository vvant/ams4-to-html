/* autoplay-to-html runtime: plays an AutoPlay Media Studio 4 project (window.AUTOPLAY_PROJECT)
 * in the browser, offline, from file://.  No dependencies.  Flash objects use Ruffle when present. */
(function () {
  "use strict";
  const P = window.AUTOPLAY_PROJECT;
  const $ = (s, r = document) => r.querySelector(s);
  const win = $("#window"), stage = $("#stage"), layer = $("#layer");
  const W = P.window.width, H = P.window.height;
  const params = new URLSearchParams(location.search);
  const vars = { "%SrcDir%": ".", "%Result%": "", "%LastError%": "0" };
  const log = (...a) => console.log("[autoplay]", ...a);
  const warn = (...a) => console.warn("[autoplay]", ...a);
  let current = null;          // {page, el, objects: Map(name -> {o, el, media})}
  let pageIndex = -1;
  let running = false;
  const bgm = new Audio();     // project-wide MP3 track (Load/Play/Pause/Stop/Set Repeat)
  bgm.preload = "auto";
  const sounds = {};

  if (params.has("debug")) document.body.classList.add("debug");
  win.style.width = W + "px";
  win.style.height = H + "px";

  /* ---------- helpers ---------- */
  const norm = (r) => String(r || "").trim().replace(/[\\/]+/g, "/").toLowerCase();
  function asset(ref) {
    if (!ref) return null;
    const a = P.assets[norm(ref)];
    if (!a) warn("missing file", ref);
    return a || null;
  }
  function interp(s) {
    return String(s == null ? "" : s).replace(/%[A-Za-z0-9_]+%/g, (m) => (m in vars ? String(vars[m]) : m));
  }
  function fit() {
    const s = Math.min(innerWidth / W, innerHeight / H);
    win.style.transform = "scale(" + s + ")";
  }
  addEventListener("resize", fit);
  fit();

  // fonts shipped with the build
  const css = [];
  for (const [fam, url] of Object.entries(P.fonts || {})) {
    css.push('@font-face{font-family:"' + fam + '";src:url("' + url + '");}');
  }
  if (css.length) { const st = document.createElement("style"); st.textContent = css.join("\n"); document.head.appendChild(st); }
  const FALLBACK = {
    "din 1451 engschrift": '"DIN Condensed", "Arial Narrow", "Helvetica Neue", sans-serif',
    "arial": "Arial, Helvetica, sans-serif",
    "tahoma": "Tahoma, Verdana, sans-serif",
    "verdana": "Verdana, sans-serif",
    "times new roman": '"Times New Roman", Times, serif',
  };
  function applyFont(el, f) {
    if (!f) return;
    el.style.fontFamily = '"' + f.family + '", ' + (FALLBACK[f.family.toLowerCase()] || "sans-serif");
    el.style.fontSize = f.px + "px";
    el.style.fontWeight = f.weight || 400;
    if (f.italic) el.style.fontStyle = "italic";
    const deco = [f.underline && "underline", f.strike && "line-through"].filter(Boolean).join(" ");
    if (deco) el.style.textDecoration = deco;
    if (!f.antialias) { el.style.webkitFontSmoothing = "none"; el.style.fontSmooth = "never"; }
  }
  function sound(ref) {
    const a = asset(ref);
    if (!a) return null;
    if (!sounds[a.url]) { sounds[a.url] = new Audio(a.url); sounds[a.url].preload = "auto"; }
    return sounds[a.url];
  }
  function playSound(ref) {
    const s = sound(ref);
    if (s) { try { s.currentTime = 0; s.play().catch(() => {}); } catch (e) {} }
  }
  const ALIGN = ["left", "center", "right"];

  /* ---------- pages ---------- */
  function pageByName(name) {
    const n = interp(name);
    const idx = { "%pagefirst%": 0, "%pagelast%": P.pages.length - 1,
      "%pagenext%": Math.min(pageIndex + 1, P.pages.length - 1),
      "%pageprev%": Math.max(pageIndex - 1, 0), "%pageprevious%": Math.max(pageIndex - 1, 0) }[n.toLowerCase()];
    if (idx !== undefined) return idx;
    return P.pages.findIndex((p) => p.name.toLowerCase() === n.toLowerCase());
  }

  function background(el, bg) {
    const img = bg.image && asset(bg.image);
    if (img) el.style.backgroundImage = 'url("' + img.url + '")';
    else if (bg.type === 1) el.style.background = "linear-gradient(" + bg.top + "," + bg.bottom + ")";
    else el.style.backgroundColor = bg.top;
    const over = bg.imageOver && asset(bg.imageOver), down = bg.imageDown && asset(bg.imageDown);
    if (over || down) {
      const base = el.style.backgroundImage;
      if (over) { el.addEventListener("mouseenter", () => el.style.backgroundImage = 'url("' + over.url + '")');
        el.addEventListener("mouseleave", () => el.style.backgroundImage = base); }
      if (down) { el.addEventListener("mousedown", () => el.style.backgroundImage = 'url("' + down.url + '")');
        el.addEventListener("mouseup", () => el.style.backgroundImage = over ? 'url("' + over.url + '")' : base); }
    }
  }

  function stopPageMedia() {
    if (!current) return;
    for (const rec of current.objects.values()) {
      if (rec.media) { try { rec.media.pause(); rec.media.removeAttribute("src"); rec.media.load(); } catch (e) {} }
      if (rec.flash && rec.flash.remove) { try { rec.flash.remove(); } catch (e) {} }
    }
  }

  async function showPage(idx) {
    if (idx < 0 || idx >= P.pages.length) { warn("no such page", idx); return; }
    if (current) { await runEvent(current.page.events, "On Close"); stopPageMedia(); }
    const page = P.pages[idx];
    pageIndex = idx;
    vars["%PageName%"] = page.name;
    document.title = page.title || P.title;
    const el = document.createElement("div");
    el.className = "page";
    el.dataset.page = page.name;
    background(el, page.background);
    const objects = new Map();
    slideshowCount = 0;
    current = { page, el, objects };
    for (const o of page.objects) {
      const rec = makeObject(o);
      if (!rec) continue;
      objects.set(o.name.toLowerCase(), rec);
      if (o.visible) el.appendChild(rec.el);
    }
    stage.replaceChildren(el);
    for (const rec of objects.values()) if (rec.mount) rec.mount();
    await fitTexts(objects);
    await runEvent(page.events, "On Initialize");
    await runEvent(page.events, "On Show");
    for (const rec of objects.values()) if (rec.autostart) rec.autostart();
  }

  // Windows GDI set these fonts slightly narrower than browsers do. When wrapped text overflows the box its
  // author drew for it, shrink it (at most 15%) until it fits, so it does not run into the next item.
  async function fitTexts(objects) {
    try { await document.fonts.ready; } catch (e) {}
    for (const rec of objects.values()) {
      if (rec.o.kind !== "text" || !rec.el.isConnected) continue;
      const el = rec.el, span = el.firstChild, base = rec.o.font.px;
      for (let f = 1; f >= 0.85 && span.scrollHeight > el.clientHeight + 2; f -= 0.01) el.style.fontSize = (base * f).toFixed(2) + "px";
    }
  }

  /* ---------- objects ---------- */
  function box(o, cls) {
    const el = document.createElement("div");
    const [l, t, r, b] = o.rect;
    el.className = "obj " + cls;
    el.dataset.name = o.name;
    Object.assign(el.style, { left: l + "px", top: t + "px", width: Math.max(r - l, 1) + "px", height: Math.max(b - t, 1) + "px" });
    if (o.tooltip) el.title = o.tooltip;
    return el;
  }

  function interactive(o, el, { onOver, onLeave, onDown, onUp } = {}) {
    const ev = o.events || {};
    const clickable = !!ev["On Mouse Click"];
    el.style.cursor = o.cursor === 1 || clickable ? "pointer" : "default";
    el.addEventListener("mouseenter", () => { onOver && onOver(); if (o.sounds && o.sounds.over) playSound(o.sounds.over); runEvent(ev, "On Mouse Over"); });
    el.addEventListener("mouseleave", () => { onLeave && onLeave(); runEvent(ev, "On Mouse Leave"); });
    el.addEventListener("mousedown", (e) => { if (e.button === 0) onDown && onDown(); });
    el.addEventListener("mouseup", () => { onUp && onUp(); });
    el.addEventListener("click", () => { if (o.sounds && o.sounds.click) playSound(o.sounds.click); runEvent(ev, "On Mouse Click"); });
  }

  function makeObject(o) {
    const rec = { o };
    if (o.kind === "text") {
      const el = box(o, "text" + (o.vcenter ? " vcenter" : ""));
      const span = document.createElement("span");
      span.textContent = o.text.replace(/\r\n?/g, "\n");
      span.style.textAlign = ALIGN[o.align] || "left";
      el.appendChild(span);
      applyFont(el, o.font);
      const [normal, hi, down] = o.colors;
      el.style.color = normal;
      let inside = false;
      interactive(o, el, {
        onOver: () => { inside = true; el.style.color = hi; },
        onLeave: () => { inside = false; el.style.color = normal; },
        onDown: () => { el.style.color = down; },
        onUp: () => { el.style.color = inside ? hi : normal; },
      });
      rec.el = el;
    } else if (o.kind === "hotspot") {
      const el = box(o, "hotspot");
      interactive(o, el, {
        onOver: () => { if (o.pane.over) el.classList.add("pane-over"); },
        onLeave: () => el.classList.remove("pane-over", "pane-down"),
        onDown: () => { if (o.pane.down) { el.classList.remove("pane-over"); el.classList.add("pane-down"); } },
        onUp: () => { el.classList.remove("pane-down"); if (o.pane.over) el.classList.add("pane-over"); },
      });
      rec.el = el;
    } else if (o.kind === "textbox") {
      const el = box(o, "textbox" + (o.vscroll ? " vscroll" : "") + (o.border ? " border" : "") + (o.sunken ? " sunken" : ""));
      el.textContent = o.text.replace(/\r\n?/g, "\n");
      applyFont(el, o.font);
      el.style.color = o.color;
      el.style.backgroundColor = o.background;
      el.style.textAlign = ALIGN[o.align] || "left";
      rec.el = el;
    } else if (o.kind === "media") {
      const el = box(o, "media");
      el.style.background = o.background || "#000";
      const v = document.createElement("video");
      v.controls = o.controls;
      v.playsInline = true;
      v.preload = "metadata";
      el.appendChild(v);
      rec.el = el; rec.media = v;
      const ev = o.events || {};
      v.addEventListener("ended", () => runEvent(ev, "On End of Stream"));
      v.addEventListener("play", () => runEvent(ev, "On Play"));
      v.addEventListener("pause", () => { if (!v.ended) runEvent(ev, "On Pause"); });
      if (o.clickToPlay && !o.controls) v.addEventListener("click", () => v.paused ? v.play() : v.pause());
      const a = asset(o.file);
      if (a) { v.src = a.url; rec.file = o.file; }
      else if (o.file) {
        const n = document.createElement("div"); n.className = "obj placeholder"; n.style.inset = "0";
        n.textContent = "Not on the archived CD: " + o.file.replace(/^%SrcDir%[\\/]/i, "");
        el.appendChild(n);
      }
      rec.autostart = () => { if (o.autoplay && v.getAttribute("src")) v.play().catch((e) => warn("autoplay blocked", e.message)); };
    } else if (o.kind === "flash") {
      const el = box(o, "flash");
      if (o.background) el.style.background = o.background;
      rec.el = el;
      const a = asset(o.file);
      rec.mount = () => {
        if (a && a.kind === "slideshow") return slideshow(el, a, rec);
        if (!a || !window.RufflePlayer) {
          el.classList.add("placeholder");
          el.textContent = "Flash: " + (a ? a.name : o.file) + (window.RufflePlayer ? "" : " (Ruffle not bundled)");
          return;
        }
        const player = window.RufflePlayer.newest().createPlayer();
        el.appendChild(player);
        rec.flash = player;
        player.load({
          url: a.url, autoplay: o.autoplay ? "on" : "off", unmuteOverlay: "hidden", splashScreen: false,
          letterbox: "on", backgroundColor: o.background || null, contextMenu: "off",
          scale: ["showAll", "noBorder", "exactFit", "noScale"][o.scaleMode] || "showAll",
          quality: ["low", "medium", "high", "best"][o.quality] || "high", allowScriptAccess: false,
        }).catch((e) => warn("flash failed", a.url, e));
      };
    } else {
      const el = box(o, "placeholder");
      el.textContent = (o.kind === "unknown" ? "object type " + o.typeId : o.kind) + ": " + o.name;
      rec.el = el;
    }
    return rec;
  }

  let slideshowCount = 0;
  // Stand-in for a Flash photo viewer that was not archived: its photos, cross-fading, with arrows.
  function slideshow(el, a, rec) {
    el.classList.add("slideshow");
    el.title = a.note || "";
    const imgs = a.items.map((it) => { const i = document.createElement("img"); i.src = it.url; i.alt = it.name; el.appendChild(i); return i; });
    if (!imgs.length) return;
    let k = (slideshowCount++ * Math.max(1, Math.floor(imgs.length / 2))) % imgs.length, timer = null;
    const show = (n) => { imgs[k].classList.remove("on"); k = (n + imgs.length) % imgs.length; imgs[k].classList.add("on"); };
    const go = (d) => { show(k + d); clearInterval(timer); timer = setInterval(() => show(k + 1), 4000); };
    for (const [cls, d, t] of [["prev", -1, "‹"], ["next", 1, "›"]]) {
      const b = document.createElement("button"); b.type = "button"; b.className = "ss-nav " + cls; b.textContent = t;
      b.addEventListener("click", (e) => { e.stopPropagation(); go(d); }); el.appendChild(b);
    }
    el.addEventListener("click", () => gallery({ name: a.name.replace(/\.swf$/i, ""), items: a.items }));
    show(k);
    timer = setInterval(() => show(k + 1), 4000);
    rec.flash = { remove: () => clearInterval(timer) };
  }

  function obj(name) {
    const rec = current && current.objects.get(interp(name).toLowerCase());
    if (!rec) warn("no object", name);
    return rec;
  }

  /* ---------- dialogs and viewers ---------- */
  function messageBox(title, text, type, icon) {
    const BUTTONS = { 0: ["OK"], 1: ["Yes", "No"], 2: ["OK", "Cancel"], 3: ["Yes", "No", "Cancel"], 4: ["Retry", "Cancel"], 5: ["Abort", "Retry", "Ignore"] };
    const ICON = { 0: "", 1: ["stop", "×"], 2: ["warn", "!"], 3: ["", "?"], 4: ["", "i"] };
    return new Promise((resolve) => {
      const back = document.createElement("div");
      back.className = "dialog-backdrop";
      const d = document.createElement("div");
      d.className = "dialog";
      d.setAttribute("role", "dialog");
      const t = document.createElement("div"); t.className = "title"; t.textContent = title || P.title;
      const body = document.createElement("div"); body.className = "body";
      const ic = ICON[icon];
      if (ic) { const i = document.createElement("div"); i.className = "icon " + ic[0]; i.textContent = ic[1]; body.appendChild(i); }
      const m = document.createElement("div"); m.textContent = text; body.appendChild(m);
      const btns = document.createElement("div"); btns.className = "buttons";
      for (const label of BUTTONS[type] || BUTTONS[0]) {
        const b = document.createElement("button"); b.type = "button"; b.textContent = label;
        b.addEventListener("click", () => { back.remove(); resolve(label); });
        btns.appendChild(b);
      }
      d.append(t, body, btns);
      back.appendChild(d);
      layer.appendChild(back);
      btns.firstChild.focus();
    });
  }

  function viewer(title, a) {
    const v = document.createElement("div");
    v.className = "viewer";
    const head = document.createElement("header");
    const name = document.createElement("span"); name.className = "name"; name.textContent = title;
    head.appendChild(name);
    const content = document.createElement("div"); content.className = "content";
    const close = () => { v.remove(); removeEventListener("keydown", onKey, true); content.querySelectorAll("video,audio").forEach((m) => m.pause()); };
    const onKey = (e) => { if (e.key === "Escape") { e.stopPropagation(); close(); } };
    addEventListener("keydown", onKey, true);
    if (a && a.original) {
      const dl = document.createElement("a"); dl.href = a.original; dl.download = ""; dl.textContent = "Original file";
      head.appendChild(dl);
    }
    const x = document.createElement("button"); x.type = "button"; x.textContent = "Close"; x.addEventListener("click", close);
    head.appendChild(x);
    v.append(head, content);
    document.body.appendChild(v);
    return { v, content, onKey };
  }

  function gallery(folder) {
    const imgs = folder.items.filter((i) => i.kind === "image");
    const others = folder.items.filter((i) => i.kind !== "image");
    const { v, content } = viewer(folder.name + " (" + folder.items.length + " files)");
    if (!imgs.length) {
      const list = document.createElement("div"); list.className = "files";
      for (const it of others) { const l = document.createElement("a"); l.href = it.url; l.target = "_blank"; l.textContent = it.name; list.appendChild(l); }
      content.appendChild(list);
      return;
    }
    let i = 0;
    const img = document.createElement("img");
    const strip = document.createElement("div"); strip.className = "strip";
    const thumbs = imgs.map((it, k) => {
      const t = document.createElement("img"); t.src = it.url; t.loading = "lazy"; t.alt = it.name;
      t.addEventListener("click", () => show(k)); strip.appendChild(t); return t;
    });
    const show = (k) => {
      i = (k + imgs.length) % imgs.length; img.src = imgs[i].url; img.alt = imgs[i].name;
      thumbs.forEach((t, n) => t.classList.toggle("on", n === i));
      thumbs[i].scrollIntoView({ block: "nearest", inline: "center" });
      v.querySelector("header .name").textContent = folder.name + " — " + imgs[i].name + " (" + (i + 1) + "/" + imgs.length + ")";
    };
    const prev = document.createElement("button"); prev.className = "nav prev"; prev.textContent = "‹"; prev.addEventListener("click", () => show(i - 1));
    const next = document.createElement("button"); next.className = "nav next"; next.textContent = "›"; next.addEventListener("click", () => show(i + 1));
    content.append(img, prev, next);
    v.appendChild(strip);
    const onArrow = (e) => { if (!v.isConnected) return removeEventListener("keydown", onArrow); if (e.key === "ArrowLeft") show(i - 1); if (e.key === "ArrowRight") show(i + 1); };
    addEventListener("keydown", onArrow);
    show(0);
  }

  function openFile(ref) {
    const a = asset(ref);
    if (!a) { return messageBox(P.title, "This file was not on the archived CD:\n" + ref, 0, 2); }
    if (a.kind === "folder") return gallery(a);
    const { content } = viewer(a.name, a);
    if (a.kind === "image") { const i = document.createElement("img"); i.src = a.url; content.appendChild(i); }
    else if (a.kind === "video" || a.kind === "audio") { const m = document.createElement("video"); m.src = a.url; m.controls = true; m.autoplay = true; content.appendChild(m); }
    else { const f = document.createElement("iframe"); f.src = a.url; f.title = a.name; content.appendChild(f); }
  }

  /* ---------- actions ---------- */
  function evalCondition(src) {
    // tokens: "str", numbers, %Var%, = == <> != < > <= >=, AND OR NOT, ( )
    const toks = []; const re = /\s*("([^"]*)"|%[A-Za-z0-9_]+%|<>|!=|<=|>=|==|=|<|>|\(|\)|\bAND\b|\bOR\b|\bNOT\b|-?\d+(?:\.\d+)?|[^\s()]+)/gyi;
    let m;
    while ((m = re.exec(src)) && m[0].trim()) toks.push(m[2] !== undefined ? { s: m[2] } : m[1]);
    let p = 0;
    const val = () => {
      const t = toks[p++];
      if (t && t.s !== undefined) return t.s;
      if (t === "(") { const v = or(); p++; return v; }
      if (typeof t === "string" && /^%.*%$/.test(t)) return t in vars ? vars[t] : "";
      if (typeof t === "string" && /^NOT$/i.test(t)) return !truthy(cmp());
      return t;
    };
    const truthy = (v) => v === true || (v !== false && v !== "" && v !== "0" && String(v).toLowerCase() !== "false");
    const same = (a, b) => (!isNaN(a) && !isNaN(b) && a !== "" && b !== "") ? Number(a) === Number(b) : String(a).toLowerCase() === String(b).toLowerCase();
    const cmp = () => {
      const a = val(); const op = toks[p];
      if (typeof op !== "string" || !/^(=|==|<>|!=|<|>|<=|>=)$/.test(op)) return a;
      p++; const b = val();
      switch (op) {
        case "=": case "==": return same(a, b);
        case "<>": case "!=": return !same(a, b);
        case "<": return Number(a) < Number(b); case ">": return Number(a) > Number(b);
        case "<=": return Number(a) <= Number(b); case ">=": return Number(a) >= Number(b);
      }
    };
    const and = () => { let v = truthy(cmp()); while (typeof toks[p] === "string" && /^AND$/i.test(toks[p])) { p++; v = truthy(cmp()) && v; } return v; };
    const or = () => { let v = and(); while (typeof toks[p] === "string" && /^OR$/i.test(toks[p])) { p++; v = and() || v; } return v; };
    try { return or(); } catch (e) { warn("condition", src, e); return false; }
  }

  function skipBlock(acts, i) {
    // from an IF that is false (or an ELSE reached after a true branch): jump to its ELSE / END IF
    let depth = 0;
    for (let j = i + 1; j < acts.length; j++) {
      const n = acts[j].name.toUpperCase();
      if (n === "IF" || n === "WHILE") depth++;
      else if (n === "END IF" || n === "END WHILE") { if (depth === 0) return j; depth--; }
      else if (n === "ELSE" && depth === 0 && acts[i].name.toUpperCase() === "IF") return j;
    }
    return acts.length;
  }

  async function runEvent(events, name) {
    const acts = events && events[name];
    if (acts && acts.length) await run(acts, name);
  }

  let pendingJump = null;
  async function run(acts, label) {
    const outer = !running;
    running = true;
    try {
      for (let i = 0; i < acts.length; i++) {
        const a = acts[i];
        if (!a.enabled) continue;
        const n = a.name.toUpperCase(), q = a.params;
        if (params.has("debug")) log(label, a.name, q);
        switch (n) {
          case "IF": if (!evalCondition(q.Condition)) i = skipBlock(acts, i); break;
          case "ELSE": i = skipBlock(acts, i); break;
          case "END IF": case "END WHILE": break;
          case "JUMP": { const k = pageByName(q.PageName); if (k >= 0) pendingJump = k; else warn("unknown page", q.PageName); break; }
          case "EXIT": await exitApp(); return;
          case "MINIMIZE": minimize(); break;
          case "MESSAGE BOX": {
            const r = await messageBox(interp(q.DialogTitle), interp(q.DialogMessage), Number(q.DialogType || 0), Number(q.Icon || 0));
            if (q.Variable) vars[q.Variable] = r;
            break;
          }
          case "OPEN": openFile(q.FileName); break;
          case "LOAD":
            if (q.MP3File !== undefined) { const x = asset(q.MP3File); if (x) { bgm.src = x.url; bgm.play().catch(() => {}); } }
            else if (q.ObjectName) { const r = obj(q.ObjectName), x = asset(q.Document); if (r && r.media && x) { r.media.src = x.url; r.file = q.Document; if (r.o.autoplay) r.media.play().catch(() => {}); } }
            break;
          case "PLAY":
            if (q.MediaPlayerObjectName) { const r = obj(q.MediaPlayerObjectName); r && r.media && r.media.play().catch(() => {}); }
            else bgm.play().catch(() => {});
            break;
          case "PAUSE":
            if (q.MediaPlayerObjectName) { const r = obj(q.MediaPlayerObjectName); r && r.media && r.media.pause(); }
            else bgm.pause();
            break;
          case "STOP":
            if (q.MediaPlayerObjectName) { const r = obj(q.MediaPlayerObjectName); if (r && r.media) { r.media.pause(); r.media.currentTime = 0; } }
            else { bgm.pause(); bgm.currentTime = 0; }
            break;
          case "SET REPEAT": bgm.loop = /^(true|1)$/i.test(q.Repeat); break;
          case "SET FULL SCREEN": {
            const r = obj(q.ObjectName);
            if (r && r.media && /^(true|1)$/i.test(q.FullScreen)) (r.media.requestFullscreen || r.media.webkitEnterFullscreen || (() => {})).call(r.media);
            break;
          }
          case "GET PROPERTY": {
            const r = obj(q.ObjectName);
            if (r && q.Variable) vars[q.Variable] = /file/i.test(q.Property) ? (r.file || "") : "";
            break;
          }
          case "SET VARIABLE": case "ASSIGN": if (q.Variable) vars[q.Variable] = interp(q.Value); break;
          default: warn("action not supported yet:", a.name, q);
        }
      }
    } finally {
      if (outer) {
        running = false;
        if (pendingJump !== null) { const k = pendingJump; pendingJump = null; await showPage(k); }
      }
    }
  }

  /* ---------- app lifecycle ---------- */
  async function exitApp() {
    pendingJump = null;
    await runEvent(P.events, "On Close");
    stopPageMedia();
    bgm.pause();
    stage.replaceChildren();
    current = null;
    $("#restart").hidden = false;
  }
  function minimize() {
    win.style.visibility = "hidden";
    bgm.pause();
    $("#restore").hidden = false;
  }
  $("#restore").addEventListener("click", () => { win.style.visibility = ""; $("#restore").hidden = true; });

  async function splash(cfg) {
    const a = cfg && cfg.show && asset(cfg.image);
    if (!a) return;
    const el = document.createElement("div");
    el.className = "page";
    el.style.backgroundImage = 'url("' + a.url + '")';
    stage.replaceChildren(el);
    await new Promise((r) => { const t = setTimeout(r, cfg.ms || 3000); el.addEventListener("click", () => { clearTimeout(t); r(); }); });
  }

  async function start() {
    $("#restart").hidden = true;
    for (const k of Object.keys(vars)) if (k !== "%SrcDir%") vars[k] = "";
    await splash(P.splash);
    await runEvent(P.events, "On Initialize");
    const first = pageByName(P.startPage);
    await showPage(first >= 0 ? first : 0);
  }

  // Browsers hold back sound until the first click or key press; replay whatever was held back then.
  const held = new Set();
  const origPlay = HTMLMediaElement.prototype.play;
  HTMLMediaElement.prototype.play = function () {
    return origPlay.call(this).catch((e) => { if (e && e.name === "NotAllowedError") held.add(this); throw e; });
  };
  const release = () => { for (const m of held) if (m.isConnected || m === bgm) origPlay.call(m).catch(() => {}); held.clear(); };
  ["pointerdown", "keydown"].forEach((t) => addEventListener(t, release, { capture: true }));

  $("#restart").addEventListener("click", start);
  addEventListener("keydown", (e) => {
    if (e.target.closest && e.target.closest(".viewer")) return;
    if ((e.key === "f" || e.key === "F") && !e.metaKey && !e.ctrlKey) {
      document.fullscreenElement ? document.exitFullscreen() : document.documentElement.requestFullscreen().catch(() => {});
    }
    if (e.key === "d" && e.altKey) document.body.classList.toggle("debug");
    if (!current) return;
    for (const rec of current.objects.values()) {
      const [vk, mods] = rec.o.hotkey || [0, 0];
      if (!vk || e.keyCode !== vk) continue;
      if (!!(mods & 1) !== e.shiftKey || !!(mods & 2) !== e.ctrlKey || !!(mods & 4) !== e.altKey) continue;
      rec.el.click();
    }
  });

  // test hook: lets headless checks drive the player without guessing internals
  window.__autoplay = { start, showPage, pageByName, vars, get page() { return current && current.page.name; }, bgm };
  start();
})();
