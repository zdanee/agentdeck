// Agent Deck web page: tab list | terminal (ttyd, one per visited tab) | context panel
import * as M3D from "./model.js";

const $ = s => document.querySelector(s);
const DOT = { busy: "●", waiting: "◐", idle: "○", none: "✕", starting: "…" };
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const short = p => (p || "").replace(/^\/home\/[^/]+/, "~");
const post = (url, body) => fetch(url, { method: "POST", headers: { "X-Deck": "1", "Content-Type": "application/json" }, body: JSON.stringify(body) }).then(r => r.json());

const params = new URLSearchParams(location.search);
const SOLO = params.get("solo");          // this page shows one tab (or the overview) in its own window
let tabs = [], active = SOLO || localStorage.getItem("deck-active") || null;   // window id
const popups = new Map();                 // window id -> browser window showing that tab on its own
if (SOLO) document.body.classList.add("solo", ...(SOLO === "overview" ? ["solo-ov"] : []));
let items = [], sel = null, itemsKey = "";
const frames = new Map();   // window id -> iframe (kept alive, at most 8)

// ---------------------------------------------------------------- tabs
async function refresh() {
  let s;
  try { s = await (await fetch("/api/state")).json(); } catch { return; }
  tabs = s.tabs;
  // a click in the home desk (or overview popup) shown in this page: select that tab here
  if (window.lastGoto === undefined) window.lastGoto = s.goto ? s.goto.t : 0;
  if (s.goto && s.goto.t > window.lastGoto && !SOLO) {
    window.lastGoto = s.goto.t;
    if (tabs.find(t => t.wid === s.goto.wid)) setTimeout(() => select(s.goto.wid), 0);
  }
  if (SOLO && SOLO !== "overview") document.title = (tabs.find(t => t.wid === SOLO) || {}).title || "Agent Deck";
  if (active !== "overview" && !tabs.find(t => t.wid === active)) active = (tabs.find(t => t.id !== "home") || tabs[0] || {}).wid || null;
  renderTabs();
  if (active && !frames.has(active)) showTerm(active);
  for (const wid of [...frames.keys()]) if (!tabs.find(t => t.wid === wid)) { frames.get(wid).remove(); frames.delete(wid); }
  loadItems();
}

function renderTabs() {
  const nav = $("#tabs"), mini = $("#mini-dots");
  nav.innerHTML = ""; mini.innerHTML = "";
  for (const t of tabs) {
    const home = t.id === "home";
    const d = document.createElement("div");
    d.className = `tab ${t.state} ${t.wid === active ? "active" : ""}`;
    if (t.color) d.style.setProperty("--accent", t.color);
    d.innerHTML = `<span class="dot">${home ? "⌂" : DOT[t.state] || "?"}</span>
      <div class="meta"><div class="t">${esc(home ? "home" : t.title)}</div><div class="c">${esc(home ? "projects & sessions" : short(t.cwd))}</div>${t.case ? `<div class="cs">📁 ${esc(t.case)}</div>` : ""}</div>
      ${t.restart ? `<span class="rs" title="access changed: restart the agent to apply">↻</span>` : ""}
      ${t.count ? `<span class="n" title="context items">${t.count}</span>` : ""}
      ${t.popped ? `<div class="where">⧉ in a desktop window</div>` : popups.has(t.wid) ? `<div class="where">⧉ in its own browser window</div>` : ""}
      ${home ? "" : `<span class="acts">${t.popped ? `<button class="icon back" title="bring it back from the desktop window">⇤</button>`
        : `<button class="icon popb" title="open in its own browser window (click again to bring it back)">⧉</button><button class="icon popd" title="open in its own terminal window on the desktop">🖥</button>`}<button class="icon x" title="close this tab (the agent stops)">✕</button></span>`}`;
    d.onclick = e => {
      if (e.target.closest(".acts")) return;
      if (popups.has(t.wid)) { popups.get(t.wid).focus(); return; }
      select(t.wid);
    };
    const pb = d.querySelector(".popb"), pd = d.querySelector(".popd"), bk = d.querySelector(".back");
    if (pb) pb.onclick = () => popBrowser(t);
    if (pd) pd.onclick = async () => { const r = await post("/api/pop", { tab: t.id }); if (r.error) alert(r.error); refresh(); };
    if (bk) bk.onclick = async () => { await post("/api/back", { tab: t.id }); refresh(); };
    const x = d.querySelector(".x");
    if (x) x.onclick = async () => {
      if (!confirm(`Close "${t.title}"?\nIts agent stops; the session can be resumed later from home.`)) return;
      await post("/api/close", { wid: t.wid }); refresh();
    };
    nav.appendChild(d);
    const m = document.createElement("span");
    m.className = `${t.state} ${t.wid === active ? "active" : ""}`;
    m.textContent = home ? "⌂" : DOT[t.state] || "?";
    m.title = home ? "home" : t.title;
    m.onclick = e => { e.stopPropagation(); select(t.wid); };
    mini.appendChild(m);
  }
  const waiting = waitingCount();
  document.title = (waiting ? `(${waiting}) ` : "") + "Agent Deck";
  $("#ov-entry").classList.toggle("attn", waiting > 0);
  $("#ov-sub").textContent = waiting ? `${waiting} waiting for you` : "all sessions & questions";
}

