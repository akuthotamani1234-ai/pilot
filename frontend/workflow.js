/* Shared workflow selection and server-enforced privacy settings. AI-assisted testing runs here with the chosen
   Qpilot AI model; there is no external assistant or MCP. No automation starts here. */
(function () {
  "use strict";
  const $ = (id) => document.getElementById(id);
  const state = { engine: "web", workflow: "standard", busy: false, loaded: false, privacy: null,
    lastAttachedId: null, targets: { web: "", android: "" } };
  let focusBeforePrivacy = null;

  function detail(data, fallback) {
    if (typeof data.detail === "string") return data.detail;
    if (Array.isArray(data.detail)) return data.detail.map((item) => item.msg || "").join(" ");
    return fallback;
  }

  async function api(path, options) {
    const response = await fetch(path, options);
    const data = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(detail(data, "The workspace could not complete this request."));
    return data;
  }

  function render() {
    document.body.dataset.workflow = state.workflow;
    const aiAssisted = state.workflow === "mcp";
    const android = state.engine === "android";
    $("standardWorkflowBtn").classList.toggle("selected", !aiAssisted);
    $("mcpWorkflowBtn").classList.toggle("selected", aiAssisted);
    $("standardWorkflowBtn").setAttribute("aria-pressed", String(!aiAssisted));
    $("mcpWorkflowBtn").setAttribute("aria-pressed", String(aiAssisted));
    $("standardWorkflowBtn").disabled = state.busy;
    $("mcpWorkflowBtn").disabled = state.busy;
    const label = !state.loaded ? "Privacy unavailable" : state.privacy.mode === "local" ? "Local only" : "Cloud assisted";
    $("privacyStatusBtn").textContent = label;
    $("workflowPrivacyBadge").textContent = label;
    $("workflowPrivacyBadge").dataset.mode = state.loaded ? state.privacy.mode : "unknown";
    $("privacySave").disabled = state.busy || !state.loaded;
    $("privacyForm").querySelectorAll("input").forEach((input) => { input.disabled = state.busy || !state.loaded; });
    // The AI-assisted panel is web-only. For Android, AI-assisted reuses the Standard Android form; only the run
    // button's wording changes, so there is a single "Run it here with Qpilot AI" path on both platforms.
    $("mcpPanel").hidden = !(aiAssisted && !android);
    if (android && $("androidStart") && !state.busy) {
      $("androidStart").textContent = aiAssisted ? "Run it here with Qpilot AI" : "Start Android test";
    }
    // The plain-English "what to test" box is what makes Android AI-assisted different from Standard:
    // show it only in AI-assisted mode. Its value feeds the run's requirements (see androidRequest).
    if ($("androidAiIntent")) $("androidAiIntent").hidden = !(aiAssisted && android);
    const mcpTargetLabel = $("mcpTargetLabel");
    if (mcpTargetLabel) mcpTargetLabel.textContent = "Website URL";
    updateAndroidProviders();
    window.QpilotMcpSettings?.mount(state.engine, state.workflow, state.busy);
  }

  function updateAndroidProviders() {
    const select = $("androidProvider");
    if (!select) return;
    Array.from(select.options).forEach((option) => {
      option.disabled = !!option.value && !providerAllowed(option.value);
    });
    if (select.value && !providerAllowed(select.value)) {
      select.value = "ollama";
      $("androidModel").value = "";
    }
    select.options[0].textContent = state.loaded && state.privacy.mode === "cloud"
      ? "Use configured provider" : "Use local configuration";
  }

  function providerAllowed(provider) {
    return state.loaded && state.privacy.allowed_providers.includes(provider);
  }

  async function loadPrivacy() {
    try {
      state.privacy = await api("/api/settings/privacy");
      state.loaded = true;
      render();
      window.dispatchEvent(new CustomEvent("blowai:privacychange", { detail: state.privacy }));
      return true;
    } catch (error) {
      state.loaded = false;
      $("privacyMessage").textContent = error.message + " Start ui.bat and reopen Settings.";
      render();
      return false;
    }
  }

  function privacyFields(event) {
    const cloud = $("privacyCloud").checked;
    $("privacyCloudConsentField").hidden = !cloud;
    if (event && !state.busy) $("privacyMessage").textContent = "Save to apply these settings to new runs.";
  }

  async function openPrivacy() {
    focusBeforePrivacy = document.activeElement;
    $("privacyModal").hidden = false;
    document.body.classList.add("privacy-open");
    await loadPrivacy();
    if (state.loaded) {
      const p = state.privacy;
      $("privacyLocal").checked = p.mode === "local";
      $("privacyCloud").checked = p.mode === "cloud";
      $("privacyCloudConsent").checked = p.cloud_consent;
      $("privacyMessage").textContent = state.busy
        ? "A test is running. You can review privacy now and change it after the run stops."
        : "Local only is the default. Cloud assisted lets you use cloud AI models and report integrations.";
    }
    privacyFields();
    $("privacyClose").focus();
  }

  function closePrivacy() {
    $("privacyModal").hidden = true;
    document.body.classList.remove("privacy-open");
    if (focusBeforePrivacy && focusBeforePrivacy.isConnected) focusBeforePrivacy.focus();
  }

  async function savePrivacy(event) {
    event.preventDefault();
    if (state.busy || !state.loaded) return;
    const cloud = $("privacyCloud").checked;
    if (cloud && !$("privacyCloudConsent").checked) {
      $("privacyMessage").textContent = "Confirm the data-sharing explanation before enabling Cloud assisted.";
      $("privacyCloudConsent").focus();
      return;
    }
    $("privacySave").disabled = true;
    try {
      state.privacy = await api("/api/settings/privacy", { method: "PUT",
        headers: { "Content-Type": "application/json", "X-Agentic-QA": "1" },
        body: JSON.stringify({ mode: cloud ? "cloud" : "local", cloud_consent: cloud,
          allow_mcp: false, local_assistant_confirmed: false }) });
      state.loaded = true;
      render();
      window.dispatchEvent(new CustomEvent("blowai:privacychange", { detail: state.privacy }));
      closePrivacy();
    } catch (error) {
      $("privacyMessage").textContent = error.message;
      $("privacySave").disabled = false;
    }
  }

  function syncFromStandard() {
    if (state.engine !== "web") return;
    const msg = $("msg");
    if (msg && msg.value.trim()) {
      state.targets.web = msg.value.trim();
      if ($("mcpTarget")) $("mcpTarget").value = state.targets.web;
    }
  }

  function syncToStandard() {
    if (state.engine !== "web") return;
    const target = ($("mcpTarget") && $("mcpTarget").value.trim()) || "";
    if (target && $("msg") && !$("msg").disabled) $("msg").value = target;
    state.targets.web = target;
  }

  function setEngine(engine) {
    const next = engine === "android" ? "android" : "web";
    if (next !== state.engine) {
      if ($("mcpTarget")) state.targets[state.engine] = $("mcpTarget").value;
      state.engine = next;
      if ($("mcpTarget")) $("mcpTarget").value = state.targets[next] || "";
      if (state.workflow === "mcp" && next === "web") syncFromStandard();
    }
    render();
  }

  function setWorkflow(workflow, force) {
    if (state.busy && !force) return;
    const next = workflow === "mcp" ? "mcp" : "standard";
    if (next === "mcp" && state.workflow !== "mcp") syncFromStandard();
    if (next === "standard" && state.workflow === "mcp") syncToStandard();
    state.workflow = next;
    render();
    window.dispatchEvent(new CustomEvent("blowai:workflowchange", { detail: state.workflow }));
  }

  ["privacyStatusBtn", "privacySettingsBtn"].forEach((id) => { const el = $(id); if (el) el.addEventListener("click", openPrivacy); });
  ["privacyClose", "privacyCancel"].forEach((id) => $(id).addEventListener("click", closePrivacy));
  $("privacyModal").addEventListener("click", (event) => { if (event.target === $("privacyModal")) closePrivacy(); });
  $("privacyForm").addEventListener("submit", savePrivacy);
  ["privacyLocal", "privacyCloud", "privacyCloudConsent"].forEach((id) => { const el = $(id); if (el) el.addEventListener("change", privacyFields); });
  $("standardWorkflowBtn").addEventListener("click", () => setWorkflow("standard"));
  $("mcpWorkflowBtn").addEventListener("click", () => setWorkflow("mcp"));
  document.addEventListener("keydown", (event) => {
    if ($("privacyModal").hidden) return;
    if (event.key === "Escape") { closePrivacy(); return; }
    if (event.key === "Tab") {
      const focusable = Array.from($("privacyModal").querySelectorAll("button:not(:disabled),input:not(:disabled),[tabindex='0']"))
        .filter((item) => item.getClientRects().length);
      const first = focusable[0], last = focusable[focusable.length - 1];
      if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last.focus(); }
      else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first.focus(); }
    }
  });

  window.QpilotWorkflow = {
    ready: null, providerAllowed, setEngine, setWorkflow, syncFromStandard, syncToStandard,
    markAttached(id) { state.lastAttachedId = id; },
    setBusy(value) { state.busy = !!value; render(); },
    get workflow() { return state.workflow; },
    get mode() { return state.loaded ? state.privacy.mode : null; },
    get loaded() { return state.loaded; },
    get engine() { return state.engine; },
    openPrivacy,
  };
  window.BlowAIWorkflow = window.QpilotWorkflow; // Legacy extension alias.
  window.QpilotWorkflow.ready = loadPrivacy();
})();
