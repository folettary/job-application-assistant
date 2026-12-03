// Tailor popup: save the job on this tab, or fill its application form from content she approved.
// She reviews every value here first. Nothing is ever submitted: the page script only sets field values.
const APP = "http://127.0.0.1:8765";
const API = APP + "/api/ext";
// Application systems that often sit inside a frame on a company's own careers page.
const ATS_HOST = /(greenhouse\.io|lever\.co|ashbyhq\.com|myworkdayjobs\.com|myworkdaysite\.com|icims\.com|smartrecruiters\.com|jobvite\.com|bamboohr\.com|workable\.com|governmentjobs\.com|schooljobs\.com|taleo\.net|successfactors\.(com|eu)|paylocity\.com|ultipro\.com|ukg\.net|adp\.com|recruitee\.com|breezy\.hr|applytojob\.com|teamtailor\.com|rippling\.com|dayforcehcm\.com|oraclecloud\.com|pinpointhq\.com)$/i;

const view = document.getElementById("view");
const state = { tab: null, jobs: [], jobId: null, fields: new Map(), plan: [], files: [], hasKey: false };

// ---------- small helpers ----------

function h(tag, attrs = {}, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === null || v === undefined || v === false) continue;
    if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (k === "class") el.className = v;
    else el.setAttribute(k, v === true ? "" : v);
  }
  for (const kid of kids.flat(Infinity)) if (kid !== null && kid !== undefined && kid !== false) el.append(kid);
  return el;
}

function show(...nodes) {
  view.replaceChildren(...nodes.flat(Infinity).filter(Boolean));
}

function busy(text) {
  show(h("p", { class: "muted center" }, h("span", { class: "spinner" }), text));
}

async function api(path, { method = "GET", body } = {}) {
  const r = await fetch(API + path, {
    method,
    headers: { "x-tailor": "1", ...(body ? { "content-type": "application/json" } : {}) },
    body: body ? JSON.stringify(body) : undefined,
  });
  let data = {};
  try { data = await r.json(); } catch (e) { /* not JSON */ }
  if (!r.ok) throw new Error(data.detail || `Tailor answered with an error (${r.status}).`);
  return data;
}

function openTailor(path = "") {
  chrome.tabs.create({ url: `${APP}/${path}` });
}

// ---------- talking to the page ----------

async function inject() {
  try {
    await chrome.scripting.executeScript({ target: { tabId: state.tab.id, allFrames: true }, files: ["content.js"] });
  } catch (e) {
    await chrome.scripting.executeScript({ target: { tabId: state.tab.id }, files: ["content.js"] });
  }
}

// Runs func(...args) in every frame Tailor can reach (or only frameIds). Returns [{frameId, result}].
async function inFrames(func, args = [], frameIds = null) {
  const target = frameIds ? { tabId: state.tab.id, frameIds } : { tabId: state.tab.id, allFrames: true };
  let res;
  try {
    res = await chrome.scripting.executeScript({ target, func, args });
  } catch (e) {
    if (frameIds) throw e;
    res = await chrome.scripting.executeScript({ target: { tabId: state.tab.id }, func, args });
  }
  return res.filter((r) => r.result !== undefined && r.result !== null);
}

async function framesNeedingPermission() {
  const [top] = await inFrames(() => window.__tailor ? window.__tailor.frameOrigins() : null, [], [0]).catch(() => []);
  const origins = (top?.result || []).filter((o) => ATS_HOST.test(new URL(o).hostname));
  const missing = [];
  for (const o of origins) {
    if (!(await chrome.permissions.contains({ origins: [o + "/*"] }))) missing.push(o);
  }
  return missing;
}

function frameNotice(missing) {
  if (!missing.length) return null;
  const host = new URL(missing[0]).hostname;
  return h("div", { class: "notice warn stack" },
    h("div", {}, `This application form is inside a box from ${host}. Chrome needs your OK before Tailor can read it.`),
    h("button", {
      class: "small",
      onclick: async () => {
        const ok = await chrome.permissions.request({ origins: missing.map((o) => o + "/*") });
        if (ok) home(); // the popup may close while Chrome asks; if so, just open Tailor again
      },
    }, `Allow Tailor on ${host}`),
  );
}

// ---------- screens ----------

function offline(err) {
  show(
    h("div", { class: "card stack" },
      h("h2", {}, "Tailor isn't running"),
      h("p", { class: "muted" }, "Start the Tailor app on this Mac, then try again. In Terminal:"),
      h("code", { style: "display:block;font-size:12px;background:var(--accent-soft);padding:8px;border-radius:8px" },
        "cd ~/StudioProjects/job-application-assistant && ./run.sh"),
      err ? h("p", { class: "muted", style: "font-size:11.5px" }, String(err.message || err)) : null,
      h("button", { class: "primary", onclick: start }, "Try again"),
    ),
  );
}

