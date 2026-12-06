/* C2: the Studio's opt-in checks for one run (backend/run_options.py) - one control per option, built from the
   server's catalog: its description, default, what it needs and what this machine supports. Tokens are password
   inputs: sent with this run only, never stored in the browser, never shown back. The effective configuration
   (this run's value, .env's or the default - secrets only 'set' / 'not set') is shown before the run starts. */
(function () {
  "use strict";
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
  const HEADERS = { "Content-Type": "application/json", "X-Agentic-QA": "1" };

  function control(o, id) {
    const cap = o.capability || {};
    const note = cap.note ? `<span class="ro-cap ro-${esc(cap.status)}">${esc(cap.status === "available" ? "" : cap.status + ": ")}${esc(cap.note)}</span>` : "";
    const def = o.kind === "secret" ? (o.env_set ? "set in .env (leave empty to use it)" : "not set")
      : (o.env_value ? `.env: ${o.env_value}` : (o.kind === "bool" ? "off by default" : "empty by default"));
    const help = `<small class="ro-help" id="${id}-help">${esc(o.help)} <span class="muted">(${esc(def)})</span></small>${note}`;
    if (o.kind === "bool") {
      const unsupported = cap.status === "unsupported" && o.key !== "ios_network_check";
      return `<label class="tick ro-item"><input type="checkbox" id="${id}" data-key="${esc(o.key)}" aria-describedby="${id}-help" ${unsupported ? "disabled" : ""}>
        <span><b>${esc(o.label)}</b>${o.needs === "orders" ? ' <span class="pill warn">places test orders</span>' : ""}<br>${help}</span></label>`;
    }
    if (o.kind === "list") {
      const have = (cap.installed || {});
      return `<fieldset class="ro-item ro-list"><legend>${esc(o.label)}</legend>${(o.choices || []).map((c) =>
        `<label class="tick"><input type="checkbox" data-key="${esc(o.key)}" data-choice="${esc(c)}"><span>${esc(c === "webkit" ? "WebKit (not Safari)" : c === "msedge" ? "Microsoft Edge" : c === "chrome" ? "Google Chrome" : "Firefox")}${have[c] === false ? ' <span class="muted">– not installed here (reported as not verified)</span>' : ""}</span></label>`).join("")}
        ${help}</fieldset>`;
    }
    const input = o.kind === "json"
      ? `<textarea id="${id}" data-key="${esc(o.key)}" rows="2" spellcheck="false" maxlength="8000" placeholder="${esc(o.placeholder || "")}" aria-describedby="${id}-help"></textarea>`
      : `<input id="${id}" data-key="${esc(o.key)}" type="${o.kind === "secret" ? "password" : "text"}" ${o.kind === "secret" ? 'autocomplete="new-password"' : ""} spellcheck="false" maxlength="8000" placeholder="${esc(o.placeholder || "")}" aria-describedby="${id}-help">`;
    return `<label class="ro-item ro-wide">${esc(o.label)}${o.kind === "secret" ? ' <span class="muted small">(protected – this run only)</span>' : ""}${input}${help}</label>`;
  }

  function mount(box, { target = "web", context = () => ({}), onChange = () => {} } = {}) {
    let options = [];
    const state = { box, target };
    box.innerHTML = '<p class="muted small">Loading the optional checks…</p>';
    const ready = fetch(`/api/run-options?target=${encodeURIComponent(target)}`, { headers: HEADERS })
      .then((r) => r.ok ? r.json() : Promise.reject(new Error(`HTTP ${r.status}`)))
      .then((data) => {
        options = data.options || [];
        if (!options.length) { box.innerHTML = '<p class="muted small">No optional checks for this kind of run.</p>'; return; }
        const groups = {};
        options.forEach((o, i) => { (groups[o.group] = groups[o.group] || []).push(control(o, `ro-${target}-${i}`)); });
        box.innerHTML = Object.entries(groups).map(([g, items]) => `<fieldset class="ro-group"><legend>${esc(g)}</legend>${items.join("")}</fieldset>`).join("")
          + `<div class="ro-effective" aria-live="polite"><h4>Effective configuration for this run</h4><div class="ro-table"></div><p class="ro-errors" role="alert" hidden></p></div>`;
        box.addEventListener("input", schedule);
        box.addEventListener("change", schedule);
        refresh();
      })
      .catch((e) => { box.innerHTML = `<p class="muted small">The optional checks could not be loaded (${esc(e.message)}). The run uses .env.</p>`; });

    function values() {
      const out = {};
      for (const o of options) {
        const els = box.querySelectorAll(`[data-key="${o.key}"]`);
        if (o.kind === "bool") { if (els[0] && els[0].checked) out[o.key] = true; continue; }
        if (o.kind === "list") {
          const picked = [...els].filter((e) => e.checked).map((e) => e.dataset.choice);
          if (picked.length) out[o.key] = picked.join(",");
          continue;
        }
        const v = els[0] ? els[0].value.trim() : "";
        if (v) out[o.key] = v;
      }
      return out;
    }
    state.values = values;
    let timer = null;
    function schedule() { clearTimeout(timer); timer = setTimeout(refresh, 250); onChange(); }
    async function refresh() {
      const table = box.querySelector(".ro-table"), err = box.querySelector(".ro-errors");
      if (!table) return;
      const ctx = context() || {};
      // (orders need staging + 'test copy' + test payment: shown disabled with the reason until they are given)
      for (const o of options.filter((x) => x.needs === "orders")) {
        const el = box.querySelector(`[data-key="${o.key}"]`);
        const why = ctx.environment !== "staging" ? "Environment: Staging" : !ctx.writes_confirmed ? "confirm 'This really is a test copy'"
          : !ctx.test_payment ? "the payment provider's test mode" : "";
        if (el) { el.disabled = !!why; if (why) el.checked = false; el.title = why ? `Needs: ${why}` : ""; }
      }
      try {
        const res = await fetch("/api/run-options/preview", { method: "POST", headers: HEADERS,
          body: JSON.stringify({ target, environment: ctx.environment || "test", writes_confirmed: !!ctx.writes_confirmed,
                                 test_payment: !!ctx.test_payment, values: values() }) });
        const data = await res.json();
        const shown = (data.options || []).filter((r) => r.source !== "default" || r.status !== "off");
        table.innerHTML = shown.length ? `<table class="mini"><tr><th>Check</th><th>Value</th><th>From</th><th>Status</th></tr>${shown.map((r) =>
          `<tr><td>${esc(r.label)}</td><td class="ro-val">${esc(r.value === true ? "on" : r.value === false ? "off" : r.value)}</td><td>${esc(r.source)}</td><td>${esc(r.status)}</td></tr>`).join("")}</table>`
          : '<p class="muted small">Every optional check is off (the defaults).</p>';
        err.hidden = !(data.errors || []).length;
        err.textContent = (data.errors || []).join(" · ");
        state.errors = data.errors || [];
      } catch (_) { /* (the server checks the values again when the run starts) */ }
    }
    state.refresh = refresh;
    state.ready = ready;
    return state;
  }

  window.QpilotRunOptions = { mount };
})();