function select(wid) {
  active = wid; if (!SOLO) localStorage.setItem("deck-active", wid);
  renderTabs(); showTerm(wid); sel = null; itemsKey = ""; loadItems();
}

function showTerm(wid) {
  const ov = wid === "overview";
  $("#overview").hidden = !ov;
  $("#ov-entry").classList.toggle("active", ov);
  if (ov) { for (const el of frames.values()) el.classList.remove("on"); $("#term-empty").hidden = true; loadOverview(); return; }
  $("#term-empty").hidden = !!wid;
  if (!wid) return;
  let f = frames.get(wid);
  if (!f) {
    f = document.createElement("iframe");
    f.src = `/tty/?arg=${encodeURIComponent(wid)}`;
    $("#term-stack").appendChild(f);
    frames.set(wid, f);
    if (frames.size > 8) { const [old] = [...frames.keys()].filter(k => k !== wid); frames.get(old).remove(); frames.delete(old); }
  }
  for (const [k, el] of frames) el.classList.toggle("on", k === wid);
  setTimeout(() => f.contentWindow?.focus(), 50);
}

// ---------------------------------------------------------------- pop out (browser windows)
function popBrowser(t) {
  if (popups.has(t.wid)) { popups.get(t.wid).close(); popups.delete(t.wid); renderTabs(); return; }
  const w = window.open(`/?solo=${encodeURIComponent(t.wid)}`, `deck-${t.id}`, "popup,width=1300,height=820");
  if (!w) { alert("the browser blocked the window"); return; }
  popups.set(t.wid, w);
  if (frames.has(t.wid)) { frames.get(t.wid).remove(); frames.delete(t.wid); }   // no duplicate terminal here
  if (active === t.wid) select("overview");
  renderTabs();
}
setInterval(() => { for (const [wid, w] of popups) if (w.closed) { popups.delete(wid); renderTabs(); } }, 1000);
$("#ov-pop").onclick = e => { e.stopPropagation(); window.open("/?solo=overview", "deck-overview", "popup,width=1100,height=850"); };

// ---------------------------------------------------------------- new session
async function openForm() {
  const form = $("#new-form"); form.hidden = false; $("#new-btn").hidden = true;
  const ps = await (await fetch("/api/projects")).json();
  const cur = tabs.find(t => t.wid === active);
  const sel = $("#new-cwd");
  sel.innerHTML = ps.map(p => `<option value="${esc(p.path)}">${esc(p.name)}</option>`).join("");
  if (cur && cur.id !== "home") sel.value = cur.cwd;
  loadSessions();
}
async function loadSessions() {
  const ss = await (await fetch(`/api/sessions?cwd=${encodeURIComponent($("#new-cwd").value)}`)).json();
  const open = new Set(tabs.map(t => t.session));
  $("#new-resume").innerHTML = `<option value="">new session</option>` + ss.filter(s => !open.has(s.session))
    .map(s => `<option value="${esc(s.session)}" data-title="${esc(s.title || "")}">resume: ${esc(s.title || s.session.slice(0, 8))}</option>`).join("");
}
function closeForm() { $("#new-form").hidden = true; $("#new-btn").hidden = false; }
$("#new-btn").onclick = openForm;
$("#new-cancel").onclick = closeForm;
$("#new-cwd").onchange = loadSessions;
$("#new-agent").onchange = () => { $("#new-resume").disabled = $("#new-agent").value !== "claude"; };
$("#new-go").onclick = async () => {
  const r = $("#new-resume"), opt = r.selectedOptions[0];
  const agent = $("#new-agent").value;
  const res = await post("/api/new", { cwd: $("#new-cwd").value, agent, resume: agent === "claude" ? r.value || null : null,
                                      title: agent === "claude" && r.value ? opt.dataset.title || null : null });
  closeForm();
  if (res.wid) { await refresh(); select(res.wid); } else alert(res.error || "failed");
};

