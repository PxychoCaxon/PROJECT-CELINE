const $ = (s) => document.querySelector(s),
  all = (s) => [...document.querySelectorAll(s)];
const esc = (s) =>
  String(s ?? "").replace(
    /[&<>"']/g,
    (c) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[
        c
      ],
  );
const title = (s) =>
  String(s ?? "")
    .replace(/[_.]/g, " ")
    .replace(/^./, (x) => x.toUpperCase());
const mono = (s) => `<code>${esc(s)}</code>`;
const paths = {
  Overview: "M3 3h7v7H3z M14 3h7v7h-7z M3 14h7v7H3z M14 14h7v7h-7z",
  Cognition: "M12 3a9 9 0 1 0 9 9 M12 7a5 5 0 1 0 5 5 M12 12l9-9 M16 3h5v5",
  Processes: "M3 3h6v6H3z M15 15h6v6h-6z M6 9v9h9 M9 6h9v5",
  Memory: "M2 7l10-5 10 5-10 5z M2 12l10 5 10-5 M2 17l10 5 10-5",
  Curiosity: "M12 2a10 10 0 1 0 .1 0 M17 7l-3 7-7 3 3-7z",
  Intentions: "M5 22V3 M5 4q4-3 8 0t8 0v10q-4 3-8 0t-8 0",
  World: "M12 2a10 10 0 1 0 .1 0 M12 2q-9 10 0 20 9-10 0-20 M2 12h20",
  Development: "M3 20V4 M3 20h18 M6 15l5-6 4 3 6-8",
  Communications: "M4 4h16v13H9l-5 4z M8 9h8 M8 13h5",
  Artifacts: "M12 2l9 5v10l-9 5-9-5V7z M3 7l9 5 9-5 M12 12v10",
  Diagnostics: "M2 12h5l3-9 4 18 3-9h5",
  Configuration: "M3 7h5m4 0h9M3 17h10m4 0h4 M8 5h4v4H8z M13 15h4v4h-4z",
  Ledger: "M5 3h15v18H5z M9 3v18 M13 8h4 M13 12h4",
  Search: "M10 3a7 7 0 1 0 .1 0 M15 15l6 6",
  Menu: "M3 4h18v16H3z M9 4v16",
  Privacy: "M2 12q10-16 20 0-10 16-20 0 M3 3l18 18",
  Clock: "M12 2a10 10 0 1 0 .1 0 M12 6v6l4 2",
  Warn: "M12 3L2 21h20z M12 9v5m0 3v.3",
  Go: "M5 12h14m-6-6 6 6-6 6",
  Expand: "M3 9V3h6 M15 3h6v6 M21 15v6h-6 M9 21H3v-6",
};
const icon = (k, x = 0, y = 0, size = 18) =>
  `<svg aria-hidden="true" x="${x}" y="${y}" width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-linecap="round" stroke-linejoin="round" stroke-width="1.55"><path d="${paths[k]}"/></svg>`;
const logo = `<svg viewBox="0 0 40 40" width="33" height="33" aria-hidden="true" fill="none" stroke="currentColor">${Array.from({ length: 8 }, (_, i) => `<ellipse cx="20" cy="20" rx="7" ry="18" transform="rotate(${i * 22.5} 20 20)"/>`).join("")}</svg>`;
const groups = {
  Observation: ["Overview", "Cognition", "Processes", "Ledger"],
  "Knowledge & motivation": ["Memory", "Curiosity", "Intentions"],
  "Persistent world": ["World", "Development", "Communications", "Artifacts"],
  System: ["Diagnostics", "Configuration"],
};
const pages = Object.values(groups).flat();
const nav = (page, tab = "", label = tab || page) =>
  `<a href="#${page}/${encodeURIComponent(tab)}">${esc(label)}</a>`;
const button = (action, label, text = label) =>
  `<button type="button" data-act="${esc(action)}" title="${esc(label)}" aria-label="${esc(label)}">${text}</button>`;
const record = (table, key, label) =>
  `<a class="record" href="#${cat[table].page}/${table}/${encodeURIComponent(JSON.stringify(key.map(String)))}">${label}</a>`;
const idLink = (t, k, label) => (k != null ? record(t, [k], esc(label)) : "");
let token = "",
  mask = false,
  session,
  cat = {},
  snap = {},
  live = {},
  historyRuns = [],
  errors = [],
  online = false,
  db = false,
  conn,
  prev,
  epoch = 0,
  renderId = 0;
let page,
  tab,
  key,
  query = {},
  cursors = [],
  atlas = {},
  replay,
  step,
  trail = [],
  comparison,
  settingsCache;
const privateAccess = () => session.role === "owner";
const zone = () => live.health?.zone || session.health.zone;
const time = (v, short = false) =>
  v
    ? new Date(v).toLocaleString("en-GB", {
        timeZone: zone(),
        ...(short ? {} : { day: "2-digit", month: "short", year: "numeric" }),
        hour: "2-digit",
        minute: "2-digit",
        second: "2-digit",
      })
    : "—";
const fmt = (v) =>
  typeof v === "string" &&
  /^\d{4}-\d\d-\d\d[T ]\d\d:\d\d:\d\d/.test(v) &&
  Number.isFinite(Date.parse(v))
    ? time(v)
    : typeof v === "object" && v !== null
      ? JSON.stringify(v, null, 2)
      : String(v ?? "Unavailable");
const headers = () => ({
  Authorization: "Bearer " + token,
  "Content-Type": "application/json",
  "X-Privacy": mask ? "1" : "0",
});
async function api(op, q = {}) {
  const e = epoch;
  const res = await fetch("/api/v1/" + op, {
    method: "POST",
    headers: headers(),
    body: JSON.stringify(q),
    cache: "no-store",
  });
  if (!res.ok)
    throw Error(
      {
        401: "Access denied. Check your instance key.",
        403: "This key does not grant access.",
        404: "This source is no longer retained.",
        413: "Result too large. Narrow your filters.",
        429: "Request limit reached. Try again shortly.",
        503: "Database unavailable or query timed out.",
      }[res.status] || "Unable to load this selection.",
    );
  const data = await (op === "asset" && q.format === "png"
    ? res.blob()
    : res.json());
  if (e !== epoch) throw Error("Session changed");
  return data;
}
function login() {
  $("#root").innerHTML =
    `<main class="login"><form id="login">${logo}<h1>CELINE</h1><p>Connect to your local instance</p><label>Access key<input name="key" type="password" required autocomplete="off" autofocus></label><button class="primary">Connect ${icon("Go")}</button><p role="alert"></p><details><summary>First connection</summary>Set CELINE_OBSERVATORY_OWNER in .env to a unique random key of at least 24 characters. Recreate the gateway, then enter the key here. Keys stay in this tab until reload.</details></form></main>`;
  $("#login").onsubmit = async (e) => {
    e.preventDefault();
    token = e.target.elements.key.value;
    try {
      await start();
    } catch (err) {
      token = "";
      login();
      $("[role=alert]").textContent = err.message;
    }
  };
}
function clearSession() {
  clearTimeout(timer);
  timer = null;
  exportData = null;
  epoch++;
  conn?.abort();
  online = false;
  db = false;
  settingsCache = undefined;
  snap = {};
  live = {};
  errors = [];
  historyRuns = [];
  replay = null;
  comparison = null;
  trail = [];
  query = {};
  cursors = [];
  all("dialog").forEach((d) => {
    d.close();
    d.replaceChildren();
  });
  $("#root").replaceChildren();
}
async function start() {
  clearSession();
  session = await api("session");
  cat = session.catalog;
  $("#root").innerHTML =
    `<aside><div class="brand">${logo}<b>CELINE</b></div><nav>${Object.entries(
      groups,
    )
      .map(
        ([g, names]) =>
          `<small>${g}</small>${names.map((p) => `<a href="#${p}" title="${p}">${icon(p)}<span>${p}</span></a>`).join("")}`,
      )
      .join(
        "",
      )}</nav><footer>${button("mask", "Presentation masking", icon("Privacy") + `<span>${mask ? "Masked" : "Privacy mode"}</span>`)}${button("logout", "Disconnect", "<span>Disconnect</span> →")}</footer></aside>
 <div class="body"><header>${button("menu", "Toggle sidebar", icon("Menu"))}<b id="crumb"></b><div class="spacer"></div>${button("search", "Search", icon("Search") + "<span>Search</span><kbd>Ctrl K</kbd>")}<div id="status"></div>${button("alerts", "Diagnostics", icon("Warn"))}${button("mask", "Toggle privacy", icon("Privacy"))}</header><main id="main"></main></div>`;
  try {
    prev = privateAccess() ? localStorage.getItem("celine.since") : null;
  } catch {
    prev = null;
  }
  await refresh();
  route();
  stream(epoch);
}
async function refresh() {
  const e = epoch;
  try {
    snap = await api("snapshot");
    db = true;
    if (privateAccess()) {
      try {
        localStorage.setItem("celine.since", new Date().toISOString());
      } catch {}
    }
  } catch {
    if (epoch === e) {
      snap = {};
      db = false;
    }
  }
}
function status() {
  if (!$("#status")) return;
  const h = live.health || session.health;
  $("#status").innerHTML =
    `<span class="clock">${icon("Clock")} ${time(snap.cursor, true)} · ${esc(zone())}</span><span class="${online ? "ok" : "warn"}">● ${online ? "Live" : "Stale"}</span>${mask ? badge("Masked") : ""}`;
  const alert = $("[data-act=alerts]");
  alert.classList.toggle(
    "warn",
    !!h.warnings || !h.discord || !h.scheduler || !db,
  );
  alert.title = `${h.warnings} retained warnings · ${db ? "Database connected" : "Database unavailable"}`;
}
async function stream(e) {
  while (epoch === e) {
    conn = new AbortController();
    let timeout;
    try {
      const r = await fetch("/api/v1/live", {
        headers: {
          ...headers(),
          ...(live.instance
            ? { "Last-Event-ID": live.instance + "-" + live.revision }
            : {}),
        },
        signal: conn.signal,
      });
      if (!r.ok) throw Error();
      const reader = r.body.pipeThrough(new TextDecoderStream()).getReader();
      let buffer = "";
      while (epoch === e) {
        clearTimeout(timeout);
        const signal = conn;
        timeout = setTimeout(() => signal.abort(), 16000);
        const { value, done } = await reader.read();
        if (done || epoch !== e) break;
        buffer += value;
        const chunks = buffer.split("\n\n");
        buffer = chunks.pop();
        for (const part of chunks) {
          const next = JSON.parse(part.split("\ndata: ")[1]);
          if (
            live.instance &&
            (next.invalidation !== live.invalidation ||
              live.instance !== next.instance)
          ) {
            await start();
            return;
          }
          if (next.reset) {
            historyRuns = [];
            errors = [];
          }
          historyRuns = [
            ...new Map(
              [...next.runs, ...historyRuns].map((r) => [r.id, r]),
            ).values(),
          ].slice(0, 80);
          errors = next.errors || errors;
          live = next;
          online = true;
          if ((next.reset && snap.last == null) || next.runs.length || !db)
            queueRefresh(e);
          status();
          updateLive();
        }
      }
    } catch {
    } finally {
      clearTimeout(timeout);
    }
    if (epoch !== e) return;
    online = false;
    status();
    updateLive();
    await new Promise((r) => setTimeout(r, 2500));
  }
}
let timer;
function queueRefresh(e) {
  if (timer) return;
  timer = setTimeout(async () => {
    timer = null;
    if (e !== epoch) return;
    await refresh();
    if (e !== epoch) return;
    status();
    updateLive();
    if (
      !key &&
      $("#results") &&
      !cursors.length &&
      !Object.keys(query).length &&
      !document.hidden &&
      ["Ledger", "Cognition", "Intentions", "Communications"].includes(page)
    )
      loadRows(true);
  }, 350);
}
function route() {
  if (!$("#main")) return;
  const pieces = location.hash.slice(1).split("/");
  page = pages.includes(pieces[0]) ? pieces[0] : "Overview";
  try {
    tab = decodeURIComponent(pieces[1] || "");
    key = pieces[2] ? JSON.parse(decodeURIComponent(pieces[2])) : null;
  } catch {
    tab = "";
    key = null;
  }
  if (!Object.hasOwn(cat, tab) && tab in Object.prototype) tab = "";
  if (!Array.isArray(key) || !cat[tab] || cat[tab].page !== page) key = null;
  if (!key) trail = [];
  query = {};
  cursors = [];
  replay = null;
  document.body.classList.remove("open");
  $("#crumb").textContent = page;
  document.title = page + " · CELINE";
  all("nav a").forEach((a) => a.classList.toggle("selected", a.title === page));
  all("dialog").forEach((d) => d.close());
  status();
  render();
  if (key) inspectRecord();
}
window.onhashchange = route;
const panel = (name, content, extra = "") =>
  `<section><div class="heading"><h2>${name}</h2>${extra}</div>${content}</section>`;
const empty = (text) => `<p class="empty">${esc(text)}</p>`;
const badge = (label, good) =>
  `<span class="tag ${good ? "ok" : ""}">${esc(label)}</span>`;
const heading = (name, desc = "", tools = "") =>
  `<div class="heading"><div><h1>${esc(name)}</h1><p>${esc(desc)}</p></div>${tools}</div>`;
const fields = (obj) =>
  `<dl>${Object.entries(obj)
    .map(([k, v]) => `<dt>${esc(title(k))}</dt><dd>${esc(fmt(v))}</dd>`)
    .join("")}</dl>`;
const details = (label, content) =>
  `<details><summary>${esc(label)}</summary>${content}</details>`;
const raw = (obj) =>
  details(
    "Technical details",
    `<pre>${esc(JSON.stringify(obj, null, 2))}</pre>`,
  );
const tabs = (items) =>
  `<div class="tabs">${items.map(([id, label]) => `<a class="${tab === id ? "selected" : ""}" href="#${page}/${encodeURIComponent(id)}">${esc(label)}</a>`).join("")}</div>`;
function health() {
  const h = live.health || session.health;
  return `<div class="health">${Object.entries({
    World: !db ? "unknown" : snap.initialized ? "initialized" : "empty",
    PostgreSQL: db ? "connected" : "unavailable",
    Scheduler: h.scheduler ? "fresh" : "stale",
    Discord: h.discord ? "connected" : "offline",
    Voice: h.voice,
    Renderer: h.visual ? "enabled" : "disabled",
  })
    .map(
      ([k, v]) =>
        `<span>${k} <b class="${["connected", "fresh", "initialized"].includes(v) ? "ok" : ["offline", "unavailable", "stale"].includes(v) ? "warn" : ""}">${esc(v)}</b></span>`,
    )
    .join("")}</div>`;
}
const nodes = [
  [
    "World",
    142,
    112,
    "World",
    "activity",
    "Activities and commitments drive world progression.",
  ],
  [
    "Cognition",
    380,
    212,
    "Cognition",
    "cognitive_state",
    "Appraisals integrate events with attention, affect and scoped recall.",
  ],
  [
    "Memory",
    597,
    103,
    "Memory",
    "memory",
    "Retained facts and inferences support subsequent decisions.",
  ],
  [
    "Interests",
    378,
    44,
    "Curiosity",
    "interest",
    "Weighted topics influence discovery selection.",
  ],
  [
    "Research",
    576,
    216,
    "Curiosity",
    "research_question",
    "Open questions guide acquisition and goal review.",
  ],
  [
    "Experiences",
    615,
    343,
    "Curiosity",
    "experience",
    "Recorded outcomes can prompt interpretation and reflection.",
  ],
  [
    "Goals",
    414,
    390,
    "Intentions",
    "goal",
    "Goals organize evidence and progress toward review criteria.",
  ],
  [
    "Intentions",
    246,
    306,
    "Intentions",
    "intention",
    "Motivations become proposals subject to eligibility checks.",
  ],
  [
    "Communication",
    104,
    219,
    "Communications",
    "outbox",
    "Eligible messages enter durable delivery.",
  ],
  [
    "Institution",
    148,
    406,
    "World",
    "institutional_review",
    "Reviews allocate limited capacity for assessment offers.",
  ],
  [
    "Development",
    349,
    123,
    "Development",
    "development_revision",
    "Trial evidence revises domain estimates.",
  ],
];
function constellation() {
  const edges = [
    [0, 1],
    [0, 8],
    [0, 9],
    [0, 10],
    [1, 2],
    [1, 5],
    [1, 7],
    [1, 8],
    [2, 3],
    [2, 4],
    [2, 5],
    [3, 4],
    [4, 5],
    [4, 6],
    [5, 6],
    [5, 7],
    [6, 7],
    [7, 8],
    [9, 10],
    [10, 1],
    [8, 2],
  ];
  return `<div class="map"><svg viewBox="0 0 740 452" role="group" aria-label="Subsystem dependencies">
 <defs><pattern id="dots" width="19" height="19" patternUnits="userSpaceOnUse"><circle cx="2" cy="2" r=".85" fill="#293143"/></pattern></defs>
 <rect width="100%" height="100%" fill="url(#dots)"/>
 ${[68, 154, 218].map((r) => `<circle cx="380" cy="212" r="${r}" fill="none" stroke="#232c40" stroke-dasharray="3 7"/>`).join("")}
 ${edges
   .map(([a, b], i) => {
     let [, x, y] = nodes[a],
       [, u, v] = nodes[b];
     return `<path d="M${x} ${y}Q${(x + u) / 2 + (i % 2 ? 26 : -26)} ${(y + v) / 2 + (i % 3 ? 26 : -46)} ${u} ${v}" fill="none" stroke="#41526e"/>`;
   })
   .join("")}
 ${nodes
   .map(([name, x, y, p], i) => {
     let w = 54 + name.length * 8;
     return `<g data-act="node:${i}" tabindex="0" role="button" aria-label="${name}" transform="translate(${x},${y})"><rect x="${-w / 2}" y="-19" width="${w}" height="38" rx="19"/>${icon(p, 12 - w / 2, -9)}<text x="12" y="5" text-anchor="middle">${name}</text></g>`;
   })
   .join("")}</svg>
 <div class="maptools">${button("zoom:1.2", "Zoom in", "+")}${button("zoom:0.833333", "Zoom out", "−")}${button("fit", "Fit view", "Fit")}${button("expand", "Fullscreen", icon("Expand"))}</div></div>`;
}
function activity() {
  const a = snap.activity,
    w = snap.world,
    h = live.health || session.health;
  if (!a)
    return empty(
      db
        ? "No active simulation record. The heartbeat initializes world time."
        : "World data unavailable.",
    );
  const progress = Math.max(
    0,
    Math.min(
      1,
      (Date.parse(snap.cursor) - Date.parse(a.starts)) /
        (Date.parse(a.ends) - Date.parse(a.starts)),
    ),
  );
  return `<div class="activity"><div><small>Simulated activity</small><h2>${privateAccess() ? idLink("activity", a.id, title(a.kind)) : esc(title(a.kind))}</h2><p>${esc(a.reason)}</p></div><div><div class="heading">${mono(time(a.starts, true))}${mono(time(a.ends, true))}</div><progress value="${progress}" max="1"></progress><p>World cursor · ${time(snap.cursor)}</p></div><div><small>Discord projection</small><p>${esc(h.presence?.join(" · ") || "Unavailable")}</p>${a.commitment ? idLink("commitment", a.commitment, "Commitment") : ""} ${w?.paused_activity ? idLink("activity", w.paused_activity, "Paused activity") : ""}</div></div>`;
}
function runs() {
  return !online
    ? empty("Connection stale. Execution status unknown.")
    : live.active?.length
      ? live.active
          .map((r) =>
            nav(
              "Processes",
              r.process,
              `${title(r.process)} · ${r.status} · ${r.stage}`,
            ),
          )
          .join("<br>")
      : '<span class="muted">No observed worker stage running</span>';
}
function feed() {
  return snap.events?.length
    ? snap.events
        .slice(0, 7)
        .map((r) =>
          record(
            "event",
            [r.id],
            `<span class="pin"></span><div>${esc(eventLabel(r))}<br>${mono(time(r.at, true) + "   ·   #" + r.id)}</div>${icon("Go")}`,
          ),
        )
        .join("")
    : empty(
        privateAccess()
          ? "World transitions and decisions appear here as they are recorded."
          : "Private event details are hidden.",
      );
}
function overview() {
  return (
    heading(
      "Overview",
      "",
      button("guide", "Explore the system", "Guided tour  →"),
    ) +
    `<div id="activity">${activity()}</div>
 <div class="columns"><div>${panel("System constellation", constellation() + `<p class="foot">Select a subsystem to explore its dependencies. Lines show architecture.</p>`, badge("11 systems"))}</div>
 <div>${panel("Execution", '<div id="runs">' + runs() + "</div>", nav("Processes", "", "Inspect →"))}
 ${panel("Recent developments", '<div class="feed" id="feed">' + feed() + "</div>", nav("Ledger", "", "Ledger →"))}</div></div>
 <div id="health">${health()}</div><div id="digest"></div>`
  );
}
function updateLive() {
  for (const [id, fn] of Object.entries({
    activity,
    runs,
    feed,
    health,
    liveDetail: processLive,
    issues: diagnostics,
  })) {
    const el = $("#" + id);
    if (
      el &&
      !el.contains(document.activeElement) &&
      !el.querySelector("details[open]")
    ) {
      const html = fn();
      if (el.innerHTML !== html) el.innerHTML = html;
    }
  }
  if ($("#flow") && !replay && atlas[tab]) {
    const el = $("#flow"),
      run = online && live.active?.find((r) => matchesRun(r, tab));
    const stage = run ? run.id + run.stage : "idle";
    if (el.dataset.stage !== stage) {
      el.dataset.stage = stage;
      el.innerHTML = flow(tab);
    }
  }
}

const intro = {
  Cognition:
    "Scoped state and recorded appraisals. Affect decays with a 12-hour half-life. Working references expire after two days.",
  Memory:
    "Search retained evidence or follow an explicit association. Superseded records can remain in history.",
  Curiosity:
    "Follow a question from its origin through evidence and interpretation.",
  Intentions:
    "Inspect motivations, eligibility at the last evaluation and recorded outcomes.",
  World:
    "Explore the simulated calendar, observations and institutional decisions.",
  Development:
    "Compare estimates against independent trials within each domain.",
  Communications:
    "Inspect delivery, conversational expectations and authorized voice sessions.",
  Artifacts: "Retained drawings, revisions and renderer outcomes.",
  Ledger:
    "Retained developments by record time. Mutable records show their latest recorded value.",
  Diagnostics: "Gateway health, worker history and durable queues.",
  Configuration:
    "Effective runtime values. Edit the indicated source and recreate the gateway to apply changes.",
};
const specials = {
  Cognition: { reflection: ["event", "Reflection jobs"] },
  Curiosity: {
    open: ["research_question", "Open questions"],
    ask: ["intention", "Participant questions"],
    expectations: ["conversation_thread", "Expectations"],
    followup: ["assessment_followup", "Assessment follow-ups"],
  },
  Intentions: { deferred: ["intention", "Deferred"] },
  Diagnostics: {
    health: ["", "Health"],
    jobs: ["event", "Scheduled jobs"],
    pending: ["inbound", "Inbox"],
    delivery: ["outbox", "Delivery"],
    backlog: ["cognitive_event", "Cognitive queue"],
    coverage: ["", "Data coverage"],
  },
  Ledger: { changes: ["", "Developments"] },
};
const labels = {
  memory_link: "Association atlas",
  memory_provenance: "Source records",
  memory_abstraction: "Mechanisms",
  epistemic_proposition: "Propositions",
  epistemic_evidence: "Evidence assessments",
  epistemic_revision: "Belief revisions",
  belief_exposure: "Delivered claims",
  investigation_attempt: "Investigation attempts",
  decision_trace: "Decision laboratory",
  activity: "Timeline",
  visual_artifact: "Gallery",
  cognitive_transition: "Transitions",
  intention: "Intentions",
  goal: "Goals",
  media_stage: "Pipeline",
  event: "Event journal",
  media_item: "Discoveries",
};
const primary = {
  memory: "fact",
  epistemic_proposition: "claim",
  epistemic_evidence: "assessment",
  epistemic_revision: "status",
  belief_exposure: "claim",
  investigation_attempt: "outcome",
  memory_provenance: "record_key",
  memory_abstraction: "mapping",
  research_question: "question",
  goal: "description",
  intention: "motivation",
  research_evidence: "interpretation",
  visual_artifact: "title",
  visual_revision: "summary",
  media_item: "title",
  experience: "kind",
  decision_trace: "selected",
  cognitive_transition: "action",
  conversation_thread: "summary",
  inbound: "body",
  outbox: "reason",
  interest: "topic",
  media_stage: "stage",
  world_observation: "subject",
  world_belief_revision: "proposition",
  development_revision: "domain",
  strategy_attempt: "domain",
  runtime_counter: "metric",
  daily_usage: "task",
  assessment_followup: "question",
  reflection_segment: "summary",
  discovery_motivation: "subject",
  intention_transition: "reason",
};
const table = () => specials[page]?.[tab]?.[0] ?? tab;
function summary(t, r) {
  const v =
    r[primary[t]] ||
    r.kind ||
    r.domain ||
    r.topic ||
    r.provider ||
    r.role ||
    r.relation ||
    r.source ||
    r._key.join(" · ") ||
    "Private state";
  return typeof v === "string" ? v.slice(0, 240) : fmt(v).slice(0, 240);
}
const pager = () =>
  `<div class="pager">${cursors.length ? button("back", "Previous page", "← Previous") : ""}${nextCursor ? button("next", "Next page", "Older records →") : ""}</div>`;
let nextCursor, exportData;
function download(value, name = "celine.json") {
  const a = document.createElement("a");
  a.href = URL.createObjectURL(
    new Blob([JSON.stringify(value, null, 2)], { type: "application/json" }),
  );
  a.download = name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
}
function filter(t) {
  const options = (list) =>
    list
      .map((k) => `<option value="${esc(k)}">${esc(title(k))}</option>`)
      .join("");
  return `<form id="filters"><input name="q" aria-label="Search records" placeholder="Search records or IDs" maxlength="128">
 ${!t ? `<select name="page" aria-label="Subsystem"><option value="">All subsystems</option>${options([...new Set(Object.values(cat).map((x) => x.page))])}</select>` : ""}
 ${!t || cat[t].when ? '<label>From <input type="date" name="from"></label><label>Before <input type="date" name="to"></label> UTC' : ""}
 ${!t || t === "memory" ? `<input name="minimum" type="number" step=".01" min="0" max="1" placeholder="Min. score" aria-label="Minimum significance, salience or importance">` : ""}
 ${t === "memory" ? `<input name="concept" placeholder="Concept" aria-label="Concept"><input name="neighbor" type="number" placeholder="Linked ID" aria-label="Linked ID"><select name="review" aria-label="Review"><option value="">All reviews</option><option value="confirmed">Confirmed</option><option value="due">Due</option></select>` : ""}
 ${t ? `<select name="field" aria-label="Exact field"><option value="">Exact field</option>${options(cat[t].fields)}</select><input name="value" aria-label="Exact value" placeholder="Value">` : ""}
 <button>Apply</button>${button("reset", "Reset")}${button("export", "Export this page", "JSON ↓")}</form>`;
}
function list(rows) {
  return rows
    .map((r) =>
      record(
        r.source,
        r._key,
        `<div>${mono(time(r.at))}<strong>${esc(title(r.title))}</strong></div>${badge(title(r.source))}${icon("Go")}`,
      ),
    )
    .join("");
}
function cards(t, rows) {
  if (t === "memory_link")
    return `<div class="associations">${rows.map((r) => `<div>${idLink("memory", r.earlier, "Memory " + r.earlier)}<span>── ${record(t, r._key, esc(r.relation))} · ${esc(r.confidence)} ──</span>${idLink("memory", r.later, "Memory " + r.later)}</div>`).join("")}</div>`;
  return `<div class="cards ${t}">${rows
    .map((r) => {
      const state = typeof r.state === "string" ? r.state : r.status;
      const top = [
        r.category,
        r.author != null
          ? r.author
            ? `Participant ${r.author} · ${r.channel}`
            : "Private"
          : null,
        r.provider,
        r.stage && r.outcome,
        t === "memory" ? (r.inferred ? "Inferred" : "Recorded") : null,
      ].filter(Boolean);
      const points = [
        "last_reason",
        "reason",
        "topic",
        "next_action",
        "interpretation",
        "expectation",
        "unresolved",
        "effort",
        "attempts",
        "independent_trials",
        "progress",
        "weight",
        "depth",
        "salience",
        "priority",
        "utility",
        "threshold",
        "confidence",
        "importance",
        "calls",
        "failures",
        "milliseconds",
        "total",
        "performance",
        "previous",
        "estimate",
        "prior",
        "delta",
        "retry_at",
        "review_at",
        "due",
        "ends",
        "earliest_at",
        "error",
        "version",
      ].filter(
        (k) => r[k] != null && k !== primary[t] && typeof r[k] !== "object",
      );
      const rev =
        t === "visual_artifact"
          ? r.current_revision
          : t === "visual_revision"
            ? r.id
            : null;
      return record(
        t,
        r._key,
        `${rev ? `<img alt="Retained preview" data-preview="${esc(rev)}">` : ""}<div><div class="meta">${mono(cat[t].when ? time(r[cat[t].when]) : "#" + r._key.join(" · "))} ${state ? badge(state, state === "active" || state === "open" || state === "FULFILLED") : ""} ${top.map((k) => badge(k)).join(" ")}</div>
 <strong>${esc(summary(t, r))}</strong>${t === "interest" ? `<progress max="1" value="${Number(r.weight)}"></progress>` : ""}
 ${points.length ? `<p>${points.map((k) => esc(`${title(k)} ${(typeof r[k] === "number" && !Number.isInteger(r[k]) ? r[k].toFixed(4) : fmt(r[k])).slice(0, 110)}`)).join("  ·  ")}</p>` : ""}
 ${t === "cognitive_state" || t === "world" ? stateSummary(r.state || r.needs || {}) : ""}</div>${icon("Go")}`,
      );
    })
    .join("")}</div>`;
}
async function previews() {
  for (const img of all("img[data-preview]")) {
    if (!img.isConnected) return;
    try {
      const url = URL.createObjectURL(
        await api("asset", {
          table: "visual_revision",
          id: img.dataset.preview,
          format: "png",
        }),
      );
      img.onload = img.onerror = () => URL.revokeObjectURL(url);
      img.src = url;
    } catch {
      img.replaceWith("Preview unavailable");
    }
  }
}
function temporal(t, rows) {
  if (t === "development_revision") return trends(rows);
  if (
    ![
      "activity",
      "commitment",
      "development_revision",
      "world_belief_revision",
      "strategy_attempt",
    ].includes(t)
  )
    return "";
  const timeline = ["activity", "commitment"].includes(t);
  if (!timeline)
    return details(
      "Evidence by domain or proposition",
      Object.entries(Object.groupBy(rows, (r) => r.domain || r.proposition))
        .map(
          ([k, group]) =>
            `<h3>${esc(k)}</h3>${group
              .slice()
              .reverse()
              .map((r) =>
                record(
                  t,
                  r._key,
                  `${mono(time(r[cat[t].when]))} ${esc(fmt(r.previous ?? r.prior ?? r.strategy))} → ${esc(fmt(r.estimate ?? r.performance))}`,
                ),
              )
              .join("")}`,
        )
        .join(""),
    );
  return `<div class="timeline">${rows
    .slice()
    .reverse()
    .map((r) =>
      record(
        t,
        r._key,
        `<div>${mono(time(r.starts))}<h3>${esc(title(r.kind))}</h3>${mono(time(r.ends, true))} ${badge(r.status)}</div>`,
      ),
    )
    .join("")}</div>`;
}
async function loadRows(background = false) {
  const target = $("#results"),
    t = table();
  if (!target) return;
  const id = ++renderId;
  const q = { ...query, table: t, cursor: cursors.at(-1) };
  if (specials[page]?.[tab] && t && tab !== "followup") q.view = tab;
  if (!background) target.innerHTML = empty("Reading retained records…");
  try {
    const data = await api(t ? "records" : "ledger", q);
    if (id !== renderId) return;
    exportData = { source: t || "ledger", filters: q, records: data.rows };
    nextCursor = data.cursor;
    const html =
      (data.rows.length
        ? t
          ? temporal(t, data.rows) + cards(t, data.rows)
          : list(data.rows)
        : empty(
            `No matching records. ${emptyHint[page] || "Adjust filters or return after the next recorded change."}`,
          )) + pager();
    if (
      !background ||
      (!target.contains(document.activeElement) &&
        !target.querySelector("details[open]") &&
        target.innerHTML !== html)
    ) {
      target.innerHTML = html;
      previews();
    }
  } catch (err) {
    target.innerHTML = empty(err.message);
  }
}
const emptyHint = {
  Memory: "Validated facts and reflection can form memories.",
  Cognition: "Appraisals appear after a cognitive event is processed.",
  Curiosity:
    "Interpreted discoveries and reflection can produce research questions.",
  Intentions: "A motivation needs supporting evidence before formation.",
  Artifacts: "Drawing requires visual capability and a retained revision.",
  Communications: "Authorized Discord interactions populate this history.",
  Development: "Completed trials can revise domain estimates.",
  World: "The scheduler advances the simulated world and settles activities.",
};
async function render() {
  const id = ++renderId,
    main = $("#main");
  main.innerHTML = empty("Loading…");
  exportData = null;
  try {
    if (page === "Overview") {
      main.innerHTML = overview();
      const digest = $("#digest");
      if (privateAccess() && prev) {
        const d = await api("ledger", { from: prev });
        digest.innerHTML = panel(
          "Since your last visit",
          list(d.rows) || empty("No retained developments since " + time(prev)),
          button("since", "Explore interval", "Explore →"),
        );
      } else
        digest.innerHTML = panel(
          "Start exploring",
          empty(
            "Select Cognition in the constellation to trace an appraisal. The next owner visit will show developments since this session.",
          ),
        );
      return;
    }
    if (page === "Processes") {
      atlas = (await import("/ui/atlas.js")).atlas;
      if (renderId !== id) return;
      main.innerHTML = processes();
      return;
    }
    if (!privateAccess() && page !== "Diagnostics") {
      main.innerHTML =
        heading(page) +
        empty(
          mask
            ? "Presentation masking is on. Turn it off to inspect records."
            : "An owner key is required for private history.",
        );
      return;
    }
    if (page === "Configuration") {
      settingsCache = await api("settings");
      if (id === renderId) configuration();
      return;
    }
    const options = [
      ...Object.entries(specials[page] || {}).map(([k, v]) => [k, v[1]]),
      ...Object.keys(cat)
        .filter((t) => cat[t].page === page)
        .map((t) => [t, labels[t] || title(t)]),
    ].filter(
      ([k]) =>
        privateAccess() ||
        k === "health" ||
        (session.role === "diagnostics" && cat[k]),
    );
    if (!options.some(([k]) => k === tab))
      tab =
        { Cognition: "cognitive_state", Intentions: "intention" }[page] ||
        options[0][0];
    main.innerHTML = heading(page, intro[page]) + tabs(options);
    if (tab === "health") {
      main.insertAdjacentHTML(
        "beforeend",
        '<div id="issues">' + diagnostics() + '</div><div id="ops"></div>',
      );
      if (session.role !== "view") await operations($("#ops"));
      return;
    }
    if (tab === "coverage") {
      main.insertAdjacentHTML(
        "beforeend",
        panel(
          "Data inventory",
          `<p>Exact counts on demand. Storage includes indexes. Times reflect the indicated field, where retained. JSON exports are scoped to a page.</p>${Object.entries(
            cat,
          )
            .map(
              ([k, v]) =>
                `<div class="inventory"><div>${nav(v.page, k, title(k))}<p>${esc(v.page)} · ${esc(retention(k,v.page))}</p></div> ${mono(v.when || "No time field")} ${button("count:" + k, "Measure", "Measure")}</div>`,
            )
            .join("")}`,
        ),
      );
      return;
    }
    main.insertAdjacentHTML(
      "beforeend",
      contextBlock(table()) +
        filter(table()) +
        '<section id="results"></section>',
    );
    $("#filters").onsubmit = (e) => {
      e.preventDefault();
      const { value, field, ...data } = Object.fromEntries(
        new FormData(e.target),
      );
      query = { ...data, match: field ? { [field]: value } : {} };
      cursors = [];
      loadRows();
    };
    await Promise.all([loadRows(), interests()]);
  } catch (err) {
    if (id === renderId) main.innerHTML = empty(err.message);
  }
}
function configuration() {
  const categories = [...new Set(settingsCache.map((r) => r.category))];
  if (!categories.includes(tab)) tab = "General";
  const rows = settingsCache.filter((r) => r.category === tab);
  exportData = rows;
  $("#main").innerHTML =
    heading(page, intro[page], button("export", "Export category", "JSON ↓")) +
    tabs(categories.map((k) => [k, k])) +
    panel(
      esc(tab),
      rows
        .map(
          (r) =>
            `<article><div>${mono(r.key)}<p>${esc([r.source,r.type,r.unit,r.restart?"Restart required":null].filter(Boolean).join(" · "))}</p></div><pre>${esc(fmt(r.value))}</pre></article>`,
        )
        .join(""),
    );
}
function retention(name,group){
  if(group==="Artifacts")return "Visual cleanup policy and delivery pins"
  if(name==="reflection_segment")return "Cleared on finalization"
  if(["cognitive_event","cognitive_transition"].includes(name))return "Processed history up to 90 days unless pinned"
  if(["world","interest","cognitive_state","conversation_thread","media_provider_health","feed_health"].includes(name))return "Latest stored state"
  if(["Memory","Communications","Intentions"].includes(group))return "Subject to participant erasure and source lifetime"
  return "Retained history subject to source lifetime"
}
function diagnostics() {
  const grouped = Object.groupBy(errors, (r) => r.name);
  return (
    health() +
    panel(
      "Warnings & errors",
      Object.entries(grouped)
        .map(([name, items]) =>
          details(
            `${title(name)} · ${items.length} · ${time(items[0].at)}`,
            items.map(fields).join(""),
          ),
        )
        .join("") ||
        empty(
          session.role === "view"
            ? "Diagnostic details require a diagnostics key."
            : "No captured errors this session.",
        ),
      mono("Latest 100 · since restart"),
    ) +
    panel(
      "Worker checks",
      Object.entries(live.workers || {})
        .map(
          ([k, w]) =>
            `<article>${nav("Processes", w.name, title(w.name))} ${mono(k)} ${badge(!online || Date.now() - Date.parse(w.checked) > Math.max(30000, 3000 * w.interval) ? "stale" : live.active.find((r) => r.worker == k)?.status || w.status)} ${mono(time(w.checked))}</article>`,
        )
        .join("") || empty("Waiting for worker checks."),
    )
  );
}

function matchesRun(r, k) {
  if (!atlas[k] || r.process === k) return true;
  const triggers = {
    reflection: ["reflection.run"],
    discovery: ["rss.read", "web.read", "youtube.read"],
    interpretation: ["experience.interpret"],
    goal: ["goal.review"],
    recall: ["recall"],
  };
  return r.stages.some((s) => triggers[k]?.includes(s.name));
}
function processLive() {
  const rows = [...(online ? live.active || [] : []), ...historyRuns].filter(
    (r) => matchesRun(r, tab),
  );
  return panel(
    "Observed executions",
    rows
      .map(
        (r) =>
          `<article>${nav("Processes", r.process, title(r.process))} ${mono(time(r.started, true))} ${badge(r.status, !r.finished)} ${mono((r.ms ?? Math.max(0, Date.parse(live.at) - Date.parse(r.started))).toFixed(1) + " ms")} ${r.finished ? button("replay:" + r.id, "Inspect execution", "Replay") : esc(r.stage)}</article>`,
      )
      .join("") ||
      empty("No matching executions retained. Empty queue checks are omitted."),
    badge(online ? "Live" : "Stale", online),
  );
}
function flow(k) {
  const stages = atlas[k][2].split("|");
  const run =
    replay || (online ? live.active?.find((r) => matchesRun(r, k)) : null);
  const seen = run?.stages.slice(0, replay ? step + 1 : undefined) || [];
  const now = seen.at(-1)?.name;
  return `<div class="map flow"><div class="track">${stages
    .map(
      (s, i) =>
        `<div>${s
          .split(" / ")
          .map((n) => {
            const name = n.replace("?", ""),
              hit = seen.find((a) => a.name === name);
            return `<button data-act="stage:${i}" class="${now === name ? (replay ? "past" : "running") : hit ? "past" : ""}">${esc(title(n))}${hit ? `<br>${mono("+" + hit.ms + " ms")}` : ""}</button>`;
          })
          .join("")}</div>`,
    )
    .join(
      "<span>→</span>",
    )}</div><div class="maptools">${button("zoom:1.15", "Zoom in", "+")}${button("zoom:0.87", "Zoom out", "−")}${button("fit", "Fit view", "Fit")}${button("expand", "Fullscreen", icon("Expand"))}</div></div>${run ? `<p>${replay ? "Replay" : "Observed"} · ${esc(now)} ${run.job ? idLink("event", run.job, "Job #" + run.job) : ""}</p>` : ""}`;
}
function processes() {
  const k = atlas[tab] ? tab : "";
  return (
    heading("Processes", "Runtime observation and process atlas · v1") +
    tabs([
      ["", "Live execution"],
      ["atlas", "Process atlas"],
      ...(k ? [[k, atlas[k][0]]] : []),
    ]) +
    `<div id="replay"></div>` +
    (k
      ? panel(
          atlas[k][0],
          `<p>${esc(atlas[k][3])}</p><div id="flow">${flow(k)}</div>${mono(atlas[k][1])}<p>? Conditional stage · stacked choices indicate alternatives. Unmarked stages have no observed entry.</p>`,
          nav(atlas[k][4], "", "Open " + atlas[k][4] + " →"),
        )
      : "") +
    (tab === "atlas" ? "" : `<div id="liveDetail">${processLive()}</div>`) +
    panel(
      "Process atlas",
      `<input type="search" id="atlasFilter" placeholder="Find a mechanism" aria-label="Filter processes"><div class="library">${Object.entries(
        atlas,
      )
        .map(
          ([id, v]) =>
            `<a href="#Processes/${id}">${icon(v[4])}<div>${esc(v[0])}<p>${esc(v[1])}</p></div>${icon("Go")}</a>`,
        )
        .join("")}</div>`,
    )
  );
}
function showReplay() {
  const r = replay;
  $("#replay").innerHTML = panel(
    "Execution replay",
    `<p>${mono(r.id)} · ${time(r.started)} · ${esc(r.status)} · ${r.ms} ms</p><input aria-label="Recorded stage" type="range" min="0" max="${r.stages.length - 1}" value="${step}" id="scrub"><div id="stage"></div>${raw(r)}`,
    button("stop", "Close replay"),
  );
  const show = () => {
    step = Number($("#scrub").value);
    const a = r.stages[step];
    $("#stage").textContent =
      `${step + 1} / ${r.stages.length}   ${a.name} · ${((r.stages[step + 1]?.ms ?? r.ms) - a.ms).toFixed(2)} ms until next boundary`;
    if ($("#flow")) $("#flow").innerHTML = flow(tab);
  };
  $("#scrub").oninput = show;
  show();
}
function modal(content, selector = "#inspect") {
  const d = $(selector);
  d.innerHTML = `<div class="close">${button("close", "Close", "×")}</div>${content}`;
  if (!d.open) d.showModal();
  return d;
}
let selection = 0;
async function inspectRecord() {
  const t = tab,
    selected = key,
    n = ++selection;
  if (!privateAccess() && cat[t]?.page !== "Diagnostics") return;
  const hash = location.hash;
  if (trail.at(-1) !== hash) {
    trail = trail.includes(hash)
      ? trail.slice(0, trail.indexOf(hash) + 1)
      : [...trail.slice(-7), hash];
    modal(empty("Loading evidence…"));
  }
  try {
    const data = await api("records", { table: t, key: selected });
    if (n !== selection || location.hash !== hash || !$("#inspect").open)
      return;
    const r = data.rows[0];
    if (!r) {
      modal(empty("Source unavailable. It may have been removed or expired."));
      return;
    }
    const previous =
      comparison?.table === t
        ? (await api("records", { table: t, key: comparison.key })).rows[0]
        : null;
    if (n !== selection || location.hash !== hash || !$("#inspect").open)
      return;
    const links = data.links
      .map(
        (l) =>
          `<div class="linkrow"><small>${esc(title(l.label))}</small>${l.keys.map((k) => record(l.table, k, esc(title(l.table) + " · " + k.join(" / ")) + (trail.some((x) => x.endsWith("/" + encodeURIComponent(JSON.stringify(k))) && x.includes("/" + l.table + "/")) ? " ↩" : ""))).join("") || empty("No retained target")}</div>`,
      )
      .join("");
    const compare = previous
      ? panel(
          "Changed fields",
          Object.keys(r)
            .filter((k) => fmt(previous[k]) !== fmt(r[k]))
            .map((k) => fields({ [k]: fmt(previous[k]) + " → " + fmt(r[k]) }))
            .join("") || empty("No differences"),
        )
      : "";
    const content =
      heading(title(t), selected.join(" · ") || "Private scope") +
      `<h3>${esc(summary(t, r))}</h3>` +
      highlight(t, r) +
      (t === "intention"
        ? panel(
            "Last recorded evaluation",
            fields({
              reason: r.last_reason,
              status: r.status,
              earliest: r.earliest_at,
              expires: r.expires_at,
            }),
          ) + empty("Current eligibility has not been recomputed.")
        : "") +
      (t === "visual_revision"
        ? `<img data-preview="${esc(r.id)}" alt="Revision preview">${button("scene", "Download editable scene")}`
        : "") +
      (t === "memory"
        ? badge(r.inferred ? "Inferred" : "Recorded") +
          ` ${button("neighbors", "Explore linked memories")}`
        : "") +
      `<div class="actions">${button("compare", "Compare with next " + title(t))}${button("recordexport", "Export JSON")}</div>` +
      compare +
      (t === "memory" ? '<div id="neighbors"></div>' : "") +
      (data.weights?.length
        ? panel(
            "Weight history",
            data.weights
              .map((w) =>
                record(
                  "event",
                  [w.id],
                  mono(
                    time(w.at) +
                      " · " +
                      (w.previous ?? "unknown") +
                      " → " +
                      w.weight,
                  ),
                ),
              )
              .join(""),
          )
        : "") +
      panel(
        "Causes & evidence",
        links ||
          empty(
            "No accessible direct links recorded. Correlation alone does not establish cause.",
          ),
      ) +
      fields(
        Object.fromEntries(
          Object.entries(r).filter(([k, v]) => k !== "_key" && v != null),
        ),
      ) +
      raw(r);
    const d = modal(content);
    d.querySelector("[data-act=compare]").onclick = () => {
      comparison = { table: t, key: r._key };
      dismiss(d);
    };
    d.querySelector("[data-act=recordexport]").onclick = () =>
      download({ table: t, record: r });
    if (t === "visual_revision") previews();
    if (t === "memory") await neighborhood(r.id, 1);
  } catch (err) {
    if (location.hash === hash && epoch && $("#inspect").open)
      modal(empty(err.message));
  }
}
function dismiss(d) {
  d.close();
  d.replaceChildren();
  if (d.id === "inspect" && key) location.hash = page + "/" + tab;
}
async function palette() {
  const d = modal(
    `<h2>Search CELINE</h2><form id="find"><input name="term" placeholder="Page, process or retained record" maxlength="100" aria-label="Search"><button>Search</button></form><div id="matches"></div>`,
    "#palette",
  );
  const input = d.querySelector("input");
  input.focus();
  atlas = (await import("/ui/atlas.js")).atlas;
  const find = () => {
    const term = input.value.trim().toLowerCase();
    $("#matches").innerHTML =
      pages
        .filter((p) => p.toLowerCase().includes(term))
        .map((p) => nav(p))
        .join("") +
      Object.entries(atlas)
        .filter(([, v]) => v[0].toLowerCase().includes(term))
        .map(([k, v]) => nav("Processes", k, v[0]))
        .join("");
  };
  input.oninput = find;
  find();
  $("#find").onsubmit = async (e) => {
    e.preventDefault();
    find();
    const term = input.value.trim(),
      target = $("#matches");
    if (!term || !privateAccess()) return;
    try {
      const data = await api("ledger", { global: true, q: term });
      const config = await api("settings");
      target.insertAdjacentHTML(
        "beforeend",
        config
          .filter((r) => r.key.toLowerCase().includes(term.toLowerCase()))
          .map((r) => nav("Configuration", r.category, r.key))
          .join("") +
          list(data.rows) +
          errors
            .filter((r) => r.name.includes(term))
            .map((r) => nav("Diagnostics", "health", r.name))
            .join(""),
      );
      if (!target.children.length)
        target.innerHTML = empty("No retained matches.");
    } catch (err) {
      target.insertAdjacentHTML("beforeend", empty(err.message));
    }
  };
}
document.addEventListener("input", (e) => {
  if (e.target.id === "atlasFilter")
    all(".library a").forEach(
      (a) =>
        (a.hidden = !a.textContent
          .toLowerCase()
          .includes(e.target.value.toLowerCase())),
    );
});
document.addEventListener("click", async (e) => {
  const a = e.target.closest("a");
  if (a) {
    if (a.closest("dialog")) a.closest("dialog").close();
    if (a.hash === location.hash) route();
    return;
  }
  const b = e.target.closest("[data-act]");
  if (!b) return;
  const [action, v] = b.dataset.act.split(":");
  try {
    switch (action) {
      case "menu":
        document.body.classList.toggle(innerWidth < 900 ? "open" : "compact");
        break;
      case "logout":
        clearSession();
        token = "";
        session = null;
        mask = false;
        location.hash = "";
        login();
        break;
      case "mask":
        mask = !mask;
        history.replaceState(null, "", location.pathname);
        await start();
        break;
      case "close":
        dismiss(b.closest("dialog"));
        break;
      case "search":
        await palette();
        break;
      case "alerts":
        location.hash = "Diagnostics";
        break;
      case "guide":
        modal(
          heading("Explore CELINE") +
            health() +
            `<p>Start with ${nav("World", "activity", "world time")}. Follow an activity into its supporting records, then inspect ${nav("Cognition", "cognitive_transition", "a transition")} and its memory references.</p><p>${nav("Processes", "atlas", "Process atlas")} explains mechanisms even when idle. ${nav("Ledger")} collects retained changes.</p><p>Live traces cover this gateway session only. Earlier records may lack stages or causal links.</p>`,
        );
        break;
      case "node": {
        const [name, , , p, t, desc] = nodes[v];
        const d = modal(
          heading(name, desc) +
            nav(p, t, "Open " + p + " →") +
            '<div id="recent"></div>',
        );
        if (privateAccess()) {
          const target = d.querySelector("#recent");
          const data = await api("records", { table: t });
          target.innerHTML =
            cards(t, data.rows.slice(0, 3)) || empty(emptyHint[p]);
        }
        break;
      }
      case "expand":
        if (document.fullscreenElement) await document.exitFullscreen();
        else await b.closest(".map").requestFullscreen();
        break;
      case "fit":
      case "zoom": {
        const map = b.closest(".map"),
          el = map.firstElementChild;
        map.dataset.zoom =
          action === "fit"
            ? 1
            : Math.max(
                0.5,
                Math.min(3, Number(map.dataset.zoom || 1) * Number(v)),
              );
        el.style.width = 100 * map.dataset.zoom + "%";
        if (el.classList.contains("track")) {
          el.style.zoom = map.dataset.zoom;
          el.style.width = "max-content";
        }
        break;
      }
      case "stage":
        modal(
          heading(atlas[tab][2].split("|")[v], atlas[tab][3]) +
            mono(atlas[tab][1]),
        );
        break;
      case "replay":
        replay = historyRuns.find((r) => r.id === v);
        step = 0;
        showReplay();
        break;
      case "stop":
        replay = null;
        render();
        break;
      case "next":
        cursors.push(nextCursor);
        await loadRows();
        $("#filters").scrollIntoView();
        break;
      case "back":
        cursors.pop();
        await loadRows();
        break;
      case "reset":
        query = {};
        cursors = [];
        render();
        break;
      case "export":
        if (exportData) download(exportData);
        break;
      case "count": {
        const result = await api("coverage", { table: v });
        b.replaceWith(
          `${result.records} records · ${result.bytes} B · ${time(result.earliest)} — ${time(result.latest)}`,
        );
        break;
      }
      case "depth":
        await neighborhood(key[0], Number(v));
        break;
      case "scene":
        download(
          await api("asset", {
            table: "visual_revision",
            id: key[0],
            format: "scene",
          }),
          "revision.excalidraw",
        );
        break;
      case "neighbors": {
        const k = key[0];
        dismiss($("#inspect"));
        setTimeout(() => {
          query = { neighbor: k };
          if ($("#filters")) {
            $("#filters").elements.neighbor.value = k;
            loadRows();
          }
        }, 80);
        break;
      }
      case "since":
        location.hash = "Ledger";
        setTimeout(() => {
          query = { from: prev };
          loadRows();
        }, 80);
        break;
    }
  } catch (err) {
    modal(empty(err.message));
  }
});
document.onkeydown = (e) => {
  if (!$("#main")) return;
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
    e.preventDefault();
    palette();
  }
  if (e.target.matches("g[role=button]") && ["Enter", " "].includes(e.key)) {
    e.preventDefault();
    e.target.dispatchEvent(new MouseEvent("click", { bubbles: true }));
  }
};
all("dialog").forEach(
  (d) =>
    (d.oncancel = (e) => {
      e.preventDefault();
      dismiss(d);
    }),
);
let drag;
document.onpointerdown = (e) => {
  const map = e.target.closest(".map");
  if (map && !e.target.closest("button,g"))
    drag = [map, e.clientX + map.scrollLeft, e.clientY + map.scrollTop];
};
document.onpointermove = (e) => {
  if (drag) {
    drag[0].scrollLeft = drag[1] - e.clientX;
    drag[0].scrollTop = drag[2] - e.clientY;
  }
};
document.onpointerup = document.onpointercancel = () => (drag = null);
login();
function eventLabel(r) {
  if (r.kind === "activity.started" && r.activity)
    return "Started " + r.activity;
  if (r.kind === "interest.updated") return "Interest revised · " + r.ref;
  if (r.kind === "delivery.sent") return "Message delivered";
  return title(r.kind) + (r.status !== "done" ? " · " + r.status : "");
}
function contextBlock(t) {
  const line = (k, v) =>
    `<div><small>${esc(title(k))}</small><progress max="1" value="${Number(v)}"></progress>${mono(Number(v).toFixed(2))}</div>`;
  if (t === "cognitive_state" && snap.world?.needs)
    return panel(
      "Modeled needs",
      `<div class="metrics">${Object.entries(snap.world.needs)
        .map(([k, v]) => line(k, v))
        .join("")}</div>`,
      nav("World", "world", "World state →"),
    );
  if (t === "research_question" && tab === "open")
    return panel(
      "Interest weights",
      '<div class="metrics" id="interests"></div>',
      nav("Curiosity", "interest", "All topics →"),
    );
  if (t === "intention")
    return panel(
      "Delivery policy",
      `<p>Inspect the last evaluation on a proposal, then follow its transition and outbox links for the recorded result.</p>`,
      nav("Processes", "outreach", "Eligibility →"),
    );
  if (t === "memory")
    return panel(
      "Recall & provenance",
      `<p>Follow a memory to its source or expand recorded links up to three steps. The transition journal retains selected memory IDs when enabled.</p>`,
      nav("Processes", "recall", "Ranking →"),
    );
  if (t === "visual_artifact")
    return panel(
      "Visual renderer",
      `<p>Existing revisions remain inspectable until cleanup. A pending, sending or uncertain delivery can pin its revision.</p>`,
      badge(live.health?.visual ? "Enabled" : "Disabled in this instance"),
    );
  if (t === "inbound")
    return panel(
      "Voice channel",
      `<p>Authorized voice turns share the direct-message pipeline. Session state and delivery outcomes are recorded separately.</p>`,
      badge(
        [live.health?.voice, live.health?.turn].filter(Boolean).join(" · ") ||
          "Unknown",
      ),
    );
  if (t === "development_revision")
    return panel(
      "Estimate revisions",
      `<p>Compare previous and updated estimates within one domain. An independent trial count distinguishes repeated evidence.</p>`,
      nav("Processes", "strategy", "Trial policy →"),
    );
  return "";
}
async function interests() {
  const el = $("#interests");
  if (!el) return;
  const { rows } = await api("records", { table: "interest" });
  el.innerHTML =
    rows
      .slice(0, 5)
      .map((r) =>
        record(
          "interest",
          r._key,
          `<div>${esc(r.topic)}<progress value="${Number(r.weight)}" max="1"></progress>${mono(Number(r.weight).toFixed(2))}</div>`,
        ),
      )
      .join("") || empty("No topics retained.");
}
async function operations(el) {
  const data = await api("operations");
  el.innerHTML =
    panel(
      "Queues & earliest due times",
      data.queues
        .map(
          (r) =>
            `<article><b>${esc(title(r.queue))}</b>${mono(r.total + " · " + time(r.earliest))}</article>`,
        )
        .join(""),
    ) +
    panel(
      "Model budgets",
      data.budgets
        .map(
          (r) =>
            `<article>${esc(title(r.group))}${mono(r.used + " / " + r.limit + " · " + Math.max(0, r.limit - r.used) + " remaining")}</article>`,
        )
        .join(""),
      mono(data.day),
    ) +
    panel(
      "Inference usage (UTC)",
      [
        ["Calls today", data.inference.calls_today],
        ["Failed attempts today", data.inference.failures_today],
        ["Reported tokens today", data.inference.tokens_today],
        ["Reported tokens this month", data.inference.tokens_month],
        ["Estimated USD today", data.inference.estimated_usd_today],
        ["Estimated USD this month", data.inference.estimated_usd_month],
        ["Reserved or estimated USD this month", data.inference.held_usd_month],
        ["Unconfirmed attempts this month", data.inference.unconfirmed_month],
        ["Available USD this month", data.inference.remaining_usd_month ?? "No paid limit"],
        ["Providers cooling down", data.runtime?.providers_in_cooldown?.join(", ") || "None"],
      ].map(([label, value]) => `<article>${esc(label)}${mono(value)}</article>`).join(""),
    );
}
async function neighborhood(id, depth) {
  const el = $("#neighbors");
  const { nodes, edges } = await api("neighbors", { id, depth });
  function node(k) {
    const n = nodes.find((n) => n.id === k);
    return record("memory", [k], esc(n?.topic || k));
  }
  el.innerHTML =
    `<div class="actions">Depth ${[1, 2, 3].map((n) => button("depth:" + n, "Expand " + n + " steps", String(n))).join("")}</div><p>At most 24 memories. Select a topic to change the center.</p>` +
    Object.entries(Object.groupBy(edges, (r) => r.depth))
      .map(
        ([step, rows]) =>
          `<h3>Step ${step}</h3><div class="branches">${rows.map((r) => `<article>${node(r.earlier)}${record("memory_link", [r.earlier, r.later, r.relation], esc(r.relation) + " · " + esc(r.confidence))}${node(r.later)}</article>`).join("")}</div>`,
      )
      .join("") +
    (edges.length ? "" : empty("No retained associations."));
}
function trends(rows) {
  const groups = Object.groupBy(rows, (r) => r.domain);
  return `<div class="trends">${Object.entries(groups)
    .map(([k, group]) => {
      group.reverse();
      const points = group.map((r, i) => [
        15 + (i * 265) / Math.max(1, group.length - 1),
        110 - 100 * r.estimate,
      ]);
      const r = group.at(-1),
        change = r.estimate - r.previous;
      return `<div><small>${esc(k)}</small>
  <svg viewBox="0 0 300 130" role="img" aria-label="Recorded estimates from zero to one, oldest to newest">
  <path d="M15 10H285M15 60H285M15 110H285" stroke="#273043" stroke-dasharray="4 5"/>
  <polyline points="${points.join(" ")}" fill="none" stroke="#9bacd8" stroke-width="2"/>
  ${points.map(([x, y], i) => `<circle cx="${x}" cy="${y}" r="3" fill="#bad2ff"><title>${esc(time(group[i].observed_at) + " · " + group[i].estimate.toFixed(4))}</title></circle>`).join("")}</svg>
  ${record("development_revision", r._key, `${mono(r.previous.toFixed(4) + " → " + r.estimate.toFixed(4))} ${badge(change > 0 ? "Increased" : change < 0 ? "Decreased" : "Unchanged")}`)}
  <p>${group.length} revisions on this page · ${Number(r.independent_trials)} independent trials at last point</p></div>`;
    })
    .join("")}</div>`;
}
function stateSummary(state) {
  return fields(
    Object.fromEntries(
      Object.entries(state).map(([k, v]) => [
        k,
        Array.isArray(v)
          ? `${v.length} retained`
          : typeof v === "object" && v !== null
            ? v.text ||
              Object.entries(v)
                .map(([a, b]) => `${title(a)} ${fmt(b)}`)
                .join(" · ")
            : v,
      ]),
    ),
  );
}
function highlight(t, r) {
  switch (t) {
    case "decision_trace":
      return panel(
        "Recorded choice",
        fields({
          preferred: r.preferred,
          selected: r.selected,
          reason: r.reason,
          utility: r.utility,
          threshold: r.threshold,
          eligibility: r.eligibility,
          blocks: r.blocks,
          model: r.model,
          validation: r.validation,
        }),
      );
    case "cognitive_transition":
      return (
        panel(
          "Applied changes",
          fields(r.changes || {}) || empty("No changed fields recorded."),
        ) + panel("Appraisal", fields(r.appraisal || {}))
      );
    case "research_question":
      return panel(
        "Investigation",
        fields({
          status: r.status,
          depth: r.depth,
          interpretation: r.interpretation,
          next_action: r.next_action,
        }),
      );
    case "goal":
      return panel(
        "Review",
        fields({
          motivation: r.motivation,
          progress: r.progress,
          criteria: r.criteria,
          review_at: r.review_at,
        }),
      );
    case "media_stage":
      return panel(
        "Provider evidence",
        fields({ stage: r.stage, outcome: r.outcome, detail: r.detail }),
      );
    default:
      return "";
  }
}
