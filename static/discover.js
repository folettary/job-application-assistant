// "For you": jobs Tailor suggests from her profile and search preferences.
// Uses the helpers in app.js (h, fill, api, toast, icon, avatar, relTime, openModal).
"use strict";

Object.assign(ICONS, {
  compass: '<svg viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><circle cx="10" cy="10" r="7"/><path d="M12.8 7.2l-1.6 4-4 1.6 1.6-4z"/></svg>',
  refresh: '<svg viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M15.5 8A6 6 0 004.6 6.5M4.5 12a6 6 0 0010.9 1.5"/><path d="M15.5 3.5V8H11M4.5 16.5V12H9"/></svg>',
  bookmark: '<svg viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round"><path d="M5.5 3.5h9v13L10 13l-4.5 3.5z"/></svg>',
  bookmarkFill: '<svg viewBox="0 0 20 20" fill="currentColor" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round"><path d="M5.5 3.5h9v13L10 13l-4.5 3.5z"/></svg>',
  x: '<svg viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><path d="M5.5 5.5l9 9M14.5 5.5l-9 9"/></svg>',
  pin: '<svg viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="M10 17s5.5-4.8 5.5-9a5.5 5.5 0 00-11 0c0 4.2 5.5 9 5.5 9z"/><circle cx="10" cy="8" r="2"/></svg>',
  laptop: '<svg viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><rect x="4" y="4.5" width="12" height="8" rx="1.5"/><path d="M2.5 15.5h15"/></svg>',
  split: '<svg viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="M3.5 9.5L10 4l6.5 5.5"/><path d="M5 8.5v7.5h4v-4h2"/><rect x="12.5" y="12" width="5" height="4" rx=".8"/></svg>',
  building: '<svg viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><rect x="4.5" y="3.5" width="11" height="13" rx="1.2"/><path d="M8 7h1M11 7h1M8 10h1M11 10h1M9 16.5v-3h2v3"/></svg>',
  wallet: '<svg viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="5.5" width="14" height="10" rx="2"/><path d="M13.5 10.5h.5M3 8.5h14"/></svg>',
  clock: '<svg viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round"><circle cx="10" cy="10" r="6.5"/><path d="M10 6.5V10l2.5 1.5"/></svg>',
  target: '<svg viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.7"><circle cx="10" cy="10" r="6.5"/><circle cx="10" cy="10" r="3"/><circle cx="10" cy="10" r=".6" fill="currentColor"/></svg>',
  sliders: '<svg viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round"><path d="M4 6h7M15 6h1M4 14h1M9 14h7"/><circle cx="13" cy="6" r="2"/><circle cx="7" cy="14" r="2"/></svg>',
});

const WORK = {
  remote: { label: "Remote", icon: "laptop", hint: "Work from home" },
  hybrid: { label: "Hybrid", icon: "split", hint: "Some days in the office" },
  onsite: { label: "On-site", icon: "building", hint: "In the office daily" },
};
const JOB_TYPES = { full_time: "Full-time", part_time: "Part-time", contract: "Contract" };
const DISMISS_REASONS = ["Not my field", "Wrong level", "Too far", "Pay too low", "Company isn't for me"];

let discoverTab = "foryou";
let discoverPoll = null;

// ---------- sidebar badge ----------

async function refreshBadge() {
  try {
    const { unseen } = await api("GET", "/api/discover/badge", undefined, null, { quiet: true });
    const b = document.getElementById("discover-badge");
    if (b) { b.textContent = unseen > 9 ? "9+" : String(unseen); b.hidden = !unseen; }
  } catch { /* the badge is a nicety */ }
}
setInterval(refreshBadge, 5 * 60 * 1000);
window.addEventListener("hashchange", () => { refreshBadge(); document.querySelectorAll(".modal-overlay").forEach((m) => m.remove()); });
refreshBadge();

// ---------- small pieces ----------

function scoreRing(score, by) {
  const s = Math.max(0, Math.min(100, score || 0));
  const r = 19, c = 2 * Math.PI * r;
  const tone = s >= 80 ? "great" : s >= 65 ? "good" : "ok";
  const el = h("div", { class: `ring ring-${tone}`, title: by === "claude" ? "How well Claude thinks it fits you" : "Keyword match with your profile" });
  el.innerHTML = `<svg viewBox="0 0 48 48"><circle cx="24" cy="24" r="${r}" class="ring-bg"/><circle cx="24" cy="24" r="${r}" class="ring-fg" stroke-dasharray="${(s / 100) * c} ${c}"/></svg>`;
  el.append(h("span", { class: "ring-num" }, String(s)));
  return el;
}

