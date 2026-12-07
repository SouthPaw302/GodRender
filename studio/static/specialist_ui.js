(() => {
  const host = document.querySelector('#surface-finish .surface-actions');
  const trigger = document.createElement('button');
  trigger.type = 'button';
  trigger.className = 'soft';
  trigger.textContent = 'Subtitle jobs';
  host.append(trigger);

  trigger.addEventListener('click', async () => {
    const pid = projectId();
    const dialog = document.createElement('dialog');
    dialog.innerHTML = '<form method="dialog"><div class="panel-head"><h3>Subtitle jobs</h3><button class="soft">Close</button></div></form>'
      + '<p data-availability></p><label>Approved audio<select data-audio></select></label>'
      + '<label>Published project manifest<input data-manifest placeholder="projects/song-name/subtitles.json"></label>'
      + '<label><span><input type="checkbox" data-public style="width:auto"> Approve public processing of this audio and transcript</span></label>'
      + '<div class="dialog-actions" data-submit></div><label>Request<select data-request></select></label>'
      + '<div class="dialog-actions" data-actions></div><p class="micro" role="status"></p>'
      + '<label>Transcript preview<textarea readonly rows="8" data-preview></textarea></label>';
    const at = selector => dialog.querySelector(selector);
    const message = at('[role=status]');
    let availability = null;
    let verifiedResult = null;
    const call = (name, args = {}) => {
      if (pid !== projectId()) throw new Error('Reopen subtitle jobs for the selected project.');
      return toolCall(name, {project_id:pid, ...args});
    };
    const request = () => ({request_id:at('[data-request]').value});
    function button(where, label, task) {
      const control = document.createElement('button');
      control.type = 'button';
      control.className = 'soft';
      control.textContent = label;
      at(where).append(control);
      control.onclick = async () => {
        control.disabled = true;
        try { await task(); }
        catch (err) { message.textContent = err.message; }
        finally { control.disabled = false; }
      };
      return control;
    }
    async function list(selectId) {
      const data = await call('specialists.status');
      const select = at('[data-request]');
      select.replaceChildren();
      for (const job of data.requests) select.add(new Option(job.request_id + ' · ' + job.status, job.request_id));
      if (selectId) select.value = selectId;
    }
    function clearResult() {
      verifiedResult = null;
      at('[data-preview]').value = '';
    }
    at('[data-request]').addEventListener('change', clearResult);
    button('[data-submit]', 'Queue Whisper', async () => {
      if (!availability?.enabled || !availability?.credentials_ready)
        throw new Error('Subtitle jobs need the workstation opt-in and GitHub Actions credentials.');
      if (!at('[data-public]').checked) throw new Error('Confirm approval for public processing first.');
      const job = await call('specialists.submit', {provider:'whisper-cpu', asset_id:at('[data-audio]').value,
        manifest:at('[data-manifest]').value.trim(), approve_public_run:true});
      at('[data-public]').checked = false;
      clearResult();
      await list(job.request_id);
      message.textContent = job.error || 'Request saved. Refresh its status to see the runner.';
    });
    button('[data-actions]', 'Refresh status', async () => {
      if (!request().request_id) throw new Error('Select a saved request.');
      const job = await call('specialists.status', request());
      message.textContent = [job.run_id ? 'GitHub run ' + job.run_id : 'Request', job.status, job.conclusion, job.error]
        .filter(Boolean).join(' · ');
    });
    button('[data-actions]', 'Cancel run', async () => {
      if (!confirm('Cancel the selected subtitle run?')) return;
      await call('specialists.cancel', request());
      message.textContent = 'Cancellation requested.';
    });
    button('[data-actions]', 'Import candidate', async () => {
      const active = request().request_id;
      const data = await call('specialists.retrieve', request());
      if (request().request_id !== active) return;
      verifiedResult = data;
      at('[data-preview]').value = data.subtitles;
      message.textContent = 'Verified subtitle candidate · run ' + data.receipt.run_id
        + ' · ' + (data.review?.status || 'needs review');
    });
    button('[data-actions]', 'Download SRT', async () => {
      if (!verifiedResult) throw new Error('Import a verified subtitle candidate first.');
      const url = URL.createObjectURL(new Blob([verifiedResult.subtitles], {type:'text/plain;charset=utf-8'}));
      const link = document.createElement('a');
      link.href = url;
      link.download = 'subtitles-' + verifiedResult.receipt.request_id + '.srt';
      link.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    });
    for (const decision of ['accepted', 'rejected']) {
      button('[data-actions]', decision === 'accepted' ? 'Accept subtitles' : 'Reject subtitles', async () => {
        if (!verifiedResult) throw new Error('Import a verified subtitle candidate first.');
        const instruction = prompt('Record the reason for your subtitle review decision.');
        if (!instruction?.trim()) return;
        const result = await call('specialists.review', {...request(), decision, instruction});
        message.textContent = 'Subtitle review recorded · ' + result.status;
      });
    }
    dialog.addEventListener('close', () => dialog.remove(), {once:true});
    document.body.append(dialog);
    dialog.showModal();
    try {
      const [catalog, media] = await Promise.all([call('specialists.catalog'), call('media.list')]);
      availability = catalog;
      at('[data-availability]').textContent = catalog.enabled && catalog.credentials_ready
        ? 'Whisper CPU · runner ready for authorized public media'
        : 'Whisper CPU · workstation opt-in or GitHub Actions credentials needed';
      for (const audio of media.assets.filter(asset => asset.status === 'ready' && asset.content_type?.startsWith('audio/')))
        at('[data-audio]').add(new Option(audio.filename, audio.id));
      await list();
    } catch (err) { message.textContent = err.message; }
  });
})();
