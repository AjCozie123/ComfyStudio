/* ===== Scenes v20261216 =====
   A video prompt as scenes. The prompt box stays the one source of truth: the server reads it (/api/scenes, the same
   reader that makes the video), this panel shows what it understood, and editing the panel writes plain
   "Scene 1 (4s): ..." text back into the prompt. Also takes a length / resolution from the prompt ("10 second video", "720p"). */
(function () {
  "use strict";
  if (!$("scenes-pill")) return;

  const CAMERA = [
    ["", "Camera: any"],
    ["The camera slowly pushes in.", "Push in"], ["The camera slowly pulls back.", "Pull back"],
    ["The camera pans left.", "Pan left"], ["The camera pans right.", "Pan right"],
    ["The camera tilts up.", "Tilt up"], ["The camera tilts down.", "Tilt down"],
    ["The camera follows the subject.", "Follow"], ["The camera circles around the subject.", "Orbit"],
    ["Handheld camera with natural movement.", "Handheld"], ["The camera stays still.", "Still"],
  ];
  let oneScene = false;                         // "One scene" pressed: this prompt isn't split until it's emptied or rewritten as scenes
  const auto = () => typeof tuneMode !== "function" || tuneMode() !== "manual";
  const NONE = { text: "", kind: "", head: "", scenes: [], split: false, wishes: {} };
  let data = NONE, draft = null, seq = 0, wishSig = null;

  const isVideo = () => state.media === "video";
  const card = () => { const a = window.__wfActive && window.__wfActive(); return a && a.card; };
  const hasScenes = () => { const c = card(); return !!(isVideo() && c && c.media === "video" && !$("scenes-pill").classList.contains("role-off")); };

  // "first ... then ..." and separate paragraphs: their own clips only when the video is long enough to need several
  // (the same rule the server uses); in one short clip the model follows the order by itself
  function splits(d) {
    if (d.scenes.length < 2) return false;
    if (d.kind === "numbered" || d.kind === "list") return true;
    if (d.kind === "time" || oneScene) return false;
    const c = card();
    if (!c) return false;
    if (d.kind === "sentences") return clipPerScene(c);        // Auto: a full stop ends a scene
    const one = ((c.single || {})[state.video.res]) || 5;
    return c.task === "long" || state.video.len > one;
  }

  const clipPerScene = (c) => !!(c && c.scene_clips !== false && c.family === "MiniMax H3" && ["t2v", "i2v", "long"].indexOf(c.task) >= 0);

  async function read() {
    const text = $("prompt").value;
    if (!text.trim()) oneScene = false;
    if (!isVideo() || !text.trim()) { data = Object.assign({}, NONE, { text }); window.__scenes = data; show(); return data; }
    const mine = ++seq;
    let d;
    try {
      d = await api("/api/scenes", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ text, by_sentence: auto() && !oneScene }) });
    } catch (e) { return data; }
    if (mine !== seq) return data;
    data = Object.assign({ text }, d);
    applyWishes(d.wishes || {});
    data.split = splits(data);
    window.__scenes = data;
    if (window.__syncShots) window.__syncShots();
    show();
    return data;
  }
  window.__readScenes = read;

  function applyWishes(w) {
    const sig = JSON.stringify(w);
    if (sig === wishSig) return;               // only when the words change: a length you set by hand afterwards stays
    const first = wishSig === null;
    wishSig = sig;
    const c = card(), said = [];
    if (!c || c.media !== "video" || !auto() || (first && sig === "{}")) return;
    if (w.res && state.video.res !== w.res && (c.resolutions || []).indexOf(w.res) >= 0 && !((c.locked || {})[w.res])) {
      state.video.res = w.res;
      LS.set("cs.v.res", w.res);
      if (window.syncVideoPills) window.syncVideoPills();
      said.push(w.res);
    }
    if (w.seconds && state.video.len !== w.seconds && window.__setLen) {
      window.__setLen(w.seconds);
      said.push(state.video.len + " s");
    }
    if (said.length) toast("From your prompt: " + said.join(", "));
  }

  /* ---------- pill and the line under the prompt ---------- */
  function show() {
    const on = hasScenes(), n = data.split || data.kind === "time" ? data.scenes.length : 1;
    $("scenes-pill-label").textContent = n;
    $("scenes-pill").classList.toggle("is-on", n > 1);
    const strip = $("scene-strip");
    const visible = on && data.scenes.length >= 2;
    strip.classList.toggle("hidden", !visible && !(on && oneScene));
    $("scene-strip-one").classList.toggle("hidden", !(visible && data.split));
    if (!visible && oneScene) {
      $("scene-strip-text").textContent = "One scene · " + state.video.len + " s";
      $("scene-strip-btn").textContent = "Split into scenes";
    }
    if (visible) {
      const k = data.scenes.length;
      $("scene-strip-text").textContent = data.kind === "time" ? k + " timed parts, used exactly as you wrote them"
        : data.split ? k + " scenes · " + state.video.len + " s" + (data.kind === "sentences" ? " · each sentence is a scene" : "")
        : "Plays as one clip, in this order: " + k + " parts";
      $("scene-strip-btn").textContent = data.split || data.kind === "time" ? "Edit scenes" : "Make them separate scenes";
    }
    if (typeof syncDockHeight === "function") syncDockHeight();
  }

  /* ---------- the panel ---------- */
  function splitCamera(text) {
    const hit = CAMERA.find(([p]) => p && text.trim().endsWith(p));
    return hit ? { text: text.trim().slice(0, -hit[0].length).trim(), camera: hit[0] } : { text: text, camera: "" };
  }
  function startDraft() {
    const src = data.scenes.length >= 2 ? data.scenes : [{ seconds: null, text: $("prompt").value.trim() }, { seconds: null, text: "" }];
    draft = { head: data.scenes.length >= 2 ? data.head : "", scenes: src.map((s) => Object.assign({ seconds: s.seconds || null }, splitCamera(s.text || ""))) };
  }
  function write() {
    oneScene = false;
    const lines = draft.scenes.map((s, i) => {
      let t = (s.text || "").trim();
      if (s.camera) t = (t ? t.replace(/([^.!?"'”])$/, "$1.") + " " : "") + s.camera;
      return "Scene " + (i + 1) + (s.seconds ? " (" + s.seconds + "s)" : "") + ": " + t;
    });
    const head = draft.head.trim();
    setPrompt((head ? head + "\n\n" : "") + lines.join("\n"));
  }
  function setPrompt(text) {
    const p = $("prompt");
    p.value = text;
    p.dispatchEvent(new Event("input", { bubbles: true }));     // saves the draft, grows the box, reads the size words
  }
  function button(label, title, fn, off) {
    const b = document.createElement("button");
    b.type = "button"; b.className = "icon-btn sm"; b.textContent = label; b.title = title; b.setAttribute("aria-label", title);
    b.disabled = !!off;
    b.addEventListener("click", fn);
    return b;
  }
  function render(focus) {
    $("scenes-head").value = draft.head;
    const ol = $("scenes-list");
    ol.innerHTML = "";
    draft.scenes.forEach((s, i) => {
      const li = document.createElement("li");
      li.className = "scene-card";
      const top = document.createElement("div");
      top.className = "scene-top";
      const name = document.createElement("strong");
      name.textContent = "Scene " + (i + 1);
      const grow = document.createElement("span"); grow.className = "grow";
      const move = (d) => () => { const x = draft.scenes.splice(i, 1)[0]; draft.scenes.splice(i + d, 0, x); write(); render(); };
      top.append(name, grow, button("↑", "Move scene " + (i + 1) + " earlier", move(-1), i === 0),
        button("↓", "Move scene " + (i + 1) + " later", move(1), i === draft.scenes.length - 1),
        button("✕", "Remove scene " + (i + 1), () => { draft.scenes.splice(i, 1); write(); render(); }, draft.scenes.length <= 2));
      const ta = document.createElement("textarea");
      ta.className = "search-box"; ta.rows = 2; ta.value = s.text;
      ta.placeholder = i === 0 ? "What happens first" : "What happens next";
      ta.setAttribute("aria-label", "What happens in scene " + (i + 1));
      ta.addEventListener("input", () => { s.text = ta.value; write(); });
      const row = document.createElement("div");
      row.className = "scene-row";
      const cam = document.createElement("select");
      cam.setAttribute("aria-label", "Camera in scene " + (i + 1));
      CAMERA.forEach(([v, l]) => { const o = document.createElement("option"); o.value = v; o.textContent = l; cam.appendChild(o); });
      cam.value = s.camera;
      cam.addEventListener("change", () => { s.camera = cam.value; write(); });
      const sec = document.createElement("label");
      sec.className = "scene-sec";
      const inp = document.createElement("input");
      inp.type = "number"; inp.min = 1; inp.max = 13; inp.step = 0.5; inp.inputMode = "decimal"; inp.placeholder = "Auto";
      inp.value = s.seconds || "";
      inp.setAttribute("aria-label", "Seconds for scene " + (i + 1));
      inp.addEventListener("change", () => { const v = Number(inp.value); s.seconds = v > 0 ? Math.min(13, v) : null; write(); });
      sec.append(inp, document.createTextNode("s"));
      row.append(cam, sec);
      li.append(top, ta, row);
      ol.appendChild(li);
      if (focus === i) setTimeout(() => ta.focus(), 30);
    });
    note();
  }
  function note() {
    const c = card();
    const multi = clipPerScene(c);
    let t = multi ? "Each scene is its own clip, carrying on from the last frame of the one before. " + (window.__shotNote ? window.__shotNote().trim() : "")
      : "This engine makes one clip, so the scenes play one after another inside it. For a clip per scene, use a MiniMax H3 text, image or long video.";
    if (draft && draft.scenes.length > 7 && multi) t += " Scenes 8 and up share the last clip.";
    $("scenes-note").textContent = t;
  }
  async function open(anchor) {
    await read();
    startDraft();
    if (data.scenes.length >= 2 && !data.split && data.kind !== "time") write();      // "Make them separate scenes"
    render(data.scenes.length >= 2 ? -1 : (draft.scenes[0].text ? 1 : 0));
    showPop("scenes-pop", anchor);
  }
  $("scenes-pill").addEventListener("click", (e) => open(e.currentTarget));
  $("scene-strip-btn").addEventListener("click", (e) => {
    if (oneScene) { oneScene = false; read(); return; }
    open(manualScreen() ? e.currentTarget : $("scenes-pill"));
  });
  $("scene-strip-one").addEventListener("click", () => { oneScene = true; if (window.__setLen) window.__setLen(oneClip()); read(); });
  const manualScreen = () => document.body.classList.contains("manual-ui");
  const oneClip = () => { const c = card(); return ((c && c.single) || {})[state.video.res] || 5; };
  window.__oneScene = () => oneScene;
  $("scenes-close").addEventListener("click", () => hidePops());
  $("scenes-head").addEventListener("input", () => { if (draft) { draft.head = $("scenes-head").value; write(); } });
  $("scenes-add").addEventListener("click", () => {
    draft.scenes.push({ seconds: null, text: "", camera: "" });
    write(); render(draft.scenes.length - 1);
  });
  $("scenes-join").addEventListener("click", () => {
    const parts = [draft.head].concat(draft.scenes.map((s) => [s.text, s.camera].filter(Boolean).join(" ")));
    setPrompt(parts.map((p) => p.trim()).filter(Boolean).map((p) => p.replace(/([^.!?"'”])$/, "$1.")).join(" "));
    oneScene = true;
    read();
    hidePops();
    toast("One scene again");
  });
  if (window.__swipeClose) window.__swipeClose($("scenes-pop"), () => hidePops(), isPhoneUi);

  /* ---------- keep up with the prompt, the engine and the size ---------- */
  let timer = 0;
  $("prompt").addEventListener("input", () => {
    clearTimeout(timer);
    timer = setTimeout(() => read().then(() => { if (draft && !$("scenes-pop").hidden) note(); }), 300);
  });
  const baseEngine = window.onEngineChanged;
  window.onEngineChanged = function () {
    if (typeof baseEngine === "function") baseEngine.apply(this, arguments);
    wishSig = null;
    read();
  };
  // sending right after typing: the length and size in the words are settled first
  const baseGenerate = generate;
  generate = async function () {
    if (isVideo()) { clearTimeout(timer); if (data.text !== $("prompt").value) await read(); }
    return baseGenerate.apply(this, arguments);
  };

  /* ---------- Size pop: what the video will really be ---------- */
  function sizeLine() {
    const el = $("vsize-out");
    if (!el || !isVideo()) return;
    const s = window.__wfSize ? window.__wfSize() : null;
    el.textContent = s ? "Output: about " + s.width + " × " + s.height + " · " + state.video.len + " s" : "";
  }
  const basePills = window.syncVideoPills;
  window.syncVideoPills = function () { const r = basePills.apply(this, arguments); sizeLine(); show(); return r; };
  ["vsize-pill", "vres-seg", "vsize-grid"].forEach((id) => $(id).addEventListener("click", () => setTimeout(sizeLine, 0)));
  window.__scenes = data;
  read();
})();