const metaChip = (ic, text, cls) => (text ? h("span", { class: "mchip " + (cls || "") }, icon(ic), text) : null);

function prefsSummary(p, rolesUsed) {
  const modes = p.work_modes.map((m) => WORK[m].label);
  const where = p.home
    ? (p.distance_miles ? `Within ${p.distance_miles} mi of ${p.home}` : `Near ${p.home}`)
    : (p.work_modes.length === 1 && p.work_modes[0] === "remote" ? "" : "Add your home location");
  return [
    metaChip("target", (p.roles.length ? p.roles : rolesUsed).join(", ") || "Add the roles you want"),
    metaChip("pin", where),
    metaChip("laptop", modes.length === 3 ? "Remote, hybrid or on-site" : modes.join(" or ")),
    p.min_salary ? metaChip("wallet", `$${Math.round(p.min_salary / 1000)}k+`) : null,
    metaChip("clock", p.job_types.map((t) => JOB_TYPES[t]).join(", ") + ` · last ${p.posted_within_days} days`),
  ];
}

// ---------- page ----------

async function renderDiscover() {
  clearTimeout(discoverPoll);
  const [data, { profile }] = await Promise.all([api("GET", "/api/discover"), api("GET", "/api/profile")]);
  drawDiscover(data, profile);
  if (data.state.running) pollDiscover();
}

function pollDiscover() {
  clearTimeout(discoverPoll);
  discoverPoll = setTimeout(async () => {
    if (!location.hash.startsWith("#/discover")) return;
    const data = await api("GET", "/api/discover", undefined, null, { quiet: true }).catch(() => null);
    if (!data) return;
    const { profile } = await api("GET", "/api/profile");
    drawDiscover(data, profile);
    if (data.state.running) pollDiscover();
    else { refreshBadge(); toast(data.leads.length ? "Your matches are up to date" : "Search finished"); }
  }, 2000);
}

