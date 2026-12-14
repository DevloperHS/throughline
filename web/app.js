"use strict";
/* Throughline web UI. Vanilla JS, no build step, no network dependencies beyond /api. */
(function () {
  const MAX_Q = 500;
  const $ = (id) => document.getElementById(id);

  const state = {
    workspaces: [],
    ws: null,
    health: null,
    asking: false,
    watchesOk: null, // null unknown, true available, false (404) not available yet
    briefOk: true,
    cardSeq: 0,
    timer: null,
    pollTimer: null,
    lastQuestion: "",
  };

  /* ---------- helpers ---------- */
  function h(tag, attrs, ...kids) {
    const el = document.createElement(tag);
    if (attrs) {
      for (const [k, v] of Object.entries(attrs)) {
        if (v === null || v === undefined || v === false) continue;
        if (k === "class") el.className = v;
        else if (k === "text") el.textContent = v;
        else if (k.startsWith("on") && typeof v === "function") el.addEventListener(k.slice(2), v);
        else if (v === true) el.setAttribute(k, "");
        else el.setAttribute(k, String(v));
      }
    }
    for (const kid of kids.flat()) {
      if (kid === null || kid === undefined || kid === false) continue;
      el.append(kid.nodeType ? kid : document.createTextNode(String(kid)));
    }
    return el;
  }
  function safeUrl(u) {
    try {
      const p = new URL(u);
      return p.protocol === "http:" || p.protocol === "https:" ? p.href : null;
    } catch (e) {
      return null;
    }
  }
  function ext(url, label) {
    const href = safeUrl(url);
    if (!href) return h("span", { text: label || url || "" });
    return h("a", { href, target: "_blank", rel: "noopener noreferrer", text: label || url });
  }
  const day = (iso) => (iso ? String(iso).slice(0, 10) : "");
  const usd = (n) => "$" + (Number(n) || 0).toFixed(2);
  const num = (n) => Number(n || 0).toLocaleString("en-US");
  const secs = (n) => (Number(n) || 0).toFixed(1);

  async function api(path, opts) {
    try {
      const r = await fetch(path, opts);
      let data = null;
      const ct = r.headers.get("content-type") || "";
      if (ct.includes("json")) {
        try {
          data = await r.json();
        } catch (e) {
          data = null;
        }
      }
      return { ok: r.ok, status: r.status, data, res: r };
    } catch (e) {
      return { ok: false, status: 0, data: null, error: e };
    }
  }
  const post = (path, body) =>
    api(path, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body || {}),
    });
  const errMsg = (r, fallback) =>
    (r.data && r.data.error && r.data.error.message) || fallback || "Something failed, try again.";

  function banner(text, kind) {
    $("banner").hidden = !text;
    $("banner").className = "banner" + (kind === "err" ? " err" : "");
    $("banner-text").textContent = text || "";
  }
  function setStatus(text, busy) {
    const el = $("ask-status");
    el.textContent = text || "";
    el.classList.toggle("busy", !!busy);
  }

  /* ---------- health, workspaces ---------- */
  async function loadHealth() {
    const r = await api("/api/health");
    if (!r.ok || !r.data) {
      banner("Cannot reach the Throughline server. Check that it is running, then retry.", "err");
      return false;
    }
    state.health = r.data;
    $("version").textContent = r.data.version ? "v" + r.data.version : "";
    if (r.data.degraded) {
      banner("The knowledge graph is not available right now, so answers may fail. Retry in a moment.");
    } else if (navigator.onLine !== false) {
      banner("");
    }
    renderQuota();
    return true;
  }

  async function loadWorkspaces() {
    const r = await api("/api/workspaces");
    const sel = $("workspace");
    sel.textContent = "";
    if (!r.ok || !Array.isArray(r.data) || !r.data.length) {
      state.workspaces = [];
      state.ws = null;
      if (r.ok) {
        sel.append(h("option", { text: "No workspaces" }));
        $("sources-summary").textContent = "No workspaces found. Create one on the server to begin.";
      } else {
        banner("Cannot load workspaces. Check that the server is running, then retry.", "err");
      }
      $("ask-btn").disabled = true;
      return;
    }
    state.workspaces = r.data;
    for (const w of r.data) sel.append(h("option", { value: w.id, text: w.name }));
    const saved = sessionStorage.getItem("tl_ws");
    selectWorkspace(r.data.some((w) => w.id === saved) ? saved : r.data[0].id);
  }

  function selectWorkspace(id) {
    state.ws = state.workspaces.find((w) => w.id === id) || null;
    if (!state.ws) return;
    sessionStorage.setItem("tl_ws", id);
    $("workspace").value = id;
    $("card-area").textContent = "";
    $("ask-btn").disabled = state.asking;
    state.watchesOk = null;
    syncAsOf();
    renderRail();
    renderExamples();
    loadSources();
    loadHistory();
    probeWatches();
    if ($("tab-watch").getAttribute("aria-selected") === "true") loadWatches();
  }

  function renderRail() {
    const w = state.ws;
    const sum = $("sources-summary");
    if (w.read_only) {
      const range = w.min_published && w.max_published ? `, ${fmtRange(w.min_published, w.max_published)}` : "";
      sum.textContent = `${num(w.article_count)} articles, read-only${range}`;
    } else {
      sum.textContent = `${num(w.article_count)} ${w.article_count === 1 ? "article" : "articles"} ready`;
    }
    $("add-form").hidden = !!w.read_only;
    $("paste-form").hidden = true;
    $("source-list").textContent = "";
    const q = $("question");
    q.placeholder = w.kind === "user" && !w.article_count ? "Add sources first, then ask here" : "For example: Who is the CEO of Synapse?";
  }
  function fmtRange(a, b) {
    const f = (s) => {
      const d = new Date(s + "T00:00:00Z");
      return d.toLocaleDateString("en-US", { month: "short", day: "numeric", timeZone: "UTC" });
    };
    return `${f(a)} to ${f(b)} ${b.slice(0, 4)}`;
  }

  /* ---------- as-of slider (issue #24) ---------- */
  const DAY_MS = 86400000;
  const toDay = (iso) => Math.round(Date.parse(iso.slice(0, 10) + "T00:00:00Z") / DAY_MS);
  const fromDay = (n) => new Date(n * DAY_MS).toISOString().slice(0, 10);
  function syncAsOf() {
    const w = state.ws;
    const range = $("as-of-range");
    const input = $("as-of");
    const ok = !!(w && w.min_published && w.max_published);
    if (ok) {
      range.min = String(toDay(w.min_published));
      range.max = String(toDay(w.max_published));
      input.min = w.min_published;
      input.max = w.max_published;
    } else {
      input.removeAttribute("min");
      input.removeAttribute("max");
    }
    range.disabled = !ok;
    if (input.value && ok && (input.value < w.min_published || input.value > w.max_published)) input.value = "";
    asOfChanged("input");
  }
  function asOfChanged(from) {
    const range = $("as-of-range");
    const input = $("as-of");
    if (from === "range") input.value = fromDay(Number(range.value));
    else if (input.value && !range.disabled) range.value = String(Math.min(Number(range.max), Math.max(Number(range.min), toDay(input.value))));
    else if (!input.value) range.value = range.max;
    $("as-of-clear").hidden = !input.value;
    $("as-of-note").textContent = input.value
      ? `Using only articles published on or before ${input.value}.`
      : "Using every article.";
  }

  function renderExamples() {
    const w = state.ws;
    const box = $("examples");
    const list = $("example-list");
    list.textContent = "";
    const ex = (w.examples || []).slice(0, 3);
    if (!ex.length) {
      box.hidden = !(w.kind === "user" && !w.article_count);
      if (!box.hidden) list.append(h("p", { class: "muted small", text: "Add sources to start." }));
      return;
    }
    box.hidden = false;
    for (const e of ex) {
      list.append(
        h("button", {
          type: "button",
          class: "example",
          text: e.question,
          onclick: () => {
            $("question").value = e.question;
            updateCount();
            submitAsk();
          },
        }),
      );
    }
  }

  /* ---------- quota ---------- */
  async function renderQuota() {
    let q = null;
    const r = await api("/api/quota");
    if (r.ok && r.data && r.data.cap) q = r.data;
    else {
      const arr = state.health && state.health.provider && state.health.provider.quota;
      if (arr && arr.length) q = { calls_used: arr[0].used_today, cap: arr[0].cap, model: arr[0].model };
    }
    $("quota").hidden = !q;
    if (!q) return;
    const pct = Math.min(100, Math.round((q.calls_used / q.cap) * 100));
    $("quota-text").textContent = `${num(q.calls_used)} of ${num(q.cap)}`;
    $("quota-fill").style.width = pct + "%";
    $("quota-meter").setAttribute("aria-valuenow", String(pct));
  }

  /* ---------- sources panel ---------- */
  async function loadSources() {
    clearTimeout(state.pollTimer);
    const w = state.ws;
    if (!w || w.read_only) return;
    const r = await api(`/api/workspaces/${encodeURIComponent(w.id)}/sources`);
    const ul = $("source-list");
    ul.textContent = "";
    if (!r.ok || !r.data) return; // route not available yet: panel just stays minimal
    const items = r.data.items || [];
    const ready = items.filter((i) => i.status === "ready").length;
    $("sources-summary").textContent = `${items.length} ${items.length === 1 ? "source" : "sources"}, ${ready} ready`;
    for (const it of items) {
      const label = it.title || it.source_url || "Untitled";
      ul.append(
        h(
          "li",
          null,
          h("span", { class: "t", text: label }),
          h("span", { class: "chip " + it.status, text: statusLabel(it.status) }),
          it.fail_reason ? h("span", { class: "muted small", text: " " + it.fail_reason }) : null,
          it.status === "failed"
            ? h("button", {
                type: "button",
                class: "link small",
                text: " Retry",
                onclick: async () => {
                  await post(`/api/sources/${it.article_id}/retry`);
                  loadSources();
                },
              })
            : null,
        ),
      );
    }
    if (items.some((i) => ["queued", "fetching", "extracting", "quota_wait"].includes(i.status))) {
      state.pollTimer = setTimeout(loadSources, 3000);
    } else {
      const wr = await api("/api/workspaces");
      if (wr.ok && Array.isArray(wr.data)) {
        state.workspaces = wr.data;
        state.ws = wr.data.find((x) => x.id === w.id) || state.ws;
        syncAsOf();
        renderExamples();
      }
    }
    renderQuota();
  }
  const statusLabel = (s) =>
    ({
      queued: "Waiting",
      fetching: "Fetching",
      extracting: "Reading",
      ready: "Ready",
      failed: "Failed",
      quota_wait: "Waiting for free quota",
    })[s] || s;

  async function addSources(e) {
    e.preventDefault();
    const urls = $("add-urls").value.split(/\s+/).filter(Boolean);
    const msg = $("add-msg");
    if (!urls.length) {
      msg.textContent = "Paste at least one link.";
      return;
    }
    $("add-btn").disabled = true;
    const r = await post(`/api/workspaces/${encodeURIComponent(state.ws.id)}/sources`, { urls });
    $("add-btn").disabled = false;
    if (r.status === 404) msg.textContent = "Adding sources is not available yet.";
    else if (!r.ok) msg.textContent = errMsg(r);
    else {
      msg.textContent = `Added ${urls.length} ${urls.length === 1 ? "link" : "links"}. They are being read now.`;
      $("add-urls").value = "";
      loadSources();
    }
  }
  async function addPasted(e) {
    e.preventDefault();
    const title = $("paste-title").value.trim();
    const text = $("paste-text").value.trim();
    const date = $("paste-date").value;
    const msg = $("paste-msg");
    if (!text) {
      msg.textContent = "Paste the article text first.";
      return;
    }
    const body = { title: title || "Pasted text", text };
    if (date) body.date = date;
    $("paste-btn").disabled = true;
    const r = await post(`/api/workspaces/${encodeURIComponent(state.ws.id)}/sources`, body);
    $("paste-btn").disabled = false;
    if (r.status === 404) msg.textContent = "Adding sources is not available yet.";
    else if (!r.ok) msg.textContent = errMsg(r);
    else {
      msg.textContent = "Added. It is being read now.";
      $("paste-text").value = "";
      loadSources();
    }
  }

  /* ---------- ask ---------- */
  function updateCount() {
    const n = $("question").value.length;
    $("q-count").textContent = `${n} / ${MAX_Q}`;
  }

  async function submitAsk() {
    if (state.asking || !state.ws) return;
    const q = $("question").value.trim();
    if (!q) {
      setStatus("Type a question first.");
      $("question").focus();
      return;
    }
    if (q.length > MAX_Q) {
      setStatus(`Questions can be up to ${MAX_Q} characters.`);
      return;
    }
    await runAsk(q, $("as-of").value || null);
  }

  async function runAsk(q, asOf) {
    state.asking = true;
    state.lastQuestion = q;
    $("ask-btn").disabled = true;
    const started = Date.now();
    const tick = () =>
      setStatus(`Working on it, ${Math.floor((Date.now() - started) / 1000)} s. This takes about 15 to 40 seconds on the free tier.`, true);
    tick();
    state.timer = setInterval(tick, 1000);
    const body = { question: q };
    if (asOf) {
      body.as_of = asOf;
      body.compare_now = true; // one extra retrieval, no model call: is there something newer?
    }
    const r = await post(`/api/workspaces/${encodeURIComponent(state.ws.id)}/ask`, body);
    clearInterval(state.timer);
    state.asking = false;
    $("ask-btn").disabled = false;
    $("question").value = q; // the question is always kept
    updateCount();
    if (r.ok && r.data) {
      setStatus(`Done in ${secs((Date.now() - started) / 1000)} s.`);
      showCard(r.data);
      loadHistory();
      renderQuota();
      return;
    }
    setStatus("");
    const msg =
      r.status === 0
        ? "Cannot reach the server. Check your connection."
        : errMsg(r);
    showCard(null, { error: msg, question: (r.data && r.data.error && r.data.error.question) || q, asOf });
  }

  /* ---------- cards ---------- */
  function showCard(a, errInfo) {
    const area = $("card-area");
    area.textContent = "";
    const card = errInfo ? errorCard(errInfo) : buildCard(a);
    area.append(card);
    card.scrollIntoView({ block: "nearest", behavior: "smooth" });
    const head = card.querySelector("[data-focus]");
    if (head) head.focus({ preventScroll: true });
  }

  function errorCard(info) {
    return h(
      "article",
      { class: "card card--error", "aria-label": "Error" },
      h("p", { class: "card-q" }, "Question: ", h("strong", { text: info.question })),
      h("h2", { tabindex: "-1", "data-focus": "1", text: "That did not work" }),
      h("p", { text: info.error }),
      h("p", { class: "muted", text: "Your question was kept in the box above." }),
      h(
        "div",
        { class: "actions" },
        h("button", { type: "button", class: "btn btn-primary", text: "Retry", onclick: () => runAsk(info.question, info.asOf) }),
      ),
    );
  }

  function buildCard(a) {
    const id = ++state.cardSeq;
    const abstain = a.state === "abstain";
    const unverified = !abstain && a.citation_check && a.citation_check.passed === false;
    const card = h("article", { class: "card" + (abstain ? " card--abstain" : "") + (unverified ? " card--unverified" : ""), "aria-label": abstain ? "No answer" : "Answer" });
    card.append(h("p", { class: "card-q" }, "Question: ", h("strong", { text: a.question }), a.as_of ? ` (as of ${a.as_of})` : ""));
    if (abstain) card.append(...abstainBody(a));
    else card.append(...answeredBody(a, id, unverified));
    card.append(costFooter(a));
    return card;
  }

  function abstainBody(a) {
    const ab = a.abstain || {};
    const terms = ab.missing_terms || ab.missing || [];
    const rel = (ab.related || []).slice(0, 5);
    const out = [
      h("h2", { tabindex: "-1", "data-focus": "1", text: "The sources don't say" }),
      h("p", { text: ab.message || "Insufficient information in these sources." }),
    ];
    if (ab.note) out.push(h("p", { class: "muted", text: ab.note }));
    if (terms.length) {
      out.push(
        h("h3", { text: "Words from your question the articles never mention" }),
        h("div", { class: "terms" }, terms.map((t) => h("span", { text: t }))),
      );
    }
    if (rel.length) {
      out.push(
        h("h3", { text: "Related articles (related, not answering)" }),
        h(
          "ul",
          { class: "related" },
          rel.map((r) =>
            h(
              "li",
              null,
              ext(r.url, r.title || r.url),
              h("div", { class: "src-meta", text: [r.outlet, day(r.published_at)].filter(Boolean).join(", ") }),
            ),
          ),
        ),
      );
    }
    return out;
  }

  function verdictPill(v) {
    if (!v || v.kind === "abstain" || v.kind === "text") return null;
    let t = String(v.value || "");
    if (v.kind === "yes_no") t = /^(yes|true)/i.test(t) ? "Yes" : "No";
    else if (v.kind === "before_after") t = /^(before|earlier)/i.test(t) ? "Before" : "After";
    else t = t.replace(/\b\w/g, (c) => c.toUpperCase());
    return h("span", { class: "pill verdict", title: "The short answer", text: t });
  }

  function sinceNote(a) {
    if (!a.as_of || a.changed_since_as_of === null || a.changed_since_as_of === undefined) return null;
    if (!a.changed_since_as_of) return h("p", { class: "muted small", text: `No newer article changes the sources for this question after ${a.as_of}.` });
    const newer = a.newer_sources || [];
    return h(
      "div",
      { class: "since", role: "note" },
      h("strong", { text: `Newer articles exist. Asking today could give a different answer than on ${a.as_of}.` }),
      newer.length ? h("ul", null, newer.map((s) => h("li", null, ext(s.url, s.title || s.url), ` (${[s.outlet, day(s.published_at)].filter(Boolean).join(", ")})`))) : null,
    );
  }

  function answeredBody(a, id, unverified) {
    const out = [];
    const cc = a.citation_check || {};
    const top = h("div", { class: "card-top" });
    top.append(verdictPill(a.verdict));
    top.append(h("span", { class: "pill", text: a.as_of ? "As of " + a.as_of : "Using all articles" }));
    if (unverified) top.append(h("span", { class: "pill warn", text: "Citations could not be verified" }));
    else if (cc.checked === false) top.append(h("span", { class: "pill", text: "Citations not checked" }));
    else top.append(h("span", { class: "pill ok", title: "Every claim was matched to its cited source", text: "Citations checked: passed" }));
    out.push(top);
    const since = sinceNote(a);
    if (since) out.push(since);
    out.push(h("h2", { class: "sr-only", tabindex: "-1", "data-focus": "1", style: "position:absolute;left:-9999px", text: "Answer" }));
    out.push(h("p", { class: "answer" }, renderMarked(a.answer || "", id)));
    if (unverified) out.push(problemsBox(cc.problems || []));

    out.push(h("h3", { text: "How the answer connects" }), pathView(a, id));
    out.push(h("h3", { text: "Sources" }), sourceList(a, id));
    out.push(actions(a));
    return out;
  }

  function renderMarked(text, id) {
    const frag = document.createDocumentFragment();
    const re = /\[(\d+(?:\s*,\s*\d+)*)\]/g;
    let last = 0;
    let m;
    while ((m = re.exec(text))) {
      frag.append(document.createTextNode(text.slice(last, m.index)));
      for (const n of m[1].split(",").map((s) => s.trim())) frag.append(citeChip(n, id));
      last = re.lastIndex;
    }
    frag.append(document.createTextNode(text.slice(last)));
    return frag;
  }
  function citeChip(n, id) {
    return h("button", { type: "button", class: "cite", "aria-label": `Show source ${n}`, title: `Go to source ${n}`, text: n, onclick: () => focusSource(id, n) });
  }
  function focusSource(id, n) {
    const el = document.getElementById(`src-${id}-${n}`);
    if (!el) return;
    document.querySelectorAll(".sources li.hl").forEach((x) => x.classList.remove("hl"));
    el.classList.add("hl");
    el.scrollIntoView({ block: "center", behavior: "smooth" });
    el.setAttribute("tabindex", "-1");
    el.focus({ preventScroll: true });
  }

  function problemsBox(problems) {
    const box = h("div", { class: "notice", role: "note" }, h("strong", { text: "Citations could not be verified. Treat this answer with care." }));
    if (problems.length) {
      box.append(
        h(
          "ul",
          null,
          problems.map((p) => h("li", { text: problemText(p) })),
        ),
      );
    }
    return box;
  }
  function problemText(p) {
    if (p.kind === "uncited") return `No source given for: "${p.sentence}"`;
    if (p.kind === "unknown") return `Cites a source that does not exist: ${(p.numbers || []).join(", ")}`;
    if (p.kind === "unsupported") {
      const w = (p.missing || []).join(", ");
      return `"${p.sentence}" is not fully backed by source ${(p.cited || []).join(", ")}${w ? ` (not found there: ${w})` : ""}`;
    }
    return p.sentence || p.kind || "Unknown problem";
  }

  function pathView(a, id) {
    const wrap = h("div", { class: "path-wrap" });
    const hops = a.path || [];
    if (!hops.length) {
      wrap.append(h("p", { class: "muted", text: "No path available" + (a.path_reason ? ": " + a.path_reason : "") }));
      return wrap;
    }
    const render = (list) => {
      const ol = h("ol", { class: "path", "aria-label": "Chain of facts" });
      list.forEach((hop, i) => {
        if (i === 0) ol.append(h("li", null, h("strong", { text: hop.from })));
        ol.append(
          h(
            "li",
            null,
            h("span", { class: "rel", text: `${prettyRel(hop.relation)}${hop.reversed ? " (read backwards)" : ""}${hop.date ? ", " + day(hop.date) : ""}` }),
            h("strong", { text: hop.to }),
            (hop.sources || []).length ? h("span", { class: "src-meta" }, " source ", (hop.sources || []).map((n) => citeChip(String(n), id))) : null,
          ),
        );
      });
      return ol;
    };
    let showing = hops;
    let list = render(showing);
    wrap.append(list);
    const all = a.path_all || [];
    if (a.path_truncated && all.length) {
      const btn = h("button", { type: "button", class: "link", text: `Show all ${all.length + 1} steps`, "aria-expanded": "false" });
      let open = false;
      btn.addEventListener("click", () => {
        open = !open;
        showing = open ? all : hops;
        const next = render(showing);
        list.replaceWith(next);
        list = next;
        btn.textContent = open ? "Show fewer" : `Show all ${all.length + 1} steps`;
        btn.setAttribute("aria-expanded", String(open));
      });
      wrap.append(btn);
    }
    return wrap;
  }
  const prettyRel = (r) => String(r || "").toLowerCase().replace(/_/g, " ");

  function sourceList(a, id) {
    const srcs = a.sources || [];
    if (!srcs.length) return h("p", { class: "muted", text: "No sources." });
    return h(
      "ol",
      { class: "sources", style: "list-style:none;padding:0" },
      srcs.map((s) =>
        h(
          "li",
          { id: `src-${id}-${s.n}` },
          h("span", { class: "src-n", text: `[${s.n}]` }),
          " ",
          s.url ? ext(s.url, s.title || s.url) : h("span", { text: s.title || "Untitled" }),
          h("div", { class: "src-meta", text: [s.outlet, day(s.published_at)].filter(Boolean).join(", ") }),
          s.passage ? h("details", null, h("summary", { text: "Show the passage" }), h("blockquote", { text: s.passage })) : null,
        ),
      ),
    );
  }

  function actions(a) {
    const row = h("div", { class: "actions" });
    const watch = h("button", { type: "button", class: "btn", text: "Watch this question" });
    const brief = h("button", { type: "button", class: "btn", text: "Export brief" });
    if (state.watchesOk === false) disable(watch, "Coming soon");
    else
      watch.addEventListener("click", async () => {
        watch.disabled = true;
        const body = { question: a.question };
        if (a.as_of) body.as_of = a.as_of;
        const r = await post(`/api/workspaces/${encodeURIComponent(a.workspace_id || state.ws.id)}/watches`, body);
        if (r.status === 404 || r.status === 405) {
          state.watchesOk = false;
          disable(watch, "Coming soon");
        } else if (!r.ok) {
          watch.disabled = false;
          watch.textContent = "Could not watch, try again";
        } else {
          watch.textContent = "Watching";
          state.watchesOk = true;
        }
      });
    if (!state.briefOk || !a.ask_id) disable(brief, "Coming soon");
    else
      brief.addEventListener("click", async () => {
        const r = await post("/api/brief", { ask_id: a.ask_id });
        if (r.status === 404 || r.status === 405) {
          state.briefOk = false;
          disable(brief, "Coming soon");
        } else if (!r.ok) brief.textContent = "Export failed, try again";
        else {
          const blob = await r.res.blob();
          const url = URL.createObjectURL(blob);
          const link = h("a", { href: url, download: `throughline-brief-${a.ask_id}.md` });
          document.body.append(link);
          link.click();
          link.remove();
          setTimeout(() => URL.revokeObjectURL(url), 2000);
        }
      });
    row.append(watch, brief);
    return row;
  }
  function disable(btn, why) {
    btn.disabled = true;
    btn.title = why;
    btn.setAttribute("aria-label", `${btn.textContent} (${why.toLowerCase()})`);
  }

  function costFooter(a) {
    const c = a.cost || {};
    const sep = () => h("span", { class: "sep", "aria-hidden": "true", text: "|" });
    const list = c.list_price_usd === null || c.list_price_usd === undefined ? "list price n/a" : `list price ${usd(c.list_price_usd)}`;
    const tip = (t, tipText) => h("span", { title: tipText, tabindex: "0", text: t });
    const bits = [
      tip(`Cost ${usd(c.spent_usd)}`, `Money spent on this answer. The free tier is used, so this is $0.00; ${list}.`),
      sep(),
      tip(`${num(c.calls)} model ${c.calls === 1 ? "call" : "calls"}`, "How many times the language model was asked to read text for this answer."),
      sep(),
      tip(`${num(c.tokens_in)} in / ${num(c.tokens_out)} out tokens`, "Tokens are small pieces of text, about three quarters of a word. In is what the model read, out is what it wrote."),
      sep(),
      tip(`${secs(c.seconds)} s`, "Total time from asking to answer."),
    ];
    if (c.model) bits.push(sep(), h("span", { text: c.model }));
    if (c.cache_hit) bits.push(sep(), tip("cached", "This exact request was answered before, so the model was not called again."));
    bits.push(sep(), h("span", { text: list }));
    const foot = h("div", { class: "cost" }, h("div", null, bits), howDetails(a));
    return foot;
  }

  function howDetails(a) {
    const c = a.cost || {};
    const ctx = a.context || {};
    const steps = [];
    if (ctx.retrieved !== undefined) {
      steps.push(`Searched the knowledge graph and found ${ctx.retrieved} items; ${ctx.usable} were usable${a.as_of ? " before the as-of date" : ""}, ${ctx.shown} went to the model (about ${num(ctx.est_tokens)} tokens).`);
    }
    if (a.answerable_verdict) steps.push(`Checked whether the question can be answered at all: ${a.answerable_verdict}.`);
    if (a.state === "abstain") steps.push(`Stopped without an answer: ${(a.abstain && a.abstain.reason || "not enough information").replace(/_/g, " ")}.`);
    else {
      steps.push(`Asked the model once to answer using only those items${c.model ? " (" + c.model + ")" : ""}.`);
      const cc = a.citation_check || {};
      steps.push(cc.checked === false ? "Citation check did not run." : `Checked every sentence against its cited source: ${cc.passed ? "passed" : "problems found"}${cc.retried ? " (the model was asked a second time to fix it)" : ""}.`);
      steps.push(`Built the chain of facts that links the question to the answer${(a.path || []).length ? "" : " (none found)"}.`);
    }
    steps.push(`Total ${num(c.calls)} model ${c.calls === 1 ? "call" : "calls"}${c.cache_hit ? ", served from the saved copy" : ""}.`);
    return h("details", { class: "how" }, h("summary", { text: "How this was answered" }), h("ol", null, steps.map((s) => h("li", { text: s }))));
  }

  /* ---------- history ---------- */
  async function loadHistory() {
    if (!state.ws) return;
    const r = await api(`/api/workspaces/${encodeURIComponent(state.ws.id)}/history?session=true&limit=50`);
    const ul = $("history-list");
    ul.textContent = "";
    const items = (r.ok && r.data && r.data.items) || [];
    $("history-empty").hidden = items.length > 0;
    let spent = 0;
    for (const it of items) {
      spent += (it.answer && it.answer.cost && it.answer.cost.spent_usd) || 0;
      const a = it.answer || {};
      ul.append(
        h(
          "li",
          null,
          h(
            "button",
            {
              type: "button",
              onclick: () => {
                $("question").value = it.question;
                updateCount();
                if (it.as_of) {
                  $("as-of").value = it.as_of;
                  asOfChanged("input");
                }
                showCard(a);
              },
            },
            h("span", { class: "q", text: it.question }),
            h("span", { class: "muted small", text: a.state === "abstain" ? "no answer" : day(it.created_at) }),
          ),
        ),
      );
    }
    $("spent-badge").textContent = `Spent ${usd(spent)}`;
  }

  /* ---------- watchlist ---------- */
  async function probeWatches() {
    const r = await api(`/api/workspaces/${encodeURIComponent(state.ws.id)}/watches`);
    state.watchesOk = r.status !== 404 && r.status !== 405 && r.status !== 0 ? true : r.status === 0 ? null : false;
  }
  async function loadWatches() {
    const ul = $("watch-list");
    ul.textContent = "";
    $("refresh-result").textContent = "";
    $("refresh-confirm").hidden = true;
    const r = await api(`/api/workspaces/${encodeURIComponent(state.ws.id)}/watches`);
    const msg = $("watch-msg");
    if (r.status === 404 || r.status === 405) {
      state.watchesOk = false;
      msg.textContent = "Watching questions is coming soon.";
      $("refresh-btn").disabled = true;
      $("refresh-btn").title = "Coming soon";
      return;
    }
    if (!r.ok) {
      msg.textContent = errMsg(r, "Could not load the watchlist.");
      return;
    }
    state.watchesOk = true;
    const items = (r.data && r.data.items) || [];
    $("refresh-btn").disabled = !items.length;
    $("refresh-btn").title = items.length ? "" : "Watch a question first";
    msg.textContent = items.length ? "" : "No watched questions yet. Use Watch this question on an answer.";
    for (const w of items) {
      const lat = w.latest;
      ul.append(
        h(
          "li",
          { class: "watch-item" },
          h("strong", { text: w.question }),
          h(
            "div",
            { class: "src-meta" },
            lat ? `Last verdict: ${lat.verdict || "none"}. Checked ${day(lat.checked_at)}. ${(lat.evidence_ids || []).length} sources.` : "Not checked yet.",
            " ",
            h("span", { class: "chip" + (w.state === "changed" ? " quota_wait" : ""), text: ({ changed: "Changed", no_change: "No change", not_checked_yet: "Not checked yet" })[w.state] || w.state }),
          ),
          w.active === false ? h("span", { class: "muted small", text: "Stopped watching" }) : null,
          w.state === "changed" && lat && lat.diff ? diffView(lat.diff) : null,
        ),
      );
    }
  }

  async function refreshWatches() {
    const ws = encodeURIComponent(state.ws.id);
    const conf = $("refresh-confirm");
    $("refresh-btn").disabled = true;
    const est = await api(`/api/workspaces/${ws}/refresh?dry_run=true`, { method: "POST" });
    $("refresh-btn").disabled = false;
    if (est.status === 404 || est.status === 405) {
      $("watch-msg").textContent = "Refresh is coming soon.";
      return;
    }
    if (!est.ok) {
      $("watch-msg").textContent = errMsg(est);
      return;
    }
    const d = est.data || {};
    if (d.nothing_new_since) {
      $("watch-msg").textContent = `Nothing new since ${day(d.nothing_new_since)}. No model calls needed.`;
      return;
    }
    conf.hidden = false;
    conf.textContent = "";
    conf.append(
      h(
        "div",
        { class: "panel" },
        h("p", { text: `Refreshing re-asks ${d.watches || 0} watched ${d.watches === 1 ? "question" : "questions"} and uses about ${d.estimated_calls || 0} model calls.` }),
        h("div", { class: "row" },
          h("button", { type: "button", class: "btn btn-primary", text: "Refresh now", onclick: doRefresh }),
          h("button", { type: "button", class: "btn", text: "Cancel", onclick: () => (conf.hidden = true) }),
        ),
      ),
    );
  }

  async function doRefresh() {
    $("refresh-confirm").hidden = true;
    $("watch-msg").textContent = "Refreshing. This can take a minute.";
    const r = await post(`/api/workspaces/${encodeURIComponent(state.ws.id)}/refresh`);
    if (!r.ok) {
      $("watch-msg").textContent = errMsg(r);
      return;
    }
    const d = r.data || {};
    $("watch-msg").textContent = `Checked ${d.checked || 0}, changed ${d.changed || 0}${d.not_checked_quota ? `, not checked yet (quota) ${d.not_checked_quota}` : ""}.`;
    const out = $("refresh-result");
    out.textContent = "";
    for (const c of d.checks || []) out.append(await checkView(c));
  }

  const plain = (t) => String(t || "").replace(/\s*\[\d+(?:\s*[,;-]\s*\d+)*\]/g, "").trim();
  function sideView(title, side) {
    const srcs = (side.sources || []).filter((s) => s.url);
    return h(
      "div",
      null,
      h("h4", { text: `${title} (${day(side.checked_at)})` }),
      side.verdict && side.verdict_kind !== "abstain" ? h("span", { class: "pill verdict", text: String(side.verdict) }) : h("span", { class: "pill", text: "No answer" }),
      h("p", { text: plain(side.answer) || (side.state === "abstain" ? "The sources did not say." : "No answer text.") }),
      srcs.length ? h("ul", { class: "diff-src" }, srcs.map((s) => h("li", null, ext(s.url, s.title || s.url), s.published_at ? ` (${day(s.published_at)})` : ""))) : null,
    );
  }
  function diffView(d) {
    const box = h("div", null);
    box.append(h("p", { class: "diff-why", text: d.explanation || "The answer changed." }));
    box.append(h("div", { class: "compare" }, sideView("Old answer", d.old), sideView("New answer", d.new)));
    const causes = d.caused_by || [];
    if (causes.length) {
      box.append(
        h("h3", { text: "Caused by" }),
        h("ul", { class: "related" }, causes.map((s) => h("li", null, ext(s.url, s.title || s.url), ` (${[s.outlet, day(s.published_at)].filter(Boolean).join(", ")})`, s.n ? ` [source ${s.n}]` : ""))),
      );
    }
    return box;
  }

  async function checkView(c) {
    const box = h("div", { class: "watch-item", style: "margin-top:.6rem" });
    const q = c.question || (c.watch_id ? `Watch ${c.watch_id}` : "Watched question");
    box.append(h("strong", { text: q }), " ", h("span", { class: "chip" + (c.changed ? " quota_wait" : " ready"), text: c.status === "quota_wait" || c.status === "not_checked" || c.status === "not_checked_quota" ? "Not checked yet" : c.status === "error" ? "Check failed" : c.changed ? "Changed" : "Unchanged" }));
    if (c.changed && c.diff) {
      box.append(diffView(c.diff));
    } else if (c.changed) {
      let prev = c.previous || null;
      if (!prev && c.watch_id) {
        const hr = await api(`/api/watches/${c.watch_id}/history`);
        const checks = (hr.ok && hr.data && hr.data.checks) || [];
        if (checks.length > 1) prev = checks[checks.length - 2];
      }
      box.append(
        h(
          "div",
          { class: "compare" },
          cmp("Old answer", prev),
          cmp("New answer", c),
        ),
      );
      if (c.superseded_note) box.append(h("p", { class: "muted small", text: c.superseded_note }));
      const causes = c.new_source_ids || [];
      if (causes.length) {
        box.append(h("h3", { text: "New sources behind the change" }), h("ul", { class: "related" }, causes.map((u) => h("li", null, ext(u, u)))));
      }
    }
    return box;
  }
  function cmp(title, chk) {
    return h(
      "div",
      null,
      h("h4", { text: title + (chk && chk.checked_at ? ` (${day(chk.checked_at)})` : "") }),
      chk ? h("div", null, chk.verdict ? h("span", { class: "pill verdict", text: String(chk.verdict) }) : null, h("p", { text: chk.answer_text || "No answer text." })) : h("p", { class: "muted", text: "Not available." }),
    );
  }

  /* ---------- tabs ---------- */
  function selectTab(which) {
    const ask = which === "ask";
    $("tab-ask").setAttribute("aria-selected", String(ask));
    $("tab-watch").setAttribute("aria-selected", String(!ask));
    $("tab-ask").tabIndex = ask ? 0 : -1;
    $("tab-watch").tabIndex = ask ? -1 : 0;
    $("view-ask").hidden = !ask;
    $("view-watch").hidden = ask;
    if (!ask && state.ws) loadWatches();
  }

  /* ---------- init ---------- */
  function bind() {
    $("ask-form").addEventListener("submit", (e) => {
      e.preventDefault();
      submitAsk();
    });
    $("question").addEventListener("keydown", (e) => {
      if (e.key === "Enter" && !e.shiftKey && !e.isComposing) {
        e.preventDefault();
        submitAsk();
      }
    });
    $("question").addEventListener("input", updateCount);
    $("as-of").addEventListener("input", () => asOfChanged("input"));
    $("as-of-range").addEventListener("input", () => asOfChanged("range"));
    $("as-of-clear").addEventListener("click", () => {
      $("as-of").value = "";
      asOfChanged("input");
    });
    $("workspace").addEventListener("change", (e) => selectWorkspace(e.target.value));
    $("add-form").addEventListener("submit", addSources);
    $("paste-form").addEventListener("submit", addPasted);
    $("paste-toggle").addEventListener("click", () => {
      $("add-form").hidden = true;
      $("paste-form").hidden = false;
      $("paste-title").focus();
    });
    $("paste-cancel").addEventListener("click", () => {
      $("paste-form").hidden = true;
      $("add-form").hidden = false;
    });
    $("tab-ask").addEventListener("click", () => selectTab("ask"));
    $("tab-watch").addEventListener("click", () => selectTab("watch"));
    for (const t of [$("tab-ask"), $("tab-watch")]) {
      t.addEventListener("keydown", (e) => {
        if (e.key === "ArrowRight" || e.key === "ArrowLeft") {
          const to = t.id === "tab-ask" ? "watch" : "ask";
          selectTab(to);
          $("tab-" + to).focus();
        }
      });
    }
    $("refresh-btn").addEventListener("click", refreshWatches);
    $("banner-retry").addEventListener("click", init);
    window.addEventListener("offline", () => banner("You are offline. Answers need a connection to the server."));
    window.addEventListener("online", () => {
      banner("");
      loadHealth();
    });
  }

  async function init() {
    const ok = await loadHealth();
    if (ok || !state.workspaces.length) await loadWorkspaces();
    if (!navigator.onLine) banner("You are offline. Answers need a connection to the server.");
  }

  bind();
  updateCount();
  init();
})();