function jobPicker() {
  const sel = h("select", {
    onchange: (e) => { state.jobId = e.target.value ? Number(e.target.value) : null; home(); },
  },
  h("option", { value: "" }, state.jobs.length ? "Pick one of your saved jobs…" : "No saved jobs yet"),
  state.jobs.map((j) => h("option", { value: j.id, selected: j.id === state.jobId }, `${j.title || "Untitled job"}${j.company ? " · " + j.company : ""}`)),
  );
  return sel;
}

function approvedCount(job) {
  return Object.values(job?.drafts || {}).filter((s) => s === "approved").length;
}

async function home(message) {
  const job = state.jobs.find((j) => j.id === state.jobId);
  const missing = await framesNeedingPermission().catch(() => []);
  const parts = [];
  if (message) parts.push(message);
  parts.push(frameNotice(missing));

  if (job) {
    const n = approvedCount(job);
    const onOtherPage = job.id !== state.matchedId; // she picked this job while on some other page
    const hasLink = onOtherPage && /^https?:\/\//.test(job.url || "");
    parts.push(h("div", { class: "card stack" },
      h("div", {}, h("span", { class: "chip" }, onOtherPage ? "Selected job" : "This page is for")),
      h("h2", {}, `${job.title || "Untitled job"}${job.company ? " at " + job.company : ""}`),
      h("div", { class: "muted" }, n === 3 ? "Resume, letter and answers are approved." : n ? `${n} of 3 approved. Only approved items are used.` : "Approve something in Tailor first. Only approved items are used."),
      hasLink ? null : h("button", { class: "primary", style: "width:100%", onclick: planFill, disabled: n === 0 }, "Fill this page"),
      hasLink
        ? h("button", { class: "primary", style: "width:100%", onclick: () => { chrome.tabs.create({ url: job.url }); window.close(); } }, "Go to this job's posting \u2197")
        : null,
      hasLink ? h("button", { style: "width:100%", onclick: planFill, disabled: n === 0 }, "Fill this page anyway") : null,
      h("div", { class: "row" },
        h("button", { class: "small grow", onclick: () => importPage(job.id) }, "Add questions from this page"),
        h("button", { class: "small", onclick: () => openTailor(`#/job/${job.id}`) }, "Open in Tailor")),
    ));
    parts.push(h("label", { class: "field" }, "Not the right job?"), jobPicker());
  } else {
    parts.push(h("div", { class: "card stack" },
      h("h2", {}, "New job?"),
      h("p", { class: "muted", style: "margin:0" }, "Save this posting to Tailor so you can draft a resume, letter and answers for it."),
      h("button", { class: "primary", style: "width:100%", onclick: () => importPage(null) }, "Save this job to Tailor"),
    ));
    parts.push(h("label", { class: "field" }, "Already saved it? Pick the job:"), jobPicker());
  }
  show(parts);
}

async function digestAll() {
  const res = await inFrames(() => window.__tailor ? window.__tailor.pageDigest() : null);
  const top = res.find((r) => r.frameId === 0)?.result || res[0]?.result;
  if (!top) throw new Error("Couldn't read this page.");
  const extra = res.filter((r) => r.result !== top).map((r) => r.result);
  return {
    url: state.tab.url,
    title: top.title,
    text: [top.text, ...extra.map((x) => x.text)].join("\n\n"),
    digest: [top.digest, ...extra.map((x) => `--- FORM INSIDE THE PAGE (${x.url}) ---\n${x.digest}`)].join("\n\n"),
  };
}

async function importPage(jobId) {
  busy(jobId ? "Looking for questions on this page…" : "Reading this job…");
  try {
    const page = await digestAll();
    const r = await api("/import", { method: "POST", body: { ...page, job_id: jobId } });
    state.jobs = (await api("/jobs")).jobs;
    state.jobId = r.job_id;
    state.matchedId = r.job_id; // saved from this page, so this page is the job's page
    let text;
    if (r.created) text = "Saved to Tailor. Open it there to draft your resume, letter and answers.";
    else if (r.questions_added > 0) text = `Added ${r.questions_added} new question${r.questions_added === 1 ? "" : "s"}. Draft answers for them in Tailor, then come back to fill.`;
    else text = "No new questions on this page.";
    if (!r.has_api_key) text += " (Without an API key Tailor keeps the page text but can't pick out the questions.)";
    home(h("div", { class: "notice ok" }, text));
  } catch (e) {
    home(h("div", { class: "notice err" }, e.message));
  }
}