// ---------------------------------------------------------------- context
const tabOf = wid => tabs.find(t => t.wid === wid);
let noteCount = 0;
const waitingCount = () => tabs.filter(t => t.state === "waiting").length + noteCount;
setInterval(async () => { try { noteCount = (await (await fetch("/api/notifications")).json()).open.length; } catch {} }, 4000);
async function loadItems() {
  const t = tabOf(active);
  if (!t || t.id === "home") { items = []; renderItems(); return; }
  const list = await (await fetch(`/api/items?tab=${t.id}`)).json();
  const key = t.id + ":" + list.map(i => i.n).join(",");
  if (key === itemsKey) return;
  const fresh = list.length && (!items.length || list[list.length - 1].n !== (items[items.length - 1] || {}).n);
  const sameTab = itemsKey.startsWith(t.id + ":");
  items = list; itemsKey = key;
  renderItems();
  if (!sel || !items.find(i => i.n === sel.n) || (fresh && sameTab) || !sameTab) showItem(items[items.length - 1] || null);
}

const ICON = { text: "≡", markdown: "¶", code: "‹›", image: "▣", model: "◆", log: "≡" };
function renderItems() {
  const box = $("#ctx-items"); box.innerHTML = "";
  const t = tabOf(active);
  for (const it of [...items].reverse()) {
    const c = document.createElement("div");
    c.className = "it" + (sel && sel.n === it.n ? " on" : "");
    c.title = `${it.title} · ${it.time}`;
    c.innerHTML = `<span class="k">${ICON[it.kind] || "·"}</span><div class="m"><div class="t">${esc(it.title)}</div>
      <div class="tm">${esc((it.time || "").slice(0, 5))} · ${it.kind}</div>
      ${it.kind === "image" && t ? `<img loading="lazy" src="/api/file/${t.id}/${it.n}" alt="">` : ""}</div>`;
    c.onclick = () => showItem(it);
    box.appendChild(c);
  }
  $("#ctx-count").textContent = items.length ? items.length : "";
  if (!items.length) {
    M3D.dispose(); sel = null;
    $("#ctx-title").textContent = "Context";
    $("#ctx-view").innerHTML = `<div class="empty">${tabOf(active)?.id === "home" ? "The home tab has no context." :
      "The agent puts things here with <code>deck show FILE</code> or <code>deck note TEXT</code>: notes, code, images, 3D models."}</div>`;
  }
}

function showItem(it) {
  sel = it; renderItems();
  if (!it) return;
  const t = tabOf(active), base = `${t.id}/${it.n}`, view = $("#ctx-view");
  $("#ctx-title").textContent = `${ICON[it.kind] || ""} ${it.title}`;
  M3D.dispose(); view.innerHTML = "";
  if (it.kind === "image") {
    view.innerHTML = `<div class="img"><img src="/api/file/${base}" alt=""></div>`;
    const box = view.firstChild; box.onclick = () => box.classList.toggle("full");
  } else if (it.kind === "model") {
    const ext = it.file.split(".").pop().toLowerCase();
    if (M3D.SUPPORTED.includes(ext)) {
      const info = document.createElement("div"); info.className = "m3d-info";
      M3D.show(view, `/api/file/${base}`, ext, info);
    } else {
      view.innerHTML = `<div class="img"><img src="/api/preview/${base}" alt="rendering…"></div>`;
    }
  } else {
    // markdown / code / text: rendered by the server, shown sandboxed (no scripts)
    const f = document.createElement("iframe");
    f.setAttribute("sandbox", ""); f.src = `/api/view/${base}`;
    view.appendChild(f);
  }
}

