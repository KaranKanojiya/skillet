// Skillet console. No framework, no external scripts.
// Every piece of text from the server is inserted with textContent, never innerHTML.
"use strict";

const $ = (id) => document.getElementById(id);
const PRESETS = [
  "The orders-service consumer is lagging, what should I do?",
  "Write an incident summary for the orders-service lag.",
  "Which consumer groups exist and are any of them unhealthy?",
];
let state = null;
const params = new URLSearchParams(location.search);

function el(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text !== undefined && text !== null) e.textContent = text;
  return e;
}

async function api(path, body) {
  const opts = body === undefined ? {} : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) };
  const res = await fetch(path, opts);
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || res.statusText);
  return data;
}

// ── tabs ───────────────────────────────────────────────────────────────────
function showTab(name) {
  document.querySelectorAll(".tabs button").forEach((b) => b.classList.toggle("active", b.dataset.tab === name));
  document.querySelectorAll(".tab").forEach((t) => { t.hidden = t.id !== "tab-" + name; });
}
document.querySelectorAll(".tabs button").forEach((b) => (b.onclick = () => showTab(b.dataset.tab)));

// ── state: servers, catalog, pills ─────────────────────────────────────────
async function refresh() {
  state = await api("/api/state");
  renderServers();
  renderCatalog();
  $("ask").disabled = state.chatRunning || !state.connected.length;
}

function renderServers() {
  const ul = $("servers");
  ul.replaceChildren();
  for (const s of state.servers) {
    const li = el("li");
    const label = el("label");
    const box = el("input");
    box.type = "checkbox";
    box.value = s.label;
    box.checked = s.connected;
    box.disabled = !s.available;
    const text = el("span");
    text.append(el("b", null, s.label));
    if (s.connected) text.append(el("span", "on", "● connected"));
    text.append(el("span", "desc", s.description));
    if (!s.available) text.append(el("span", "na", s.unavailable));
    label.append(box, text);
    li.append(label);
    ul.append(li);
  }
  const dl = $("server-details");
  dl.replaceChildren();
  for (const [label, d] of Object.entries(state.details)) {
    dl.append(el("dt", null, label), el("dd", null, `${d.protocol} · skills ext: ${d.skills_extension ? "yes" : "no"} · ${d.tools.length} tools`));
  }
  const ps = $("pill-servers");
  ps.textContent = state.connected.length ? "Connected: " + state.connected.join(", ") : "Not connected";
  ps.className = "pill " + (state.connected.length ? "ok" : "quiet");
  $("pill-skills").textContent = state.skills.length + " skills";
  const pr = $("pill-rejected");
  pr.textContent = state.rejected.length + " rejected";
  pr.className = "pill " + (state.rejected.length ? "bad" : "quiet");
}

function renderCatalog() {
  const tb = $("skills");
  tb.replaceChildren();
  if (!state.skills.length) {
    const tr = el("tr"); const td = el("td", "help", "Connect a server to see its skills."); td.colSpan = 5; tr.append(td); tb.append(tr);
  }
  for (const s of state.skills) {
    const tr = el("tr");
    const name = el("td"); name.append(el("b", null, s.name), el("br"), el("span", "mono help", s.uri));
    const view = el("button", "ghost", "View");
    view.onclick = () => openViewer(s, null);
    const act = el("td"); act.append(view);
    tr.append(el("td", "mono", s.server), name, el("td", null, s.description), el("td", "mono", `${s.files.length} files · ${s.bytes} B`), act);
    tb.append(tr);
  }
  const rb = $("rejected");
  rb.replaceChildren();
  if (!state.rejected.length) {
    const tr = el("tr"); const td = el("td", "help", "Nothing rejected."); td.colSpan = 4; tr.append(td); rb.append(tr);
  }
  for (const r of state.rejected) {
    const tr = el("tr");
    tr.append(el("td", "mono", r.server), el("td", "mono", r.uri || "(no uri)"), el("td", "reason", r.reason), el("td", "help", r.detail));
    rb.append(tr);
  }
}

$("connect").onclick = async () => {
  const servers = [...document.querySelectorAll("#servers input:checked")].map((b) => b.value);
  $("connect").disabled = true;
  try { await api("/api/connect", { servers }); } catch (e) { alert(e.message); }
  $("connect").disabled = false;
  refresh();
};

// ── skill viewer: exactly what the model would receive ─────────────────────
async function openViewer(skill, file) {
  $("viewer-title").textContent = skill.name + (file ? " / " + file : "");
  $("viewer-sub").textContent = `${skill.server} · ${skill.uri} · this is the exact text the model receives`;
  const files = $("viewer-files");
  files.replaceChildren();
  for (const f of skill.files) {
    const b = el("button", f === (file || "SKILL.md") ? "active" : null, f);
    b.onclick = () => openViewer(skill, f === "SKILL.md" ? null : f);
    files.append(b);
  }
  $("viewer-body").textContent = "Loading…";
  if (!$("viewer").open) $("viewer").showModal();
  try {
    const out = await api("/api/view", { server: skill.server, uri: skill.uri, file });
    $("viewer-body").textContent = out.text;
  } catch (e) { $("viewer-body").textContent = e.message; }
}
$("viewer-close").onclick = () => $("viewer").close();

