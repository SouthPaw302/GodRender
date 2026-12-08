(() => {
  const byId = id => document.getElementById(id);
  const status = message => { byId('productionStatus').textContent = message; };
  const call = (name, args = {}) => toolCall(name, { project_id: projectId(), ...args });

  function dialog(title, markup) {
    const box = document.createElement('dialog');
    box.innerHTML = '<form method="dialog"><div class="panel-head"><h3></h3><button class="soft" aria-label="Close">Close</button></div></form>' + markup
      + '<p class="micro" role="status" data-message></p>';
    box.querySelector('h3').textContent = title;
    box.addEventListener('close', () => box.remove(), { once: true });
    document.body.append(box);
    box.showModal();
    return box;
  }

  function button(root, label, action) {
    const control = document.createElement('button');
    control.textContent = label;
    control.type = 'button';
    control.className = 'soft';
    control.addEventListener('click', async () => {
      const message = control.closest('dialog')?.querySelector('[data-message]');
      control.disabled = true;
      try { await action(); }
      catch (err) { if (message) message.textContent = err.message; else status(err.message); }
      finally { control.disabled = false; }
    });
    root.append(control);
    return control;
  }

  function option(select, value, label) {
    select.add(new Option(label, value));
  }

  async function openRender(shotId) {
    const pid = projectId();
    const [form, registry, fx] = await Promise.all([call('shots.template'), call('fx.registry'), call('fx.status')]);
    if (pid !== projectId()) return;
    const shot = form.shots.find(item => item.shot_id === shotId);
    if (!shot?.package_ready) throw new Error('Build and lock the shot packages before rendering.');
    if (!Number.isInteger(form.target_fps) || form.target_fps > 60)
      throw new Error('The local renderer requires a whole-number frame rate up to 60 fps.');
    const box = dialog('Render proof for ' + shotId,
      '<label>Source<select data-source></select></label><label data-scene-label hidden>Native Godot scene<input data-scene placeholder="projects/song-name/godot/scenes/shot.tscn"></label>'
      + '<label data-hold-label><input type="checkbox" data-hold> Hold camera on the still</label>'
      + '<label>Effects<select data-effects multiple size="6"></select></label><details><summary>Reviewed spatial inputs for this still</summary>'
      + '<label>Depth request ID<input data-depth-request maxlength="32"></label>'
      + '<label>Mask request ID<input data-mask-request maxlength="32"></label></details><div data-buttons class="dialog-actions"></div>');
    const select = box.querySelector('[data-source]');
    const scene = box.querySelector('[data-scene]');
    for (const asset of form.assets.filter(item => shot.assigned_asset_ids.includes(item.id)
      && /^(image|video)\//.test(item.content_type) && item.creative_status !== 'rejected')) {
      option(select, asset.id, asset.filename);
    }
    option(select, 'godot', 'Native Godot scene');
    const showScene = () => {
      box.querySelector('[data-scene-label]').hidden = select.value !== 'godot';
      box.querySelector('[data-hold-label]').hidden = !form.assets.find(item => item.id === select.value)?.content_type?.startsWith('image/');
    };
    select.addEventListener('change', showScene);
    showScene();
    const effects = box.querySelector('[data-effects]');
    const requested = new Set((fx.requested_effects||[]).filter(item => !item.shot_ids?.length || item.shot_ids.includes(shotId)).map(item => item.id));
    for (const effect of registry.effects.filter(item =>
      item.gate_status === 'approved' && item.family !== 'transition' && item.implementation?.kind !== 'runtime_transition')) {
      effects.add(new Option(effect.name || effect.id, effect.id, false, requested.has(effect.id)));
    }
    button(box.querySelector('[data-buttons]'), 'Queue proof render', async () => {
      if (projectId() !== pid) throw new Error('Reopen the render controls for the current project.');
      const frames = shot.end_frame - shot.start_frame + 1;
      const source = form.assets.find(item => item.id === select.value);
      const mode = select.value === 'godot' ? 'godot' : source?.content_type?.startsWith('video/') ? 'video_fx' : 'still_fx';
      await call('render.local_shot', { shot_id: shotId, mode, asset_id: source?.id, scene: scene.value.trim(),
        seconds: frames / form.target_fps, fps: form.target_fps, width: 1280, height: 720,
        camera_hold: mode === 'still_fx' && box.querySelector('[data-hold]').checked,
        depth_request:box.querySelector('[data-depth-request]').value.trim(),
        mask_request:box.querySelector('[data-mask-request]').value.trim(),
        fx_ids: [...effects.selectedOptions].map(item => item.value) });
      box.close();
      status('Shot render queued. Open Review proof when the job finishes.');
      await loadJobs();
    });
  }

  function installShotButtons() {
    const canRender = ['SHOT_PACKAGES_BUILT', 'SHOT_PROOFS_ACCEPTED', 'FX_LOCKED'].includes(productionState?.stage);
    for (const card of document.querySelectorAll('[data-shot-card]')) {
      let control = card.querySelector('[data-render-proof]');
      if (canRender && !control) {
        control = button(card, 'Render proof', () => openRender(card.dataset.shotCard));
        control.dataset.renderProof = '1';
      }
      if (control) control.hidden = !canRender;
    }
  }
  new MutationObserver(installShotButtons).observe(byId('shotsGrid'), { childList: true, subtree: true });

  async function showWorkprints() {
    const pid = projectId();
    const data = await call('media.list');
    if (pid !== projectId()) return;
    const host = byId('runnerWorkprints');
    const films = data.assets.filter(item => item.kind === 'runner_workprint').slice(-5).reverse();
    const revision = [pid, ...films.map(asset => asset.id)].join('/');
    if (host.dataset.revision === revision) return;
    host.dataset.revision = revision;
    host.replaceChildren();
    for (const asset of films) {
      const details = document.createElement('details');
      const heading = document.createElement('summary');
      heading.textContent = 'GitHub workprint ' + asset.github_run_id + ' · review pending';
      const video = document.createElement('video');
      video.controls = true;
      video.preload = 'none';
      video.src = asset.source_url;
      const git = document.createElement('a');
      git.href = 'https://github.com/SouthPaw302/GodRender/actions/runs/' + asset.github_run_id;
      git.target = '_blank';
      git.rel = 'noopener noreferrer';
      git.textContent = 'Open run and original receipt';
      details.append(heading, video, git);
      host.append(details);
    }
  }

  byId('githubWorkprints').addEventListener('click', async () => {
    const pid = projectId();
    const box = dialog('GitHub renders',
      '<p data-branch></p><label>Tracked project render manifest<input data-manifest placeholder="projects/song-name/render.json"></label>'
      + '<label><input type="checkbox" data-approval> Approve running the selected project manifest on GitHub</label>'
      + '<div class="dialog-actions" data-buttons></div><div data-runs class="state-list"></div>');
    const actions = box.querySelector('[data-buttons]');
    const host = box.querySelector('[data-runs]');
    const message = box.querySelector('[data-message]');
    const requireProject = () => {
      if (projectId() !== pid) throw new Error('Reopen GitHub renders for the current project.');
    };
    async function refresh() {
      requireProject();
      const native = await call('native.status');
      box.querySelector('[data-branch]').textContent = native.branch + (native.remote_published ? ' · published' : ' · local branch');
      const runs = await call('github.runs');
      requireProject();
      host.replaceChildren();
      for (const run of runs.runs) {
        const row = document.createElement('div');
        const link = document.createElement('a');
        link.href = 'https://github.com/SouthPaw302/GodRender/actions/runs/' + run.id;
        link.target = '_blank';
        link.rel = 'noopener noreferrer';
        link.textContent = 'Run ' + run.id + ' · ' + (run.conclusion || run.status);
        row.append(link);
        if (run.event === 'workflow_dispatch' && run.conclusion === 'success') {
          button(row, 'Import workprint', async () => {
            requireProject();
            await call('github.import_workprint', { run_id: run.id });
            message.textContent = 'Import queued. The verified film will appear in Finish.';
            await loadJobs();
          });
        }
        host.append(row);
      }
      if (!runs.runs.length) host.textContent = 'This project has no production workflow runs yet.';
      await showWorkprints();
    }
    button(actions, 'Refresh runs', refresh);
    button(actions, 'Stage accepted cut', async () => {
      requireProject();
      if (!box.querySelector('[data-approval]').checked) throw new Error('Approve public staging of the accepted cut first.');
      const prepared = await call('github.prepare_cut',{approve_public_run:true});
      box.querySelector('[data-manifest]').value=prepared.manifest;
      message.textContent='Accepted cut staged. Publish the song branch before running it.';
    });
    button(actions, 'Publish project branch', async () => {
      requireProject();
      if (!confirm('Push the current native project branch to SouthPaw302/GodRender?')) return;
      await call('native.publish', { approve_push: true });
      await refresh();
    });
    button(actions, 'Run on GitHub', async () => {
      requireProject();
      if (!box.querySelector('[data-approval]').checked) throw new Error('Approve the GitHub run before dispatching.');
      await call('github.dispatch', { manifest: box.querySelector('[data-manifest]').value.trim(),
        fixture: false, approve_dispatch: true });
      box.querySelector('[data-approval]').checked = false;
      message.textContent = 'GitHub accepted the run request. Refresh to check its status.';
    });
    try { await refresh(); } catch (err) { message.textContent = err.message; }
  });

  byId('generatedMedia').addEventListener('click', async () => {
    const pid = projectId();
    const box = dialog('Generated media',
      '<label>Shot<select data-shot></select></label><label>Project capability<select data-capability></select></label>'
      + '<label>Prompt<textarea data-prompt rows="3"></textarea></label><label>Existing uploaded asset<select data-asset></select></label>'
      + '<label>Request to fulfill<select data-request></select></label><div class="dialog-actions" data-buttons></div>');
    const message = box.querySelector('[data-message]');
    const controls = box.querySelector('[data-buttons]');
    const get = name => box.querySelector('[data-' + name + ']');
    function selection() {
      if (pid !== projectId()) throw new Error('Reopen Generated media for the current project.');
      return { shot_id: get('shot').value, capability: get('capability').value,
        prompt: get('prompt').value.trim(), asset_id: get('asset').value, request_id: get('request').value };
    }
    async function refresh() {
      const [tpl, generated, approach] = await Promise.all([call('shots.template'), call('generated.status'), call('approach.status')]);
      if (pid !== projectId()) return;
      for (const name of ['shot', 'capability', 'asset', 'request']) get(name).replaceChildren();
      for (const shot of tpl.shots) option(get('shot'), shot.shot_id, shot.shot_id);
      for (const cap of approach.selected_capabilities || []) option(get('capability'), cap.id || cap, cap.name || cap.id || cap);
      for (const asset of tpl.assets.filter(a => /^(image|video)\//.test(a.content_type) && !a.render_shot_id))
        option(get('asset'), asset.id, asset.filename + ' · ' + asset.creative_status);
      option(get('request'), '', 'No saved request');
      for (const request of generated.requests || [])
        option(get('request'), request.id || request.request_id, request.shot_id + ' · ' + request.status + ' · ' + request.prompt);
    }
    button(controls, 'Save request', async () => { await call('generated.request', selection()); await refresh(); message.textContent = 'Generation request saved.'; });
    button(controls, 'Register uploaded asset', async () => { await call('generated.register', selection()); await refresh(); message.textContent = 'Asset registered for review.'; });
    button(controls, 'Accept asset', async () => {
      const instruction = prompt('Record your acceptance of the selected generated asset.');
      if (instruction?.trim()) { await call('generated.accept', { ...selection(), instruction }); await refresh(); }
    });
    button(controls, 'Reject asset', async () => {
      const reason = prompt('Why are you rejecting the selected generated asset?');
      if (reason?.trim()) { await call('generated.reject', { ...selection(), reason }); await refresh(); }
    });
    try { await refresh(); } catch (err) { message.textContent = err.message; }
  });

  const finish = byId('surface-finish').querySelector('.surface-actions');
  const modelControls = byId('runJob').parentElement;
  button(modelControls, 'Model availability', async () => {
    const catalog = await toolCall('models.catalog');
    const box = dialog('Model availability', '<div class="state-list" data-models></div>');
    const host = box.querySelector('[data-models]');
    for (const provider of catalog.providers || []) {
      const row = document.createElement('div');
      row.className = 'state-line';
      const name = document.createElement('strong');
      const detail = document.createElement('span');
      name.textContent = provider.id;
      detail.textContent = provider.available ? 'Ready' : (provider.reason || 'Unavailable on this workstation');
      row.append(name, detail);
      host.append(row);
    }
  });
  button(finish, 'Reject final review', async () => {
    const reason = prompt('Why are you rejecting this final review?');
    if (reason?.trim()) { await call('final_qc.reject', { reason }); await refreshAll(); }
  });
  button(finish, 'Verify archive', async () => {
    const result = await call('archive.verify');
    status(result.ok ? 'Archive verified against its content hashes.' : (result.error || result.errors?.join(' · ') || 'Archive verification failed.'));
  });

  new MutationObserver(() => {
    if (byId('surface-finish').classList.contains('active'))
      showWorkprints().catch(err => status(err.message));
  }).observe(byId('finishBody'), { childList: true });
})();
