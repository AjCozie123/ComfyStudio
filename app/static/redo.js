/* ===== Redo one scene + "about how long" v20261216i =====
   Redo: a finished clip-by-clip video keeps its scenes (item.scenes). Pick one, change its words, and the server cuts
   the video there and makes that scene and the ones after it again (server.py redo_scene).
   Time: the server works it out from your own last runs of the same workflow (/api/estimate); no runs yet = no guess. */
(function () {
  "use strict";
  const post = (url, body) => api(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });

  /* ---------- redo a scene ---------- */
  window.__redoScenes = function (it, anchor) {
    const ol = $("redo-list"), texts = ((it.scenes || {}).texts || []).slice(), boxes = [];
    ol.innerHTML = "";
    texts.forEach((t, i) => {
      const li = document.createElement("li");
      li.className = "scene-card";
      const name = document.createElement("strong");
      name.textContent = "Scene " + (i + 1);
      li.append(name);
      if (i === 0) {
        const p = document.createElement("p"), why = document.createElement("p");
        p.className = why.className = "redo-keep";
        p.textContent = t;
        why.textContent = "To change scene 1, make the whole video again: every other scene carries on from it.";
        li.append(p, why);
      } else {
        const ta = document.createElement("textarea");
        ta.className = "search-box"; ta.rows = 2; ta.value = t;
        ta.setAttribute("aria-label", "What happens in scene " + (i + 1));
        boxes[i] = ta;
        const b = document.createElement("button");
        b.type = "button"; b.className = "chip-btn redo-btn";
        b.textContent = i === texts.length - 1 ? "Redo scene " + (i + 1) : "Redo from scene " + (i + 1);
        b.addEventListener("click", async () => {
          const changed = {};
          boxes.forEach((x, k) => { if (x && k >= i && x.value.trim() && x.value.trim() !== texts[k]) changed[k + 1] = x.value.trim(); });
          ol.querySelectorAll("button").forEach((x) => { x.disabled = true; });
          b.textContent = "Getting it ready…";
          try {
            const r = await post("/api/scenes/redo", { id: it.id, scene: i + 1, texts: changed });
            hidePops();
            enqueueJob(r.job);
          } catch (e) {
            hidePops();
            showError(e.message || "Couldn't redo that scene.");
          }
        });
        li.append(ta, b);
      }
      ol.append(li);
    });
    showPop("redo-pop", anchor);
  };
  $("redo-close").addEventListener("click", () => hidePops());
  if (window.__swipeClose) window.__swipeClose($("redo-pop"), () => hidePops(), isPhoneUi);

  /* ---------- about how long ---------- */
  const words = (s) => {
    if (s < 50) return "under a minute";
    const m = Math.round(s / 60);
    if (m < 90) return "about " + Math.max(1, m) + " min";
    const t = Math.round(m / 10) * 10, h = Math.floor(t / 60), r = t % 60;
    return "about " + h + " h" + (r ? " " + r + " min" : "");
  };
  window.__etaLeft = function (job) {
    if (!job.estimate || !job.t_run) return "";
    const left = job.estimate - (Date.now() / 1000 - job.t_run);
    return left > 20 ? words(left) + " left" : "";          // running over: say nothing rather than something wrong
  };
  let last = "";
  async function eta() {
    const box = $("eta");
    if (!box || document.hidden || !state.engine) return;
    const a = window.__wfActive && window.__wfActive(), video = state.media === "video", c = a && a.card;
    const size = video ? null : (window.__wfSize ? window.__wfSize() : null);
    const sc = window.__scenes;
    const ask = {
      workflow_id: c ? c.id : "builtin", mode: state.mode, steps: Number($("steps").value) || null,
      seconds: video ? state.video.len : null, res: video ? state.video.res : null,
      scenes: video && sc && sc.split ? sc.scenes.length : 0,
      clip_seconds: video && window.__userClip ? window.__userClip() || null : null,
      width: size && size.width, height: size && size.height,
      more_detail: !!(window.__moreDetail && window.__moreDetail()), tune_mode: tuneMode(),
    };
    const key = JSON.stringify(ask) + (state.activeJobs || []).length;
    if (key === last) return;
    last = key;
    let d = {};
    try { d = await post("/api/estimate", ask); } catch (e) { last = ""; }
    if (last && last !== key) return;                       // something changed while asking: the next answer counts
    box.textContent = d.seconds ? words(d.seconds).replace(/^./, (ch) => ch.toUpperCase()) : "";
    box.title = d.seconds ? "From your last " + (d.runs === 1 ? "run" : d.runs + " runs") + " of this workflow" : "";
    box.classList.toggle("hidden", !d.seconds);
  }
  setInterval(() => { eta().catch(() => {}); }, 1500);
})();