async function planFill() {
  busy("Matching this form to your approved answers…");
  try {
    const res = await inFrames(() => window.__tailor ? window.__tailor.collect() : null);
    state.fields = new Map();
    const fields = [];
    for (const { frameId, result } of res) {
      for (const f of result) {
        state.fields.set(f.fid, { frameId, field: f });
        fields.push(f);
      }
    }
    if (!fields.length) {
      return home(h("div", { class: "notice warn" }, "No form fields here yet. If the site needs you to click Apply or sign in first, do that, then try again."));
    }
    const r = await api("/fill-plan", { method: "POST", body: { job_id: state.jobId, fields } });
    state.plan = r.plan.map((e) => ({ ...e, group: groupOf(e) }));
    state.files = r.files;
    review();
  } catch (e) {
    home(h("div", { class: "notice err" }, e.message));
  }
}

function editorFor(entry, field, onEdit) {
  const opts = field.options || [];
  if (opts.length && field.type !== "text") {
    const label = (o) => (field.type === "checkbox" && o === "checked" ? "Tick this box" : o);
    return h("select", { onchange: (e) => onEdit(e.target.value) },
      h("option", { value: "" }, "Leave blank"),
      opts.map((o) => h("option", { value: o, selected: o === entry.value }, label(o))));
  }
  const long = field.type === "textarea" || (entry.value || "").length > 70;
  const el = long ? h("textarea", { rows: Math.min(8, Math.max(3, Math.ceil((entry.value || "").length / 55))) }) : h("input", { type: "text" });
  el.value = entry.value || "";
  if (field.max_length) el.maxLength = field.max_length;
  el.addEventListener("input", (e) => onEdit(e.target.value));
  return el;
}

const GROUPS = [
  ["ready", "Ready to fill", "Matched to your approved content.", "ready"],
  ["check", "Check these", "Claude's best guess. Tick to use it, or change it.", "to check"],
  ["answer", "Needs your answer", "Answer here once and Tailor can remember it.", "to answer"],
  ["locked", "Left for you", "Tailor never fills these.", "left for you"],
];

function groupOf(e) {
  if (e.locked) return "locked";
  if (e.fill) return "ready";
  if (e.needs_answer) return "answer";
  return "check";
}

function sourceText(e) {
  if (!e.source) return "";
  // "Answer: <the same question>" adds nothing; say where it came from instead.
  const q = (e.label || "").toLowerCase().replace(/[^a-z0-9]+/g, " ").trim();
  const src = e.source.toLowerCase().replace(/[^a-z0-9]+/g, " ").trim();
  if (q && src.includes(q)) return "From your approved answers";
  return `From ${e.source}`;
}

function review(message) {
  const fillBtn = h("button", { class: "primary grow", onclick: doFill });
  const refresh = () => {
    const n = state.plan.filter((e) => e.fill && e.value && !e.locked).length;
    fillBtn.textContent = n ? `Fill ${n} field${n === 1 ? "" : "s"}` : "Nothing selected";
    fillBtn.disabled = !n;
  };

  const item = (e) => {
    const { field } = state.fields.get(e.fid) || { field: {} };
    const box = h("input", { type: "checkbox", checked: e.fill && !e.locked, disabled: e.locked, "aria-label": "Fill this field" });
    const wrap = h("div", { class: "item" + (e.fill ? "" : " off") });
    const sync = () => { box.checked = e.fill; wrap.classList.toggle("off", !e.fill); refresh(); };
    box.addEventListener("change", () => { e.fill = box.checked && Boolean(e.value); sync(); });
    let remember = null;
    if (e.group === "answer" && field.type !== "checkbox") {
      remember = h("label", { class: "remember", hidden: !e.value },
        h("input", { type: "checkbox", checked: e.remember !== false, onchange: (ev) => { e.remember = ev.target.checked; } }),
        "Save to my answer bank for next time");
    }
    const onEdit = (v) => {
      e.value = v;
      e.fill = Boolean(v);
      if (remember) remember.hidden = !v;
      sync();
    };
    const meta = e.locked || e.group === "check" || e.group === "answer"
      ? (e.note ? h("div", { class: "meta note" }, e.note) : null)
      : h("div", { class: "meta" }, sourceText(e), e.note ? h("span", { class: "why" }, e.note) : null);
    wrap.append(...[
      h("div", { class: "top" }, box, h("div", { class: "q" }, e.label || field.name || "Unlabeled field")),
      meta,
      e.locked ? null : h("div", { class: "val" }, editorFor(e, field, onEdit), remember),
    ].filter(Boolean));
    return wrap;
  };

  const fileButtons = state.files.map((f) => h("button", { class: "small", onclick: () => attach(f.kind) }, `Attach ${f.label}`));
  const counts = Object.fromEntries(GROUPS.map(([g]) => [g, state.plan.filter((e) => e.group === g).length]));

  show(
    message || h("div", { class: "notice ok" }, "Check each value. Edit anything, untick what you'd rather do yourself."),
    h("div", { class: "summary" },
      GROUPS.filter(([g]) => counts[g]).map(([g, , , short]) => h("span", { class: "chip " + g }, `${counts[g]} ${short}`))),
    state.hasKey ? null : h("div", { class: "notice warn" }, "Without an API key Tailor only fills your contact details. Add a key in Tailor's Settings so Claude can answer the questions."),
    fileButtons.length ? h("div", { class: "card stack" }, h("div", { class: "muted" }, "Your approved files"), h("div", { class: "row" }, fileButtons)) : null,
    GROUPS.filter(([g]) => counts[g]).map(([g, title, hint]) => [
      h("div", { class: "group-title" }, title, h("span", { class: "hint" }, hint)),
      h("div", { class: "card" }, state.plan.filter((e) => e.group === g).map(item)),
    ]),
    counts.ready ? null : h("p", { class: "muted center" }, "Nothing on this page matched your approved content yet."),
    h("div", { class: "sticky row" }, h("button", { onclick: () => home() }, "Back"), fillBtn),
  );
  refresh();
}