$("#list-btn").onclick = () => { document.body.classList.toggle("list-hidden"); localStorage.setItem("deck-list-hidden", document.body.classList.contains("list-hidden") ? "1" : ""); };
if (localStorage.getItem("deck-list-hidden")) document.body.classList.add("list-hidden");
$("#ctx-open").onclick = () => sel && post("/api/open", { tab: tabOf(active).id, n: sel.n });
$("#ctx-del").onclick = async () => {
  if (!sel || !confirm(`Delete "${sel.title}" from the context?`)) return;
  await post("/api/delete", { tab: tabOf(active).id, n: sel.n }); sel = null; itemsKey = ""; loadItems();
};

// ---------------------------------------------------------------- folding & resizing
const body = document.body;
const setFold = (cls, on) => { body.classList.toggle(cls, on); localStorage.setItem("deck-" + cls, on ? "1" : "0"); };
setFold("side-folded", localStorage.getItem("deck-side-folded") === "1");
setFold("ctx-folded", localStorage.getItem("deck-ctx-folded") === "1");
$("#fold-side").onclick = e => { e.stopPropagation(); setFold("side-folded", true); };
$("#side").onclick = () => body.classList.contains("side-folded") && setFold("side-folded", false);
$("#fold-ctx").onclick = () => setFold("ctx-folded", true);
$("#ctx-mini").onclick = () => setFold("ctx-folded", false);
$("#ctx-handle").ondblclick = () => setFold("ctx-folded", true);

const savedW = localStorage.getItem("deck-ctx-w");
if (savedW) document.documentElement.style.setProperty("--ctx", savedW);
$("#ctx-handle").onpointerdown = e => {
  const h = e.target; h.classList.add("drag"); h.setPointerCapture(e.pointerId);
  document.querySelectorAll("iframe").forEach(f => f.style.pointerEvents = "none");
  h.onpointermove = ev => {
    const w = Math.min(Math.max(window.innerWidth - ev.clientX, 260), window.innerWidth - 400);
    document.documentElement.style.setProperty("--ctx", w + "px");
  };
  h.onpointerup = () => {
    h.classList.remove("drag"); h.onpointermove = null;
    document.querySelectorAll("iframe").forEach(f => f.style.pointerEvents = "");
    localStorage.setItem("deck-ctx-w", getComputedStyle(document.documentElement).getPropertyValue("--ctx").trim());
  };
};

