// Application Assistant frontend. Plain JS, no build step.
"use strict";

// ---------- tiny DOM + API helpers ----------

function h(tag, attrs, ...children) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === null || v === undefined || v === false) continue;
    if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (k === "class") el.className = v;
    else if (k === "value") el.value = v;
    else if (k === "checked" || k === "disabled" || k === "selected") el[k] = !!v;
    else el.setAttribute(k, v === true ? "" : v);
  }
  for (const c of children.flat()) {
    if (c === null || c === undefined || c === false) continue;
    el.append(c instanceof Node ? c : document.createTextNode(String(c)));
  }
  return el;
}

const main = document.getElementById("main");

// replaceChildren, skipping null/false placeholders from conditional sections
function fill(el, ...kids) {
  el.replaceChildren(...kids.flat().filter((k) => k !== null && k !== undefined && k !== false));
}

function toast(msg, isError) {
  const t = document.getElementById("toast");
  t.textContent = msg;
  t.className = "toast" + (isError ? " error" : "");
  t.hidden = false;
  clearTimeout(toast._t);
  toast._t = setTimeout(() => (t.hidden = true), isError ? 6000 : 2500);
}

async function api(method, url, body, busyText, opts = {}) {
  const busy = document.getElementById("busy");
  if (busyText) {
    document.getElementById("busy-text").textContent = busyText;
    busy.hidden = false;
  }
  try {
    const opts = { method, headers: {} };
    if (body instanceof FormData) opts.body = body;
    else if (body !== undefined) {
      opts.headers["Content-Type"] = "application/json";
      opts.body = JSON.stringify(body);
    }
    const res = await fetch(url, opts);
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      let msg = data.detail || `Something went wrong (${res.status})`;
      if (Array.isArray(msg)) msg = msg.map((d) => d.msg).join("; ");
      throw new Error(msg);
    }
    return data;
  } catch (e) {
    if (!opts.quiet) toast(e.message, true);
    throw e;
  } finally {
    busy.hidden = true;
  }
}

async function copy(text) {
  try {
    await navigator.clipboard.writeText(text || "");
    toast("Copied");
  } catch {
    toast("Could not copy. Select the text and press Cmd+C.", true);
  }
}

const copyBtn = (text) => h("button", { class: "small", onclick: () => copy(text) }, "Copy");
const statusPill = (s) => h("span", { class: "pill " + (s || "") }, s === "approved" ? "Approved" : s === "draft" ? "Needs review" : "Not started");
const fmtDate = (iso) => (iso ? new Date(iso).toLocaleString() : "");

// Unsaved-changes guard
let dirty = false;
function markDirty() { dirty = true; }
window.addEventListener("beforeunload", (e) => { if (dirty) { e.preventDefault(); e.returnValue = ""; } });

// ---------- router ----------