async function doFill() {
  const chosen = state.plan.filter((e) => e.fill && e.value && !e.locked);
  const byFrame = new Map();
  for (const e of chosen) {
    const where = state.fields.get(e.fid);
    if (!where) continue;
    if (!byFrame.has(where.frameId)) byFrame.set(where.frameId, []);
    byFrame.get(where.frameId).push({ fid: e.fid, value: e.value });
  }
  const failed = [];
  let ok = 0;
  for (const [frameId, assignments] of byFrame) {
    try {
      const [r] = await inFrames((a) => window.__tailor.fill(a), [assignments], [frameId]);
      for (const x of r?.result || []) {
        if (x.ok) ok++;
        else failed.push(state.plan.find((e) => e.fid === x.fid)?.label || x.fid);
      }
    } catch (e) {
      failed.push(...assignments.map((a) => state.plan.find((e) => e.fid === a.fid)?.label || a.fid));
    }
  }
  let saved = 0;
  for (const e of chosen.filter((x) => x.group === "answer" && x.remember !== false && x.type !== "checkbox")) {
    try {
      await api("/remember", { method: "POST", body: { question: e.label, answer: e.value } });
      e.group = "ready";
      saved++;
    } catch (err) { /* keep going; she can save it in Tailor */ }
  }
  const msg = h("div", { class: "notice " + (failed.length ? "warn" : "ok") },
    `Filled ${ok} field${ok === 1 ? "" : "s"}, outlined in purple. `,
    saved ? `Saved ${saved} new answer${saved === 1 ? "" : "s"} to your answer bank. ` : "",
    failed.length ? `Couldn't set: ${failed.slice(0, 5).join("; ")}${failed.length > 5 ? "…" : ""}. Do those by hand. ` : "",
    "Look over the page, then submit it yourself. On multi-page forms, open Tailor again on each page.");
  review(msg);
}

async function attach(kind) {
  try {
    const f = await api(`/jobs/${state.jobId}/file/${kind}`);
    const res = await inFrames((k, n, b, m) => window.__tailor ? window.__tailor.attachFile(k, n, b, m) : null, [kind, f.name, f.base64, f.mime]);
    const hit = res.find((r) => r.result.ok);
    review(h("div", { class: "notice " + (hit ? "ok" : "warn") },
      hit ? `Attached ${f.name}. Check the page shows it.` : "Couldn't find an upload box for that here. Download it from Tailor's Apply tab and upload it yourself."));
  } catch (e) {
    review(h("div", { class: "notice err" }, e.message));
  }
}

// ---------- start ----------

async function start() {
  busy("Connecting to Tailor…");
  let status;
  try {
    status = await api("/status");
  } catch (e) {
    return offline(e);
  }
  state.hasKey = status.has_api_key;
  document.getElementById("who").textContent = status.name ? `for ${status.name.split(" ")[0]}` : "";
  [state.tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  if (!state.tab || !/^https?:/.test(state.tab.url || "")) {
    return show(h("div", { class: "card" }, h("h2", {}, "Open a job page"), h("p", { class: "muted", style: "margin:0" },
      "Go to a job posting or an application form, then click Tailor again.")));
  }
  try {
    await inject();
  } catch (e) {
    return show(h("div", { class: "notice err" }, "Chrome won't let extensions read this page."));
  }
  try {
    state.jobs = (await api("/jobs")).jobs;
    state.jobId = state.matchedId = (await api("/match", { method: "POST", body: { url: state.tab.url, title: state.tab.title } })).job_id;
  } catch (e) {
    return offline(e);
  }
  home();
}

start();
