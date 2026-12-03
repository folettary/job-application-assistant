// Tailor content script: reads form fields on the page and fills the ones she approved.
// It never clicks buttons or submits anything.
(() => {
  if (window.__tailor) return;

  const clean = (s) => (s || "").replace(/\s+/g, " ").replace(/[*✱]+\s*$/, "").trim();

  function visible(el) {
    if (el.type === "radio" || el.type === "checkbox") {
      // Styled radios/checkboxes are often visually hidden; judge by their label instead.
      const lab = el.closest("label") || (el.id && document.querySelector(`label[for="${CSS.escape(el.id)}"]`));
      if (lab) return lab.getClientRects().length > 0;
    }
    const r = el.getClientRects();
    if (!r.length) return false;
    const st = getComputedStyle(el);
    return st.visibility !== "hidden" && st.display !== "none";
  }

  function textOf(ids) {
    return clean((ids || "").split(/\s+/).map((id) => document.getElementById(id)?.innerText || "").join(" "));
  }

  function labelFor(el) {
    if (el.getAttribute("aria-labelledby")) {
      const t = textOf(el.getAttribute("aria-labelledby"));
      if (t) return t;
    }
    if (el.id) {
      const lab = document.querySelector(`label[for="${CSS.escape(el.id)}"]`);
      if (lab && clean(lab.innerText)) return clean(lab.innerText);
    }
    const wrap = el.closest("label");
    if (wrap) {
      const copy = wrap.cloneNode(true);
      copy.querySelectorAll("input,select,textarea,option").forEach((n) => n.remove());
      if (clean(copy.innerText || copy.textContent)) return clean(copy.innerText || copy.textContent);
    }
    if (el.getAttribute("aria-label")) return clean(el.getAttribute("aria-label"));
    // Nearby text: the closest preceding label-ish element in the same field container.
    let node = el;
    for (let depth = 0; node && depth < 4; depth++) {
      node = node.parentElement;
      if (!node) break;
      const cand = node.querySelector("label, legend, [class*=label i], [class*=question i], h3, h4, p");
      if (cand && !cand.contains(el) && clean(cand.innerText).length > 1 && clean(cand.innerText).length < 500) {
        return clean(cand.innerText);
      }
    }
    return clean(el.getAttribute("placeholder") || el.getAttribute("data-automation-id") || el.name || "");
  }

  function sectionOf(el) {
    const fs = el.closest("fieldset");
    const legend = fs?.querySelector("legend");
    if (legend) return clean(legend.innerText);
    const sec = el.closest("section,[role=group],[data-automation-id*=Section i]");
    const h = sec?.querySelector("h2,h3,h4,legend");
    return h ? clean(h.innerText) : "";
  }

  let counter = 0;
  const fid = (el) => el.dataset.tailorFid || (el.dataset.tailorFid = `t${Date.now() % 100000}_${counter++}`);

  function collect() {
    const fields = [];
    const groups = new Map();
    for (const el of document.querySelectorAll("input, select, textarea")) {
      if (el.disabled || el.readOnly || !visible(el)) continue;
      const type = el.tagName === "INPUT" ? (el.type || "text").toLowerCase() : el.tagName.toLowerCase();
      if (["hidden", "submit", "button", "image", "reset", "search"].includes(type)) continue;
      if (type === "radio" || (type === "checkbox" && el.name && document.querySelectorAll(`input[type=checkbox][name="${CSS.escape(el.name)}"]`).length > 1)) {
        const key = `${type}:${el.name || fid(el)}`;
        if (!groups.has(key)) {
          const fs = el.closest("fieldset,[role=radiogroup],[role=group]");
          const question = fs?.querySelector("legend")?.innerText || (fs && fs.getAttribute("aria-labelledby") && textOf(fs.getAttribute("aria-labelledby"))) || fs?.getAttribute("aria-label") || "";
          const g = { fid: fid(el), type, label: clean(question) || labelFor(el), options: [], required: el.required, section: sectionOf(el), name: el.name };
          groups.set(key, g);
          fields.push(g);
        }
        const g = groups.get(key);
        el.dataset.tailorGroup = g.fid;
        const optLabel = (() => {
          const wrap = el.closest("label");
          if (wrap) return clean(wrap.innerText);
          if (el.id) { const l = document.querySelector(`label[for="${CSS.escape(el.id)}"]`); if (l) return clean(l.innerText); }
          return clean(el.value);
        })();
        el.dataset.tailorOption = optLabel;
        g.options.push(optLabel);
        continue;
      }
      const f = {
        fid: fid(el), type, label: labelFor(el), required: el.required || el.getAttribute("aria-required") === "true",
        name: el.name || "", autocomplete: el.getAttribute("autocomplete") || "", section: sectionOf(el),
      };
      if (type === "select") f.options = [...el.options].filter((o) => o.value !== "" || clean(o.text)).map((o) => clean(o.text)).filter((t) => t && !/^(select|choose|--)/i.test(t));
      if (type === "checkbox") f.options = ["checked"];
      if (el.maxLength > 0 && el.maxLength < 100000) f.max_length = el.maxLength;
      fields.push(f);
    }
    return fields;
  }

  // React/Vue keep their own copy of a value; use the native setter so they see the change.
  function setNative(el, value) {
    const proto = el.tagName === "TEXTAREA" ? HTMLTextAreaElement.prototype : el.tagName === "SELECT" ? HTMLSelectElement.prototype : HTMLInputElement.prototype;
    const setter = Object.getOwnPropertyDescriptor(proto, "value")?.set;
    el.focus();
    setter ? setter.call(el, value) : (el.value = value);
    el.dispatchEvent(new Event("input", { bubbles: true }));
    el.dispatchEvent(new Event("change", { bubbles: true }));
    el.blur();
  }

  function mark(el) {
    el.style.outline = "2px solid #7a68b0";
    el.style.outlineOffset = "2px";
    el.style.transition = "outline-color .3s";
  }

  function fill(assignments) {
    const results = [];
    for (const a of assignments) {
      try {
        const single = document.querySelector(`[data-tailor-fid="${a.fid}"]`);
        const groupEls = [...document.querySelectorAll(`[data-tailor-group="${a.fid}"]`)];
        if (groupEls.length) {
          const wanted = a.value.split(/\s*;\s*/).map((v) => v.toLowerCase());
          let hit = false;
          for (const el of groupEls) {
            const on = wanted.includes((el.dataset.tailorOption || "").toLowerCase());
            if (on && !el.checked) { el.click(); hit = true; mark(el.closest("label") || el); }
            else if (on) hit = true;
          }
          results.push({ fid: a.fid, ok: hit });
        } else if (single) {
          if (single.type === "checkbox") {
            if (!single.checked) single.click();
          } else if (single.tagName === "SELECT") {
            const opt = [...single.options].find((o) => clean(o.text) === a.value || o.value === a.value);
            if (!opt) { results.push({ fid: a.fid, ok: false }); continue; }
            setNative(single, opt.value);
          } else {
            setNative(single, a.value);
          }
          mark(single);
          results.push({ fid: a.fid, ok: true });
        } else {
          results.push({ fid: a.fid, ok: false });
        }
      } catch (e) {
        results.push({ fid: a.fid, ok: false, error: String(e) });
      }
    }
    return results;
  }

  // kind is "resume" or "cover_letter". Upload fields are often hidden behind a styled button, so all are considered.
  function attachFile(kind, name, b64, mime) {
    const inputs = [...document.querySelectorAll("input[type=file]")].filter((i) => !i.disabled);
    const about = (i) => labelFor(i) + " " + (i.name || "") + " " + (i.id || "") + " " + (i.closest("[class],[data-automation-id]")?.innerText || "").slice(0, 300);
    const target = kind === "cover_letter"
      ? inputs.find((i) => /cover/i.test(about(i)))
      : inputs.find((i) => /resume|r\u00e9sum\u00e9|\bcv\b/i.test(about(i)) && !/cover/i.test(labelFor(i))) || (inputs.length === 1 ? inputs[0] : null);
    if (!target) return { ok: false, reason: "No upload field found on this page." };
    const bytes = Uint8Array.from(atob(b64), (c) => c.charCodeAt(0));
    const dt = new DataTransfer();
    dt.items.add(new File([bytes], name, { type: mime }));
    target.files = dt.files;
    target.dispatchEvent(new Event("input", { bubbles: true }));
    target.dispatchEvent(new Event("change", { bubbles: true }));
    mark(target.closest("label,div") || target);
    return { ok: true };
  }

  function pageDigest() {
    const lines = collect().map((f) => `- [${f.type}] ${f.label}${f.options?.length ? "  options: " + f.options.join(" / ") : ""}${f.required ? "  (required)" : ""}`);
    const text = document.body.innerText;
    return {
      url: location.href,
      title: document.title,
      text,
      digest: `PAGE TITLE: ${document.title}\n\n` + (lines.length ? `FORM CONTROLS:\n${lines.join("\n")}\n\n` : "") + `PAGE TEXT:\n${text}`,
    };
  }

  // Other sites' frames on this page (e.g. a Greenhouse form embedded on a company site).
  function frameOrigins() {
    const out = new Set();
    for (const f of document.querySelectorAll("iframe[src]")) {
      try {
        const o = new URL(f.src, location.href).origin;
        if (o.startsWith("https://") && o !== location.origin) out.add(o);
      } catch (e) { /* ignore */ }
    }
    return [...out];
  }

  window.__tailor = { collect, fill, attachFile, pageDigest, frameOrigins };
})();
