(function () {
  const byId = id => document.getElementById(id);
  const dialog = byId('privateChat');
  const selector = byId('chatConversations');
  const turns = byId('chatTurns');
  const message = byId('chatMessage');
  const status = byId('chatStatus');
  const memory = byId('chatMemory');
  const memoryStatus = byId('chatMemoryStatus');
  const mode = byId('chatMode');
  const send = byId('chatCompose').querySelector('button');
  const applyDirection = byId('applyChatDirection');
  let selected, timer, version = 0, pending, sending = false, lastTurns;

  const inProject = () => mode.value === 'project';
  const endpoint = () => inProject() ? '/api/project-chat' : '/api/private-chat';
  const project = () => inProject() ? byId('project').value : undefined;

  function clearAccess() {
    byId('projectChatToken').value = '';
    byId('projectChatTokenLabel').hidden = true;
    byId('projectAccessStatus').textContent = '';
  }

  function showLine(parent, label, value) {
    const title = document.createElement('strong');
    const body = document.createElement('p');
    title.textContent = label;
    body.textContent = value;
    parent.append(title, body);
  }

  function uuid() {
    const bytes = crypto.getRandomValues(new Uint8Array(16));
    bytes[6] = (bytes[6] & 15) | 64;
    bytes[8] = (bytes[8] & 63) | 128;
    const hex = Array.from(bytes, byte => byte.toString(16).padStart(2, '0')).join('');
    return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-${hex.slice(12, 16)}-${hex.slice(16, 20)}-${hex.slice(20)}`;
  }

  async function load(readMemory = false, delay = 0) {
    clearTimeout(timer);
    const sequence = ++version;
    try {
      const query = new URLSearchParams();
      if (selected !== undefined) query.set('chat', selected);
      if (inProject()) query.set('project', project());
      const state = await api(`${endpoint()}?${query}`);
      if (sequence !== version || !dialog.open) return;
      selected = state.chat;
      const brainStatus = byId('projectBrainStatus');
      brainStatus.hidden = !inProject();
      if (inProject()) {
        const records = state.drive_brain || [];
        const verified = records.filter(item => item.status === 'PUBLISHED_VERIFIED_DRIVE').length;
        const conflicts = records.filter(item => item.status === 'DRIVE_EVIDENCE_CONFLICT').length;
        const pendingCount = records.length - verified - conflicts;
        brainStatus.textContent = records.length
          ? `Drive Brain evidence · ${verified} verified · ${pendingCount} pending · ${conflicts} conflicts`
          : 'Drive Brain evidence · no renders queued from this Studio project';
      }
      selector.replaceChildren(new Option('New conversation', ''),
        ...state.conversations.map(chat => new Option(chat.title, chat.id)));
      selector.value = selected;
      if (readMemory && !inProject()) memory.value = state.memory;
      const serialized = JSON.stringify(state.turns);
      if (serialized !== lastTurns) {
        lastTurns = serialized;
        turns.replaceChildren(...state.turns.map(turn => {
          const item = document.createElement('li');
          const label = turn.status === 'direction' ? 'Applied director direction' :
            turn.status === 'finding' ? 'Production agent finding' :
            turn.actor === 'agent' ? 'Production agent' : 'You';
          showLine(item, label, turn.body);
          if (turn.reply) showLine(item, 'GodRender', turn.reply);
          if (turn.evidence) {
            const details = document.createElement('details');
            const summary = document.createElement('summary');
            summary.textContent = 'Project evidence';
            const evidence = document.createElement('p');
            evidence.textContent = turn.evidence;
            details.append(summary, evidence);
            item.append(details);
          }
          if (turn.error) showLine(item, 'Reply failed', turn.error);
          return item;
        }));
        turns.scrollTop = turns.scrollHeight;
      }
      const waiting = state.turns.some(turn => ['queued', 'local', 'submitted'].includes(turn.status));
      status.textContent = waiting ? 'Waiting for a reply…' : '';
      send.disabled = sending || waiting;
      if (waiting || inProject()) timer = setTimeout(() => load(false, 4000), waiting ? 2500 : 5500);
    } catch (error) {
      if (sequence !== version || !dialog.open) return;
      status.textContent = error.message;
      send.disabled = sending;
      if (delay) timer = setTimeout(() => load(false, delay), delay);
    }
  }

  byId('openPrivateChat').addEventListener('click', () => {
    mode.querySelector('[value=project]').disabled = !byId('project').value;
    if (inProject()) { selected = undefined; pending = undefined; turns.replaceChildren(); lastTurns = undefined; }
    dialog.showModal();
    load(true);
  });
  dialog.addEventListener('close', () => { ++version; clearTimeout(timer); clearAccess(); });
  mode.addEventListener('change', () => {
    selected = undefined;
    pending = undefined;
    message.value = '';
    turns.replaceChildren();
    lastTurns = undefined;
    clearAccess();
    byId('privateChatTitle').textContent = inProject() ? 'Project consultation' : 'Private chat';
    byId('chatPrivateMemory').hidden = inProject();
    byId('projectAgentAccess').hidden = !inProject();
    applyDirection.hidden = !inProject();
    byId('projectBrainStatus').hidden = true;
    load(true);
  });
  function selectChat(id) { selected = id; pending = undefined; load(); }
  selector.addEventListener('change', () => selectChat(selector.value));
  byId('newChat').addEventListener('click', () => { selectChat(''); message.focus(); });
  byId('chatCompose').addEventListener('submit', async event => {
    event.preventDefault();
    if (sending || !message.value.trim()) return;
    const body = message.value.trim();
    const action = inProject() && event.submitter === applyDirection ? 'direction' : 'send';
    if (pending?.body !== body || pending?.chat !== selected || pending?.action !== action) {
      pending = {id: uuid(), body, chat: selected, action};
    }
    sending = true;
    mode.disabled = selector.disabled = byId('newChat').disabled = applyDirection.disabled = send.disabled = true;
    try {
      const result = await api(endpoint(), {method: 'POST', body: JSON.stringify({project: project(), ...pending})});
      selected = result.chat;
      if (message.value.trim() === body) message.value = '';
      pending = undefined;
      if (action === 'direction') document.dispatchEvent(new Event('godrender:direction-updated'));
    } catch (error) {
      status.textContent = error.message;
    } finally {
      sending = false;
      mode.disabled = selector.disabled = byId('newChat').disabled = applyDirection.disabled = send.disabled = false;
    }
    if (!pending) load(false, 4000);
  });
  byId('chatMemoryForm').addEventListener('submit', async event => {
    event.preventDefault();
    try {
      await api('/api/private-chat', {method: 'POST', body: JSON.stringify({action: 'memory', body: memory.value})});
      memoryStatus.textContent = 'Saved.';
    } catch (error) {
      memoryStatus.textContent = error.message;
    }
  });
  async function updateAccess(action) {
    clearAccess();
    const scope = project();
    const grant = byId('grantProjectChat');
    const revoke = byId('revokeProjectChat');
    grant.disabled = revoke.disabled = true;
    try {
      const result = await api('/api/project-chat', {method: 'POST', body: JSON.stringify({action, project: scope})});
      if (!dialog.open || project() !== scope) return;
      if (result.token) {
        byId('projectChatToken').value = result.token;
        byId('projectChatTokenLabel').hidden = false;
      }
      byId('projectAccessStatus').textContent = result.token ? 'Project token created.' : 'Project token revoked.';
    } catch (error) {
      if (dialog.open && project() === scope) byId('projectAccessStatus').textContent = error.message;
    } finally {
      grant.disabled = revoke.disabled = false;
    }
  }
  byId('grantProjectChat').addEventListener('click', () => updateAccess('grant'));
  byId('revokeProjectChat').addEventListener('click', () => updateAccess('revoke'));
})();