function drawDiscover(data, profile) {
  const { prefs, meta, state } = data;
  const hasProfile = !!profile.experiences?.length;
  const configured = !!(meta.last_run || prefs.roles.length || prefs.home || prefs.companies.length);

  const refreshBtn = h("button", { class: "primary", disabled: state.running || !hasProfile, onclick: async () => {
    try {
      const d = await api("POST", "/api/discover/refresh");
      drawDiscover(d, profile);
      pollDiscover();
    } catch { /* toast shown */ }
  } }, icon("refresh", state.running ? "spin" : ""), state.running ? "Searching…" : "Find new matches");

  const head = h("header", { class: "page-head" },
    h("div", { class: "grow" },
      h("div", { class: "eyebrow" }, "Suggested for you"),
      h("h1", {}, "Jobs worth a look"),
      h("p", { class: "sub" }, "Fresh roles matched to your experience. Nothing is ever applied to for you: you pick the ones worth your time."),
    ),
    configured ? h("button", { onclick: () => openPrefs(data, profile) }, icon("sliders"), "Preferences") : null,
    configured ? refreshBtn : null,
  );

  if (!hasProfile) {
    return fill(main, head, h("div", { class: "empty" },
      h("div", { class: "empty-art" }, icon("compass")),
      h("h3", { class: "serif" }, "First, tell me about you"),
      h("p", { class: "muted" }, "Suggestions are matched to your experience, so start by importing your resume on your profile."),
      h("a", { class: "button primary", href: "#/profile" }, "Go to my profile")));
  }

  if (!configured) {
    return fill(main, head, h("div", { class: "card hero" },
      h("div", { class: "hero-art" }, icon("compass")),
      h("div", { class: "grow" },
        h("h2", { class: "serif", style: "margin:0 0 6px" }, "What are you looking for?"),
        h("p", { class: "muted", style: "margin:0 0 16px" }, "Tell me the kind of role, where you'd like to work and what matters to you. I'll look for new openings twice a day and show you only the ones that fit."),
        h("button", { class: "primary", onclick: () => openPrefs(data, profile) }, icon("sparkle"), "Set up my job search")),
    ));
  }

  const summary = h("button", { class: "prefs-bar", onclick: () => openPrefs(data, profile) },
    h("div", { class: "mchips" }, prefsSummary(prefs, data.roles_used)), h("span", { class: "edit" }, "Edit"));

  const sources = (meta.sources || []).filter((s) => !s.error);
  const errors = (meta.sources || []).filter((s) => s.error);
  const statusLine = state.running
    ? h("div", { class: "status-line live" }, h("span", { class: "pulse" }), state.stage || "Searching…")
    : h("div", { class: "status-line" },
        meta.last_run ? `Updated ${relTime(meta.last_run)}` : "Not searched yet",
        sources.length ? `  ·  checked ${sources.map((s) => s.label).join(", ")}` : "",
        errors.length ? h("span", { class: "warn-text", title: errors.map((e) => `${e.label}: ${e.error}`).join("\n") }, `  ·  ${errors.length} source${errors.length > 1 ? "s" : ""} didn't answer`) : null);

  const notices = [
    !data.has_claude ? h("div", { class: "notice soft" }, icon("sparkle"), h("span", {},
      "Ranked by keyword match for now. ", h("a", { href: "#/settings" }, "Add an API key"), " and Claude will read each posting and tell you why it fits, in plain words.")) : null,
    (state.warning || meta.warning) && !state.running ? h("div", { class: "notice warn" }, state.warning || meta.warning) : null,
    state.error ? h("div", { class: "notice warn" }, state.error) : null,
  ];

  const tabs = [["foryou", "For you", data.leads.length], ["saved", "Saved", data.saved.length], ["passed", "Passed", data.passed.length]];
  const tabBar = h("div", { class: "filters" }, tabs.map(([k, label, n]) => h("button", {
    class: "filter" + (discoverTab === k ? " active" : ""), onclick: () => { discoverTab = k; drawDiscover(data, profile); },
  }, label, h("span", { class: "count" }, n))));

  const list = { foryou: data.leads, saved: data.saved, passed: data.passed }[discoverTab];
  let body;
  if (list.length) {
    body = h("div", { class: "lead-list" }, list.map((l, i) => leadCard(l, i, data, profile)));
  } else if (discoverTab === "foryou") {
    body = h("div", { class: "empty" },
      h("div", { class: "empty-art" }, icon(state.running ? "refresh" : "compass", state.running ? "spin" : "")),
      h("h3", { class: "serif" }, state.running ? "Looking now…" : meta.last_run ? "No new matches right now" : "Ready when you are"),
      h("p", { class: "muted" }, state.running
        ? "This takes a minute or two. You can keep working; the results will wait here."
        : meta.last_run
          ? "I check again about twice a day while Tailor is open. Widening the distance, adding a role or following a few companies brings in more."
          : "Press Find new matches to run your first search."));
  } else {
    body = h("div", { class: "empty slim" }, h("p", { class: "muted" }, discoverTab === "saved" ? "Jobs you save show up here." : "Jobs you pass on show up here, in case you change your mind."));
  }

  fill(main, head, summary, statusLine, notices, tabBar, body,
    discoverTab === "foryou" && data.more > 0 && !state.running
      ? h("p", { class: "muted small-note" }, `${data.more} more didn't make the cut: weaker fits, or ones that miss your preferences.`) : null);

  if (discoverTab === "foryou" && data.unseen) api("POST", "/api/discover/seen", undefined, null, { quiet: true }).then(refreshBadge).catch(() => {});
}