// ---------------------------------------------------------------- access
const acc = $("#acc");
async function loadAccess() {
  const t = tabOf(active); if (!t) return;
  const v = await (await fetch(`/api/access?tab=${t.id}`)).json();
  const c = short(v.cwd);
  $("#acc-title").textContent = `Access for ${c.length > 60 ? c.slice(0, 28) + "…" + c.slice(-30) : c}`;
  $("#acc-title").title = v.cwd;
  $("#acc-block").checked = v.block_outside;
  const tb = $("#acc-table tbody"); tb.innerHTML = "";
  for (const p of v.places) {
    const tr = document.createElement("tr");
    const rel = p.path === v.cwd ? ". (the project)" : p.path.startsWith(v.cwd + "/") ? "." + p.path.slice(v.cwd.length) : short(p.path);
    tr.innerHTML = `<td>${esc(p.everything ? "(everywhere)" : rel)}${p.exists ? "" : ' <span class="dim">(missing)</span>'}</td>
      <td class="${p.blocked ? "blocked" : ""}">${esc(p.text)}</td><td class="dim">${esc(p.scope_label)}</td>
      <td>${p.scope === "implicit" ? "" : '<button class="icon" title="revoke">✕</button>'}</td>`;
    const x = tr.querySelector("button");
    if (x) x.onclick = async () => {
      if (!confirm(`Remove ${short(p.path)} (${p.text}) from ${p.scope_label}?`)) return;
      accPost({ op: "revoke", path: p.path, scope: p.scope });
    };
    tb.appendChild(tr);
  }
  const lv = $("#acc-level"), sc = $("#acc-scope");
  if (!lv.options.length) {
    const SHORT = { workdir: "working folder", read: "read only", edit: "read + edit (no prompts)", block: "blocked" };
    lv.innerHTML = v.levels.map(l => `<option value="${l.key}" title="${esc(l.label)}">${esc(SHORT[l.key] || l.label)}</option>`).join("");
    sc.innerHTML = v.scopes.map(s => `<option value="${s.key}">${esc(s.label)}</option>`).join("");
    sc.value = "local";
  }
  const rb = $("#acc-restart");
  rb.hidden = t.id === "home";
  rb.classList.toggle("need", v.restart);
  rb.textContent = v.restart ? "↻ Restart agent to apply" : "Restart agent";
}
async function accPost(body) {
  const r = await post("/api/access", { tab: tabOf(active).id, ...body });
  if (r.error) alert(r.error);
  loadAccess(); refresh();
}
$("#acc-btn").onclick = () => { if (!tabOf(active)) return; acc.showModal(); loadAccess(); };
$("#acc-x").onclick = () => acc.close();
$("#acc-block").onchange = e => accPost({ op: "block", value: e.target.checked });
$("#acc-grant").onclick = () => {
  const folder = $("#acc-folder").value.trim();
  if (!folder) return;
  accPost({ op: "grant", folder, level: $("#acc-level").value, scope: $("#acc-scope").value });
  $("#acc-folder").value = "";
};
$("#acc-folder").onkeydown = e => { if (e.key === "Enter") $("#acc-grant").click(); };
$("#acc-restart").onclick = async () => {
  const t = tabOf(active);
  if (t.state === "busy" && !confirm("The agent is working. Restarting stops what it is doing. Restart anyway?")) return;
  const r = await post("/api/restart", { tab: t.id });
  if (r.error) alert(r.error); else acc.close();
  refresh();
};

// ---------------------------------------------------------------- cases
const cdlg = $("#cases");
let caseSel = null;
async function loadCases(id) {
  const t = tabOf(active); if (!t) return;
  const v = await (await fetch(`/api/cases?tab=${t.id}${id ? "&id=" + encodeURIComponent(id) : ""}`)).json();
  $("#cases-title").textContent = `Cases of ${short(v.project)}`;
  const list = $("#cases-list"); list.innerHTML = "";
  caseSel = v.case ? v.case.id : null;
  for (const c of v.cases) {
    const d = document.createElement("div");
    d.className = "case-row" + (c.id === caseSel ? " on" : "");
    d.innerHTML = `<div class="t">${c.id === v.linked ? "● " : ""}${c.private ? "🔒 " : ""}${esc(c.title)}</div>
      <div class="s"><span class="st-${c.status}">${c.status}</span> · ${esc(c.updated || "")}</div>`;
    d.onclick = () => loadCases(c.id);
    list.appendChild(d);
  }
  if (!v.cases.length) list.innerHTML = `<div class="s" style="padding:10px;color:var(--dim)">No cases yet in this project.</div>`;
  const det = $("#case-detail");
  det.style.visibility = v.case ? "visible" : "hidden";
  if (!v.case) return;
  const c = v.case;
  $("#case-head").innerHTML = `<h3>${esc(c.title)}</h3><div><span class="st-${c.status}">${c.status}</span>${c.private ? " · private" : ""} · ${c.sessions?.length || 0} session(s) · ${esc(c.id)}</div>
    ${c.goal ? `<div>Goal: ${esc(c.goal)}</div>` : ""}${c.outcome ? `<div>Outcome: ${esc(c.outcome)}</div>` : ""}`;
  $("#case-tl").innerHTML = v.timeline.map(e => `<div class="tl ${e.kind}"><span class="tm">${esc(e.time)}</span><span class="k">${e.kind}</span><span>${esc(e.text)}</span></div>`).join("")
    + (v.notes && v.notes.split("\n").length > 2 ? `<h4 style="color:var(--dim);margin:12px 0 4px">notes.md</h4><pre style="white-space:pre-wrap;margin:0">${esc(v.notes)}</pre>` : "");
  $("#case-private").checked = !!c.private;
  $("#case-link").textContent = c.id === v.linked ? "Linked ●" : "Link to this tab";
  $("#case-link").hidden = t.id === "home";
}
async function casePost(body) {
  const r = await post("/api/case", { tab: tabOf(active).id, ...body });
  if (r.error) alert(r.error);
  await loadCases(r.id || caseSel); refresh();
}
$("#case-btn").onclick = () => { if (!tabOf(active)) return; cdlg.showModal(); loadCases(); };
$("#cases-x").onclick = () => cdlg.close();
$("#case-link").onclick = () => caseSel && casePost({ op: "link", id: caseSel });
document.querySelectorAll("#cases [data-st]").forEach(b => b.onclick = () => caseSel && casePost({ op: "status", id: caseSel, status: b.dataset.st }));
$("#case-private").onchange = e => caseSel && casePost({ op: "private", id: caseSel, value: e.target.checked });
const logIt = () => { const v = $("#case-text").value.trim(); if (v && caseSel) { casePost({ op: "log", id: caseSel, kind: $("#case-kind").value, text: v }); $("#case-text").value = ""; } };
$("#case-logbtn").onclick = logIt;
$("#case-text").onkeydown = e => { if (e.key === "Enter") logIt(); };
$("#case-new").onclick = () => {
  const title = $("#case-new-title").value.trim(); if (!title) return;
  casePost({ op: "new", title, goal: $("#case-new-goal").value.trim() });
  $("#case-new-title").value = ""; $("#case-new-goal").value = "";
};

