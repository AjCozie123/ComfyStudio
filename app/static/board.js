/* ===== Manual v20261216e =====
   Manual is a screen of its own: no chat box. Workflows (image and video) on the left, the chosen one laid out as
   numbered steps in the middle, the result and Generate on the right. The layout comes from the server (board.py) for any
   workflow, uploaded ones too.
   Nothing is copied: the real prompt box, picture strip, pills, queue and preview are moved onto this screen ("borrowed")
   and go back to their own place for Auto. Other controls are mirrored, so Settings can't disagree with the board. */
(function () {
  "use strict";
  const root = $("board");
  if (!root) return;

  const GROUPS = [["t2i", "Create a picture"], ["edit", "Edit a picture"], ["t2v", "Text to video"], ["i2v", "Image to video"],
    ["r2v", "Reference to video"], ["v2v", "Video to video"], ["long", "Long video"]];
  const BUILTIN = { id: "builtin", name: "MiniMax H3 (built-in)", family: "MiniMax H3" };
  const manual = () => tuneMode() === "manual";
  const wide = () => window.innerWidth >= 1100;

  /* ---------- borrowed elements ---------- */
  const homes = new Map();
  function borrow(node, into) {
    if (!node) return;
    if (!homes.has(node)) { const mark = document.createComment("home"); node.parentNode.insertBefore(mark, node); homes.set(node, mark); }
    if (node.parentNode !== into) into.appendChild(node);
  }
  function giveBack() {
    homes.forEach((mark, node) => { mark.parentNode.insertBefore(node, mark); mark.remove(); });
    homes.clear();
  }
  const PROMPT_BITS = [".prompt-wrap", "#prompt-hint", "#size-warn", "#krea-hint", "#scene-strip", "#prompt-carry", "#swap-hint", ".composer-extras"];
  const RUN_BITS = ["#dock-alert", "#go-note", "#job-queue", "#gen-strip", "#eta"];
  // pills that repeat something the board already shows
  const PILL_FOR = { size: ["res-picker", "vsize-pill"], length: ["vlen-pill"], seed: ["seed-pill"], loras: ["lora-pill"], enhance: ["quality-pill"] };
  const QUIET = /^(weight_dtype|dtype|type|device|keep_text_encoder_loaded|upscale_method|scale_method|resolution_steps|tile_size|overlap|temporal_size|temporal_overlap|kv_cache|batch_size)$/;
  const isOpen = () => !root.classList.contains("hidden");
  const task = () => (window.__wfCurrentTask ? window.__wfCurrentTask() : "t2i");
  const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };
  let mirrors = [];        // functions that copy the real controls' values back onto the board
  let builtin = null, drawn = "";

  /* ---------- mirrored controls ---------- */
  function mirror(real, label, note) {
    const lab = el("label", "field bd-field");
    lab.append(el("span", "bd-label", label));
    const copy = document.createElement(real.tagName === "SELECT" ? "select" : real.tagName === "TEXTAREA" ? "textarea" : "input");
    if (copy.tagName === "INPUT") ["type", "min", "max", "step", "inputMode", "placeholder"].forEach((k) => { if (real[k]) copy[k] = real[k]; });
    if (copy.tagName === "TEXTAREA") { copy.rows = 3; copy.placeholder = real.placeholder; }
    const pull = () => {
      if (document.activeElement === copy) return;
      if (copy.tagName === "SELECT" && copy.innerHTML !== real.innerHTML) copy.innerHTML = real.innerHTML;
      if (copy.value !== real.value) copy.value = real.value;
      copy.disabled = real.disabled;
    };
    const push = (type) => () => {
      if (real.value === copy.value && type !== "change") return;
      real.value = copy.value;
      real.dispatchEvent(new Event(type, { bubbles: true }));
    };
    copy.addEventListener("input", push("input"));
    copy.addEventListener("change", push("change"));
    pull();
    mirrors.push(pull);
    lab.append(copy);
    if (note) lab.append(el("small", "bd-note", note));
    return lab;
  }
  // controls that open one of the app's own panels
  function opener(label, value, note, open) {
    const box = el("div", "field bd-field");
    box.append(el("span", "bd-label", label));
    const b = el("button", "bd-open");
    b.type = "button";
    const v = el("span"); b.append(v, el("span", "bd-open-go", "Change"));
    b.setAttribute("aria-label", "Change " + label.toLowerCase());
    b.addEventListener("click", () => { open(b); anchorTo(b); });
    const pull = () => { const t = value(); if (v.textContent !== t) v.textContent = t; };
    pull(); mirrors.push(pull);
    box.append(b);
    if (note) box.append(el("small", "bd-note", note));
    return box;
  }
  // a panel opened through its own (hidden) pill: put it next to the button that was pressed
  function anchorTo(b) {
    if (!_openPop || _openAnchor === b) return;
    if (_openAnchor) _openAnchor.setAttribute("aria-expanded", "false");
    _openAnchor = b;
    placePop(_openPop, b);
  }
  const txt = (id) => ($(id) ? $(id).textContent.trim() : "");
  const video = () => state.media === "video";
  const APP = {
    size: (c) => opener(c.label, () => video() ? txt("vsize-label") + " · " + txt("vsize-meta") : txt("res-trigger-label") + " · " + txt("res-trigger-meta"), c.note,
      (b) => { if (video()) { window.syncVideoPills(); showPop("vsize-pop", b); } else openResMenu(); }),
    length: (c) => opener(c.label, () => state.video.len + " seconds" + (window.__scenes && window.__scenes.split ? " · " + window.__scenes.scenes.length + " scenes" : ""), c.note,
      (b) => showPop("vlen-pop", b)),
    seed: (c) => opener(c.label, () => txt("seed-pill-label") || "Random", c.note, (b) => showPop("seed-pop", b)),
    loras: (c) => opener(c.label, () => txt("lora-pill-label") || "None", c.note, () => $("lora-pill").click()),
    enhance: (c) => opener(c.label, () => txt("quality-pill-label") || "Off", c.note, () => $("quality-pill").click()),
    pictures: (c) => {
      const box = el("div", "field bd-field bd-pictures");
      borrow($("images"), box);
      borrow($("media-in"), box);
      const add = el("button", "bd-open", "");
      add.type = "button";
      add.append(el("span", "", "Add pictures"), el("span", "bd-open-go", "+"));
      add.addEventListener("click", (e) => { e.stopPropagation(); openAddMenu(add); });
      box.append(add);
      if (c.note) box.append(el("small", "bd-note", c.note));
      return box;
    },
    prompt: (c) => {
      const box = el("div", "field bd-field bd-prompt");
      if (homes.has(document.querySelector(".prompt-wrap")) && root.contains($("prompt")) && !limbo.contains($("prompt"))) return mirror($("prompt"), c.label, c.note);
      PROMPT_BITS.forEach((s) => borrow(document.querySelector(s), box));
      borrow($("hud"), box);
      return box;
    },
    negative: (c) => mirror($("wf-negative"), c.label, c.note),
  };

  /* ---------- the workflow's other values ---------- */
  function knob(id, k, note, label) {
    const cur = () => { const v = window.__knobs.get(id), key = k.node + "." + k.input; return Object.prototype.hasOwnProperty.call(v, key) ? v[key] : k.value; };
    const lab = el("label", "field bd-field" + (k.type === "boolean" ? " bd-check" : ""));
    const name = el("span", "bd-label", label || k.label);
    name.title = k.input;
    lab.append(name);
    let e;
    if (k.type === "combo") {
      e = el("select");
      (k.options || []).forEach((o) => { const op = el("option", "", o); op.value = o; e.append(op); });
      e.value = String(cur());
    } else if (k.type === "boolean") {
      e = el("input"); e.type = "checkbox"; e.checked = !!cur();
    } else if (k.type === "int" || k.type === "float") {
      e = el("input"); e.type = "number"; e.inputMode = k.type === "int" ? "numeric" : "decimal";
      if (k.min != null) e.min = k.min;
      if (k.max != null && k.max < 1e9) e.max = k.max;
      e.step = k.step != null ? k.step : (k.type === "int" ? 1 : "any");
      e.value = cur();
    } else {
      e = el(k.multiline ? "textarea" : "input");
      if (k.multiline) e.rows = 2;
      e.value = cur() == null ? "" : cur();
    }
    const mark = () => lab.classList.toggle("is-changed", String(cur()) !== String(k.value));
    e.addEventListener("change", () => {
      let v = k.type === "boolean" ? e.checked : k.type === "int" ? Math.round(Number(e.value)) : k.type === "float" ? Number(e.value) : e.value;
      if (k.type === "int" || k.type === "float") {
        if (e.value === "" || !isFinite(v)) { e.value = cur(); return; }
        if (k.min != null) v = Math.max(k.min, v);          // the same limits the server applies, shown straight away
        if (k.max != null) v = Math.min(k.max, v);
        e.value = v;
      }
      window.__knobs.set(id, k, v);
      mark(); resetState();
    });
    mark();
    lab.append(e);
    if (note) lab.append(el("small", "bd-note", note));
    return lab;
  }

  const pen = document.createElement("canvas").getContext("2d");
  function textWidth(t, like) { pen.font = getComputedStyle(like).font; return pen.measureText(t).width; }
  function control(c, data) {
    if (c.kind === "knob") { const k = (data.knobs || [])[c.knob]; return k ? knob(data.card.id, k, c.note, c.label) : null; }
    if (c.kind === "model") {
      const real = document.querySelector('#wf-models select[data-key="' + c.key + '"]');
      if (!real) return null;                                     // not used by this video type
      const box = mirror(real, c.label, c.note), file = el("small", "bd-file");
      // a long file name is cut off inside the list, so it's written out in full underneath
      const pull = () => {
        const v = String(real.value || ""), short = v.split(/[\\/]/).pop().replace(/\.(safetensors|gguf|ckpt|pt|pth|bin)$/i, ""), sel = box.querySelector("select");
        const o = sel.options[sel.selectedIndex], t = o && sel.clientWidth && textWidth(o.textContent, sel) > sel.clientWidth - 44 ? short : "";
        if (file.textContent !== t) file.textContent = t;
        box.querySelector("select").title = v;
      };
      pull(); mirrors.push(pull);
      box.querySelector("select").after(file);
      return box;
    }
    if (APP[c.control]) return APP[c.control](c);
    const real = $(c.control);
    return real ? mirror(real, c.label, c.note) : null;
  }

  function partCard(p, data) {
    const box = el("article", "bd-card");
    const h = el("h4", "", p.title);
    if (p.class_type) h.title = "In ComfyUI: " + p.class_type;
    if (p.times > 1) h.append(el("span", "bd-times", " ×" + p.times));
    box.append(h);
    if (p.note) box.append(el("p", "bd-part-note", p.note));
    const all = (p.controls || []).map((c) => [c, control(c, data)]).filter((x) => x[1]);
    // "Strength 2" belongs right under "LoRA 2", not after the last LoRA
    const word = (x) => { const l = x[1].querySelector(".bd-label"); return l ? l.textContent.trim().toLowerCase() : ""; };
    all.slice().forEach((x) => {
      const m = word(x).match(/^strength (\d)$/), at = m ? all.findIndex((y) => word(y) === "lora " + m[1]) : -1;
      if (at < 0) return;
      all.splice(all.indexOf(x), 1);
      all.splice(all.findIndex((y) => word(y) === "lora " + m[1]) + 1, 0, x);
      x[1].classList.add("bd-pair"); x.pair = true;
    });
    // "VAE" under the heading "VAE" says nothing new (screen readers still get it)
    all.forEach((x) => { if (word(x) === p.title.toLowerCase()) x[1].querySelector(".bd-label").classList.add("is-same"); });
    // the app's own controls and the first few values stay in view. A long tail folds away, and so do the settings that
    // are right as they come (precision, graphics card, memory, resize method), unless you've changed one
    const quiet = (x) => x[0].kind === "knob" && QUIET.test(((data.knobs || [])[x[0].knob] || {}).input || "") && !x[1].classList.contains("is-changed");
    const loud = all.filter((x) => !quiet(x));
    const main = loud.filter((x, i) => x[0].kind !== "knob" || x.pair || i < 5), more = all.filter((x) => main.indexOf(x) < 0);
    main.forEach((x) => box.append(x[1]));
    if (more.length) {
      const d = el("details", "bd-more");
      d.append(el("summary", "", more.length + " more setting" + (more.length === 1 ? "" : "s")));
      more.forEach((x) => d.append(x[1]));
      if (more.some((x) => x[1].classList.contains("is-changed"))) d.open = true;
      box.append(d);
    }
    if ((p.gets || []).length) {
      const g = el("details", "bd-gets");
      g.append(el("summary", "", "Takes in " + p.gets.length + (p.gets.length === 1 ? " part" : " parts")));
      const ul = el("ul");
      p.gets.forEach((t) => ul.append(el("li", "", t)));
      g.append(ul);
      box.append(g);
    }
    const said = new Set();                       // LoRA 1-4 share one note: say it once
    box.querySelectorAll(".bd-note").forEach((n) => { if (said.has(n.textContent)) n.remove(); else said.add(n.textContent); });
    if (!all.length) box.classList.add("is-plain");
    return box;
  }

  /* ---------- drawing ---------- */
  const limbo = el("div", "hidden");            // where borrowed pieces wait while the steps are redrawn
  root.append(limbo);
  function rescue() { [...homes.keys()].forEach((n) => { if ($("bd-stages").contains(n)) limbo.append(n); }); }
  // the steps read across, then down: 1 2 3 / 4 5 6 (two columns in a smaller window, one on a phone)
  const colCount = () => (window.innerWidth >= 1280 ? 3 : window.innerWidth >= 720 ? 2 : 1);
  let colsDrawn = 0;
  function drawStages(data) {
    const box = $("bd-stages"), keep = { x: box.scrollLeft, y: box.scrollTop, same: drawn === data.card.id };
    const typing = root.contains(document.activeElement) && document.activeElement === $("prompt");
    mirrors = [];
    rescue();
    box.innerHTML = "";
    $("bd-steps").innerHTML = "";
    drawn = data.card.id;
    const b = data.board;
    if (!b) {
      const off = $("status").dataset.state === "down", go = $("comfy-start");
      const wait = el("div", "bd-empty");
      wait.append(el("p", "", (off ? "ComfyUI isn't running." : "Waiting for ComfyUI.") + " The steps appear here as soon as it's connected."));
      if (off && go) {
        const s = el("button", "chip-btn primary", "Start ComfyUI");
        s.type = "button";
        s.addEventListener("click", () => { go.click(); s.disabled = true; s.textContent = "Starting…"; });
        wait.append(s);
      }
      box.append(wait);
      return;
    }
    colsDrawn = colCount();
    const cols = Array.from({ length: colsDrawn }, () => el("div", "bd-col"));
    b.stages.forEach((s, i) => {
      const col = el("section", "bd-stage st-" + s.id);
      const head = el("header", "bd-stage-head");
      head.append(el("span", "bd-num", i + 1), el("h3", "", s.title), el("p", "", s.note));
      col.append(head);
      const has = (p) => (p.controls || []).some((c) => c.control === "prompt") ? 0 : 1;      // the box you type in comes first
      s.parts.slice().sort((a, b) => has(a) - has(b)).forEach((p) => col.append(partCard(p, data)));
      cols[i % colsDrawn].append(col);
      const go = el("button", "bd-step st-" + s.id, s.title.split(/ & | and /)[0]);
      go.type = "button";
      go.addEventListener("click", () => col.scrollIntoView({ behavior: "smooth", block: "start" }));
      $("bd-steps").append(go);
    });
    cols.filter((c) => c.childNodes.length).forEach((c) => box.append(c));
    // a workflow without a prompt or picture part still needs its pills (camera, seed ...) somewhere
    if (!homes.has($("hud")) || limbo.contains($("hud"))) borrow($("hud"), $("bd-runbox"));
    const shown = new Set();
    b.stages.forEach((s) => s.parts.forEach((p) => (p.controls || []).forEach((c) => c.kind === "app" && shown.add(c.control))));
    Object.keys(PILL_FOR).forEach((k) => PILL_FOR[k].forEach((id) => $(id) && $(id).classList.toggle("on-board", shown.has(k))));
    if (typing) $("prompt").focus();
    if ((b.idle || []).length) {
      const d = el("details", "bd-idle");
      d.append(el("summary", "", "Not used by this type of job (" + b.idle.length + ")"));
      b.idle.forEach((p) => d.append(partCard(p, data)));
      cols.filter((c) => c.childNodes.length).pop().append(d);
    }
    if (keep.same) { box.scrollLeft = keep.x; box.scrollTop = keep.y; } else { box.scrollLeft = 0; box.scrollTop = 0; }
  }
  function drawList() {
    const nav = $("bd-list"), pick = $("bd-pick"), cur = state.engine, t = task();
    nav.innerHTML = ""; pick.innerHTML = "";
    GROUPS.forEach(([id, title], gi) => {
      if (gi === 0 || id === "t2v") nav.append(el("p", "bd-media", gi === 0 ? "Image" : "Video"));
      const items = (id === "t2i" || id === "edit" ? [BUILTIN] : []).concat(window.__wfForTask ? window.__wfForTask(id) : []);
      if (!items.length) return;
      nav.append(el("p", "bd-group", title));
      // workflows whose files aren't on this PC wait behind one line, so the list only offers what works
      const rest = el("details", "bd-rest");
      rest.append(el("summary"));
      const og = document.createElement("optgroup"); og.label = title;
      items.forEach((w) => {
        const on = t === id && cur === w.id, miss = (w.missing_main || []).length;
        // "MiniMax H3 · Text to video" under "Text to video": the group already says the second half
        const parts = String(w.name || "").split(" · ");
        const same = { t2i: /^text to image$/i, edit: /^image edit$/i, t2v: /^text to video$/i, i2v: /^image to video$/i, r2v: /^reference to video$/i }[id];
        const name = parts.length > 1 && same && same.test(parts[1]) ? parts[0] : w.name;
        const b = el("button", "bd-item" + (on ? " is-on" : ""), name);
        b.type = "button";
        if (on) b.setAttribute("aria-current", "true");
        if (miss) { b.append(el("small", "", "needs " + miss + " file" + (miss === 1 ? "" : "s"))); b.title = "Not on this PC: " + w.missing_main.join(", "); }
        b.addEventListener("click", () => choose(id, w.id));
        (miss && !on ? rest : nav).append(b);
        const o = el("option", "", name + (miss ? " (files missing)" : "")); o.value = id + "|" + w.id; o.selected = on;
        og.append(o);
      });
      const nRest = rest.querySelectorAll("button").length;
      rest.firstChild.textContent = nRest + " more need" + (nRest === 1 ? "s" : "") + " files first";
      if (nRest) nav.append(rest);
      pick.append(og);
    });
    const on = nav.querySelector(".is-on");
    if (on && (on.offsetTop < nav.scrollTop || on.offsetTop > nav.scrollTop + nav.clientHeight - 60))
      nav.scrollTop = on.offsetTop - 120;
  }
  function choose(t, id) {
    const w = (window.__wfList ? window.__wfList() : []).concat([BUILTIN]).find((x) => x.id === id);
    if (w && state.engine !== id) {                 // say what's coming straight away: the old steps stay, faded, until it's here
      root.classList.add("is-loading");
      $("bd-name").textContent = w.name;
      $("bd-desc").textContent = "Loading…";
    }
    LS.set("cs.wf." + t, id);
    if (t === "t2i" || t === "edit") {
      if (state.media !== "image") window.setMedia("image");
      setMode(t);
    } else {
      if (state.media !== "video") window.setMedia("video");
      window.setVideoMode(t);
    }
  }
  function resetState() {
    const a = window.__wfActive && window.__wfActive();
    const n = a ? Object.keys(window.__knobs.get(a.card.id)).length : 0;
    $("bd-reset").textContent = n ? "Reset values (" + n + " changed)" : "Reset values";
    $("bd-reset").disabled = !a;
  }
  async function refresh() {
    try { await refreshNow(); } finally { if (!window.__enginePending) root.classList.remove("is-loading"); }
  }
  async function refreshNow() {
    if (!isOpen()) return;
    if (window.__enginePending) { try { await window.__enginePending; } catch (e) {} }
    let data = window.__wfActive && window.__wfActive();
    drawList();
    if (!data) {
      if (!builtin) {
        try { builtin = await api("/api/workflow?id=builtin"); } catch (e) { builtin = null; }
        if (!isOpen()) return;
      }
      data = builtin;
    }
    if (!data || !data.board) {
      const c = (data && data.card) || BUILTIN;
      if (!builtin || !builtin.board) builtin = null;                // ask again next time
      $("bd-name").textContent = c.name || "Workflow";
      drawStages({ card: c, board: null });
      clearTimeout(retry);
      retry = setTimeout(() => { if (isOpen() && !document.hidden) refresh(); }, 6000);
      return;
    }
    $("bd-name").textContent = data.card.name || "Workflow";
    $("bd-desc").textContent = (GROUPS.find((g) => g[0] === task()) || ["", ""])[1] + ". Work through the steps, then press Generate.";
    drawStages(data);
    resetState();
  }
  let pending = 0, retry = 0;
  function later() { clearTimeout(pending); pending = setTimeout(refresh, 60); }
  window.__boardRefresh = later;

  function open(on) {
    if (on === isOpen()) return;
    hidePops(); closeAddMenu();
    if (window.__stageOpen && window.__stageOpen()) window.__closeStage();
    root.classList.toggle("hidden", !on);
    document.body.classList.toggle("manual-ui", on);
    if (on) {
      RUN_BITS.forEach((s) => borrow(document.querySelector(s), $("bd-runbox")));
      if (!$("bd-stages").childNodes.length) $("bd-stages").append(el("p", "bd-empty", "Loading your workflow…"));
      refresh();
    } else {
      if ($("gen-stage")) document.body.appendChild($("gen-stage"));
      giveBack();
      document.querySelectorAll(".on-board").forEach((n) => n.classList.remove("on-board"));
      drawn = "";
      $("bd-stages").innerHTML = "";
    }
    syncDockHeight();
    if (typeof autoGrow === "function") autoGrow();
  }
  window.__boardSync = (isManual) => { if (isManual) setView("create"); open(isManual); };
  // app.js asks these when a job starts: the preview goes in the panel on the right, or (phone) over the screen
  window.__stageHost = () => (isOpen() && wide() ? $("bd-result") : null);
  window.__manualNarrow = () => isOpen() && !wide();

  const goAuto = () => document.querySelector('#tune-seg [data-tune="auto"]').click();
  root.querySelectorAll('[data-go="auto"]').forEach((b) => b.addEventListener("click", goAuto));
  root.querySelectorAll("[data-link]").forEach((b) => b.addEventListener("click", () => {
    if (b.dataset.link === "settings") { $("settings-gear").click(); anchorTo(b); return; }
    const nav = document.querySelector('.views button[data-view="' + b.dataset.link + '"]');
    if (nav) nav.click();
  }));
  $("bd-go").addEventListener("click", () => $("generate").click());
  window.addEventListener("resize", () => {
    if (isOpen() && colsDrawn && colsDrawn !== colCount()) later();
    // crossing between the wide and the phone layout with a preview open: close it, it reopens in the right place
    if (isOpen() && window.__stageOpen && window.__stageOpen() && !!window.__stageHost() !== $("bd-result").contains($("gen-stage"))) window.__closeStage();
  });
  $("bd-reset").addEventListener("click", () => {
    const a = window.__wfActive && window.__wfActive();
    if (!a) return;
    window.__knobs.reset(a.card.id);
    try { localStorage.removeItem(tuneKey(a.card.id)); } catch (e) {}      // steps, CFG, sampler, scheduler
    if (window.__refillWfSettings) window.__refillWfSettings();
    refresh();
    toast("Back to the workflow's own values");
  });
  $("bd-pick").addEventListener("change", () => { const [t, id] = $("bd-pick").value.split("|"); choose(t, id); });
  // the Auto label on the engine pill: one tap to Manual
  if ($("tune-chip")) $("tune-chip").addEventListener("click", (e) => {
    e.stopPropagation();
    document.querySelector('#tune-seg [data-tune="manual"]').click();
  });

  window.addEventListener("comfy:up", () => setTimeout(later, 1500));

  const baseEngine = window.onEngineChanged;
  window.onEngineChanged = function () {
    if (typeof baseEngine === "function") baseEngine.apply(this, arguments);
    later();
  };
  setInterval(() => { if (isOpen() && !document.hidden) {
    mirrors.forEach((f) => { try { f(); } catch (e) {} });
    const go = $("generate");
    $("bd-go").disabled = !!go.disabled;
    const busy = !!(state.activeJobs || []).length, blank = $("bd-result").querySelector(".bd-blank");
    if (blank && blank.dataset.busy !== String(busy)) {
      blank.dataset.busy = busy;
      blank.querySelector("b").textContent = busy ? "Making it now" : "Nothing made yet";
      blank.querySelector("span").textContent = busy ? "Tap the progress bar to watch it here." : "Press Generate and it appears here.";
    }
    $("bd-result").classList.toggle("has-stage", !!(window.__stageOpen && window.__stageOpen() && $("bd-result").contains($("gen-stage"))));
  } }, 400);
  if (manual()) open(true);
})();
