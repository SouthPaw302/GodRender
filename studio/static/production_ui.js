(() => {
  const id=x=>document.getElementById(x),safe=v=>typeof esc==='function'?esc(v):String(v??'');
  let proofShot=null,proofMode='cinematic';
  const checks={
    living_scene:['internal_motion_visible','material_motion_independent','identity_stable','camera_restrained','loop_or_join_clean'],
    cinematic:['story_action_readable','coverage_sufficient','continuity_controlled','shot_progression_present','pacing_music_directed']
  };

  function ensureDialogs(){
    if(!id('proofDialog'))document.body.insertAdjacentHTML('beforeend',`<dialog id="proofDialog"><form method="dialog"><h3>Review shot proof</h3><p id="proofIntro" class="muted"></p><label>Proof video<select id="proofAsset"></select></label><label>Production mode<select id="proofMode"><option value="cinematic">Cinematic</option><option value="living_scene">Living scene</option></select></label><div id="proofChecks" class="review-checks"></div><label>Notes<textarea id="proofNotes" rows="2"></textarea></label><div class="dialog-actions"><button value="cancel" class="soft">Cancel</button><button id="recordProof" type="button">Record proof</button></div></form></dialog>`);
    if(!id('fxDialog'))document.body.insertAdjacentHTML('beforeend',`<dialog id="fxDialog"><form method="dialog"><h3>Effects for this film</h3><p class="muted">Only production-approved canonical effects can be locked. Proof-required and unavailable effects remain visible but disabled.</p><div id="fxChoices" class="fx-choices"></div><div class="dialog-actions"><button value="cancel" class="soft">Cancel</button><button id="saveFx" type="button" class="soft">Save selection</button><button id="lockFx" type="button">Save & lock</button></div></form></dialog>`);
    if(!id('finalAcceptDialog'))document.body.insertAdjacentHTML('beforeend',`<dialog id="finalAcceptDialog"><form method="dialog"><h3>Creative final review</h3><p class="muted">Technical QC cannot accept the film. Confirm the full export was actually reviewed.</p><div id="finalChecks" class="review-checks"></div><label>Acceptance instruction<textarea id="finalInstruction" rows="3" placeholder="I reviewed the full export and accept this version."></textarea></label><div class="dialog-actions"><button value="cancel" class="soft">Cancel</button><button id="acceptFinal" type="button">Accept final film</button></div></form></dialog>`);
  }

  function nice(x){return String(x||'').replaceAll('_',' ').replace(/\b\w/g,c=>c.toUpperCase());}
  async function openProof(shot){
    ensureDialogs();proofShot=shot;
    try{
      const [template,operating]=await Promise.all([toolCall('shots.template',{project_id:projectId()}),toolCall('operating.status',{project_id:projectId()}).catch(()=>({}))]);
      const videos=(template.assets||[]).filter(a=>String(a.content_type||'').startsWith('video/') &&
        a.creative_status!=='rejected' && (a.origin!=='generated' || a.creative_status==='accepted') && (!a.render_shot_id || a.render_shot_id===shot));
      if(!videos.length){document.getElementById('productionStatus').textContent='A shot proof must be a ready, hashed video asset. Add or render the proof video first.';return;}
      id('proofAsset').innerHTML=videos.map(a=>`<option value="${safe(a.id)}">${safe(a.filename)}</option>`).join('');
      proofVideos=videos;
      const rendered=videos.find(a=>a.render_shot_id===shot);
      if(rendered)id('proofAsset').value=rendered.id;
      updateProofPlayer();
      const overall=operating.production_mode||'cinematic';proofMode=overall==='living_scene'?'living_scene':'cinematic';id('proofMode').value=proofMode;id('proofMode').disabled=overall!=='hybrid';id('proofIntro').textContent=`${shot} · select the actual temporal proof video and verify the creative behavior.`;renderProofChecks();id('proofDialog').showModal();
    }catch(e){id('productionStatus').textContent=e.message;}
  }
  function renderProofChecks(){proofMode=id('proofMode').value;id('proofChecks').innerHTML=checks[proofMode].map(k=>`<label class="review-check"><input type="checkbox" data-proof-check="${k}"><span><strong>${nice(k)}</strong><small>Confirmed in the exported proof at normal playback.</small></span></label>`).join('');}
  async function recordProof(){const selected={};document.querySelectorAll('[data-proof-check]').forEach(x=>selected[x.dataset.proofCheck]=x.checked);if(Object.values(selected).some(v=>!v)){id('productionStatus').textContent='All required mode-aware proof checks must be confirmed.';return;}try{await toolCall('proofs.record',{project_id:projectId(),shot_id:proofShot,proof_asset_id:id('proofAsset').value,production_mode:id('proofMode').value,checks:selected,notes:id('proofNotes').value.trim()});id('proofDialog').close();const instruction=prompt(`Proof recorded for ${proofShot}. Enter the explicit acceptance instruction, or Cancel to leave it Needs review.`);if(instruction?.trim())await toolCall('proofs.accept',{project_id:projectId(),shot_id:proofShot,instruction:instruction.trim()});await refreshAll();}catch(e){id('productionStatus').textContent=e.message;}}

  function enhanceShotCards(){document.querySelectorAll('[data-shot-card]').forEach(card=>{if(card.querySelector('[data-review-proof]'))return;const b=document.createElement('button');b.type='button';b.className='soft proof-button';b.dataset.reviewProof='1';b.textContent='Review proof';b.onclick=()=>openProof(card.dataset.shotCard);card.appendChild(b);});}

  let fxEffects = new Map(), transitionDetails = new Map(), proofVideos = [];
  const transition = effect => effect.family === 'transition' || effect.implementation?.kind === 'runtime_transition';

  async function openFx() {
    ensureDialogs();
    try {
      const pid = projectId();
      const [reg, state, template] = await Promise.all(['fx.registry','fx.status','shots.template']
        .map(name => toolCall(name, {project_id: pid})));
      if (pid !== projectId()) return;
      fxEffects = new Map((state.requested_effects || []).map(item => [item.id || item, item]));
      const saved = (state.requested_transitions || []).flatMap(item =>
        (item.joins || []).map(join => [join.shot_id, {...join, id: item.id}]));
      transitionDetails = new Map(saved);
      const available = reg.effects.filter(effect => effect.gate_status === 'approved');
      id('fxChoices').replaceChildren();
      for (const effect of available.filter(item => !transition(item))) {
        const label = document.createElement('label');
        label.className = 'fx-choice';
        const checkbox = document.createElement('input');
        checkbox.type = 'checkbox';
        checkbox.dataset.fxId = effect.id;
        checkbox.checked = fxEffects.has(effect.id);
        label.append(checkbox, effect.name || effect.id);
        id('fxChoices').append(label);
      }
      const cuts = document.createElement('fieldset');
      const legend = document.createElement('legend');
      legend.textContent = 'Transitions between shots';
      cuts.append(legend);
      for (const shot of template.shots.slice(0, -1)) {
        const existing = transitionDetails.get(shot.shot_id);
        const row = document.createElement('label');
        const select = document.createElement('select');
        const duration = document.createElement('input');
        row.textContent = shot.shot_id + ' → next shot · ' + (shot.transition || 'cut');
        select.dataset.joinShot = shot.shot_id;
        select.add(new Option('Straight cut', ''));
        for (const effect of available.filter(transition))
          select.add(new Option(effect.name || effect.id, effect.id));
        select.value = existing?.id || '';
        duration.type = 'number';
        duration.min = '2';
        duration.max = String(Math.min(120, shot.end_frame - shot.start_frame + 1));
        duration.value = existing?.frames || Math.min(Number(duration.max), Math.max(2, Math.round(template.target_fps / 2)));
        duration.setAttribute('aria-label', 'Transition frames after ' + shot.shot_id);
        duration.disabled = !select.value;
        select.addEventListener('change', () => { duration.disabled = !select.value; });
        row.append(select, duration);
        cuts.append(row);
      }
      id('fxChoices').after(cuts);
      id('fxDialog').querySelector('[data-fx-cuts]')?.remove();
      cuts.dataset.fxCuts = '1';
      id('fxDialog').showModal();
    } catch (err) { id('productionStatus').textContent = err.message; }
  }

  async function saveFx(lockAfter = false) {
    const effects = [...id('fxChoices').querySelectorAll('[data-fx-id]:checked')].map(control => {
      const previous = fxEffects.get(control.dataset.fxId);
      return typeof previous === 'object' ? previous : {id: control.dataset.fxId};
    });
    const transitions = new Map();
    for (const select of id('fxDialog').querySelectorAll('[data-join-shot]')) {
      if (!select.value) continue;
      const shot = select.dataset.joinShot;
      const previous = transitionDetails.get(shot);
      const join = {shot_id: shot, frames: Number(select.nextElementSibling.value)};
      if (previous?.id === select.value && previous.params) join.params = previous.params;
      if (!transitions.has(select.value)) transitions.set(select.value, {id: select.value, joins: []});
      transitions.get(select.value).joins.push(join);
    }
    if (!effects.length && !transitions.size) {
      id('productionStatus').textContent = 'Choose at least one approved effect or transition.';
      return;
    }
    const buttons = [id('saveFx'), id('lockFx')];
    buttons.forEach(control => {control.disabled = true;});
    try {
      const pid = projectId();
      await toolCall('fx.set_requirements', {project_id: pid, effects, transitions: [...transitions.values()]});
      if (lockAfter) await toolCall('fx.lock', {project_id: pid});
      id('fxDialog').close();
      id('productionStatus').textContent = lockAfter ? 'Effects locked and verified.' : 'Effect requirements saved.';
      await refreshAll();
    } catch (err) { id('productionStatus').textContent = err.message; }
    finally { buttons.forEach(control => {control.disabled = false;}); }
  }

  async function finalizeProofSet(){try{const s=await toolCall('proofs.status',{project_id:projectId()});if(!s.proof_count||s.accepted_count!==s.proof_count){id('productionStatus').textContent=`Accept every shot proof first (${s.accepted_count||0}/${s.proof_count||0}).`;return;}const instruction=prompt('All shot proofs are accepted. Enter the instruction accepting the complete proof set.');if(!instruction?.trim())return;await toolCall('proofs.finalize',{project_id:projectId(),instruction:instruction.trim()});id('productionStatus').textContent='Complete shot proof set accepted. Continue production to verify the gate.';await refreshAll();}catch(e){id('productionStatus').textContent=e.message;}}

  async function openFinalAccept(){ensureDialogs();try{const [qc,t]=await Promise.all([toolCall('final_qc.status',{project_id:projectId()}),toolCall('shots.template',{project_id:projectId()})]);if(!qc.technical_pass){id('productionStatus').textContent='Run and pass technical QC before creative acceptance.';return;}const required=['scripted_visuals_present','production_mode_visible','no_placeholder_substitution','pacing_and_transitions_accepted','full_export_reviewed_normal_speed'];id('finalChecks').innerHTML=required.map(k=>`<label class="review-check"><input type="checkbox" data-final-check="${k}"><span><strong>${nice(k)}</strong><small>Confirmed across the full exported film.</small></span></label>`).join('');id('finalAcceptDialog').dataset.shots=JSON.stringify((t.shots||[]).map(s=>s.shot_id));id('finalAcceptDialog').showModal();}catch(e){id('productionStatus').textContent=e.message;}}
  async function acceptFinal(){const mode={};document.querySelectorAll('[data-final-check]').forEach(x=>mode[x.dataset.finalCheck]=x.checked);if(Object.values(mode).some(v=>!v)){id('productionStatus').textContent='Confirm every creative final-review check.';return;}const instruction=id('finalInstruction').value.trim();if(!instruction){id('productionStatus').textContent='An explicit final acceptance instruction is required.';return;}try{const shots=JSON.parse(id('finalAcceptDialog').dataset.shots||'[]');await toolCall('final_qc.accept_creative',{project_id:projectId(),verified_shot_ids:shots,mode_aware_checks:mode,instruction});id('finalAcceptDialog').close();id('productionStatus').textContent='Final film creatively accepted. Continue production to verify FINAL QC.';await refreshAll();}catch(e){id('productionStatus').textContent=e.message;}}

  async function verifyRelease() {
    const pid=projectId();
    try {
      const qc=await toolCall('final_qc.status',{project_id:pid});
      if (qc.creative_status!=='accepted' || !qc.release_approval_instruction) throw new Error('Review the assembled export before authorizing release.');
      const box=document.createElement('dialog');
      box.innerHTML='<form method="dialog"><button class="soft">Close</button></form><h3>Verify GitHub approval</h3>'
        + '<label>Post this approval as the repository owner after watching the full export<textarea data-approval-text readonly rows="4"></textarea></label>'
        + '<label>GitHub approval comment URL or ID<input data-approval-id></label><button type="button" data-verify>Verify and advance</button><p role="status"></p>';
      box.querySelector('[data-approval-text]').value=qc.release_approval_instruction+'\nI watched entire film at normal speed.';
      box.querySelector('[data-verify]').onclick=async event=>{
        event.currentTarget.disabled=true;
        const button=event.currentTarget;
        try {
          if (pid!==projectId()) throw new Error('Reopen release verification for the selected project.');
          const value=box.querySelector('[data-approval-id]').value.trim();
          const digits=value.match(/^\d+$/)?.[0]||value.match(/#issuecomment-(\d+)$/)?.[1];
          if (!digits || !Number.isSafeInteger(Number(digits)) || Number(digits)<1) throw new Error('Enter the positive GitHub issue comment ID or its link.');
          const result=await toolCall('final_qc.authorize_release',{project_id:pid,approval_comment_id:Number(digits)});
          if (!result.advanced) throw new Error(result.narrative_stderr||result.guard_stderr||result.error||'Release stage was rejected.');
          box.close();
          id('productionStatus').textContent='GitHub approval and full export verified. The film is ready to archive.';
          await refreshAll();
        } catch (error) { box.querySelector('[role=status]').textContent=error.message; }
        finally { button.disabled=false; }
      };
      box.addEventListener('close',()=>box.remove(),{once:true});
      document.body.append(box);box.showModal();
    } catch(error) { id('productionStatus').textContent=error.message; }
  }

  function updateProofPlayer() {
    let player = id('proofPlayer');
    if (!player) {
      player = document.createElement('video');
      player.id = 'proofPlayer';
      player.controls = true;
      player.preload = 'metadata';
      id('proofAsset').closest('label').after(player);
    }
    const selection = proofVideos.find(a => a.id === id('proofAsset').value);
    if (selection?.source_url) player.src = selection.source_url;
    else player.removeAttribute('src');
  }

  function installButtons(){
    if (id('archiveProject') && !id('verifyRelease')) {
      const button=document.createElement('button');button.type='button';button.id='verifyRelease';button.className='soft';
      button.textContent='Verify release approval';button.onclick=verifyRelease;id('archiveProject').before(button);
    }
    ensureDialogs();
    id('proofAsset')?.addEventListener('change', updateProofPlayer);
    id('proofDialog')?.addEventListener('close', () => id('proofPlayer')?.pause());
    const reject = document.createElement('button');
    reject.type = 'button';
    reject.className = 'soft';
    reject.textContent = 'Reject recorded proof';
    reject.onclick = async () => {
      const reason = prompt('Why are you rejecting this recorded shot proof?');
      if (!reason?.trim()) return;
      try {
        await toolCall('proofs.reject', {project_id: projectId(), shot_id: proofShot, reason});
        id('proofDialog').close();
        await refreshAll();
      } catch (err) { id('productionStatus').textContent = err.message; }
    };
    id('recordProof').before(reject);
    const assemble=document.querySelector('#surface-assemble .surface-actions');if(assemble&&!id('configureFx')){const b=document.createElement('button');b.id='configureFx';b.className='soft';b.textContent='Choose effects';b.onclick=openFx;assemble.insertBefore(b,id('verifyFx'));}
    const shots=document.querySelector('#surface-shots .surface-actions');if(shots&&!id('finalizeProofs')){const b=document.createElement('button');b.id='finalizeProofs';b.className='soft';b.textContent='Accept proof set';b.onclick=finalizeProofSet;shots.appendChild(b);}
    const finish=document.querySelector('#surface-finish .surface-actions');if(finish&&!id('acceptCreativeFinal')){const b=document.createElement('button');b.id='acceptCreativeFinal';b.className='soft';b.textContent='Creative review';b.onclick=openFinalAccept;finish.insertBefore(b,id('archiveProject'));}
    id('proofMode')?.addEventListener('change',renderProofChecks);id('recordProof')?.addEventListener('click',recordProof);id('saveFx')?.addEventListener('click',()=>saveFx(false));id('lockFx')?.addEventListener('click',()=>saveFx(true));id('acceptFinal')?.addEventListener('click',acceptFinal);
  }
  const observer=new MutationObserver(enhanceShotCards);const host=id('shotsGrid');if(host)observer.observe(host,{childList:true,subtree:true});installButtons();setInterval(enhanceShotCards,1500);
})();