function leadCard(l, i, data, profile) {
  const card = h("article", { class: "lead", style: `animation-delay:${Math.min(i, 12) * 35}ms` });
  const remove = (msg) => {
    card.classList.add("leaving");
    setTimeout(async () => { if (msg) toast(msg); drawDiscover(await api("GET", "/api/discover"), profile); }, 220);
  };
  const setStatus = async (status, reason, msg) => {
    await api("POST", `/api/leads/${l.id}/status`, { status, reason });
    remove(msg);
  };
  const reasons = h("div", { class: "dismiss", hidden: true },
    h("span", { class: "muted" }, "What's off?"),
    DISMISS_REASONS.map((r) => h("button", { class: "small pill-btn", onclick: () => setStatus("dismissed", r, "Got it. I'll keep that in mind.") }, r)),
    h("button", { class: "small link", onclick: () => setStatus("dismissed", "", "Passed") }, "Just hide it"));

  const start = async () => {
    const r = await api("POST", `/api/leads/${l.id}/start`, undefined, "Pulling in the full posting and its application questions…");
    if (r.message) toast(r.message);
    location.hash = `#/job/${r.id}`;
  };

  const posted = l.posted_at ? relTime(l.posted_at) : "";
  const far = l.distance_mi != null && l.workplace !== "remote" ? (l.distance_mi < 3 ? "near home" : `${Math.round(l.distance_mi)} mi away`) : "";
  const where = [l.location, far].filter(Boolean).join(" · ");
  const wp = WORK[l.workplace];

  fill(card,
    h("div", { class: "lead-top" },
      l.score != null ? scoreRing(l.score, l.by) : avatar(l.company),
      h("div", { class: "grow" },
        h("div", { class: "lead-title" }, l.title, l.new && l.status === "new" ? h("span", { class: "new-dot" }, "New") : null),
        h("div", { class: "job-meta" }, h("strong", {}, l.company), where ? h("span", {}, where) : null),
      ),
      h("div", { class: "lead-actions" },
        l.job_id ? h("a", { class: "button", href: `#/job/${l.job_id}` }, "Open application")
          : h("button", { class: "primary", onclick: start }, "Start application"),
        l.status === "new" ? h("button", { class: "icon-btn", title: "Save for later", "aria-label": "Save for later", onclick: () => setStatus("saved", "", "Saved for later") }, icon("bookmark")) : null,
        l.status === "saved" ? h("button", { class: "icon-btn on", title: "Remove from saved", "aria-label": "Remove from saved", onclick: () => setStatus("new", "", "Moved back to For you") }, icon("bookmarkFill")) : null,
        l.status === "dismissed"
          ? h("button", { class: "small", onclick: () => setStatus("new", "", "Brought back") }, "Bring back")
          : h("button", { class: "icon-btn", title: "Not for me", "aria-label": "Not for me", onclick: () => { reasons.hidden = !reasons.hidden; } }, icon("x")),
      ),
    ),
    h("div", { class: "mchips" },
      wp ? metaChip(wp.icon, wp.label, "wp-" + l.workplace) : null,
      metaChip("wallet", l.salary),
      metaChip("clock", [JOB_TYPES[l.job_type], posted ? `posted ${posted}` : ""].filter(Boolean).join(" · ")),
    ),
    l.why ? h("p", { class: "lead-why" + (l.by === "claude" ? " ai" : "") }, l.by === "claude" ? icon("sparkle") : null, h("span", {}, l.why)) : null,
    l.concerns?.length ? h("ul", { class: "lead-concerns" }, l.concerns.map((c) => h("li", {}, c))) : null,
    l.status === "dismissed" && l.dismiss_reason ? h("p", { class: "muted small-note" }, `You said: ${l.dismiss_reason}`) : null,
    reasons,
    h("div", { class: "lead-foot" },
      h("a", { href: l.url, target: "_blank", rel: "noopener", class: "ext" }, "View posting", icon("link")),
      h("span", { class: "muted" }, l.source === "companies" ? `From the ${l.source_label} job board` : `via ${l.source_label}`),
    ),
  );
  return card;
}

// ---------- preferences ----------

function tagInput(values, placeholder) {
  const wrap = h("div", { class: "tag-input" });
  const input = h("input", { type: "text", placeholder });
  const add = (v) => {
    v = v.trim();
    if (v && !values.some((x) => x.toLowerCase() === v.toLowerCase())) values.push(v);
    input.value = "";
    draw();
  };
  input.addEventListener("keydown", (e) => {
    if ((e.key === "Enter" || e.key === ",") && input.value.trim()) { e.preventDefault(); add(input.value); }
    else if (e.key === "Backspace" && !input.value && values.length) { values.pop(); draw(); }
  });
  input.addEventListener("blur", () => input.value.trim() && add(input.value));
  function draw() {
    fill(wrap, values.map((v, i) => h("span", { class: "tag-chip" }, v,
      h("button", { "aria-label": `Remove ${v}`, onclick: () => { values.splice(i, 1); draw(); } }, "×"))), input);
  }
  wrap.addEventListener("click", (e) => e.target === wrap && input.focus());
  draw();
  wrap.addValue = add;
  wrap.redraw = draw;
  return wrap;
}

function toggleCard(on, label, hint, ic, onchange) {
  const b = h("button", { type: "button", class: "toggle-card" + (on ? " on" : ""), "aria-pressed": on ? "true" : "false" },
    h("span", { class: "tc-icon" }, icon(ic)), h("span", {}, h("strong", {}, label), h("small", {}, hint)), h("span", { class: "tc-check" }, icon("check")));
  b.addEventListener("click", () => { const now = !b.classList.contains("on"); b.classList.toggle("on", now); b.setAttribute("aria-pressed", String(now)); onchange(now); });
  return b;
}

