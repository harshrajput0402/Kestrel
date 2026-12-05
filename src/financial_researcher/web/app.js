(() => {
  "use strict";
  const $ = (id) => document.getElementById(id);
  const el = {
    form: $("form"), company: $("company"), go: $("go"), banner: $("banner"),
    path: $("path"), work: $("work"), leg: $("leg"), clock: $("clock"),
    log: $("log"), report: $("report"), placeholder: $("placeholder"), error: $("error"),
    bar: $("report-bar"), meta: $("report-meta"), copy: $("btn-copy"), dl: $("btn-dl"), print: $("btn-print"),
    toc: $("toc"), tocList: $("toc-list"), history: $("history"), histEmpty: $("history-empty"),
    modelChip: $("model-chip"),
  };
  const AGENTS = {
    researcher: { st: $("st-researcher"), now: $("now-researcher"), label: "Researcher" },
    analyst: { st: $("st-analyst"), now: $("now-analyst"), label: "Analyst" },
  };

  let stream = null, tick = null, current = null, firstT = null, markdown = "";

  // Links in reports open in a new tab, safely.
  DOMPurify.addHook("afterSanitizeAttributes", (n) => {
    if (n.tagName === "A") { n.setAttribute("target", "_blank"); n.setAttribute("rel", "noopener noreferrer"); }
  });

  const api = async (url, opts) => {
    const r = await fetch(url, opts);
    if (r.status === 401 && !url.startsWith("/api/login")) { location.href = "/login.html"; throw new Error("Signed out."); }
    if (!r.ok) {
      let msg = `Request failed (${r.status})`;
      try { msg = (await r.json()).detail || msg; } catch (_) {}
      throw new Error(msg);
    }
    return r.status === 204 ? null : r.json();
  };

  const showBanner = (text, bad) => {
    el.banner.textContent = text; el.banner.className = "banner" + (bad ? " bad" : ""); el.banner.hidden = !text;
  };

  const fmtClock = (s) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`;
  const ago = (iso) => {
    const s = (Date.now() - new Date(iso)) / 1000;
    if (s < 90) return "just now";
    if (s < 3600) return `${Math.round(s / 60)} min ago`;
    if (s < 86400) return `${Math.round(s / 3600)} h ago`;
    return new Date(iso).toLocaleDateString(undefined, { month: "short", day: "numeric" });
  };

  /* ---------- History ---------- */
  async function loadHistory() {
    const runs = await api("/api/runs");
    el.history.replaceChildren();
    el.histEmpty.hidden = runs.length > 0;
    for (const r of runs) {
      const li = document.createElement("li");
      if (r.id === current) li.className = "current";
      const a = document.createElement("a");
      a.href = `#${r.id}`;
      const n = document.createElement("span"); n.className = "h-name"; n.textContent = r.company;
      const s = document.createElement("span");
      s.className = "h-sub" + (r.status === "failed" ? " failed" : "");
      s.textContent = r.status === "done" ? ago(r.created)
        : r.status === "failed" ? "Failed" : "Running now";
      a.append(n, s); li.append(a);
      if (r.status === "done" || r.status === "failed") {
        const d = document.createElement("button");
        d.className = "del"; d.type = "button"; d.title = "Delete this report";
        d.setAttribute("aria-label", `Delete report for ${r.company}`); d.textContent = "×";
        d.onclick = async () => {
          if (!confirm(`Delete the report for ${r.company}?`)) return;
          await api(`/api/runs/${r.id}`, { method: "DELETE" });
          if (current === r.id) { history.replaceState(null, "", location.pathname); reset(); }
          loadHistory();
        };
        li.append(d);
      }
      el.history.append(li);
    }
  }

  /* ---------- View state ---------- */
  function reset() {
    if (stream) { stream.close(); stream = null; }
    clearInterval(tick);
    current = null; firstT = null; markdown = "";
    el.path.hidden = true; el.work.hidden = true;
    el.log.replaceChildren(); el.report.replaceChildren();
    el.bar.hidden = true; el.toc.hidden = true; el.error.hidden = true; el.placeholder.hidden = false;
    el.leg.classList.remove("on"); el.clock.textContent = "0:00";
    for (const a of Object.values(AGENTS)) { a.st.dataset.state = "idle"; a.now.textContent = "Waiting"; }
  }

  function logLine(cls, who, text, italic) {
    const li = document.createElement("li");
    if (cls) li.className = cls;
    const w = document.createElement("span"); w.className = "who"; w.textContent = who;
    const t = document.createElement("span"); t.textContent = text; if (italic) t.className = "thought";
    li.append(w, t); el.log.append(li);
    li.scrollIntoView({ block: "nearest" });
  }

  function handle(e) {
    if (firstT === null) firstT = e.t;
    const a = AGENTS[e.agent];
    switch (e.type) {
      case "run_start":
        logLine("", "Kestrel", `Research started for ${e.company}.`); break;
      case "agent_start":
        a.st.dataset.state = "active"; a.now.textContent = e.agent === "researcher" ? "Planning searches…" : "Reading the research…";
        logLine("", a.label, "Started."); break;
      case "tool_call":
        a.now.textContent = `Searching: ${e.query}`;
        logLine("search", a.label, `Searched “${e.query}”`); break;
      case "thought":
        if (e.agent === "analyst") a.now.textContent = "Writing…";
        logLine("", a.label, e.text, true); break;
      case "agent_done":
        a.st.dataset.state = "done"; a.now.textContent = "Finished";
        if (e.agent === "researcher") el.leg.classList.add("on");
        logLine("ok", a.label, "Finished."); break;
      case "run_done":
        clearInterval(tick); break;
      case "run_failed":
        clearInterval(tick);
        for (const x of Object.values(AGENTS)) if (x.st.dataset.state === "active") { x.st.dataset.state = "failed"; x.now.textContent = "Stopped"; }
        logLine("bad", "Kestrel", e.message);
        showError(e.message); break;
    }
  }

  function showError(msg) {
    el.placeholder.hidden = true; el.error.hidden = false;
    el.error.textContent = `The run failed. ${msg}`;
  }

  function renderReport(md, run) {
    markdown = md;
    el.placeholder.hidden = true;
    el.report.innerHTML = DOMPurify.sanitize(marked.parse(md, { gfm: true }));
    el.bar.hidden = false;
    el.meta.textContent = `${run.company}, ${new Date(run.finished || run.created).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" })}`;
    el.dl.href = `/api/runs/${run.id}/report.md`;
    // Outline
    el.tocList.replaceChildren();
    el.report.querySelectorAll("h2, h3").forEach((h, i) => {
      h.id = `s${i}`;
      const li = document.createElement("li"); const a = document.createElement("a");
      a.href = `#s${i}`; a.textContent = h.textContent; if (h.tagName === "H3") a.className = "l3";
      a.onclick = (ev) => { ev.preventDefault(); h.scrollIntoView({ behavior: "smooth" }); };
      li.append(a); el.tocList.append(li);
    });
    el.toc.hidden = !el.tocList.children.length;
  }

  /* ---------- Opening a run ---------- */
  async function open(id) {
    reset();
    let run;
    try { run = await api(`/api/runs/${id}`); }
    catch (err) { showBanner(err.message, true); return; }
    showBanner("");
    current = id;
    el.path.hidden = false; el.work.hidden = false;
    run.events.forEach(handle);

    const live = run.status === "queued" || run.status === "running";
    if (run.status === "done") renderReport(run.report, run);
    if (run.status === "failed" && !run.events.some((e) => e.type === "run_failed")) showError(run.error || "Unknown error.");

    const t0 = run.events.length ? run.events[0].t : Date.parse(run.created) / 1000;
    const tEnd = run.events.length ? run.events[run.events.length - 1].t : t0;
    if (live) {
      const draw = () => (el.clock.textContent = fmtClock(Date.now() / 1000 - t0));
      draw(); tick = setInterval(draw, 1000);
      follow(id, run.events.length);
    } else {
      el.clock.textContent = fmtClock(tEnd - t0);
    }
    loadHistory();
  }

  function follow(id, from) {
    let seen = from;
    stream = new EventSource(`/api/runs/${id}/stream?after=${from}`);
    stream.onmessage = async (m) => {
      const e = JSON.parse(m.data); seen = e.i + 1; handle(e);
      if (e.type === "run_done" || e.type === "run_failed") {
        stream.close(); stream = null;
        if (e.type === "run_done" && current === id) {
          const run = await api(`/api/runs/${id}`); renderReport(run.report, run);
          el.report.scrollIntoView({ behavior: "smooth", block: "start" });
        }
        loadHistory();
      }
    };
    stream.onerror = () => {   // browser retries on its own; resume from the last event we saw
      if (!stream) return;
      stream.close();
      fetch("/api/health").then((r) => { if (r.status === 401) location.href = "/login.html"; }).catch(() => {});
      setTimeout(() => { if (current === id) follow(id, seen); }, 1500);
    };
  }

  /* ---------- Events ---------- */
  el.form.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const company = el.company.value.trim();
    if (!company) return;
    el.go.disabled = true; el.go.textContent = "Starting…";
    try {
      const { id } = await api("/api/runs", {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ company }),
      });
      location.hash = id;
      el.company.value = "";
    } catch (err) { showBanner(err.message, true); }
    finally { el.go.disabled = false; el.go.textContent = "Start research"; }
  });

  el.copy.onclick = async () => {
    try { await navigator.clipboard.writeText(markdown); el.copy.textContent = "Copied"; }
    catch (_) { el.copy.textContent = "Copy failed"; }
    setTimeout(() => (el.copy.textContent = "Copy markdown"), 1600);
  };
  el.print.onclick = () => window.print();

  window.addEventListener("hashchange", () => {
    const id = location.hash.slice(1);
    if (/^[a-f0-9]{10}$/.test(id)) open(id); else if (!id) reset();
  });

  /* ---------- Boot ---------- */
  (async () => {
    try {
      const h = await api("/api/health");
      el.modelChip.textContent = h.model.split("/")[1] || h.model;
      if (h.auth) {
        const b = $("logout"); b.hidden = false;
        b.onclick = async () => { await fetch("/api/logout", { method: "POST" }); location.href = "/login.html"; };
      }
      if (h.demo) showBanner("Demo mode: the agents are simulated, so no API keys are used and the report is placeholder content.");
      else {
        const miss = Object.entries(h.keys).filter(([, ok]) => !ok).map(([k]) => (k === "gemini" ? "GEMINI_API_KEY" : "SERPER_API_KEY"));
        if (miss.length) showBanner(`Missing ${miss.join(" and ")}. Add it to your .env file and restart the server.`, true);
      }
    } catch (_) { showBanner("Cannot reach the Kestrel server.", true); }
    await loadHistory().catch(() => {});
    const id = location.hash.slice(1);
    if (/^[a-f0-9]{10}$/.test(id)) open(id);
  })();
})();