// ---------------------------------------------------------------- usage
let usageRep = null;
const pctBar = (pct, st, mark) => `<div class="ubar u-${st}"><i style="width:${Math.min(100, pct)}%"></i>${mark != null ? `<b style="left:${Math.min(100, mark)}%" title="even pace"></b>` : ""}</div>`;
async function loadUsage() {
  try { usageRep = await (await fetch("/api/usage")).json(); } catch { return; }
  const r = usageRep, h = r.five_hour, w = r.seven_day, m = $("#usage-mini");
  if (!h && !w) { m.innerHTML = ""; return; }
  m.innerHTML = (h ? `<div class="urow"><span>5-hour ${h.pct.toFixed(0)}%</span><span>resets ${h.reset_in_text}</span></div>${pctBar(h.pct, h.status)}` : "")
    + (w ? `<div class="urow"><span>weekly ${w.pct.toFixed(0)}%</span><span>resets ${w.reset_in_text}</span></div>${pctBar(w.pct, w.status, w.even_pct)}` : "");
  if ($("#usage").open) renderUsage();
}
function renderUsage() {
  const r = usageRep; if (!r) return;
  const h = r.five_hour, w = r.seven_day;
  let html = "";
  if (h) html += `<div class="urow"><span><b>5-hour window</b> ${h.pct.toFixed(0)}%</span><span>resets in ${h.reset_in_text}</span></div>${pctBar(h.pct, h.status)}
    <div style="color:var(--dim)">pace ${h.rate_per_hour.toFixed(0)}%/h${h.eta_text ? ` · at this pace 100% in ${h.eta_text}` : ""} · ${h.status === "green" ? "in the green: lasts until the reset" : "runs out before the reset"}</div><br>`;
  if (w) html += `<div class="urow"><span><b>Weekly</b> ${w.pct.toFixed(0)}%</span><span>resets in ${w.reset_in_text}</span></div>${pctBar(w.pct, w.status, w.even_pct)}
    <div style="color:var(--dim)">an even pace would be ${w.even_pct.toFixed(0)}% now (white mark) · at this pace ${w.projected.toFixed(0)}% by the reset</div>`;
  html += r.warnings.map(x => `<div class="warn">⚠ ${esc(x)}</div>`).join("");
  if (r.age > 600) html += `<div style="color:var(--dim);margin-top:6px">limits as of ${Math.round(r.age / 60)} min ago (they come from the last active deck tab)</div>`;
  const mx = Math.max(...r.sessions.map(s => s.share5), 0.01);
  html += `<table><thead><tr><th>Session</th><th class="n">5-hour</th><th class="n">week</th></tr></thead><tbody>` +
    r.sessions.map(s => `<tr><td>${s.live ? "● " : ""}${esc(s.title)}${s.tab ? ` <span style="color:var(--dim)">(tab)</span>` : ""}</td>
      <td class="n"><span class="sh" style="width:${Math.round(40 * s.share5 / mx)}px"></span>${(s.share5 * 100).toFixed(1)}%</td><td class="n">${(s.share7 * 100).toFixed(1)}%</td></tr>`).join("") +
    `</tbody></table><div style="color:var(--dim);margin-top:8px;font-size:12px">Shares are estimates from the transcripts (token use × calibrated price); the percentages above are what Claude reports.</div>`;
  $("#usage-body").innerHTML = html;
}
$("#usage-mini").onclick = () => { $("#usage").showModal(); renderUsage(); };
$("#usage-x").onclick = () => $("#usage").close();
loadUsage(); setInterval(loadUsage, 30000);