// ── conversation ───────────────────────────────────────────────────────────
for (const p of PRESETS) {
  const b = el("button", null, p);
  b.type = "button";
  b.onclick = () => { $("question").value = p; };
  $("presets").append(b);
}

$("ask").onclick = async () => {
  try {
    await api("/api/chat", { question: $("question").value, llm: $("llm").value, model: $("model").value, autoApproveSkills: $("auto-skills").checked });
    showTab("conversation");
  } catch (e) { alert(e.message); }
  refresh();
};
$("clear").onclick = async () => { await api("/api/clear", {}); refresh(); };

const LABEL = { user: "you", tool: "tool", result: "result", refused: "refused", approval: "approval", decision: "decision", answer: "answer", warning: "warning", step: "step", lab: "lab" };

function addEvent(ev) {
  if (ev.kind === "telemetry") return addTelemetry(ev);
  const list = $("timeline");
  list.querySelector(".empty")?.remove();
  const li = el("li", "ev " + ev.kind);
  const head = el("div", "head");
  head.append(el("span", "kind", LABEL[ev.kind] || ev.kind), el("span", "title", ev.title), el("span", "time", new Date(ev.at * 1000).toLocaleTimeString()));
  li.append(head);
  if (ev.text) li.append(el("div", "text", ev.text));
  const d = ev.data || {};
  if (ev.kind === "approval") {
    const actions = el("div", "actions");
    actions.id = "act-" + d.approvalId;
    const yes = el("button", "approve", "Approve");
    const no = el("button", null, "Decline");
    const decide = async (approved) => {
      yes.disabled = no.disabled = true;
      try { await api("/api/approvals/" + encodeURIComponent(d.approvalId), { approved }); } catch (e) { alert(e.message); }
    };
    yes.onclick = () => decide(true);
    no.onclick = () => decide(false);
    actions.append(yes, no);
    li.append(actions);
    if (!params.has("snapshot")) showTab("conversation");
  }
  if (ev.kind === "decision") document.querySelectorAll("#act-" + CSS.escape(d.approvalId) + " button").forEach((b) => (b.disabled = true));
  if (ev.kind === "answer" && d.seconds) li.append(el("div", "help", `${d.model} · ${d.seconds} s · ${d.usage}`));
  if (ev.kind === "lab") renderLab(d.results);
  if (ev.kind === "answer" || ev.kind === "warning" || ev.kind === "step") refresh();
  list.append(li);
  if (!params.has("snapshot")) li.scrollIntoView({ block: "end" });
}

function addTelemetry(ev) {
  const d = ev.data || {};
  const bad = /rejected|refused|blocked|failed|revoked/.test(ev.title);
  const li = el("li", bad ? "bad" : null);
  li.append(el("b", null, ev.title), document.createTextNode("  " + JSON.stringify(Object.fromEntries(Object.entries(d).filter(([k]) => k !== "event")))));
  $("telemetry").prepend(li);
  $("telemetry-count").textContent = $("telemetry").children.length;
}

// ── attack lab ─────────────────────────────────────────────────────────────
function renderLab(results) {
  const tb = $("lab");
  tb.replaceChildren();
  const passed = results.filter((r) => r.passed).length;
  $("lab-summary").textContent = `${passed}/${results.length} passed`;
  $("lab-summary").className = "lab-summary " + (passed === results.length ? "pass" : "fail");
  for (const r of results) {
    const tr = el("tr");
    tr.append(el("td", r.passed ? "pass" : "fail", r.passed ? "✓" : "✗"), el("td", "mono", r.case), el("td", null, r.attack),
      el("td", "mono", r.stage), el("td", "mono", r.expected), el("td", r.passed ? "mono" : "reason", r.actual));
    tb.append(tr);
  }
}

$("run-lab").onclick = async () => {
  $("run-lab").disabled = true;
  $("lab-summary").textContent = "running…";
  try { renderLab((await api("/api/lab", {})).results); } catch (e) { alert(e.message); }
  $("run-lab").disabled = false;
  refresh();
};

// ── live events ────────────────────────────────────────────────────────────
function connectEvents() {
  const src = new EventSource("/api/events");
  src.onmessage = (m) => {
    const ev = JSON.parse(m.data);
    if (ev.kind === "reset") {
      $("timeline").replaceChildren(el("li", "empty", "Conversation cleared."));
      return;
    }
    addEvent(ev);
  };
  src.onerror = () => { src.close(); setTimeout(connectEvents, 2000); };
}

refresh().then(() => {
  // ?view=<server>|<skill uri>[|<file>] opens the viewer directly (used for screenshots and links).
  const view = params.get("view");
  if (!view) return;
  const [server, uri, file] = view.split("|");
  const skill = state.skills.find((s) => s.server === server && s.uri === uri);
  if (skill) openViewer(skill, file || null);
});
if (params.get("tab")) showTab(params.get("tab"));
if (params.has("snapshot")) {
  api("/api/timeline").then((events) => events.forEach(addEvent));
} else {
  connectEvents();
}