const routes = [
  [/^#\/jobs\/?$/, renderJobs],
  [/^#\/job\/(\d+)(?:\/(\w+))?$/, renderJob],
  [/^#\/discover$/, (...a) => renderDiscover(...a)],
  [/^#\/profile$/, renderProfile],
  [/^#\/answers$/, renderAnswerBank],
  [/^#\/settings$/, renderSettings],
];

let lastHash = location.hash;
async function route() {
  if (dirty && !confirm("You have unsaved changes. Leave without saving?")) {
    history.replaceState(null, "", lastHash);
    return;
  }
  dirty = false;
  const hash = location.hash || "#/jobs";
  lastHash = hash;
  document.querySelectorAll("nav a").forEach((a) => a.classList.toggle("active", hash.startsWith("#/" + a.dataset.nav) || (a.dataset.nav === "jobs" && hash.startsWith("#/job"))));
  for (const [re, fn] of routes) {
    const m = hash.match(re);
    if (m) {
      fill(main, h("p", { class: "muted" }, "Loading…"));
      try { await fn(...m.slice(1)); } catch (e) { fill(main, h("p", { class: "muted" }, e.message)); }
      return;
    }
  }
  location.hash = "#/jobs";
}
window.addEventListener("hashchange", route);

// ---------- Jobs list ----------

const STATUS_LABELS = {
  saved: "Saved", drafting: "Drafting", ready: "Ready to send", applied: "Applied",
  interviewing: "Interviewing", offer: "Offer", rejected: "Not selected", withdrawn: "Withdrawn",
};
const STATUS_GROUP = {
  saved: "progress", drafting: "progress", ready: "ready", applied: "applied",
  interviewing: "applied", offer: "applied", rejected: "closed", withdrawn: "closed",
};
const statusChip = (s) => h("span", { class: `chip chip-${STATUS_GROUP[s] || "progress"} chip-${s}` }, STATUS_LABELS[s] || s);

function relTime(iso) {
  if (!iso) return "";
  const mins = Math.round((Date.now() - new Date(iso)) / 60000);
  if (mins < 1) return "just now";
  if (mins < 60) return `${mins} min ago`;
  const hrs = Math.round(mins / 60);
  if (hrs < 24) return `${hrs} hr${hrs > 1 ? "s" : ""} ago`;
  const days = Math.round(hrs / 24);
  if (days < 7) return `${days} day${days > 1 ? "s" : ""} ago`;
  return new Date(iso).toLocaleDateString(undefined, { month: "short", day: "numeric" });
}

function avatar(name, big) {
  const label = (name || "?").trim();
  let hash = 0;
  for (const ch of label) hash = (hash * 31 + ch.charCodeAt(0)) >>> 0;
  return h("div", { class: "avatar" + (big ? " big" : ""), style: `--hue:${hash % 360}` }, label[0].toUpperCase());
}

const ICONS = {
  check: '<svg viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"><path d="M5 10.5l3.2 3.2L15 7"/></svg>',
  plus: '<svg viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><path d="M10 4v12M4 10h12"/></svg>',
  link: '<svg viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M11 4h5v5M16 4l-7 7M14 11v4a1 1 0 01-1 1H5a1 1 0 01-1-1V7a1 1 0 011-1h4"/></svg>',
  sparkle: '<svg viewBox="0 0 20 20" fill="currentColor"><path d="M10 2l1.6 4.8L16.5 8.5l-4.9 1.7L10 15l-1.6-4.8L3.5 8.5l4.9-1.7zM15.5 13l.7 2 2 .7-2 .7-.7 2-.7-2-2-.7 2-.7z"/></svg>',
};
const icon = (name, cls) => {
  const span = h("span", { class: "icon " + (cls || "") });
  span.innerHTML = ICONS[name];
  return span;
};

function openModal(content, onClose) {
  const close = () => { overlay.classList.add("closing"); setTimeout(() => overlay.remove(), 160); document.removeEventListener("keydown", esc); onClose && onClose(); };
  const esc = (e) => e.key === "Escape" && close();
  const overlay = h("div", { class: "modal-overlay", onmousedown: (e) => e.target === overlay && close() },
    h("div", { class: "modal" }, h("button", { class: "modal-x", "aria-label": "Close", onclick: close }, "×"), content));
  document.addEventListener("keydown", esc);
  document.body.append(overlay);
  return close;
}

function openAddJob() {
  const form = {};
  const fetchNote = h("div", { hidden: true });
  const details = h("div", { class: "reveal", hidden: true });
  const doFetch = async () => {
    if (!form.url.value.trim()) return toast("Paste the job link first", true);
    let got;
    try {
      got = await api("POST", "/api/fetch-job", { url: form.url.value }, "Reading the posting and its application form…", { quiet: true });
    } catch (e) {
      fill(fetchNote, h("div", { class: "notice warn" }, e.message));
      fetchNote.hidden = false;
      pasteBox.hidden = false;
      return;
    }
    showResult(got);
  };
  const showResult = (got) => {
    for (const k of ["company", "title", "posting_text", "questions_text"]) if (got[k]) form[k].value = got[k];
    const by = got.source === "Claude" ? " (read by Claude)" : got.source === "site data + Claude" ? ` from ${got.ats}, checked by Claude` : got.ats ? ` from ${got.ats}` : "";
    const found = got.source === "pasted" ? "Saved what you pasted." : got.question_count
      ? `Found the posting and ${got.question_count} application question${got.question_count > 1 ? "s" : ""}${by}.`
      : `Found the posting${by}.`;
    fill(fetchNote,
      h("div", { class: "notice" }, icon("check"), h("span", {}, found, " Have a look below, then save.")),
      got.message ? h("div", { class: "notice warn" }, got.message) : null);
    fetchNote.hidden = false;
    pasteBox.hidden = true;
    details.hidden = false;
  };
  const pasted = h("textarea", { class: "tall", placeholder: "On the job listing, press Cmd+A then Cmd+C, then paste here with Cmd+V." });
  const pasteBox = h("div", { class: "reveal", hidden: true },
    h("label", {}, "Paste the whole job page"),
    pasted,
    h("div", { class: "actions end" }, h("button", { class: "primary", onclick: async () => {
      const got = await api("POST", "/api/read-pasted", { text: pasted.value, url: form.url.value }, "Claude is reading the page you pasted…");
      showResult(got);
    } }, icon("sparkle"), "Read it")),
  );
  const close = openModal(h("div", {},
    h("div", { class: "eyebrow" }, "New application"),
    h("h2", { class: "modal-title" }, "Which job caught your eye?"),
    h("p", { class: "sub" }, "Paste the link and I'll pull in the posting and the questions its application asks."),
    h("div", { class: "url-row" },
      (form.url = h("input", { type: "url", class: "big-input", placeholder: "https://jobs.lever.co/…", onkeydown: (e) => e.key === "Enter" && doFetch() })),
      h("button", { class: "primary", onclick: doFetch }, icon("sparkle"), "Fetch"),
    ),
    h("div", { class: "row", style: "margin-top:8px; gap:4px" },
      h("button", { class: "link", onclick: () => { pasteBox.hidden = false; details.hidden = true; pasted.focus(); } }, "Site won't load? Paste the whole page"),
      h("span", { class: "muted" }, "·"),
      h("button", { class: "link", onclick: () => { pasteBox.hidden = true; details.hidden = false; form.company.focus(); } }, "Enter it by hand"),
    ),
    fetchNote,
    pasteBox,
    h("div", {}, details),
  ));
  fill(details,
    h("div", { class: "grid2" },
      h("div", {}, h("label", {}, "Company"), (form.company = h("input", { type: "text" }))),
      h("div", {}, h("label", {}, "Job title"), (form.title = h("input", { type: "text" }))),
    ),
    h("label", {}, "Job description"),
    (form.posting_text = h("textarea", { class: "tall", placeholder: "Paste the full job description" })),
    h("label", {}, "Application questions, one per line"),
    (form.questions_text = h("textarea", { placeholder: "Paste any questions the application asks. You can add these later too." })),
    h("div", { class: "actions end" },
      h("button", { class: "ghost", onclick: () => close() }, "Cancel"),
      h("button", { class: "primary", onclick: async () => {
        const payload = Object.fromEntries(Object.entries(form).map(([k, el]) => [k, el.value]));
        const { id } = await api("POST", "/api/jobs", payload);
        close();
        location.hash = `#/job/${id}`;
      } }, "Save job"),
    ),
  );
  setTimeout(() => form.url.focus(), 50);
}

let jobsFilter = "all";

async function renderJobs() {
  const [{ jobs }, settings, { profile }, { items: bank }, picks] = await Promise.all([
    api("GET", "/api/jobs"), api("GET", "/api/settings"), api("GET", "/api/profile"), api("GET", "/api/answer-bank"),
    api("GET", "/api/discover", undefined, null, { quiet: true }).catch(() => null),
  ]);
  const first = (profile.name || "").split(" ")[0];
  const hour = new Date().getHours();
  const greeting = hour < 12 ? "Good morning" : hour < 18 ? "Good afternoon" : "Good evening";

  const steps = [
    { done: !!profile.experiences?.length, label: "Build your profile", hint: "Import your resume, then add anything it missed.", href: "#/profile" },
    { done: bank.some((b) => b.answer.trim()), label: "Fill in your standard answers", hint: "Sponsorship, salary, start date and the like.", href: "#/answers" },
    { done: settings.has_api_key, label: "Connect Claude", hint: "Add an API key so drafting can start.", href: "#/settings" },
    { done: jobs.length > 0, label: "Add your first job", hint: "Paste a link to a role you're excited about.", action: openAddJob },
  ];
  const doneCount = steps.filter((s) => s.done).length;
  const onboarding = doneCount < steps.length
    ? h("div", { class: "card onboarding" },
        h("div", { class: "row" },
          h("div", { class: "grow" }, h("div", { class: "eyebrow" }, "Getting started"), h("h3", { class: "serif", style: "margin:2px 0 0" }, `${doneCount} of ${steps.length} done`)),
          h("div", { class: "meter" }, h("div", { style: `width:${(doneCount / steps.length) * 100}%` })),
        ),
        h("div", { class: "steps" }, steps.map((s, i) => h("a", {
          class: "step" + (s.done ? " done" : ""), href: s.href || "javascript:void 0",
          onclick: s.action ? (e) => { e.preventDefault(); s.action(); } : null,
        }, h("span", { class: "step-dot" }, s.done ? icon("check") : String(i + 1)), h("span", {}, h("strong", {}, s.label), h("small", {}, s.hint))))),
      )
    : null;

  const counts = { progress: 0, ready: 0, applied: 0, closed: 0 };
  for (const j of jobs) counts[STATUS_GROUP[j.status] || "progress"]++;
  const filters = [["all", "All", jobs.length], ["progress", "In progress", counts.progress], ["ready", "Ready to send", counts.ready], ["applied", "Applied", counts.applied], ["closed", "Closed", counts.closed]];
  const visible = jobs.filter((j) => jobsFilter === "all" || STATUS_GROUP[j.status] === jobsFilter);

  const progress = (j) => {
    const parts = [["resume", "Resume"], ["cover_letter", "Letter"], ["answers", "Answers"]];
    return h("div", { class: "progress" }, parts.map(([k, label]) => h("span", { class: "seg " + (j.draft_status[k] || "none"), title: `${label}: ${j.draft_status[k] === "approved" ? "approved" : j.draft_status[k] === "draft" ? "needs review" : "not started"}` }, label)));
  };

  const list = visible.length
    ? h("div", { class: "job-list" }, visible.map((j, i) => h("a", { class: "job-card", href: `#/job/${j.id}`, style: `animation-delay:${i * 30}ms` },
        avatar(j.company || j.title),
        h("div", { class: "job-main" },
          h("div", { class: "job-title" }, j.title || "Untitled role"),
          h("div", { class: "job-meta" }, [j.company, j.ats, `updated ${relTime(j.updated_at)}`].filter(Boolean).join("  ·  ")),
        ),
        progress(j),
        statusChip(j.status),
      )))
    : h("div", { class: "empty" },
        h("div", { class: "empty-art" }, icon("sparkle")),
        h("h3", { class: "serif" }, jobs.length ? "Nothing here yet" : "Your shortlist starts here"),
        h("p", { class: "muted" }, jobs.length ? "No jobs with this status." : "Add a role you'd genuinely love. Each one gets its own tailored resume, letter and answers."),
        jobs.length ? null : h("button", { class: "primary", onclick: openAddJob }, icon("plus"), "Add a job"));

  fill(main,
    h("header", { class: "page-head" },
      h("div", { class: "grow" },
        h("div", { class: "eyebrow" }, new Date().toLocaleDateString(undefined, { weekday: "long", month: "long", day: "numeric" })),
        h("h1", {}, first ? `${greeting}, ${first}.` : `${greeting}.`),
        h("p", { class: "sub" }, "Thoughtful applications, one great fit at a time."),
      ),
      h("button", { class: "primary", onclick: openAddJob }, icon("plus"), "Add job"),
    ),
    onboarding,
    suggestionsBanner(picks, profile),
    jobs.length ? h("div", { class: "filters" }, filters.map(([k, label, n]) => h("button", {
      class: "filter" + (jobsFilter === k ? " active" : ""), onclick: () => { jobsFilter = k; renderJobs(); },
    }, label, h("span", { class: "count" }, n)))) : null,
    list,
  );
}

function suggestionsBanner(picks, profile) {
  if (!picks || !profile.experiences?.length) return null;
  const configured = picks.meta.last_run || picks.prefs.roles.length || picks.prefs.companies.length;
  if (configured && !picks.leads.length) return null;
  const top = picks.leads.slice(0, 3);
  return h("a", { class: "card suggest-banner", href: "#/discover" },
    h("div", { class: "hero-art small" }, icon("sparkle")),
    h("div", { class: "grow" },
      h("strong", {}, configured
        ? (picks.unseen ? `${picks.unseen} new job${picks.unseen > 1 ? "s" : ""} that fit you` : `${picks.leads.length} job${picks.leads.length > 1 ? "s" : ""} that fit you`)
        : "Let Tailor find jobs for you"),
      h("small", {}, configured
        ? top.map((l) => `${l.title} at ${l.company}`).join("  ·  ")
        : "Tell me what you're after and I'll suggest matching openings twice a day.")),
    h("span", { class: "button" }, configured ? "See them" : "Set it up"));
}

// ---------- Job detail ----------

let jobState = null; // { job, drafts, statuses, profile, tab }

async function renderJob(id, tab) {
  const [data, { profile }] = await Promise.all([api("GET", `/api/jobs/${id}`), api("GET", "/api/profile")]);
  jobState = { ...data, profile, tab: tab || (data.job.analysis ? "resume" : "overview") };
  drawJob();
}

function setJobData(data) {
  jobState = { ...jobState, ...data };
  dirty = false;
  drawJob();
}

function drawJob() {
  const { job, drafts, statuses, tab } = jobState;
  const tabs = [["overview", "Overview"], ["resume", "Resume"], ["cover_letter", "Cover letter"], ["answers", "Questions"], ["packet", "Apply"]];
  const stateOf = (k) => {
    if (k === "overview") return job.analysis ? "approved" : "";
    if (k === "packet") return ["applied", "interviewing", "offer"].includes(job.status) ? "approved" : "";
    return drafts[k]?.status || "";
  };
  const tabBar = h("nav", { class: "stepper" },
    tabs.map(([k, label], i) => {
      const st = stateOf(k);
      return h("button", {
        class: "stepper-item" + (tab === k ? " active" : "") + (st ? " " + st : ""),
        onclick: () => {
          if (dirty && !confirm("You have unsaved changes. Switch without saving?")) return;
          dirty = false;
          jobState.tab = k;
          history.replaceState(null, "", `#/job/${job.id}/${k}`);
          lastHash = location.hash;
          drawJob();
        },
      }, h("span", { class: "stepper-dot" }, st === "approved" ? icon("check") : String(i + 1)), h("span", { class: "stepper-label" }, label));
    }),
  );

  const statusSelect = h("select", { class: "status-select chip-" + (STATUS_GROUP[job.status] || "progress"), onchange: async (e) => setJobData(await api("PATCH", `/api/jobs/${job.id}`, { status: e.target.value })) },
    statuses.map((s) => h("option", { value: s, selected: s === job.status }, STATUS_LABELS[s] || s)));

  const header = h("header", { class: "job-head" },
    avatar(job.company || job.title, true),
    h("div", { class: "grow" },
      h("h1", {}, job.title || "Untitled role"),
      h("div", { class: "job-meta" },
        job.company ? h("span", {}, job.company) : null,
        job.ats ? h("span", { class: "tag" }, job.ats) : null,
        job.url ? h("a", { href: job.url, target: "_blank", rel: "noopener", class: "ext" }, "View posting", icon("link")) : null,
      ),
    ),
    statusSelect,
  );

  const body = { overview: drawOverview, resume: drawResume, cover_letter: drawCoverLetter, answers: drawAnswers, packet: drawPacket }[tab]();
  fill(main, h("a", { href: "#/jobs", class: "back" }, "← All jobs"), header, tabBar, h("div", { class: "fade-in" }, body));
}

function generateBar(kind, label) {
  const { job, drafts } = jobState;
  const d = drafts[kind];
  const guidance = h("input", { type: "text", placeholder: "Optional guidance, e.g. 'emphasize my healthcare experience'" });
  return h("div", { class: "panel" },
    h("div", { class: "row" },
      h("div", { class: "grow" },
        h("strong", {}, label), " ", statusPill(d?.status),
        d ? h("span", { class: "muted", style: "font-size:13px" }, `  Last change ${fmtDate(d.updated_at)}`) : null,
      ),
      d ? h("button", { class: "link", onclick: () => showHistory(kind) }, "Version history") : null,
    ),
    h("div", { class: "row", style: "margin-top:10px" },
      h("div", { class: "grow" }, guidance),
      h("button", { class: d ? "" : "primary", onclick: async () => {
        if (d && !confirm("Replace the current draft with a fresh one? Your old version stays in Version history.")) return;
        setJobData(await api("POST", `/api/jobs/${job.id}/drafts/${kind}/generate`, { guidance: guidance.value }, `Claude is drafting your ${label.toLowerCase()}... this can take a minute.`));
      } }, d ? "Redraft" : `Draft ${label.toLowerCase()}`),
    ),
  );
}

function reviseAndApprove(kind, getContent, flagCount) {
  const { job, drafts } = jobState;
  const d = drafts[kind];
  const instr = h("input", { type: "text", placeholder: "Ask Claude for a change, e.g. 'make the summary shorter and warmer'" });
  const approved = d.status === "approved";
  return h("div", { class: "sticky-actions" },
    h("div", { class: "row" },
      h("div", { class: "grow" }, instr),
      h("button", { onclick: async () => {
        if (dirty) return toast("Save your edits first, then ask for a change.", true);
        setJobData(await api("POST", `/api/jobs/${job.id}/drafts/${kind}/revise`, { instruction: instr.value }, "Claude is revising..."));
      } }, "Revise"),
    ),
    h("div", { class: "actions" },
      h("button", { class: "primary", onclick: async () => {
        setJobData(await api("PUT", `/api/jobs/${job.id}/drafts/${kind}`, { content: getContent() }));
        toast("Saved. Approve it when you're happy.");
      } }, "Save my edits"),
      approved
        ? h("button", { onclick: async () => setJobData(await api("POST", `/api/jobs/${job.id}/drafts/${kind}/approve`, { approved: false })) }, "Un-approve")
        : h("button", { class: "approve", onclick: async () => {
            if (dirty) return toast("Save your edits before approving.", true);
            setJobData(await api("POST", `/api/jobs/${job.id}/drafts/${kind}/approve`, { approved: true }));
            toast("Approved");
          } }, "Approve"),
      flagCount ? h("span", { class: "muted" }, `${flagCount} flagged item(s) to check before you can approve.`) : null,
      approved ? h("span", { class: "pill approved" }, "Approved " + fmtDate(d.approved_at)) : null,
    ),
  );
}

async function showHistory(kind) {
  const { versions } = await api("GET", `/api/jobs/${jobState.job.id}/drafts/${kind}/history`);
  const box = h("div", { class: "panel" },
    h("div", { class: "row" }, h("h3", { class: "grow", style: "margin:0" }, "Version history"), h("button", { class: "small", onclick: () => box.remove() }, "Close")),
    versions.map((v, i) => h("div", { class: "copy-row" },
      h("div", { class: "k" }, fmtDate(v.created_at)),
      h("div", { class: "v" }, v.reason),
      i === 0 ? h("span", { class: "muted small" }, "current") : h("button", { class: "small", onclick: async () => {
        if (!confirm("Restore this version? It becomes a new draft for you to review.")) return;
        setJobData(await api("PUT", `/api/jobs/${jobState.job.id}/drafts/${kind}`, { content: v.content }));
        toast("Restored");
      } }, "Restore"),
    )),
  );
  main.querySelector(".tabs").after(box);
}

// --- Overview ---

function drawOverview() {
  const { job } = jobState;
  const a = job.analysis;
  const list = (items) => (items?.length ? h("ul", { class: "tight" }, items.map((x) => h("li", {}, x))) : h("p", { class: "muted" }, "None"));
  const questions = h("textarea", { class: "tall", value: job.questions_text, oninput: markDirty });
  const posting = h("textarea", { class: "tall", value: job.posting_text, oninput: markDirty });
  const url = h("input", { type: "url", value: job.url, oninput: markDirty });
  const notes = h("textarea", { value: job.notes, oninput: markDirty, placeholder: "Your private notes: contacts, referral, deadlines..." });

  return h("div", {},
    a
      ? h("div", { class: "panel" },
          h("h3", { style: "margin-top:0" }, "How you fit"), h("p", {}, a.fit_summary),
          h("div", { class: "grid2" },
            h("div", {}, h("h3", {}, "Must-haves"), list(a.must_haves)),
            h("div", {}, h("h3", {}, "Possible gaps"), list(a.gaps)),
          ),
          h("h3", {}, "Keywords to cover (only where true)"), h("div", { class: "chips" }, a.keywords.map((k) => h("span", {}, k))),
          a.culture_notes ? h("div", {}, h("h3", {}, "Tone and culture"), h("p", {}, a.culture_notes)) : null,
          h("div", { class: "actions" }, h("button", { onclick: reanalyze }, "Re-read posting"), job.url ? h("button", { onclick: refetch }, "Re-fetch from link") : null),
        )
      : h("div", { class: "panel" },
          h("p", {}, "Claude will read the posting, pull out what they're looking for, and compare it with your profile."),
          h("button", { class: "primary", onclick: reanalyze }, "Analyze this job"),
        ),
    h("div", { class: "panel" },
      h("h3", { style: "margin-top:0" }, "Job details"),
      h("label", {}, "Job link"), url,
      h("label", {}, "This application's questions (one per line). Form answers are drafted for exactly these."), questions,
      job.url ? h("button", { class: "small", style: "margin-top:6px", onclick: refetch }, "Re-fetch posting & questions from link") : null,
      h("label", {}, "Notes"), notes,
      h("label", {}, "Posting text"), posting,
      h("div", { class: "actions" },
        h("button", { class: "primary", onclick: async () => {
          setJobData(await api("PATCH", `/api/jobs/${job.id}`, { url: url.value, questions_text: questions.value, notes: notes.value, posting_text: posting.value }));
          toast("Saved");
        } }, "Save details"),
        h("button", { class: "danger", onclick: async () => {
          if (!confirm("Delete this job and all its drafts? This can't be undone.")) return;
          await api("DELETE", `/api/jobs/${job.id}`);
          dirty = false;
          location.hash = "#/jobs";
        } }, "Delete job"),
      ),
    ),
  );
}

async function refetch() {
  if (dirty) return toast("Save your changes first.", true);
  if (!confirm("Re-read the link and replace the posting text and application questions with what's there now? Your drafts are kept.")) return;
  const data = await api("POST", `/api/jobs/${jobState.job.id}/refetch`, undefined, "Reading the job posting and its application form...");
  setJobData(data);
  const f = data.fetch;
  toast(f.question_count ? `Updated: ${f.question_count} question(s) found.` : f.message || "Posting updated.");
}

async function reanalyze() {
  setJobData(await api("POST", `/api/jobs/${jobState.job.id}/analyze`, undefined, "Claude is reading the posting..."));
}

// --- Resume ---

function accomplishmentIndex() {
  const idx = {};
  for (const e of jobState.profile.experiences || []) for (const a of e.accomplishments || []) idx[a.id] = { ...a, company: e.company };
  return idx;
}

function drawResume() {
  const d = jobState.drafts.resume;
  const wrap = h("div", {}, generateBar("resume", "Resume"));
  if (!d) return wrap;
  const r = structuredClone(d.content);
  const idx = accomplishmentIndex();
  const flagCount = () => r.roles.reduce((n, role) => n + role.bullets.filter((b) => b.flagged).length, 0);

  const field = (obj, key, el) => { el.value = obj[key] || ""; el.addEventListener("input", () => { obj[key] = el.value; markDirty(); }); return el; };

  const rolesEl = h("div", {});
  function drawRoles() {
    fill(rolesEl, ...r.roles.map((role, ri) => h("div", { class: "panel" },
      h("div", { class: "row" },
        h("strong", { class: "grow" }, `${role.title}, ${role.company}`),
        h("span", { class: "muted" }, [role.start, role.end].filter(Boolean).join(" - ")),
      ),
      role.bullets.map((b, bi) => h("div", { class: "bullet" },
        field(b, "text", h("textarea", { style: "min-height:54px" })),
        b.source_ids.length
          ? h("div", { class: "source" }, "Based on: ", b.source_ids.map((id) => idx[id]?.text || `(${id} not found in profile)`).join("  /  "))
          : null,
        b.flagged
          ? h("div", { class: "flag" }, "Check this: ", b.note || "Goes beyond what's in your profile.", " ",
              h("button", { class: "small", onclick: () => { b.flagged = false; markDirty(); drawRoles(); } }, "It's accurate"), " ",
              h("button", { class: "small", onclick: () => { role.bullets.splice(bi, 1); markDirty(); drawRoles(); } }, "Remove bullet"))
          : h("div", { class: "row" },
              b.note ? h("span", { class: "source grow" }, b.note) : h("span", { class: "grow" }),
              h("button", { class: "link small", onclick: () => { role.bullets.splice(bi, 1); markDirty(); drawRoles(); } }, "Remove")),
      )),
      h("button", { class: "small", style: "margin-top:8px", onclick: () => { role.bullets.push({ text: "", source_ids: [], flagged: false, note: "Written by you" }); markDirty(); drawRoles(); } }, "+ Add bullet"),
    )));
  }
  drawRoles();

  const skills = h("textarea", { value: r.skills.join(", "), oninput: (e) => { r.skills = e.target.value.split(",").map((s) => s.trim()).filter(Boolean); markDirty(); } });

  wrap.append(
    h("div", { class: "notice" }, h("strong", {}, "What Claude changed: "), r.change_notes),
    h("div", { class: "panel" },
      h("label", { style: "margin-top:0" }, "Headline"), field(r, "headline", h("input", { type: "text" })),
      h("label", {}, "Summary"), field(r, "summary", h("textarea", {})),
    ),
    rolesEl,
    h("div", { class: "panel" }, h("label", { style: "margin-top:0" }, "Skills (comma separated, most relevant first)"), skills),
    reviseAndApprove("resume", () => r, flagCount()),
  );
  return wrap;
}

// --- Cover letter ---

function drawCoverLetter() {
  const d = jobState.drafts.cover_letter;
  const wrap = h("div", {}, generateBar("cover_letter", "Cover letter"));
  if (!d) return wrap;
  const c = structuredClone(d.content);
  const flagsEl = h("div", {});
  function drawFlags() {
    fill(flagsEl, ...c.flagged_claims.map((f, i) => h("div", { class: "flag" }, "Check this claim: ", h("em", {}, f), " ",
      h("button", { class: "small", onclick: () => { c.flagged_claims.splice(i, 1); markDirty(); drawFlags(); } }, "Checked"))));
  }
  drawFlags();
  const words = h("span", { class: "muted" });
  const area = h("textarea", { class: "letter", value: c.text, oninput: (e) => { c.text = e.target.value; markDirty(); count(); } });
  const count = () => (words.textContent = `${c.text.trim().split(/\s+/).filter(Boolean).length} words`);
  count();
  wrap.append(
    c.change_notes ? h("div", { class: "notice" }, h("strong", {}, "Approach: "), c.change_notes) : null,
    flagsEl,
    h("div", { class: "panel" }, area, words),
    reviseAndApprove("cover_letter", () => c, c.flagged_claims.length),
  );
  return wrap;
}

// --- Form answers ---

function drawAnswers() {
  const d = jobState.drafts.answers;
  const wrap = h("div", {},
    jobState.job.questions_text ? null : h("div", { class: "notice warn" }, "No application questions saved for this job yet. Use \"Re-fetch\" on the Overview tab, or paste them there, so the answers match this exact form. Until then, only your answer bank questions are drafted."),
    generateBar("answers", "Form answers"),
  );
  if (!d) return wrap;
  const c = structuredClone(d.content);
  const listEl = h("div", { class: "panel" });
  function drawList() {
    fill(listEl, ...c.answers.map((a, i) => h("div", { class: "qa" },
      h("div", { class: "row" },
        h("input", { type: "text", class: "grow", value: a.question, style: "font-weight:600", oninput: (e) => { a.question = e.target.value; markDirty(); } }),
        h("span", { class: "pill" }, a.source),
        a.source !== "answer bank" ? h("button", {
          class: "link small", title: "Reuse this answer on other applications, even when the question is worded differently",
          onclick: async (e) => {
            if (!a.question.trim() || !a.answer.trim()) return toast("Write the answer first, then save it.", true);
            await api("POST", "/api/answer-bank/remember", { question: a.question, answer: a.answer });
            e.target.textContent = "Saved to answer bank";
            e.target.disabled = true;
            toast("Saved. Tailor will reuse it on other applications, even when it's worded differently.");
          },
        }, "Save to answer bank") : null,
        h("button", { class: "link small", onclick: () => { c.answers.splice(i, 1); markDirty(); drawList(); } }, "Remove"),
      ),
      h("textarea", { value: a.answer, style: "margin-top:6px", oninput: (e) => { a.answer = e.target.value; markDirty(); } }),
      a.flagged
        ? h("div", { class: "flag" }, a.note || "Please check this answer.", " ",
            h("button", { class: "small", onclick: () => { a.flagged = false; markDirty(); drawList(); } }, "Looks right"))
        : a.note ? h("div", { class: "source" }, a.note) : null,
    )),
    h("button", { class: "small", style: "margin-top:8px", onclick: () => { c.answers.push({ question: "", answer: "", source: "you", flagged: false, note: "" }); markDirty(); drawList(); } }, "+ Add question"));
  }
  drawList();
  wrap.append(listEl, reviseAndApprove("answers", () => c, c.answers.filter((a) => a.flagged).length));
  return wrap;
}

// --- Apply (packet) ---

const ATS_TIPS = {
  Workday: [
    "Workday usually asks you to create an account per company. Use the same email each time.",
    "Upload the resume, then check every work-history entry it auto-fills. Workday's parser often splits or merges jobs. Paste corrected fields from below.",
    "Applications are multi-page. Your progress saves between pages, so you can come back.",
  ],
  Greenhouse: ["Greenhouse is one page. Upload the resume and cover letter, then paste the answers below.", "Some fields offer 'Autofill with resume'. Check what it fills."],
  Lever: ["Lever is one page. Upload the resume, check the auto-filled name, email and links, then paste answers into 'Additional information'."],
  iCIMS: [
    "iCIMS often asks you to create an account and may re-ask for work history by hand. Use the fields below.",
    "Watch for a final 'Submit' step after the questionnaire. Pages save as you go.",
  ],
  Ashby: ["Ashby is one page. Upload the resume and paste answers. It may auto-fill from the resume, so check those fields."],
  GovernmentJobs: [
    "GovernmentJobs (NEOGOV) needs a free account, and one application profile is reused across every agency. Fill in work history carefully once.",
    "Supplemental questions are often scored. Answer each fully; \"see resume\" usually counts as incomplete.",
    "Attach any certificates or licenses the questions ask for before you submit.",
  ],
};

async function drawPacketAsync(container) {
  const p = await api("GET", `/api/jobs/${jobState.job.id}/packet`);
  const missing = Object.entries(p.ready).filter(([, ok]) => !ok).map(([k]) => ({ resume: "resume", cover_letter: "cover letter", answers: "form answers" }[k]));
  const section = (title, rows) => h("div", { class: "panel" }, h("h3", { style: "margin-top:0" }, title),
    rows.filter((r) => r.value).map((r) => h("div", { class: "copy-row" }, h("div", { class: "k" }, r.label), h("div", { class: "v" }, r.value), copyBtn(r.value))));
  const tips = ATS_TIPS[p.job.ats] || ["Upload the resume and cover letter files, then copy each field below into the matching box on the form."];

  fill(container, 
    missing.length
      ? h("div", { class: "notice warn" }, `Still to approve: ${missing.join(", ")}. Only approved items appear here.`)
      : h("div", { class: "notice" }, "Everything is approved. Open the posting, then copy each piece into the form. You submit it yourself."),
    h("div", { class: "panel" },
      h("h3", { style: "margin-top:0" }, p.job.ats ? `Tips for ${p.job.ats}` : "Tips"),
      h("ul", { class: "tight" }, tips.map((t) => h("li", {}, t))),
      h("div", { class: "actions" },
        p.job.url ? h("a", { href: p.job.url, target: "_blank", rel: "noopener" }, h("button", { class: "primary" }, "Open application")) : null,
        p.ready.resume ? h("a", { href: `/api/jobs/${p.job.id}/export/resume.docx` }, h("button", {}, "Download resume (.docx)")) : null,
        p.ready.cover_letter ? h("a", { href: `/api/jobs/${p.job.id}/export/cover_letter.docx` }, h("button", {}, "Download cover letter (.docx)")) : null,
        p.job.status !== "applied"
          ? h("button", { onclick: async () => {
              if (!confirm("Mark this job as applied?")) return;
              setJobData(await api("PATCH", `/api/jobs/${p.job.id}`, { status: "applied" }));
              toast("Marked as applied. Good luck!");
            } }, "I've submitted it")
          : h("span", { class: "pill approved" }, "Applied"),
      ),
      h("p", { class: "muted", style: "font-size:13px;margin-bottom:0" }, "To make a PDF: open the .docx in Pages or Word and choose Export to PDF. Most systems accept .docx directly."),
    ),
    section("Contact", p.contact),
    p.answers.length ? h("div", { class: "panel" }, h("h3", { style: "margin-top:0" }, "Application questions"),
      p.answers.map((a) => h("div", { class: "copy-row" }, h("div", { class: "k" }, a.question), h("div", { class: "v" }, a.answer || h("em", { class: "muted" }, "Answer this yourself")), a.answer ? copyBtn(a.answer) : null))) : null,
    h("div", { class: "panel" }, h("h3", { style: "margin-top:0" }, "Work history (for forms that ask you to retype it)"),
      p.work_history.map((w) => h("div", { class: "exp" },
        ["title", "company", "location", "start", "end", "description"].filter((k) => w[k]).map((k) => h("div", { class: "copy-row" },
          h("div", { class: "k" }, { title: "Job title", company: "Company", location: "Location", start: "Start date", end: "End date", description: "Description" }[k]),
          h("div", { class: "v" }, w[k]), copyBtn(w[k])))))),
    p.education.length ? h("div", { class: "panel" }, h("h3", { style: "margin-top:0" }, "Education"),
      p.education.map((e) => h("div", { class: "exp" },
        [["School", e.school], ["Degree", e.degree], ["Field of study", e.field], ["Start", e.start], ["End", e.end]].filter(([, v]) => v).map(([k, v]) => h("div", { class: "copy-row" }, h("div", { class: "k" }, k), h("div", { class: "v" }, v), copyBtn(v)))))) : null,
    p.skills.length ? section("Skills", [{ label: "Skills list", value: p.skills.join(", ") }]) : null,
    p.summary ? section("Summary", [{ label: "Professional summary", value: p.summary }]) : null,
    p.cover_letter ? section("Cover letter", [{ label: "Paste into text box", value: p.cover_letter }]) : null,
  );
}

function drawPacket() {
  const c = h("div", {}, h("p", { class: "muted" }, "Loading…"));
  drawPacketAsync(c).catch(() => {});
  return c;
}

// ---------- Profile ----------

async function renderProfile() {
  const { profile, base_resume_text } = await api("GET", "/api/profile");
  drawProfile(profile, base_resume_text, false);
}

function drawProfile(profile, baseText, fromImport) {
  const p = structuredClone(profile);
  const input = (obj, key, attrs = {}) => h("input", { type: "text", value: obj[key] || "", oninput: (e) => { obj[key] = e.target.value; markDirty(); }, ...attrs });
  const area = (obj, key, attrs = {}) => h("textarea", { value: obj[key] || "", oninput: (e) => { obj[key] = e.target.value; markDirty(); }, ...attrs });
  let nextId = Date.now() % 100000;

  // Import
  const file = h("input", { type: "file", accept: ".pdf,.docx,.txt,.md", hidden: true });
  const dropText = h("span", {}, h("strong", {}, "Drop your resume here"), h("small", {}, "or click to choose a PDF or Word file"));
  const showFile = () => { if (file.files[0]) fill(dropText, h("strong", {}, file.files[0].name), h("small", {}, "Ready to import. Click to choose a different file.")); };
  file.addEventListener("change", showFile);
  const drop = h("label", { class: "dropzone",
    ondragover: (e) => { e.preventDefault(); drop.classList.add("over"); },
    ondragleave: () => drop.classList.remove("over"),
    ondrop: (e) => { e.preventDefault(); drop.classList.remove("over"); if (e.dataTransfer.files.length) { file.files = e.dataTransfer.files; showFile(); } },
  }, file, h("span", { class: "drop-icon" }, "↑"), dropText);
  const pasted = h("textarea", { placeholder: "...or paste your resume text here" });
  const importPanel = h("div", { class: "panel" },
    h("h3", { style: "margin-top:0" }, p.experiences.length ? "Re-import from a resume" : "Start by importing your current resume"),
    h("p", { class: "muted" }, "Claude reads it and fills in the profile below. Nothing is saved until you review it and click Save profile."),
    drop, h("div", { style: "margin-top:10px" }, pasted),
    h("div", { class: "actions" }, h("button", { class: "primary", onclick: async () => {
      if (p.experiences.length && !confirm("This replaces the profile below with what's in the resume (you can still review before saving). Continue?")) return;
      const fd = new FormData();
      if (file.files[0]) fd.append("file", file.files[0]);
      fd.append("text", pasted.value);
      const res = await api("POST", "/api/profile/import", fd, "Claude is reading your resume...");
      drawProfile(res.profile, res.base_resume_text, true);
      dirty = true;
    } }, "Import resume")),
  );

  const linksEl = h("div", {});
  const drawLinks = () => fill(linksEl, ...p.links.map((l, i) => h("div", { class: "row", style: "margin-bottom:6px" },
    input(l, "label", { placeholder: "LinkedIn", style: "width:160px" }), h("div", { class: "grow" }, input(l, "url", { placeholder: "https://" })),
    h("button", { class: "link small", onclick: () => { p.links.splice(i, 1); markDirty(); drawLinks(); } }, "Remove"))),
    h("button", { class: "small", onclick: () => { p.links.push({ label: "", url: "" }); drawLinks(); } }, "+ Add link"));
  drawLinks();

  const expEl = h("div", {});
  function drawExps() {
    fill(expEl, ...p.experiences.map((e, ei) => h("div", { class: "exp" },
      h("div", { class: "grid2" },
        h("div", {}, h("label", {}, "Company"), input(e, "company")),
        h("div", {}, h("label", {}, "Title"), input(e, "title")),
        h("div", {}, h("label", {}, "Location"), input(e, "location")),
        h("div", { class: "row" }, h("div", { class: "grow" }, h("label", {}, "Start"), input(e, "start")), h("div", { class: "grow" }, h("label", {}, "End"), input(e, "end", { placeholder: "Present" }))),
      ),
      h("label", {}, "About the role (team, scope, what the company does)"), area(e, "description", { style: "min-height:44px" }),
      h("label", {}, "Accomplishments: what you did and what changed because of it. Be generous here; Claude picks the most relevant per job."),
      e.accomplishments.map((a, ai) => h("div", { class: "acc" },
        area(a, "text", { style: "min-height:54px" }),
        input(a, "metrics", { placeholder: "Metrics, e.g. 30% faster" }),
        h("button", { class: "link small", onclick: () => { e.accomplishments.splice(ai, 1); markDirty(); drawExps(); } }, "Remove"),
      )),
      h("div", { class: "actions" },
        h("button", { class: "small", onclick: () => { e.accomplishments.push({ id: `${e.id}a${nextId++}`, text: "", metrics: "", skills: [] }); drawExps(); } }, "+ Add accomplishment"),
        h("button", { class: "small danger", onclick: () => { if (confirm(`Remove ${e.title || "this role"} at ${e.company || "this company"}?`)) { p.experiences.splice(ei, 1); markDirty(); drawExps(); } } }, "Remove role"),
      ),
    )),
    h("button", { onclick: () => { p.experiences.unshift({ id: `e${nextId++}`, company: "", title: "", location: "", start: "", end: "", description: "", accomplishments: [] }); drawExps(); } }, "+ Add role"));
  }
  drawExps();

  const eduEl = h("div", {});
  const drawEdu = () => fill(eduEl, ...p.education.map((e, i) => h("div", { class: "exp" },
    h("div", { class: "grid2" },
      h("div", {}, h("label", {}, "School"), input(e, "school")),
      h("div", {}, h("label", {}, "Degree"), input(e, "degree")),
      h("div", {}, h("label", {}, "Field"), input(e, "field")),
      h("div", { class: "row" }, h("div", { class: "grow" }, h("label", {}, "Start"), input(e, "start")), h("div", { class: "grow" }, h("label", {}, "End"), input(e, "end"))),
    ),
    h("label", {}, "Details (honors, GPA, coursework)"), input(e, "details"),
    h("button", { class: "link small", onclick: () => { p.education.splice(i, 1); markDirty(); drawEdu(); } }, "Remove"))),
    h("button", { class: "small", onclick: () => { p.education.push({ school: "", degree: "", field: "", start: "", end: "", details: "" }); drawEdu(); } }, "+ Add education"));
  drawEdu();

  const certEl = h("div", {});
  const drawCerts = () => fill(certEl, ...p.certifications.map((c, i) => h("div", { class: "row", style: "margin-bottom:6px" },
    h("div", { class: "grow" }, input(c, "name", { placeholder: "Certification" })), input(c, "issuer", { placeholder: "Issuer", style: "width:180px" }), input(c, "year", { placeholder: "Year", style: "width:90px" }),
    h("button", { class: "link small", onclick: () => { p.certifications.splice(i, 1); markDirty(); drawCerts(); } }, "Remove"))),
    h("button", { class: "small", onclick: () => { p.certifications.push({ name: "", issuer: "", year: "" }); drawCerts(); } }, "+ Add certification"));
  drawCerts();

  const skills = h("textarea", { value: p.skills.join(", "), oninput: (e) => { p.skills = e.target.value.split(",").map((s) => s.trim()).filter(Boolean); markDirty(); } });

  fill(main, 
    h("div", { class: "eyebrow" }, "Your story"), h("h1", {}, "My profile"),
    h("p", { class: "sub" }, "Your single source of truth. Every resume, letter and answer is built only from what's here, so the more you add, the better the drafts."),
    fromImport ? h("div", { class: "notice warn" }, "Imported from your resume. Check everything, add anything it missed, then click Save profile.") : null,
    importPanel,
    h("div", { class: "panel" },
      h("h3", { style: "margin-top:0" }, "Basics"),
      h("div", { class: "grid2" },
        h("div", {}, h("label", {}, "Full name"), input(p, "name")),
        h("div", {}, h("label", {}, "Headline"), input(p, "headline", { placeholder: "e.g. Operations leader in healthcare" })),
        h("div", {}, h("label", {}, "Email"), input(p, "email")),
        h("div", {}, h("label", {}, "Phone"), input(p, "phone")),
        h("div", {}, h("label", {}, "Location"), input(p, "location", { placeholder: "City, State" })),
      ),
      h("label", {}, "Links"), linksEl,
      h("label", {}, "Summary"), area(p, "summary"),
    ),
    h("h2", {}, "Experience"), expEl,
    h("h2", {}, "Skills"), h("div", { class: "panel" }, h("label", { style: "margin-top:0" }, "Comma separated"), skills),
    h("h2", {}, "Education"), eduEl,
    h("h2", {}, "Certifications"), h("div", { class: "panel" }, certEl),
    h("h2", {}, "Anything else"),
    h("div", { class: "panel" }, h("label", { style: "margin-top:0" }, "Volunteering, awards, languages, side projects, what you're looking for next. Claude may draw on this."), area(p, "extra_notes", { class: "tall" })),
    h("div", { class: "sticky-actions" }, h("button", { class: "primary", onclick: async () => {
      await api("PUT", "/api/profile", p);
      dirty = false;
      toast("Profile saved");
      drawProfile(p, baseText, false);
    } }, "Save profile")),
  );
}

// ---------- Answer bank ----------

async function renderAnswerBank() {
  const { items } = await api("GET", "/api/answer-bank");
  const list = structuredClone(items);
  const listEl = h("div", { class: "panel" });
  function draw() {
    fill(listEl, ...list.map((it, i) => h("div", { class: "qa" },
      h("div", { class: "row" },
        h("input", { type: "text", class: "grow", style: "font-weight:600", value: it.question, oninput: (e) => { it.question = e.target.value; markDirty(); } }),
        h("button", { class: "link small", onclick: () => { list.splice(i, 1); markDirty(); draw(); } }, "Remove")),
      h("textarea", { value: it.answer, style: "margin-top:6px", placeholder: "Your standard answer", oninput: (e) => { it.answer = e.target.value; markDirty(); } }),
    )), h("button", { class: "small", style: "margin-top:8px", onclick: () => { list.push({ question: "", answer: "" }); draw(); } }, "+ Add question"));
  }
  draw();
  fill(main, 
    h("div", { class: "eyebrow" }, "Say it once"), h("h1", {}, "Answer bank"),
    h("p", { class: "sub" }, "Your answers to questions most applications ask. Write each one once: Claude recognizes the same question however a form words it, flips yes/no when a form asks it the other way round, and fits your answer to a checkbox, dropdown or text box. Leave one blank and Claude will flag it for you instead of guessing. Answers you save from a form are added here too."),
    listEl,
    h("div", { class: "sticky-actions" }, h("button", { class: "primary", onclick: async () => {
      await api("PUT", "/api/answer-bank", list.filter((x) => x.question.trim()));
      dirty = false;
      toast("Saved");
    } }, "Save answers")),
  );
}

// ---------- Settings ----------

function adzunaPanel(s) {
  const id = h("input", { type: "text", value: s.adzuna_app_id, placeholder: "Application ID" });
  const key = h("input", { type: "password", placeholder: s.has_adzuna ? "Saved. Paste a new key to replace it." : "Application key" });
  return h("div", { class: "panel" },
    h("h3", { style: "margin-top:0" }, "Job search: Adzuna (optional, free)"),
    h("p", { class: "muted" }, "Adzuna is a large job search engine with a free developer key. With it, suggestions cover far more employers and can search by distance from home. ",
      "Sign up at ", h("a", { href: "https://developer.adzuna.com/signup", target: "_blank", rel: "noopener" }, "developer.adzuna.com"), ", then copy the Application ID and Key from your dashboard."),
    h("div", { class: "grid2" }, h("div", {}, h("label", {}, "Application ID"), id), h("div", {}, h("label", {}, "Application key"), key)),
    h("div", { class: "actions" },
      h("button", { class: "primary", onclick: async () => {
        const body = { adzuna_app_id: id.value };
        if (key.value.trim()) body.adzuna_app_key = key.value;
        await api("PUT", "/api/settings", body);
        toast("Saved");
        renderSettings();
      } }, "Save"),
      s.has_adzuna ? h("span", { class: "pill approved" }, "Connected") : null));
}

async function renderSettings() {
  const s = await api("GET", "/api/settings");
  const key = h("input", { type: "password", placeholder: s.has_api_key ? `Saved (${s.api_key_hint}). Paste a new key to replace it.` : "sk-ant-..." });
  fill(main, 
    h("div", { class: "eyebrow" }, "Setup"), h("h1", {}, "Settings"),
    h("div", { class: "panel" },
      h("h3", { style: "margin-top:0" }, "Anthropic API key"),
      h("p", { class: "muted" }, "Create a key at console.anthropic.com under API Keys. It is stored only in this app's local database on this Mac."),
      key,
      h("div", { class: "actions" }, h("button", { class: "primary", onclick: async () => {
        if (!key.value.trim()) return toast("Paste a key first", true);
        await api("PUT", "/api/settings", { anthropic_api_key: key.value });
        toast("Key saved");
        renderSettings();
      } }, "Save key")),
    ),
    adzunaPanel(s),
    h("div", { class: "panel" },
      h("h3", { style: "margin-top:0" }, "Models"),
      h("p", {}, "Drafting: ", h("code", {}, s.draft_model)),
      h("p", {}, "Reading resumes and postings: ", h("code", {}, s.extract_model)),
    ),
  );
}

// discover.js loads after this file; start once everything is defined.
window.addEventListener("DOMContentLoaded", route);
