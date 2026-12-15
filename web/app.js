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
    picked: new Set(), // ask ids ticked in History for a brief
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

  /* The visitor's own Gemini key lives in this browser only (localStorage) and travels in the
     X-Gemini-Key header of requests that can need the model. The server never stores it. */
  const KEY_STORE = "tl_gemini_key";
  const KEY_RE = /^[A-Za-z0-9_.-]{20,128}$/;
  function getKey() {
    try {
      const k = localStorage.getItem(KEY_STORE);
      return k && KEY_RE.test(k) ? k : "";
    } catch (e) {
      return "";
    }
  }
  async function api(path, opts) {
    try {
      const o = Object.assign({}, opts || {});
      const k = getKey();
      if (k && o.method && o.method.toUpperCase() !== "GET" && !path.startsWith("/api/brief")) {
        o.headers = Object.assign({}, o.headers, { "X-Gemini-Key": k });
      }
      const r = await fetch(path, o);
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
    renderAccess();
    return true;
  }

  /* ---------- hosted copy: access notes and the visitor key panel ---------- */
  const HOSTED_NOTE =
    "This hosted copy uses SelfGraph's SQLite backend because free hosts cannot run the HydraDB container; the benchmark and demo ran on HydraDB 0.5.0. See README to run with HydraDB.";
  function renderAccess() {
    const hd = state.health || {};
    const note = $("hosted-note");
    note.hidden = !hd.hosted;
    note.textContent = hd.hosted ? HOSTED_NOTE : "";
    const mode = hd.access && hd.access.mode;
    const have = !!getKey();
    $("key-clear").hidden = !have;
    const st = $("key-state");
    if (have) st.textContent = "Your key is saved in this browser and will be used for your questions.";
    else if (mode === "replay") st.textContent = "No key is set. The example questions replay stored answers; asking your own questions or adding sources needs a key.";
    else if (mode === "demo_key") {
      const q = hd.access.demo_quota;
      st.textContent = `No key is set. A small shared demo quota is used${q ? ` (${num(q.used)} of ${num(q.cap)} calls today)` : ""}; paste your own key to avoid the limit.`;
    } else st.textContent = "";
  }
  function bindKeyPanel() {
    const help = $("key-help");
    help.textContent = "";
    help.append(
      "Asking your own questions and adding sources needs a language model. Google gives anyone a free key (a Google sign-in, no card): ",
      h("a", { href: "https://aistudio.google.com/apikey", target: "_blank", rel: "noopener noreferrer", text: "get one in Google AI Studio" }),
      ". Paste it here. It stays in this browser only, is sent with the requests that need the model, and the server never stores or logs it.",
    );
    $("key-form").addEventListener("submit", (e) => {
      e.preventDefault();
      const v = $("key-input").value.trim();
      const msg = $("key-msg");
      if (!KEY_RE.test(v)) {
        msg.textContent = "That does not look like a Gemini key. Keys use letters, digits, dashes, underscores and dots, and are 20 to 128 characters.";
        return;
      }
      try {
        localStorage.setItem(KEY_STORE, v);
        msg.textContent = "Saved in this browser.";
      } catch (err) {
        msg.textContent = "This browser would not save the key (private mode?). Reload and paste it again when needed.";
      }
      $("key-input").value = "";
      renderAccess();
    });
    $("key-clear").addEventListener("click", () => {
      try {
        localStorage.removeItem(KEY_STORE);
      } catch (err) {
        /* nothing stored */
      }
      $("key-msg").textContent = "Key removed from this browser.";
      renderAccess();
    });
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
    state.picked.clear();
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
    syncPlaceholder();
  }
  function syncPlaceholder() {
    const w = state.ws;
    const empty = w && w.kind === "user" && !w.article_count;
    document.body.classList.toggle("ws-empty", !!empty); // on a phone the add-sources box comes first
    $("question").placeholder = empty ? "Add sources first, then ask here" : w && w.kind === "user" ? "For example: Is the CEO of this company still the same person?" : "For example: Who is the CEO of Synapse?";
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
    for (const it of items) ul.append(sourceRow(it));
    if (items.some((i) => ["queued", "fetching", "extracting", "writing"].includes(i.status))) {
      state.pollTimer = setTimeout(loadSources, 3000);
    } else {
      const wr = await api("/api/workspaces");
      if (wr.ok && Array.isArray(wr.data)) {
        state.workspaces = wr.data;
        state.ws = wr.data.find((x) => x.id === w.id) || state.ws;
        syncAsOf();
        renderExamples();
        syncPlaceholder();
      }
    }
    renderQuota();
  }
  function shortUrl(u) {
    try {
      const p = new URL(u);
      const path = p.pathname.length > 1 ? p.pathname : "";
      const t = p.hostname.replace(/^www\./, "") + path;
      return t.length > 60 ? t.slice(0, 57) + "..." : t;
    } catch (e) {
      return String(u || "Untitled").slice(0, 60);
    }
  }
  function sourceRow(it) {
    const label = it.title || shortUrl(it.source_url) || "Untitled";
    const bits = [];
    if (it.status === "ready") {
      const calls = Number(it.calls || 0);
      const callText = calls === 0 ? "no new model call" : `${calls < 1 ? calls.toFixed(2) : calls.toFixed(1).replace(/\.0$/, "")} ${calls === 1 ? "call" : "calls"}`;
      bits.push(`${callText}, ${num(Number(it.tokens_in || 0) + Number(it.tokens_out || 0))} tokens, ${usd(it.cost_usd)}`);
      if (it.stock_calls_estimate) bits.push(`the stock pipeline would use about ${num(Math.round(it.stock_calls_estimate))} calls`);
    }
    const detail = [];
    if (it.outlet) detail.push(h("div", { class: "muted small", text: it.outlet }));
    if (bits.length) detail.push(h("div", { class: "muted small", text: bits.join("; ") }));
    if (it.date_warning) detail.push(h("div", { class: "muted small", text: it.date_warning }));
    if (it.status === "failed" || it.status === "quota_wait") {
      detail.push(h("div", { class: "small fail-msg", text: it.fail_message || (it.status === "quota_wait" ? "Waiting for free daily quota." : "This source could not be read.") }));
      if (it.retry_hint && !it.can_paste) detail.push(h("div", { class: "muted small", text: it.retry_hint }));
    }
    const acts = [];
    if (it.can_retry)
      acts.push(
        h("button", {
          type: "button",
          class: "link small",
          text: "Retry",
          "aria-label": `Retry ${label}`,
          onclick: async (e) => {
            e.target.disabled = true;
            await post(`/api/sources/${it.article_id}/retry`);
            loadSources();
          },
        }),
      );
    if (it.can_paste)
      acts.push(
        h("button", {
          type: "button",
          class: "link small",
          text: "Paste text instead",
          "aria-label": `Paste the text of ${label} instead`,
          onclick: () => openPaste(it),
        }),
      );
    return h(
      "li",
      null,
      h("span", { class: "t" }, safeUrl(it.source_url) ? ext(it.source_url, label) : label),
      h("span", { class: "chip " + it.status, text: statusLabel(it.status) }),
      ...detail,
      acts.length ? h("div", { class: "row-actions" }, acts) : null,
    );
  }
  function openPaste(it) {
    $("add-form").hidden = true;
    $("paste-form").hidden = false;
    $("paste-url").value = (it && it.source_url && safeUrl(it.source_url)) || "";
    $("paste-title").value = (it && it.title) || "";
    $("paste-msg").textContent = "";
    $("paste-text").focus();
  }
  const statusLabel = (s) =>
    ({
      queued: "Waiting",
      fetching: "Fetching",
      extracting: "Reading",
      writing: "Saving",
      duplicate: "Duplicate",
      ready: "Ready",
      failed: "Failed",
      quota_wait: "Waiting for free quota",
    })[s] || s;

  async function addSources(e) {
    e.preventDefault();
    const msg = $("add-msg");
    const tokens = $("add-urls").value.split(/[\s,]+/).filter(Boolean);
    const urls = [...new Set(tokens.filter((t) => safeUrl(t)))];
    const bad = tokens.filter((t) => !safeUrl(t));
    if (!urls.length) {
      msg.textContent = bad.length ? `"${bad[0].slice(0, 40)}" is not a web link. Links start with http:// or https://.` : "Paste at least one link.";
      return;
    }
    const maxUrls = (state.health && state.health.access && state.health.access.max_urls) || 25;
    if (urls.length > maxUrls) {
      msg.textContent = `You can add up to ${maxUrls} links at a time.`;
      return;
    }
    $("add-btn").disabled = true;
    msg.textContent = "Sending";
    const r = await post(`/api/workspaces/${encodeURIComponent(state.ws.id)}/sources`, { urls });
    $("add-btn").disabled = false;
    if (r.status === 404) msg.textContent = "Adding sources is not available yet.";
    else if (r.status === 0) msg.textContent = "Cannot reach the server. Your links are still in the box; try again.";
    else if (!r.ok) msg.textContent = errMsg(r);
    else {
      const rows = (r.data && r.data.articles) || [];
      const dup = rows.filter((x) => x.already_added).length;
      const fresh = urls.length - dup;
      let t = fresh
        ? `Added ${fresh} ${fresh === 1 ? "link" : "links"}. ${fresh === 1 ? "It is" : "They are"} being read now.`
        : "";
      if (dup) t += `${t ? " " : ""}${dup} ${dup === 1 ? "link was" : "links were"} already in this workspace, so ${dup === 1 ? "it was" : "they were"} skipped.`;
      if (bad.length) t += ` Skipped ${bad.length} ${bad.length === 1 ? "piece of text that is" : "pieces of text that are"} not a web link.`;
      msg.textContent = t;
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
    const item = { title: title || "Pasted text", text };
    const link = $("paste-url").value.trim();
    if (link) item.url = link;
    const outlet = $("paste-outlet").value.trim();
    if (outlet) item.outlet = outlet;
    if (date) item.published_at = date;
    const body = { text_items: [item] };
    $("paste-btn").disabled = true;
    const r = await post(`/api/workspaces/${encodeURIComponent(state.ws.id)}/sources`, body);
    $("paste-btn").disabled = false;
    if (r.status === 404) msg.textContent = "Adding sources is not available yet.";
    else if (!r.ok) msg.textContent = errMsg(r);
    else {
      msg.textContent = "Added. It is being read now.";
      $("paste-text").value = "";
      $("paste-url").value = "";
      $("paste-title").value = "";
      $("paste-outlet").value = "";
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
    if (state.ws.kind === "user" && !state.ws.article_count) {
      setStatus("Add at least one source first, then ask.");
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
    if (r.status === 0) banner("Cannot reach the Throughline server. Check that it is running, then retry.", "err");
    const msg =
      r.status === 0
        ? "Cannot reach the server."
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
      h("p", { class: "muted", text: "Your question is kept in the box above." }),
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
    if (abstain) {
      card.append(...abstainBody(a));
      // A question the sources cannot answer yet is the best one to watch.
      if (!a.as_of && state.ws && !state.ws.read_only) card.append(actions(a, true));
    } else card.append(...answeredBody(a, id, unverified));
    card.append(costFooter(a));
    return card;
  }

  function plainNote(note) {
    if (!note) return "";
    if (/no_seeds_matched/.test(note)) return "Nothing in these sources matched the question.";
    return note.replace(/\s*\([a-z]+(?:_[a-z]+)+\)/g, "");
  }
  function abstainBody(a) {
    const ab = a.abstain || {};
    const tooEarly = a.as_of && state.ws && state.ws.min_published && a.as_of < state.ws.min_published;
    const terms = tooEarly ? [] : ab.missing_terms || ab.missing || [];
    const rel = (ab.related || []).slice(0, 5);
    const out = [
      h("h2", { tabindex: "-1", "data-focus": "1", text: "The sources don't say" }),
      h("p", { text: tooEarly ? `No article in this workspace was published on or before ${a.as_of}, so there is nothing to answer from. The earliest article is dated ${state.ws.min_published}. Move the date later or clear it.` : ab.message || "Insufficient information in these sources." }),
    ];
    if (ab.note && !tooEarly) out.push(h("p", { class: "muted", text: plainNote(ab.note) }));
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
    if (!v || v.kind === "abstain" || v.kind === "text" || v.kind === "null") return null;
    if (v.value === null || v.value === undefined || String(v.value).trim().toLowerCase() === "null") return null;
    let t = String(v.value);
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
    const vp = verdictPill(a.verdict);
    if (vp) top.append(vp);
    top.append(h("span", { class: "pill", text: a.as_of ? "As of " + a.as_of : "Using all articles" }));
    if (unverified) top.append(h("span", { class: "pill warn", text: "Citations could not be verified" }));
    else if (cc.checked === false) top.append(h("span", { class: "pill", text: "Citations not checked" }));
    else top.append(h("span", { class: "pill ok", title: "Every claim was matched to its cited source", text: "Citations checked: passed" }));
    out.push(top);
    const since = sinceNote(a);
    if (since) out.push(since);
    out.push(h("h2", { class: "sr-only", tabindex: "-1", "data-focus": "1", text: "Answer" }));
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
      wrap.append(h("p", { class: "muted", text: "No chain of facts to show for this answer." + (a.path_reason ? " Reason: " + a.path_reason + "." : "") }));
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
      { class: "sources" },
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

  function actions(a, watchOnly) {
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
          watch.textContent = r.status === 0 ? "Server not reachable, try again" : errMsg(r, "Could not watch, try again");
        } else {
          watch.textContent = r.data && r.data.already_watching ? "Already watching" : "Watching";
          state.watchesOk = true;
        }
      });
    if (watchOnly) {
      row.append(watch, h("span", { class: "muted small", text: "We will tell you when a new article can answer this." }));
      return row;
    }
    if (!a.ask_id) disable(brief, "Not saved yet");
    else
      brief.addEventListener("click", () => exportBrief({ ask_ids: [a.ask_id] }, brief, "Export brief"));
    row.append(watch, brief);
    if (a.ask_id) row.append(printLink({ ask_ids: [a.ask_id] }));
    row.append(h("span", { class: "export-msg small muted", role: "status", "aria-live": "polite" }));
    return row;
  }
  /* ---------- brief export (POST /api/brief?format=md, GET /api/brief/print) ---------- */
  function briefQuery(sel) {
    const q = new URLSearchParams({ workspace_id: state.ws.id });
    if ((sel.ask_ids || []).length) q.set("ask_ids", sel.ask_ids.join(","));
    if ((sel.watch_ids || []).length) q.set("watch_ids", sel.watch_ids.join(","));
    return q.toString();
  }
  function printLink(sel) {
    return h("a", { class: "btn-link", href: "/api/brief/print?" + briefQuery(sel), target: "_blank", rel: "noopener noreferrer", text: "Print view" });
  }
  async function exportBrief(sel, btn, label) {
    const note = btn.parentElement && btn.parentElement.querySelector(".export-msg");
    const say = (t) => {
      if (note) note.textContent = t || "";
    };
    btn.disabled = true;
    btn.textContent = "Preparing";
    say("");
    const r = await api("/api/brief?format=md", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ workspace_id: state.ws.id, ask_ids: sel.ask_ids || [], watch_ids: sel.watch_ids || [], include_changes: true }),
    });
    btn.disabled = false;
    btn.textContent = label;
    if (!r.ok) {
      say(r.status === 0 ? "Cannot reach the server. Try again." : errMsg(r, "Could not make the brief, try again."));
      return;
    }
    const blob = await r.res.blob();
    const cd = r.res.headers.get("content-disposition") || "";
    const m = /filename="?([^";]+)"?/.exec(cd);
    const name = m ? m[1] : `throughline-brief-${state.ws.id}.md`;
    const url = URL.createObjectURL(blob);
    const link = h("a", { href: url, download: name });
    document.body.append(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 4000);
    say(`Saved ${name}`);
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
    if (c.replayed) bits.push(sep(), tip("Replayed answer from the shipped cache", "No model key is set here, so this stored answer from the shipped cache was replayed. Nothing was sent to a model."));
    else if (c.cache_hit) bits.push(sep(), tip("cached", "This exact request was answered before, so the model was not called again."));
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
  function syncPicked(known) {
    if (known) for (const id of [...state.picked]) if (!known.includes(id)) state.picked.delete(id);
    const n = state.picked.size;
    const bar = $("history-export");
    bar.hidden = !(known ? known.length : $("history-list").children.length);
    const btn = $("history-export-btn");
    btn.disabled = n === 0;
    btn.textContent = n ? `Export ${n} selected as a brief` : "Export selected as a brief";
    const link = $("history-print");
    link.hidden = n === 0;
    if (n && state.ws) link.href = "/api/brief/print?" + briefQuery({ ask_ids: [...state.picked] });
  }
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
      const pick = h("input", {
        type: "checkbox",
        id: `pick-${it.ask_id}`,
        "aria-label": `Select for brief: ${it.question}`,
        onchange: (e) => {
          if (e.target.checked) state.picked.add(it.ask_id);
          else state.picked.delete(it.ask_id);
          syncPicked();
        },
      });
      pick.checked = state.picked.has(it.ask_id);
      ul.append(
        h(
          "li",
          null,
          pick,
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
    syncPicked(items.map((i) => i.ask_id));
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
    const all = $("watch-export-all");
    all.textContent = "";
    const ids = items.filter((w) => w.latest).map((w) => w.watch_id);
    if (ids.length > 1) all.append(h("p", { class: "muted small", text: "All watched questions:" }), watchExport(ids));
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
            h("span", { class: "chip" + (w.state === "changed" ? " quota_wait" : w.state === "needs_review" ? " review" : ""), text: ({ changed: "Changed", no_change: "No change", needs_review: "Answer form changed, review", not_checked_yet: "Not checked yet" })[w.state] || w.state }),
            w.state === "needs_review" && lat && lat.error ? h("span", { class: "muted small", text: ` ${lat.error}.` }) : null,
          ),
          w.active === false ? h("span", { class: "muted small", text: "Stopped watching" }) : null,
          w.state === "changed" && lat && lat.diff ? diffView(lat.diff) : null,
          lat ? watchExport([w.watch_id]) : null,
          w.active === false ? null : h("button", { type: "button", class: "link small stop-watch", text: "Stop watching", "aria-label": `Stop watching: ${w.question}`, onclick: async () => {
            await api(`/api/workspaces/${encodeURIComponent(state.ws.id)}/watches/${w.watch_id}`, { method: "DELETE" });
            loadWatches();
          } }),
        ),
      );
    }
  }

  function watchExport(ids) {
    const btn = h("button", { type: "button", class: "btn btn-small", text: "Export brief" });
    const row = h("div", { class: "actions" }, btn, printLink({ watch_ids: ids }), h("span", { class: "export-msg small muted", role: "status", "aria-live": "polite" }));
    btn.addEventListener("click", () => exportBrief({ watch_ids: ids }, btn, "Export brief"));
    return row;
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
      $("watch-msg").textContent = est.status === 0 ? "Cannot reach the server. Try again." : errMsg(est);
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
    $("refresh-btn").disabled = true;
    $("watch-msg").textContent = "Refreshing. This takes about 15 to 40 seconds for each watched question.";
    $("watch-msg").classList.add("busy");
    const r = await post(`/api/workspaces/${encodeURIComponent(state.ws.id)}/refresh`);
    $("refresh-btn").disabled = false;
    $("watch-msg").classList.remove("busy");
    if (r.status === 0) {
      banner("Cannot reach the Throughline server. Check that it is running, then retry.", "err");
      $("watch-msg").textContent = "Could not refresh because the server is not reachable.";
      return;
    }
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
    const box = h("div", { class: "watch-item watch-item--gap" });
    const q = c.question || (c.watch_id ? `Watch ${c.watch_id}` : "Watched question");
    box.append(h("strong", { text: q }), " ", h("span", { class: "chip" + (c.status === "needs_review" ? " review" : c.changed ? " quota_wait" : " ready"), text: c.status === "needs_review" ? "Answer form changed, review" : c.status === "quota_wait" || c.status === "not_checked" || c.status === "not_checked_quota" ? "Not checked yet" : c.status === "error" ? "Check failed" : c.changed ? "Changed" : "Unchanged" }));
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

  /* ---------- benchmark (read-only, GET /api/benchmark) ---------- */
  const SLICE_NAMES = { overall: "All questions", comparison_query: "Comparison", inference_query: "Inference", temporal_query: "Temporal", null_query: "Unanswerable (null)" };
  const pct = (x) => (x === null || x === undefined ? "n/a" : (x * 100).toFixed(1) + "%");
  async function loadBenchmark() {
    const box = $("bench-body");
    if (box.dataset.loaded === "1") return;
    box.textContent = "Loading the saved results.";
    const r = await api("/api/benchmark");
    box.textContent = "";
    if (!r.ok || !r.data) {
      box.append(h("p", { class: "muted", text: r.status === 404 ? "No benchmark results are stored in this copy." : "Could not load the benchmark. Try again in a moment." }));
      return;
    }
    const d = r.data;
    box.dataset.loaded = "1";
    box.append(
      h("p", { class: "notice", role: "note" }, h("strong", { text: "Read this first. " }), d.honesty_note),
      h("p", { class: "muted small", text: `Model ${d.model}, a ${d.questions}-question sample, run on ${d.date}. These numbers were saved earlier; nothing is asked of the model when you open this tab.` }),
    );
    const head = h("tr", null, ["Type", "System", "Correct", "Accuracy", "95% range", "Not run", "No answer", "Typical s"].map((t) => h("th", { scope: "col", text: t })));
    const body = d.rows.map((r2) =>
      h(
        "tr",
        { class: r2.slice === "overall" ? "overall" : "" },
        h("th", { scope: "row", text: SLICE_NAMES[r2.slice] || r2.slice }),
        h("td", { text: r2.system === "graph" ? "Graph" : "Vector RAG" }),
        h("td", { text: `${r2.correct} of ${r2.n}` }),
        h("td", { text: pct(r2.accuracy) }),
        h("td", { text: `${pct(r2.wilson_lo)} to ${pct(r2.wilson_hi)}` }),
        h("td", { text: String(r2.not_run) }),
        h("td", { text: pct(r2.abstain_rate) }),
        h("td", { text: r2.wall_p50 === null ? "n/a" : secs(r2.wall_p50) }),
      ),
    );
    box.append(h("div", { class: "table-wrap" }, h("table", { class: "bench" }, h("caption", { class: "sr-only", text: "Graph against vector RAG, by question type" }), h("thead", null, head), h("tbody", null, body))));
    box.append(h("p", { class: "muted small", text: `Cost: $0.00 (free tier). Full report with the paired comparison and limits: ${d.report} in the repository. Re-derive every number with make eval-replay.` }));
  }

  /* ---------- tabs ---------- */
  const TABS = ["ask", "watch", "bench"];
  function selectTab(which) {
    for (const t of TABS) {
      const on = t === which;
      $("tab-" + t).setAttribute("aria-selected", String(on));
      $("tab-" + t).tabIndex = on ? 0 : -1;
      $("view-" + t).hidden = !on;
    }
    if (which === "watch" && state.ws) loadWatches();
    if (which === "bench") loadBenchmark();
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
    $("paste-toggle").addEventListener("click", () => openPaste(null));
    $("paste-cancel").addEventListener("click", () => {
      $("paste-form").hidden = true;
      $("add-form").hidden = false;
    });
    for (const t of TABS) {
      $("tab-" + t).addEventListener("click", () => selectTab(t));
      $("tab-" + t).addEventListener("keydown", (e) => {
        const i = TABS.indexOf(t);
        let to = null;
        if (e.key === "ArrowRight") to = TABS[(i + 1) % TABS.length];
        else if (e.key === "ArrowLeft") to = TABS[(i + TABS.length - 1) % TABS.length];
        else if (e.key === "Home") to = TABS[0];
        else if (e.key === "End") to = TABS[TABS.length - 1];
        if (to) {
          e.preventDefault();
          selectTab(to);
          $("tab-" + to).focus();
        }
      });
    }
    $("history-export-btn").addEventListener("click", () => exportBrief({ ask_ids: [...state.picked] }, $("history-export-btn"), "Export selected as a brief"));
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
  bindKeyPanel();
  updateCount();
  init();
})();
