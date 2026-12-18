/* ===== News page + "New" pop-ups v20261124 =====
   News tab (between Guide and Workflows): What's new (static/news.json: where to find it, how to try it, Auto vs
   Manual), New workflows (with their set-up state on this PC), Coming soon, and All updates (the app's GitHub
   releases and commits, via /api/news/remote: read-only, nothing is installed from here).
   Anything new you haven't seen gets a dot on the tab and one small pop-up with a "Try it" button that takes you to
   the right place (the Swap sheet, the Workflows card, the pills ...). Seen items: localStorage cs.news.seen. */
(function () {
  "use strict";
  const $ = (id) => document.getElementById(id);
  const page = $("view-news");
  if (!page || typeof setView !== "function") return;
  const esc = (t) => String(t == null ? "" : t).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);
  const seenGet = () => { try { return JSON.parse(localStorage.getItem("cs.news.seen") || "[]"); } catch (e) { return []; } };
  const seenAdd = (ids) => { try { const s = new Set(seenGet()); ids.forEach((i) => s.add(i)); localStorage.setItem("cs.news.seen", JSON.stringify([...s])); } catch (e) {} };
  let NEWS = null, remote = null, tab = "releases";

  async function loadNews() {
    if (NEWS) return NEWS;
    try { NEWS = await (await fetch("/static/news.json?v=" + Date.now(), { cache: "no-store" })).json(); }
    catch (e) { NEWS = { items: [], soon: [] }; }
    return NEWS;
  }
  function unseen() { const s = new Set(seenGet()); return ((NEWS && NEWS.items) || []).filter((i) => !s.has(i.id)); }
  function syncDot() { const d = $("news-dot"); if (d) d.classList.toggle("hidden", !unseen().length); }

  /* ---------- the page ---------- */
  const base = setView;
  setView = function (view) {
    const r = base.apply(this, arguments);
    const on = view === "news";
    page.classList.toggle("hidden", !on);
    document.body.classList.toggle("view-news", on);
    if (on) {
      document.body.classList.remove("view-create");
      $("view-create").classList.add("hidden");
      document.querySelectorAll(".views button").forEach((b) => b.classList.toggle("is-on", b.dataset.view === "news"));
      window.scrollTo(0, 0);
      render();
    }
    return r;
  };
  page.querySelectorAll(".gd-jump a").forEach((a) => a.addEventListener("click", (e) => {
    const t = document.querySelector(a.getAttribute("href"));
    if (!t) return;
    e.preventDefault();
    t.scrollIntoView({ behavior: "smooth", block: "start" });
  }));

  const KIND = { workflow: "New workflow", feature: "New", fix: "Fixed" };
  function card(it) {
    const how = (it.how || []).map((s) => "<li>" + esc(s) + "</li>").join("");
    return '<article class="nw-card" id="nw-' + esc(it.id) + '">'
      + '<div class="nw-top"><span class="nw-kind nw-' + esc(it.kind) + '">' + esc(KIND[it.kind] || "New") + "</span>"
      + '<span class="nw-meta">' + esc(it.version ? "v" + it.version : "") + (it.date ? " · " + esc(it.date) : "") + "</span></div>"
      + "<h3>" + esc(it.title) + "</h3><p>" + esc(it.summary) + "</p>"
      + (it.where ? '<p class="nw-where"><b>Where:</b> ' + esc(it.where) + "</p>" : "")
      + (how ? '<div class="nw-how"><b>How to try it</b><ol>' + how + "</ol></div>" : "")
      + ((it.auto || it.manual) ? '<div class="nw-modes">'
        + (it.auto ? '<div><span class="nw-mode">Auto</span><p>' + esc(it.auto) + "</p></div>" : "")
        + (it.manual ? '<div><span class="nw-mode nw-manual">Manual</span><p>' + esc(it.manual) + "</p></div>" : "") + "</div>" : "")
      + (it.setup ? '<p class="nw-setup">' + esc(it.setup) + "</p>" : "")
      + (it.try ? '<div class="nw-actions"><button type="button" class="chip-btn primary" data-try="' + esc(it.try) + '" data-id="'
        + esc(it.id) + '">' + esc(it.try_label || "Try it") + "</button></div>" : "")
      + "</article>";
  }

  async function render() {
    await loadNews();
    const ver = $("news-version");
    $("news-list").innerHTML = (NEWS.items || []).map(card).join("") || '<p class="muted">Nothing new yet.</p>';
    $("news-soon").innerHTML = (NEWS.soon || []).map((s) => '<div class="nw-soon"><b>' + esc(s.title) + "</b><p>" + esc(s.text) + "</p></div>").join("");
    bindTry(page);
    seenAdd((NEWS.items || []).map((i) => i.id));
    syncDot();
    renderWorkflows();
    renderGet();
    loadRemote().then((d) => { if (ver && d && d.version) ver.textContent = "You have version " + d.version + "."; });
  }

  async function renderWorkflows() {
    const box = $("news-wf");
    const wfs = (NEWS.items || []).filter((i) => i.workflow);
    if (!wfs.length) { box.innerHTML = '<p class="muted">No new workflows right now.</p>'; return; }
    let cards = [];
    try { cards = (await (await fetch("/api/workflows")).json()).items || []; } catch (e) {}
    box.innerHTML = wfs.map((i) => {
      const c = cards.find((x) => x.id === i.workflow) || {};
      const ready = c.id && !(c.missing_custom || []).length && c.fit !== "no";
      const state = !c.id ? "" : (ready ? '<span class="nw-ok">Ready on this PC</span>' : '<span class="nw-warn">Needs Set up</span>');
      return '<button type="button" class="nw-wf" data-try="workflows:' + esc(i.workflow) + '"><span class="nw-wf-name">'
        + esc(c.name || i.title) + "</span>" + state + '<small>' + esc(i.summary) + "</small></button>";
    }).join("");
    bindTry(box);
  }

  /* ---------- To download for what you already use ----------
     Helper files for workflows this PC can already run (server: EXTRAS) and ComfyUI add-ons that are missing or old.
     New engines aren't listed here: the cards on Create and Set up do that. */
  let getTimer = 0;
  async function toGet() {
    let it = null, packs = [];
    try { it = ((await (await fetch("/api/install/plan?id=extras")).json()).items || [])[0] || null; } catch (e) {}
    try { packs = ((await (await fetch("/api/nodes/required")).json()).packs || []).filter((p) => !p.installed || p.outdated); } catch (e) {}
    const files = ((it && it.files) || []).filter((f) => !f.present);
    if (!it || !it.features.length) packs = [];            // nothing set up yet: Set up brings the add-ons along
    return { it, files, packs, gb: files.reduce((n, f) => n + (f.size_gb || 0), 0) };
  }
  async function renderGet() {
    clearTimeout(getTimer);
    const d = await toGet(), box = $("news-get"), any = d.files.length || d.packs.length;
    $("nw-get").classList.toggle("hidden", !any);
    $("nw-get-link").classList.toggle("hidden", !any);
    if (!any) { box.innerHTML = ""; return; }
    let dl = null;
    try { dl = await (await fetch("/api/install/progress", { cache: "no-store" })).json(); } catch (e) {}
    const coming = new Set([dl && dl.active].concat((dl && dl.queue) || []).filter(Boolean).map((x) => x.file));
    const btn = (files, label) => '<button type="button" class="chip-btn' + (files.length > 1 ? " primary" : "") + '" data-get="' + esc(files.map((f) => f.file).join("|")) + '">' + esc(label) + "</button>";
    const fileRow = (f) => '<li><div><b>' + esc(f.file) + "</b><small>" + (f.size_gb ? esc(size(f.size_gb)) + " · " : "")
      + (f.page ? '<a href="' + esc(f.page) + '" target="_blank" rel="noopener">Its page</a> · ' : "") + "goes in models/" + esc(f.folder) + "</small></div>"
      + (coming.has(f.file) ? '<span class="nw-ok">Downloading</span>' : f.url && f.target_dir ? btn([f], "Download") : "") + "</li>";
    const left = d.files.filter((f) => !coming.has(f.file) && f.url && f.target_dir);
    box.innerHTML = ((d.it && d.it.features) || []).map((x) => {
      const fs = d.files.filter((f) => x.files.includes(f.file));
      return fs.length ? '<article class="nw-get"><h3>' + esc(x.name) + "</h3><p>" + esc(x.why) + "</p><ul>" + fs.map(fileRow).join("") + "</ul></article>" : "";
    }).join("")
      + (d.packs.length ? '<article class="nw-get"><h3>ComfyUI add-ons</h3><p>Press Install on the Workflows page. Comfy Studio adds them and restarts ComfyUI for you.</p><ul>'
        + d.packs.map((p) => "<li><div><b>" + esc(p.folder) + "</b><small>" + esc(p.for) + (p.outdated ? " · newer version" : "") + (p.repo ? ' · <a href="https://github.com/' + esc(p.repo) + '" target="_blank" rel="noopener">Its page</a>' : " · comes with Comfy Studio") + "</small></div></li>").join("")
        + '</ul><button type="button" class="chip-btn primary" data-try="workflows">Open Workflows</button></article>' : "")
      + (d.files.length ? '<div class="nw-get-all">' + (left.length > 1 ? btn(left, "Download all · " + size(left.reduce((n, f) => n + (f.size_gb || 0), 0))) : "")
        + "<p>Download puts each file in the right place by itself. To do it by hand, open its page, download the file and save it in that folder inside ComfyUI.</p></div>" : "");
    bindTry(box);
    box.querySelectorAll("[data-get]").forEach((b) => b.addEventListener("click", async () => {
      b.disabled = true;
      if (window.__startDownload) await window.__startDownload("extras", b.dataset.get.split("|"));
      renderGet();
    }));
    if (coming.size && document.body.classList.contains("view-news")) getTimer = setTimeout(renderGet, 4000);
  }

  async function loadRemote() {
    const box = $("news-remote");
    if (!remote) {
      try { remote = await (await fetch("/api/news/remote")).json(); } catch (e) { remote = { error: "Couldn't load the update list." }; }
    }
    paintRemote();
    return remote;
  }
  function md(text) {
    const lines = String(text || "").replace(/\r/g, "").split("\n");
    let html = "", list = false;
    const inline = (s) => esc(s).replace(/\*\*(.+?)\*\*/g, "<b>$1</b>").replace(/`([^`]+)`/g, "<code>$1</code>");
    lines.forEach((l) => {
      const li = l.match(/^\s*(?:[-*]|\d+\.)\s+(.*)/);
      if (li) { if (!list) { html += "<ul>"; list = true; } html += "<li>" + inline(li[1]) + "</li>"; return; }
      if (list) { html += "</ul>"; list = false; }
      if (/^#{1,4}\s/.test(l)) html += "<h4>" + inline(l.replace(/^#+\s*/, "")) + "</h4>";
      else if (l.trim()) html += "<p>" + inline(l) + "</p>";
    });
    return html + (list ? "</ul>" : "");
  }
  function paintRemote() {
    const box = $("news-remote");
    if (!box || !remote) return;
    document.querySelectorAll("#news-tabs button").forEach((b) => b.classList.toggle("is-on", b.dataset.tab === tab));
    const err = remote.error ? '<p class="muted">' + esc(remote.error) + "</p>" : "";
    if (tab === "releases") {
      box.innerHTML = err + (remote.releases || []).map((r, i) =>
        '<details class="nw-rel"' + (i === 0 ? " open" : "") + "><summary><b>" + esc(r.name) + "</b><span>" + esc(r.date) + "</span></summary>"
        + '<div class="nw-rel-body">' + md(r.body) + "</div></details>").join("");
    } else {
      box.innerHTML = err + '<ul class="nw-commits">' + (remote.commits || []).map((c) =>
        "<li><span>" + esc(c.date) + "</span>" + esc(c.msg) + "</li>").join("") + "</ul>";
    }
  }
  document.querySelectorAll("#news-tabs button").forEach((b) => b.addEventListener("click", () => { tab = b.dataset.tab; paintRemote(); }));

  /* ---------- "Try it": take the user to the right place ---------- */
  function go(action) {
    const a = String(action || "");
    if (a === "swap") {
      setView("create");
      if (typeof setMode === "function") setMode("edit");
      setTimeout(() => {
        if (window.openSwapSheet) window.openSwapSheet();
        const n = (typeof state !== "undefined" && state.images) ? state.images.length : 0;
        if (n < 2 && typeof toast === "function") toast(n ? "Now add the new person with + (Picture 2)" : "Add your photo with +, then the new person", 3500);
      }, 250);
    } else if (a.startsWith("engine:")) {
      openEngine(a.slice(7));
    } else if (a === "get") {
      setView("news");
      renderGet().then(() => { const s = $("nw-get"); if (!s.classList.contains("hidden")) s.scrollIntoView({ behavior: "smooth", block: "start" }); else if (typeof toast === "function") toast("You already have everything", 3000); });
    } else if (a === "downloads") {
      if (window.openDownloads) window.openDownloads();
    } else if (a === "enhance") {
      setView("create");
      setTimeout(() => { const p = $("quality-pill"); if (p) p.click(); }, 250);
    } else if (a === "create" || a === "edit") {
      setView("create");
      if (a === "edit" && typeof setMode === "function") setMode("edit");
      const hud = $("hud");
      if (hud) { hud.classList.remove("nw-flash"); void hud.offsetWidth; hud.classList.add("nw-flash"); }
    } else if (a.startsWith("workflows")) {
      setView("workflows");
      const id = a.split(":")[1];
      if (id) setTimeout(() => flashWorkflow(id), 700);
    } else if (a.startsWith("guide:")) {
      setView("guide");
      setTimeout(() => { const t = $(a.slice(6)); if (t) t.scrollIntoView({ behavior: "smooth", block: "start" }); }, 200);
    }
  }
  function flashWorkflow(id, tries) {
    const it = ((NEWS && NEWS.items) || []).find((i) => i.workflow === id);
    const name = (it && it.title) || "";
    const h = [...document.querySelectorAll("#view-workflows h3, #view-workflows h2, #view-workflows .wf-name")]
      .find((x) => /character swap/i.test(x.textContent) && name && /swap/i.test(name) || (name && x.textContent.indexOf(name) >= 0));
    const c = h && (h.closest("article, .wf-card, li") || h);
    if (!c) { if ((tries || 0) < 6) setTimeout(() => flashWorkflow(id, (tries || 0) + 1), 400); return; }
    c.scrollIntoView({ behavior: "smooth", block: "center" });
    c.classList.remove("nw-flash"); void c.offsetWidth; c.classList.add("nw-flash");
  }
  function bindTry(root) {
    root.querySelectorAll("[data-try]").forEach((b) => {
      if (b._nw) return;
      b._nw = true;
      b.addEventListener("click", () => { if (b.dataset.id) seenAdd([b.dataset.id]); go(b.dataset.try); });
    });
  }

  /* ---------- "Try something new": cards above your pictures (news.json: spotlight) ----------
     Ready on this PC = "Try it" opens it, ready to type. Not here yet = "Get it" with the size; one press downloads
     what's missing and the card shows how far it is. */
  const hiddenGet = () => { try { return JSON.parse(localStorage.getItem("cs.try.hidden") || "[]"); } catch (e) { return []; } };
  const hiddenAdd = (ids) => { try { localStorage.setItem("cs.try.hidden", JSON.stringify([...new Set(hiddenGet().concat(ids))])); } catch (e) {} };
  const size = (v) => v >= 1 ? v.toFixed(v < 10 ? 1 : 0) + " GB" : Math.max(1, Math.round(v * 1000)) + " MB";
  let tryTimer = 0, getTurn = 0, getIds = [];
  const plans = {};                // what's still to download, per workflow

  async function openEngine(id, ask) {
    let w = null;
    try { w = ((await (await fetch("/api/workflows")).json()).items || []).find((x) => x.id === id); } catch (e) {}
    if (!w) { setView("workflows"); return; }
    LS.set("cs.wf." + w.task, id);
    setView("create");
    if (w.media === "video") { window.setMedia("video"); window.setVideoMode(w.task); }
    else { if (state.media !== "image") window.setMedia("image"); setMode(w.task === "edit" ? "edit" : "t2i"); }
    const p = $("prompt");
    if (p && ask && !p.value.trim()) { p.value = ask; p.dispatchEvent(new Event("input", { bubbles: true })); }
    if (p) p.focus();
    if (typeof toast === "function") toast(w.task === "edit" && !state.images.length ? "Add a picture with +, then say what to change" : "Ready: type and send", 3500);
  }

  async function paintTry() {
    clearTimeout(tryTimer);
    const strip = $("try-strip"), row = $("try-row");
    if (!strip || !row) return;
    await loadNews();
    const gone = hiddenGet(), items = (NEWS.spotlight || []).filter((i) => !gone.includes(i.id));
    let list = [], setup = null, dl = null;
    if (items.length) {
      try { list = (await (await fetch("/api/workflows")).json()).items || []; } catch (e) {}
      try { setup = await (await fetch("/api/setup/status", { cache: "no-store" })).json(); } catch (e) {}
      try { dl = await (await fetch("/api/install/progress", { cache: "no-store" })).json(); } catch (e) {}
    }
    const shown = items.map((i) => ({ i, w: list.find((x) => x.id === i.workflow) })).filter((x) => x.w && x.w.fit !== "no");
    strip.classList.toggle("hidden", !shown.length);
    let busy = false;
    for (const x of shown) {
      const missing = (x.w.missing_main || []).length || (x.w.missing_custom || []).length;
      const running = setup && setup.state === "running" && setup.id === x.w.id;
      if (running) {
        const a = dl && dl.active;
        x.label = a && a.total ? "Downloading " + Math.floor(100 * (a.got || 0) / a.total) + "%" + ((dl.queue || []).length ? " · " + dl.queue.length + " more" : "") : "Setting up…";
        x.act = "downloads"; busy = true;
      } else if (missing) {
        if (!plans[x.w.id]) { try { plans[x.w.id] = ((await (await fetch("/api/install/plan?id=" + encodeURIComponent(x.w.id))).json()).items || [])[0]; } catch (e) {} }
        const pl = plans[x.w.id], gb = ((pl && pl.files) || []).filter((f) => !f.present).reduce((n, f) => n + (f.size_gb || 0), 0);
        x.label = "Get it" + (gb ? " · " + size(gb) : ""); x.act = "get";
        x.note = setup && setup.id === x.w.id && (setup.state === "needs" || setup.state === "error") ? setup.message : "";
      } else { x.label = "Try it"; x.act = "open"; }
    }
    row.innerHTML = shown.map((x) => '<article class="try-card" data-id="' + esc(x.i.id) + '">'
      + '<button type="button" class="try-x" aria-label="Hide ' + esc(x.i.title) + '">✕</button>'
      + '<span class="try-name">' + esc(String(x.w.name || "").split(" · ")[0]) + "</span>"
      + "<h3>" + esc(x.i.title) + "</h3><p>" + esc(x.i.line) + "</p>"
      + (x.note ? '<p class="try-note">' + esc(x.note) + "</p>" : "")
      + '<button type="button" class="chip-btn try-go' + (x.act === "open" ? " primary" : "") + '">' + esc(x.label) + "</button></article>").join("");
    shown.forEach((x, n) => {
      const c = row.children[n];
      c.querySelector(".try-x").addEventListener("click", () => { hiddenAdd([x.i.id]); paintTry(); });
      c.querySelector(".try-go").addEventListener("click", async (ev) => {
        if (x.act === "open") return openEngine(x.w.id, x.i.ask);
        if (x.act === "downloads") return go("downloads");
        ev.currentTarget.disabled = true;
        try {
          const r = await fetch("/api/setup/start", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ id: x.w.id }) });
          const d = await r.json();
          if (!r.ok) throw new Error(d.error || "Couldn't start the download.");
          delete plans[x.w.id];
          if (window.__pollDownloads) setTimeout(window.__pollDownloads, 800);
          if (typeof toast === "function") toast("Downloading what it needs. You can keep using the app.", 3500);
        } catch (e) { if (typeof showError === "function") showError(e.message); }
        setTimeout(paintTry, 700);
      });
    });
    if (busy) tryTimer = setTimeout(paintTry, 3000);
    // files and add-ons that improve what you already use: one card, until you have them or hide it
    const turn = ++getTurn, d = await toGet(), ids = d.files.map((f) => "get-" + f.file).concat(d.packs.map((p) => "get-" + p.folder));
    if (turn !== getTurn) return;                // painted again meanwhile
    getIds = ids.some((i) => !hiddenGet().includes(i)) ? ids : [];
    strip.classList.toggle("hidden", !shown.length && !getIds.length);
    if (getIds.length) {
      const names = d.it.features.filter((x) => d.files.some((f) => x.files.includes(f.file))).map((x) => x.name);
      row.insertAdjacentHTML("afterbegin", '<article class="try-card"><button type="button" class="try-x" aria-label="Hide this">✕</button>'
        + '<span class="try-name">For what you already use</span><h3>New files to download</h3><p>'
        + esc(names.length ? "They improve: " + names.join(", ") + "." : "ComfyUI add-ons to install or update.") + '</p><button type="button" class="chip-btn primary try-go">See what to get'
        + (d.gb ? " · " + esc(size(d.gb)) : "") + "</button></article>");
      row.firstChild.querySelector(".try-x").addEventListener("click", () => { hiddenAdd(ids); getIds = []; row.firstChild.remove(); strip.classList.toggle("hidden", !row.children.length); });
      row.firstChild.querySelector(".try-go").addEventListener("click", () => go("get"));
    }
  }
  if ($("try-hide")) $("try-hide").addEventListener("click", () => { hiddenAdd(((NEWS && NEWS.spotlight) || []).map((i) => i.id).concat(getIds)); paintTry(); });
  window.__paintTry = paintTry;
  window.addEventListener("comfy:up", () => setTimeout(paintTry, 1500));      // ComfyUI just started: now it can tell what's here
  paintTry();

  loadNews().then(syncDot);      // the dot on the News tab says there is something new; nothing covers your pictures
})();