// ---------------------------------------------------------------- overview
$("#ov-entry").onclick = () => select("overview");
const cards = new Map();
async function loadNotes() {
  let d; try { d = await (await fetch("/api/notifications")).json(); } catch { return; }
  let box = $("#notes");
  if (!box) { box = document.createElement("div"); box.id = "notes"; $("#overview").prepend(box); }
  const key = JSON.stringify(d.open.map(n => n.id)) + d.on_the_way;
  if (box.dataset.key === key) return;
  box.dataset.key = key;
  const colors = Object.fromEntries(tabs.map(t => [t.id, t]));
  box.innerHTML = d.open.length || d.on_the_way ? `<div class="nh">Questions for you${d.on_the_way ? ` <span>· ${d.on_the_way} answer(s) on the way</span>` : ""}</div>` : "";
  for (const n of d.open) {
    const t = colors[n.tab] || {};
    const el = document.createElement("div"); el.className = "note";
    if (t.color) el.style.setProperty("--accent", t.color);
    el.innerHTML = `<div class="hd"><b>${esc(n.title)}</b> asks <span class="ago">${new Date(n.time * 1000).toLocaleTimeString()}</span></div>
      <pre>${esc(n.question)}</pre><div class="opts">${n.options.map((o, i) => `<button data-i="${i}">${esc(o)}</button>`).join("")}</div>
      <div class="send"><textarea placeholder="your answer (Ctrl+Enter); it reaches the agent when it is idle"></textarea><button class="go">Send</button>
      ${t.wid ? `<button class="jump" title="open the tab">↗</button>` : ""}<button class="dis" title="dismiss">✕</button></div>`;
    const act = async body => { const r = await post("/api/notify", { id: n.id, ...body }); if (r.error) alert(r.error); box.dataset.key = ""; loadNotes(); };
    el.querySelectorAll(".opts button").forEach(b => b.onclick = () => act({ text: n.options[+b.dataset.i] }));
    const ta = el.querySelector("textarea");
    el.querySelector(".go").onclick = () => ta.value.trim() && act({ text: ta.value });
    ta.onkeydown = e => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) { e.preventDefault(); el.querySelector(".go").click(); } };
    el.querySelector(".dis").onclick = () => act({ action: "dismiss" });
    const j = el.querySelector(".jump"); if (j) j.onclick = () => select(t.wid);
    box.appendChild(el);
  }
}
async function loadOverview() {
  if (active !== "overview") return;
  loadNotes();
  let list; try { list = await (await fetch("/api/overview")).json(); } catch { return; }
  const box = $("#overview");
  for (const [id, el] of cards) if (!list.find(c => c.id === id)) { el.remove(); cards.delete(id); }
  box.querySelectorAll(":scope > .empty").forEach(e => e.remove());
  if (!list.length) box.insertAdjacentHTML("beforeend", `<div class="empty" style="color:var(--dim)">No sessions open. Start one with + New session.</div>`);
  for (const c of list) {
    let el = cards.get(c.id);
    if (!el) {
      el = document.createElement("div"); el.className = "card";
      el.innerHTML = `<div class="hd"><span class="d"></span><span class="t"></span>
        <button class="icon rc" title="Claude Remote Control: also reach this session from claude.ai/code and the Claude app (the agent restarts, the conversation stays)">☁</button>
        <button class="icon ap" title="autopilot: an overseer approves routine steps and asks you for the rest">✈</button>
        <button class="icon open" title="open this tab">↗</button></div>
        <div class="sub"></div><div class="apl"></div><div class="qbox"></div><pre class="tail"></pre>
        <div class="send"><textarea placeholder="send a message to this agent (Ctrl+Enter)"></textarea><button>Send</button></div>`;
      el.querySelector(".open").onclick = () => select(c.wid);
      el.querySelector(".rc").onclick = async () => {
        const on = !el.classList.contains("remote");
        if (on && !confirm("Remote Control for this tab: the agent restarts (the conversation stays) and the session also shows up in claude.ai/code and the Claude app, under your account. Continue?")) return;
        const r = await post("/api/remote", { tab: c.id, on }); if (r.error) alert(r.error); loadOverview();
      };
      el.querySelector(".ap").onclick = async () => {
        const on = !el.classList.contains("auto");
        if (on && !confirm("Autopilot for this tab: an overseer approves routine steps (reads, edits in the project, builds, tests) and asks you for everything risky. Continue?")) return;
        const r = await post("/api/autopilot", { tab: c.id, on }); if (r.error) alert(r.error); loadOverview();
      };
      const ta = el.querySelector("textarea"), go = async () => {
        const text = ta.value.trim(); if (!text) return;
        const r = await post("/api/prompt", { tab: c.id, text });
        if (r.error) alert(r.error); else { ta.value = ""; setTimeout(loadOverview, 800); }
      };
      el.querySelector(".send button").onclick = go;
      ta.onkeydown = e => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) { e.preventDefault(); go(); } };
      box.appendChild(el); cards.set(c.id, el);
    }
    el.className = `card ${c.state}${c.autopilot ? " auto" : ""}${c.remote ? " remote" : ""}`;
    el.querySelector(".rc").hidden = c.agent !== "claude";
    if (/^#[0-9a-f]{6}$/i.test(c.color || "")) el.style.setProperty("--accent", c.color);
    const al = c.autopilot_last;
    el.querySelector(".apl").textContent = c.autopilot ? (al ? `✈ ${al.decision === "allow" ? "approved" : al.decision === "ask" ? "asked you" : "left to auto mode"}: ${al.what} — ${al.reason}` : "✈ autopilot on") : "";
    box.appendChild(el);   // keep the server's order: waiting first
    el.querySelector(".d").textContent = DOT[c.state] || "?";
    el.querySelector(".t").textContent = c.title;
    el.querySelector(".sub").innerHTML = esc(short(c.cwd) + (c.case ? `  ·  📁 ${c.case}` : "")) +
      (c.remote && /^https:\/\/claude\.ai\/code\/session_\w+$/.test(c.remote_url || "") ? `  ·  <a href="${c.remote_url}" target="_blank" rel="noopener">☁ open in claude.ai</a>` : c.remote ? "  ·  ☁ remote control" : "");
    el.querySelector(".tail").textContent = (c.tail || []).join("\n");
    const qb = el.querySelector(".qbox"), key = c.question ? JSON.stringify(c.question) : "";
    if (qb.dataset.key !== key) {
      qb.dataset.key = key;
      if (!c.question) qb.innerHTML = "";
      else {
        const q = c.question;
        qb.innerHTML = `<div class="q"><b>${esc(q.title)}</b><pre>${esc(q.text)}</pre><div class="opts">${q.options.map(o =>
          `<button class="n${o.n}" data-n="${o.n}">${o.n}. ${esc(o.label)}</button>`).join("")}<button data-n="esc" title="Escape: cancel / tell Claude something else">Esc</button></div></div>`;
        qb.querySelectorAll("button[data-n]").forEach(b => b.onclick = async () => {
          const r = await post("/api/answer", { tab: c.id, key: b.dataset.n });
          if (r.error) alert(r.error);
          setTimeout(loadOverview, 600);
        });
      }
    }
    el.querySelector(".send").hidden = !(c.state === "idle" || c.state === "waiting");
  }
}
setInterval(loadOverview, 2000);

refresh();
setInterval(refresh, 2000);