function switchRow(on, title, desc, onchange, extra) {
  const input = h("input", { type: "checkbox", checked: on, onchange: (e) => onchange(e.target.checked) });
  return h("label", { class: "switch-row" }, h("span", { class: "grow" }, h("strong", {}, title), h("small", {}, desc, extra || "")),
    h("span", { class: "switch" }, input, h("span", { class: "slider" })));
}

function openPrefs(data, profile) {
  const p = structuredClone(data.prefs);
  if (!p.roles.length && data.roles_used?.length && !data.meta.last_run) p.roles = [...data.roles_used];

  const roles = tagInput(p.roles, "Type a job title and press Enter");
  const suggest = h("button", { class: "small", onclick: async () => {
    const r = await api("POST", "/api/discover/suggest-roles", undefined, data.has_claude ? "Claude is reading your profile…" : null);
    r.roles.forEach((x) => roles.addValue(x));
    if (r.by !== "claude") toast("Added titles from your profile");
  } }, icon("sparkle"), "Suggest from my resume");

  const home = h("input", { type: "text", value: p.home, placeholder: "City and state, or ZIP code", oninput: (e) => (p.home = e.target.value) });
  const distLabel = h("span", { class: "range-value" });
  const showDist = () => (distLabel.textContent = p.distance_miles ? `${p.distance_miles} miles` : "Any distance");
  const dist = h("input", { type: "range", min: 0, max: 100, step: 5, value: p.distance_miles, class: "range",
    oninput: (e) => { p.distance_miles = +e.target.value; showDist(); } });
  showDist();

  const regionBox = h("div", { hidden: !p.work_modes.includes("remote") },
    h("label", {}, "For remote jobs, I live in"),
    h("input", { type: "text", value: p.remote_region, placeholder: "United States", oninput: (e) => (p.remote_region = e.target.value) }));
  const setMode = (m, on) => {
    p.work_modes = on ? [...new Set([...p.work_modes, m])] : p.work_modes.filter((x) => x !== m);
    regionBox.hidden = !p.work_modes.includes("remote");
  };

  const salary = h("input", { type: "text", inputmode: "numeric", value: p.min_salary ? p.min_salary.toLocaleString() : "", placeholder: "No minimum",
    oninput: (e) => { p.min_salary = +e.target.value.replace(/[^0-9]/g, "") || 0; } });

  const avoid = tagInput(p.avoid, "Words or companies to skip, e.g. night shift");
  const notes = h("textarea", { value: p.notes, placeholder: "Anything else? e.g. I'd love healthcare or nonprofit work, and I'd rather not travel much.", oninput: (e) => (p.notes = e.target.value) });

  const companyList = h("div", { class: "company-list" });
  const drawCompanies = () => fill(companyList, p.companies.length
    ? p.companies.map((c) => h("span", { class: "tag-chip co" }, avatar(c.name), c.name, h("small", {}, c.ats),
        h("button", { "aria-label": `Unfollow ${c.name}`, onclick: async () => {
          await api("DELETE", `/api/discover/companies/${encodeURIComponent(c.ats)}/${encodeURIComponent(c.token)}`);
          p.companies = p.companies.filter((x) => !(x.ats === c.ats && x.token === c.token));
          drawCompanies();
        } }, "×")))
    : h("p", { class: "muted small-note", style: "margin:0" }, "None yet. Following employers you admire means you'll hear about their openings first."));
  drawCompanies();
  const coLink = h("input", { type: "url", placeholder: "Paste a company's careers page or one of its job links" });
  const follow = async () => {
    if (!coLink.value.trim()) return;
    const r = await api("POST", "/api/discover/companies", { link: coLink.value }, "Finding their job board…");
    p.companies = r.prefs.companies;
    coLink.value = "";
    drawCompanies();
    toast(`Following ${r.company.name} (${r.open_jobs} open job${r.open_jobs === 1 ? "" : "s"})`);
  };
  coLink.addEventListener("keydown", (e) => e.key === "Enter" && follow());

  const section = (n, title, sub, ...kids) => h("section", { class: "pref-section" },
    h("div", { class: "pref-head" }, h("span", { class: "pref-n" }, n), h("div", {}, h("h3", {}, title), sub ? h("p", { class: "muted" }, sub) : null)), ...kids);

  const close = openModal(h("div", { class: "prefs" },
    h("div", { class: "eyebrow" }, "Search preferences"),
    h("h2", { class: "modal-title" }, "What are you looking for?"),
    h("p", { class: "sub" }, "I'll use these to look for new openings twice a day. Only jobs that fit make it to your list."),

    section("1", "Roles", "Job titles you'd be glad to see. I also match on your experience, so similar titles still show up.",
      roles, h("div", { class: "actions", style: "margin-top:8px" }, suggest)),

    section("2", "Where and how", null,
      h("div", { class: "toggle-grid" }, Object.entries(WORK).map(([k, w]) => toggleCard(p.work_modes.includes(k), w.label, w.hint, w.icon, (on) => setMode(k, on)))),
      h("div", { class: "grid2" },
        h("div", {}, h("label", {}, "Home"), home),
        h("div", {}, h("label", {}, "How far would you commute? ", distLabel), dist)),
      regionBox),

    section("3", "Pay and schedule", null,
      h("div", { class: "grid2" },
        h("div", {}, h("label", {}, "Minimum salary (per year)"), h("div", { class: "prefix" }, h("span", {}, "$"), salary)),
        h("div", {}, h("label", {}, "Posted in the last"), h("select", { onchange: (e) => (p.posted_within_days = +e.target.value) },
          [3, 7, 14, 30].map((d) => h("option", { value: d, selected: p.posted_within_days === d }, `${d} days`))))),
      h("label", {}, "Job type"),
      h("div", { class: "pill-toggles" }, Object.entries(JOB_TYPES).map(([k, label]) => {
        const b = h("button", { type: "button", class: "pill-toggle" + (p.job_types.includes(k) ? " on" : "") }, label);
        b.onclick = () => { const on = !b.classList.contains("on"); b.classList.toggle("on", on); p.job_types = on ? [...p.job_types, k] : p.job_types.filter((x) => x !== k); };
        return b;
      })),
      h("label", { class: "check" }, h("input", { type: "checkbox", checked: p.hide_unlisted_salary, onchange: (e) => (p.hide_unlisted_salary = e.target.checked) }),
        "Hide jobs that don't list pay")),

    section("4", "Fine-tuning", data.has_claude ? "Claude reads your note when judging each job." : "With an API key, Claude reads your note when judging each job.",
      h("label", { style: "margin-top:0" }, "Skip anything mentioning"), avoid,
      h("label", {}, "In your own words"), notes),

    section("5", "Where to look", null,
      switchRow(p.sources.muse !== false, "The Muse", "Openings at thousands of US employers, near home or remote.", (on) => (p.sources.muse = on)),
      switchRow(p.sources.remotive !== false, "Remotive", "Remote jobs. Checked a few times a day, as they ask.", (on) => (p.sources.remotive = on)),
      switchRow(p.sources.adzuna !== false, "Adzuna", "The widest search, and the best one for distance from home.", (on) => (p.sources.adzuna = on),
        data.has_adzuna ? "" : h("span", {}, " Needs a free key: ", h("a", { href: "#/settings", onclick: () => close() }, "add it in Settings"), ".")),
      h("label", {}, "Companies you follow"),
      companyList,
      h("div", { class: "url-row", style: "margin-top:8px" }, coLink, h("button", { onclick: follow }, icon("plus"), "Follow"))),

    h("div", { class: "actions end sticky-foot" },
      h("button", { class: "ghost", onclick: () => close() }, "Cancel"),
      h("button", { class: "primary", onclick: async () => {
        roles.querySelector("input").value.trim() && roles.addValue(roles.querySelector("input").value);
        if (!p.work_modes.length) return toast("Pick at least one way of working", true);
        if (!p.job_types.length) return toast("Pick at least one job type", true);
        if (!p.roles.length && !p.companies.length) return toast("Add at least one role, or follow a company", true);
        if (!p.home.trim() && p.work_modes.some((m) => m !== "remote")) toast("Tip: add your home so I can check the distance");
        const d = await api("PUT", "/api/discover/prefs", p);
        close();
        discoverTab = "foryou";
        if (!location.hash.startsWith("#/discover")) location.hash = "#/discover";
        else { drawDiscover(d, profile); if (d.state.running) pollDiscover(); }
      } }, icon("sparkle"), "Save and find matches")),
  ), null);
  document.querySelector(".modal").classList.add("wide");
}
