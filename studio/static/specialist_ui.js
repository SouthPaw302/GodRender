(() => {
  const host = document.querySelector('#surface-finish .surface-actions');
  const trigger = document.createElement('button');
  trigger.type = 'button';
  trigger.className = 'soft';
  trigger.textContent = 'Specialist jobs';
  host.append(trigger);

  trigger.addEventListener('click', async () => {
    const pid = projectId();
    const dialog = document.createElement('dialog');
    dialog.innerHTML = '<form method="dialog"><div class="panel-head"><h3>Specialist jobs</h3><button class="soft">Close</button></div></form>'
      + '<p data-availability></p><label>Provider<select data-provider></select></label><label>Approved source<select data-source></select></label>'
      + '<label data-for="text">Approved text<textarea data-text rows="3"></textarea></label>'
      + '<label data-for="generated">Open shot generation request<select data-generation></select></label>'
      + '<label data-for="generated">Seed<input data-seed type="number" min="0" value="42"></label>'
      + '<label data-for="qwen">Language<select data-language><option>English</option><option>Spanish</option></select></label>'
      + '<label data-for="score">Tempo in BPM<input data-bpm type="number" min="60" max="130" value="90"></label>'
      + '<label data-for="score">Key<input data-key value="C minor"></label>'
      + '<label data-for="sam">Subject box (left, top, right, bottom in pixels)<input data-box></label>'
      + '<label data-for="rife">Output frame rate<select data-target><option>24</option><option>48</option></select></label>'
      + '<label data-for="mmaudio">Environmental sound prompt<input data-sound></label>'
      + '<label data-for="mmaudio"><span><input type="checkbox" data-conditioned checked> Use source video for timing</span></label>'
      + '<label data-for="restricted"><span><input type="checkbox" data-usage> Accept checkpoint terms for the indicated project use</span></label>'
      + '<label>Published project manifest<input data-manifest placeholder="projects/song-name/specialist.json"></label>'
      + '<label><span><input type="checkbox" data-public style="width:auto"> Approve public processing of this input and output</span></label>'
      + '<div class="dialog-actions" data-submit></div><label>Request<select data-request></select></label>'
      + '<div class="dialog-actions" data-actions></div><p class="micro" role="status"></p>'
      + '<label data-transcript hidden>Subtitle preview<textarea readonly rows="8" data-preview></textarea></label>'
      + '<div data-caption-cue hidden><label>Caption start in seconds<input data-caption-start type="number" min="0" step="0.01" value="0"></label><div data-caption-actions class="dialog-actions"></div></div>'
      + '<img data-image hidden alt="Verified spatial candidate" style="max-width:100%;max-height:50vh">'
      + '<video data-motion hidden controls style="width:100%;max-height:50vh"></video>'
      + '<audio data-stem hidden controls></audio><div data-audio-cue hidden>'
      + '<label>Stem start in seconds<input data-start type="number" min="0" step="0.01" value="0"></label>'
      + '<label>Stem gain in dB<input data-gain type="number" min="-40" max="0" step="0.5" value="-12"></label>'
      + '<div data-stem-actions class="dialog-actions"></div></div>';
    const at = selector => dialog.querySelector(selector);
    const message = at('[role=status]');
    let availability = null, assets = [];
    let verifiedResult = null;
    const call = (name, args = {}) => {
      if (pid !== projectId()) throw new Error('Reopen specialist jobs for the selected project.');
      return toolCall(name, {project_id:pid, ...args});
    };
    const request = () => ({request_id:at('[data-request]').value});
    function loadSources() {
      const selected = at('[data-provider]').value;
      const kind = selected === 'whisper-cpu' ? 'audio/' : ['rife','mmaudio','mmaudio-44k'].includes(selected) ? 'video/' : 'image/';
      const select = at('[data-source]');
      const generated = ['flux-cpu','flux-edit-cpu','wan-cpu','ltx-cpu'].includes(selected);
      const restricted = ['flux-cpu','flux-edit-cpu','ltx-cpu','fish-s2','mmaudio','mmaudio-44k'].includes(selected);
      const visible = {text:['qwen-tts','qwen-tts-1.7b','ace-step','fish-s2'].includes(selected), generated,
        qwen:selected.startsWith('qwen-tts'),score:selected==='ace-step',sam:selected==='sam2',rife:selected==='rife',
        mmaudio:selected.startsWith('mmaudio'),restricted};
      dialog.querySelectorAll('[data-for]').forEach(field => field.hidden = !visible[field.dataset.for]);
      at('[data-usage]').checked=false;
      const requests = at('[data-generation]');
      requests.replaceChildren();
      if (generated) call('generated.status').then(data => {
        if (at('[data-provider]').value !== selected) return;
        const capability = ['flux-cpu','flux-edit-cpu'].includes(selected) ? 'generated_stills' : 'generated_continuation';
        for (const item of data.requests.filter(x => x.status === 'requested' && x.capability === capability))
          requests.add(new Option(item.shot_id + ' · ' + item.prompt, item.id));
      }).catch(error => message.textContent=error.message);
      select.replaceChildren();
      select.disabled = ['qwen-tts','qwen-tts-1.7b','ace-step','flux-cpu','fish-s2'].includes(selected);
      if (select.disabled) {
        select.add(new Option('Approved text file in the manifest', ''));
        return;
      }
      for (const asset of assets.filter(item => item.status === 'ready' && item.content_type?.startsWith(kind)))
        select.add(new Option(asset.filename, asset.id));
    }
    at('[data-provider]').addEventListener('change', loadSources);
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
      for (const job of data.requests) select.add(new Option(job.provider + ' · ' + job.request_id + ' · ' + job.status, job.request_id));
      if (selectId) select.value = selectId;
    }
    function clearResult() {
      verifiedResult = null;
      at('[data-preview]').value = '';
      at('[data-transcript]').hidden = true;
      at('[data-image]').hidden = true;
      at('[data-image]').removeAttribute('src');
      at('[data-motion]').pause();
      at('[data-motion]').hidden = true;
      at('[data-motion]').removeAttribute('src');
      at('[data-stem]').pause();
      at('[data-stem]').hidden = true;
      at('[data-stem]').removeAttribute('src');
      at('[data-audio-cue]').hidden = true;
      at('[data-caption-cue]').hidden = true;
    }
    at('[data-request]').addEventListener('change', clearResult);
    button('[data-submit]', 'Stage approved input', async () => {
      const id = at('[data-provider]').value;
      const settings = {};
      if (['flux-cpu','flux-edit-cpu','wan-cpu','ltx-cpu'].includes(id)) settings.seed = at('[data-seed]').valueAsNumber;
      if (id.startsWith('qwen-tts')) settings.language = at('[data-language]').value;
      if (id === 'ace-step') Object.assign(settings,{bpm:at('[data-bpm]').valueAsNumber,keyscale:at('[data-key]').value.trim()});
      if (id === 'sam2') settings.box_xyxy = at('[data-box]').value.split(',').map(value => value.trim() ? Number(value) : null);
      if (id === 'rife') settings.target_fps = Number(at('[data-target]').value);
      if (id.startsWith('mmaudio')) Object.assign(settings,{prompt:at('[data-sound]').value.trim(),conditioned:at('[data-conditioned]').checked});
      const prepared = await call('specialists.prepare',{provider:id,asset_id:at('[data-source]').value,text:at('[data-text]').value,
        generation_request_id:at('[data-generation]').value,settings,approve_public_run:at('[data-public]').checked,approve_usage:at('[data-usage]').checked});
      at('[data-manifest]').value=prepared.manifest;
      message.textContent='Input staged on the song branch. Publish it before queuing.';
    });
    button('[data-submit]', 'Publish song branch', async () => {
      if (!confirm('Publish the staged song branch and its approved assets to GitHub?')) return;
      await call('native.publish',{approve_push:true});
      message.textContent='Song branch published. You can queue the selected manifest.';
    });
    button('[data-submit]', 'Queue specialist', async () => {
      if (!availability?.enabled || !availability?.credentials_ready)
        throw new Error('Specialist jobs need the workstation opt-in and GitHub Actions credentials.');
      if (!at('[data-public]').checked) throw new Error('Confirm approval for public processing first.');
      const job = await call('specialists.submit', {provider:at('[data-provider]').value, asset_id:at('[data-source]').value,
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
      if (!confirm('Cancel the selected specialist run?')) return;
      await call('specialists.cancel', request());
      message.textContent = 'Cancellation requested.';
    });
    button('[data-actions]', 'Import candidate', async () => {
      const active = request().request_id;
      const data = await call('specialists.retrieve', request());
      if (request().request_id !== active) return;
      clearResult();
      verifiedResult = data;
      if (data.image_base64) {
        at('[data-image]').src = 'data:image/png;base64,' + data.image_base64;
        at('[data-image]').hidden = false;
      } else if (data.video_base64) {
        at('[data-motion]').src = 'data:video/mp4;base64,' + data.video_base64;
        at('[data-motion]').hidden = false;
      } else if (data.audio_base64) {
        at('[data-stem]').src = 'data:audio/wav;base64,' + data.audio_base64;
        at('[data-stem]').hidden = false;
        at('[data-audio-cue]').hidden = false;
      } else if (data.subtitles) {
        at('[data-preview]').value = data.subtitles;
        at('[data-transcript]').hidden = false;
        at('[data-caption-cue]').hidden = false;
      }
      message.textContent = 'Verified candidate · run ' + data.receipt.run_id
        + ' · ' + (data.review?.status || 'needs review');
    });
    button('[data-actions]', 'Download candidate', async () => {
      if (!verifiedResult) throw new Error('Import a verified candidate first.');
      if (!verifiedResult.image_base64 && !verifiedResult.subtitles && !verifiedResult.audio_base64 && !verifiedResult.video_base64)
        throw new Error('Register the verified motion in Generated media to play it.');
      const image = verifiedResult.image_base64;
      const stem = verifiedResult.audio_base64;
      const video = verifiedResult.video_base64;
      const url = image ? 'data:image/png;base64,' + image : video ? 'data:video/mp4;base64,' + video : stem ? 'data:audio/wav;base64,' + stem
        : URL.createObjectURL(new Blob([verifiedResult.subtitles], {type:'text/plain;charset=utf-8'}));
      const link = document.createElement('a');
      link.href = url;
      link.download = image ? verifiedResult.image_name : video ? verifiedResult.video_name : stem ? 'specialist-stem.wav' : 'subtitles-' + verifiedResult.receipt.request_id + '.srt';
      link.click();
      if (!image && !video && !stem) setTimeout(() => URL.revokeObjectURL(url), 1000);
    });
    button('[data-stem-actions]', 'Place accepted stem', async () => {
      const start = at('[data-start]').valueAsNumber;
      const gain = at('[data-gain]').valueAsNumber;
      if (!Number.isFinite(start) || !Number.isFinite(gain)) throw new Error('Enter a valid cue and gain.');
      await call('specialists.place_audio', {...request(), start, gain});
      message.textContent = verifiedResult?.receipt.usage === 'noncommercial_evaluation'
        ? 'Stem placed for a noncommercial workprint in Media.'
        : 'Stem placement saved for the next workprint.';
    });
    button('[data-stem-actions]', 'Remove from mix', async () => {
      await call('specialists.place_audio', {...request(), remove:true});
      message.textContent = 'Stem removed from the workprint mix plan.';
    });
    button('[data-caption-actions]', 'Place accepted captions', async () => {
      await call('specialists.place_captions',{...request(),start:at('[data-caption-start]').valueAsNumber});
      message.textContent='Captions placed on the film timeline.';
    });
    button('[data-caption-actions]', 'Remove captions', async () => {
      await call('specialists.place_captions',{remove:true});
      message.textContent='Caption track removed from the next export.';
    });
    button('[data-actions]', 'Register motion candidate', async () => {
      const active = request().request_id;
      const data = await call('specialists.register_motion', request());
      if (request().request_id !== active) return;
      clearResult();
      at('[data-motion]').src = data.asset.source_url;
      at('[data-motion]').hidden = false;
      message.textContent = 'Motion registered. Open Shots → Generated media to review the candidate.';
    });
    button('[data-actions]', 'Register generated still', async () => {
      const active = request().request_id;
      const data = await call('specialists.register_still', request());
      if (request().request_id !== active) return;
      clearResult();
      at('[data-image]').src = data.asset.source_url;
      at('[data-image]').hidden = false;
      message.textContent = 'Still registered. Open Shots → Generated media to review the candidate.';
    });
    button('[data-actions]', 'Add accepted derivative to Media', async () => {
      const data = await call('specialists.register_derivative', request());
      message.textContent = data.asset.filename + ' is available as a separate project asset.';
    });
    for (const decision of ['accepted', 'rejected']) {
      button('[data-actions]', decision === 'accepted' ? 'Accept candidate' : 'Reject candidate', async () => {
        if (!verifiedResult) throw new Error('Import a verified candidate first.');
        if (['wan-cpu','ltx-cpu','flux-cpu','flux-edit-cpu'].includes(verifiedResult.receipt.provider))
          throw new Error('Review registered generation through the shot’s Generated media controls.');
        const instruction = prompt('Record the reason for your review decision.');
        if (!instruction?.trim()) return;
        const result = await call('specialists.review', {...request(), decision, instruction});
        message.textContent = 'Specialist review recorded · ' + result.status;
      });
    }
    dialog.addEventListener('close', () => dialog.remove(), {once:true});
    document.body.append(dialog);
    dialog.showModal();
    try {
      const [catalog, media] = await Promise.all([call('specialists.catalog'), call('media.list')]);
      availability = catalog;
      at('[data-availability]').textContent = catalog.enabled && catalog.credentials_ready
        ? 'CPU runners ready for authorized public media'
        : 'Workstation opt-in or GitHub Actions credentials needed';
      const labels = {'whisper-cpu':'Whisper subtitles','depth-anything':'Depth Anything relative depth','sam2':'SAM 2 object mask','wan-cpu':'Wan short motion','ltx-cpu':'LTX short motion','flux-cpu':'FLUX Klein generated still','flux-edit-cpu':'FLUX Klein reference image variation','qwen-tts':'Qwen narration (0.6B)','qwen-tts-1.7b':'Qwen narration (1.7B)','ace-step':'ACE-Step instrumental score','fish-s2':'Fish S2 dialogue (research)','mmaudio':'MMAudio 16 kHz (research)','mmaudio-44k':'MMAudio 44.1 kHz (research)','rife':'RIFE frame interpolation','real-esrgan':'Real-ESRGAN 4× upscaling'};
      for (const provider of catalog.providers.filter(item => Object.hasOwn(labels,item.id) && ['runner_candidate','research_runner'].includes(item.state)))
        at('[data-provider]').add(new Option(labels[provider.id],provider.id));
      assets = media.assets;
      loadSources();
      await list();
    } catch (err) { message.textContent = err.message; }
  });
})();
