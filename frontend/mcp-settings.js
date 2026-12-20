/* AI-assisted web testing. The request typed here becomes this run's own test, started with the chosen Qpilot AI
   model and run locally - no external assistant, no MCP. (Android AI-assisted reuses the Standard Android form.) */
(() => {
  const $ = id => document.getElementById(id), slot = document.createElement('section');
  slot.id = 'mcpSharedSettings'; slot.className = 'mcp-shared-settings';
  slot.innerHTML = '<h3>Test configuration</h3><p class="muted small">The same settings and workflow builders used in Standard testing. Private inputs stay on this computer.</p>' +
    '<button type="button" class="secondary" id="mcpConfigureWeb">Configure website test</button>' +
    '<div id="mcpProviderFields" class="fields"></div><div id="mcpAdvancedFields"></div><div id="mcpWebFields"></div>';
  const runRow = $('mcpRunRow');
  runRow.before(slot);
  let platform = 'web', active = false, configuredFor = '', webMove = null;
  const workflow = () => window.QpilotWorkflow || window.BlowAIWorkflow;
  function move(node, parent) {
    const marker = document.createComment('shared test settings'); node.before(marker); parent.append(node);
    return {node, marker};
  }
  function restore(item) {
    if (item.marker.isConnected) item.marker.replaceWith(item.node);
    else item.node.remove();
  }
  async function configureWeb(target) {
    const url = new URL(target); if (!['http:','https:'].includes(url.protocol) || url.username || url.password) throw new Error('Enter a complete website URL without credentials.');
    if (webMove) { restore(webMove); webMove = null; }
    const node = await window.QpilotChat.configureMcpWeb(target);
    if (!active || platform !== 'web') return false;
    webMove = move(node,$('mcpWebFields')); configuredFor = target;
    return true;
  }
  $('mcpConfigureWeb').onclick = async event => {
    const target = $('mcpTarget').value.trim();
    const button = event.currentTarget; button.disabled = true;
    try {
      if (await configureWeb(target))
        $('mcpPanelMessage').textContent = 'Review the AI model, account and exploration settings below, then press Run it here with Qpilot AI.';
    } catch(error) { $('mcpPanelMessage').textContent = error.message.includes('URL') ? 'Enter a complete website URL without credentials.' : error.message; }
    finally { button.disabled = false; }
  };
  // "Run it here": Qpilot runs the typed request itself with the AI model chosen in the settings - no external
  // assistant. The first press opens the settings (AI model, account) when they are not shown yet.
  const runHere = document.createElement('button');
  runHere.type = 'button'; runHere.className = 'primary'; runHere.id = 'mcpRunHere'; runHere.textContent = 'Run it here with Qpilot AI';
  runRow.append(runHere);
  const hint = document.createElement('span'); hint.className = 'muted small';
  hint.textContent = 'Runs here with the AI model chosen below. Nothing is sent to any external assistant.';
  runRow.append(hint);
  runHere.onclick = async () => {
    const target = $('mcpTarget').value.trim(), task = $('mcpTask').value.trim();
    if (!target || !task) { $('mcpPanelMessage').textContent = 'Enter the website and describe what you want to check.'; return; }
    runHere.disabled = true;
    try {
      if (!webMove || configuredFor !== target) {
        if (await configureWeb(target)) {
          $('mcpPanelMessage').textContent = 'Choose the AI model and account below, then press Run it here with Qpilot AI again.';
          const ai = document.querySelector('#mcpWebFields [data-provider], #mcpWebFields .provider, #mcpWebFields select');
          if (ai && ai.scrollIntoView) ai.scrollIntoView({block: 'center', behavior: 'smooth'});
        }
        return;
      }
      $('mcpPanelMessage').textContent = 'Starting…';
      await window.QpilotChat.runHere(task);
      $('mcpPanelMessage').textContent = 'Started in Qpilot with your request as its own test - follow it below.';
    } catch(error) { $('mcpPanelMessage').textContent = error.message; }
    finally { runHere.disabled = false; }
  };
  window.QpilotMcpSettings = {
    // The AI-assisted panel is web-only; Android AI-assisted reuses the Standard Android form (relabelled run button).
    mount(engine, mode, busy) {
      const enabled = mode === 'mcp' && engine === 'web';
      platform = engine; active = enabled; slot.hidden = !enabled;
      if (!enabled && webMove) { restore(webMove); webMove = null; configuredFor = ''; }
      slot.querySelectorAll('input,select,textarea,button').forEach(node => { node.disabled = !!busy; });
      runHere.disabled = !!busy;
    }
  };
  const current = workflow(); window.QpilotMcpSettings.mount(current.engine, current.workflow, false);
})();
