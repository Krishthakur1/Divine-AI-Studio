/* Divine AI Studio — Client Controller */
(() => {
  'use strict';

  const VIEW_TITLES = {
    dashboard: 'Dashboard',
    generator: 'AI Video Generator',
    spiritual: 'Spiritual Character Studio',
    avatar: 'AI Avatar Studio',
    voice: 'AI Voice Studio',
    t2v: 'Text-to-Video',
    i2v: 'Image-to-Video',
    a2v: 'Audio-to-Video',
    editor: 'Video Editor',
    transcription: 'Captions & Subtitles',
    broll: 'Assets Library & Audio Mixer',
    queue: 'Render Queue',
    export: 'Export History & Render',
    settings: 'Settings & System Status',
  };

  const state = {
    bootstrap: null,
    currentProject: null,
    preparedMediaPath: '',
    preparedMediaUrl: '',
    isAudioOnly: false,
    durationS: 0,
    words: [],
    transcriptJson: '[]',
    selectedAvatarPack: 'devi',
    convertedVoicePath: '',
    ttsAudioPath: '',
    ttsAudioUrl: '',
    ttsDurationS: 0,
    activeFile: null,
    queueTimer: null,
    mediaRecorder: null,
    recordedChunks: [],
  };

  const $ = (id) => document.getElementById(id);

  function escapeHtml(str) {
    return String(str ?? '')
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;');
  }

  function fmtTime(sec) {
    const s = Math.max(0, Number(sec) || 0);
    const mins = Math.floor(s / 60);
    const rem = s % 60;
    return `${String(mins).padStart(2, '0')}:${rem.toFixed(2).padStart(5, '0')}`;
  }

  function showToast(msg, type = 'info') {
    const container = $('toast-container');
    if (!container) return;
    const iconMap = { info: 'info', success: 'check_circle', error: 'error', warning: 'warning' };
    const colorMap = { info: 'var(--gold-primary)', success: 'var(--success)', error: 'var(--error)', warning: 'var(--warning)' };
    const el = document.createElement('div');
    el.className = 'toast';
    el.innerHTML = `<span class="material-symbols-outlined text-[19px]" style="color:${colorMap[type] || colorMap.info}">${iconMap[type] || 'info'}</span><span class="flex-1">${escapeHtml(msg)}</span>`;
    container.appendChild(el);
    setTimeout(() => el.remove(), 4500);
  }

  // Theme Toggle (Dark Golden / Light Champagne)
  function initTheme() {
    const saved = localStorage.getItem('divine_studio_theme') || 'dark';
    applyTheme(saved);
    $('theme-toggle')?.addEventListener('click', () => {
      const next = document.documentElement.classList.contains('dark') ? 'light' : 'dark';
      applyTheme(next);
      localStorage.setItem('divine_studio_theme', next);
    });
  }

  function applyTheme(mode) {
    const isDark = mode === 'dark';
    document.documentElement.classList.toggle('dark', isDark);
    if ($('theme-icon')) $('theme-icon').textContent = isDark ? 'light_mode' : 'dark_mode';
    if ($('theme-label')) $('theme-label').textContent = isDark ? 'Champagne' : 'Golden Dark';
  }

  // Devi Front Page Landing
  function buildDeviParticles() {
    const wrap = $('devi-particles');
    if (!wrap || wrap.childElementCount) return;
    for (let i = 0; i < 18; i++) {
      const dot = document.createElement('span');
      dot.className = 'devi-dot';
      const size = 2 + (i % 3) * 1.5;
      dot.style.width = `${size}px`;
      dot.style.height = `${size}px`;
      dot.style.left = `${(i * 23 + 9) % 94}%`;
      dot.style.top = `${(i * 31 + 7) % 92}%`;
      dot.style.setProperty('--dur', `${5 + (i % 4) * 1.2}s`);
      dot.style.setProperty('--delay', `${(i % 5) * 0.4}s`);
      wrap.appendChild(dot);
    }
  }

  function enterStudio(targetView = 'dashboard') {
    const landing = $('devi-landing');
    if (landing) landing.classList.add('hidden-landing');
    try { sessionStorage.setItem('divine_entered', '1'); } catch (_) {}
    switchView(targetView);
  }

  function showDeviLanding() {
    const landing = $('devi-landing');
    if (landing) landing.classList.remove('hidden-landing');
  }

  function initLanding() {
    buildDeviParticles();
    try {
      if (sessionStorage.getItem('divine_entered') === '1') {
        $('devi-landing')?.classList.add('hidden-landing');
      }
    } catch (_) {}

    $('landing-enter-btn')?.addEventListener('click', () => enterStudio('dashboard'));
    $('landing-new-project-btn')?.addEventListener('click', () => {
      enterStudio('dashboard');
      openProjectModal();
    });
    $('landing-explore-btn')?.addEventListener('click', () => enterStudio('generator'));
    $('landing-recent-btn')?.addEventListener('click', () => enterStudio('dashboard'));
    $('brand-home-btn')?.addEventListener('click', showDeviLanding);
    $('btn-show-landing')?.addEventListener('click', showDeviLanding);
  }

  // Navigation & Quick Search
  function switchView(viewId) {
    if (!VIEW_TITLES[viewId]) return;
    document.querySelectorAll('.view-section').forEach((sec) => {
      sec.classList.toggle('active', sec.id === `view-${viewId}`);
    });
    document.querySelectorAll('.nav-item').forEach((btn) => {
      btn.classList.toggle('active', btn.dataset.view === viewId);
    });
    if ($('header-title')) $('header-title').textContent = VIEW_TITLES[viewId];
    $('studio-sidebar')?.classList.remove('open');
  }

  function initNavigation() {
    document.querySelectorAll('.nav-item').forEach((btn) => {
      btn.addEventListener('click', () => switchView(btn.dataset.view));
    });
    document.querySelectorAll('[data-goto]').forEach((el) => {
      el.addEventListener('click', () => switchView(el.dataset.goto));
    });
    $('mobile-nav-btn')?.addEventListener('click', () => $('studio-sidebar')?.classList.add('open'));
    $('close-mobile-nav')?.addEventListener('click', () => $('studio-sidebar')?.classList.remove('open'));
    $('quick-search')?.addEventListener('keydown', (e) => {
      if (e.key === 'Enter') {
        const q = e.target.value.trim().toLowerCase();
        const match = Object.entries(VIEW_TITLES).find(([k, v]) => k.includes(q) || v.toLowerCase().includes(q));
        if (match) {
          switchView(match[0]);
          e.target.value = '';
        }
      }
    });
  }

  // Project Persistence Modal & Helpers
  function openProjectModal() {
    $('project-modal')?.classList.add('open');
    $('modal-project-name')?.focus();
  }

  function closeProjectModal() {
    $('project-modal')?.classList.remove('open');
  }

  async function saveCurrentProjectState() {
    if (!state.currentProject) return;
    try {
      const res = await fetch(`/api/projects/${encodeURIComponent(state.currentProject.id)}/save`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          updates: {
            prepared_media_path: state.preparedMediaPath,
            prepared_media_url: state.preparedMediaUrl,
            is_audio_only: state.isAudioOnly,
            duration_s: state.durationS,
            avatar_pack: state.selectedAvatarPack,
            mode: $('render-mode')?.value || '2D Anime Avatar (Local Lip-Sync)',
            hook_title: $('render-hook-title')?.value || '',
            subtitles_text: $('subs-editor')?.value || '',
            transcript_json: state.transcriptJson || '[]',
          },
        }),
      });
      const data = await res.json();
      if (data.ok) {
        state.currentProject = data.project;
        showToast(`Saved project "${data.project.name}"`, 'success');
      }
    } catch (_) {}
  }

  async function loadProjectIntoWorkspace(projId) {
    try {
      const res = await fetch(`/api/projects/${encodeURIComponent(projId)}`);
      const data = await res.json();
      if (!data.ok) throw new Error(data.error || 'Could not load project');
      const p = data.project;
      state.currentProject = p;
      state.preparedMediaPath = p.prepared_media_path || '';
      state.preparedMediaUrl = p.prepared_media_url || '';
      state.isAudioOnly = !!p.is_audio_only;
      state.durationS = Number(p.duration_s || 0);
      state.selectedAvatarPack = p.avatar_pack || 'devi';
      state.transcriptJson = p.transcript_json || '[]';
      if ($('current-project-name')) $('current-project-name').textContent = p.name;
      if ($('render-mode') && p.mode) $('render-mode').value = p.mode;
      if ($('render-hook-title')) $('render-hook-title').value = p.hook_title || '';
      if ($('subs-editor')) $('subs-editor').value = p.subtitles_text || '';
      if ($('export-format') && p.aspect_preset) $('export-format').value = p.aspect_preset;
      updateTranscriptStats();
      enterStudio('editor');
      showToast(`Opened project: ${p.name}`, 'success');
    } catch (err) {
      showToast(err.message, 'error');
    }
  }

  function initProjects() {
    $('dash-new-project-btn')?.addEventListener('click', openProjectModal);
    $('project-modal-close')?.addEventListener('click', closeProjectModal);
    $('project-modal-cancel')?.addEventListener('click', closeProjectModal);
    $('current-project-pill')?.addEventListener('click', () => {
      if (state.currentProject) saveCurrentProjectState();
      else openProjectModal();
    });
    $('dash-refresh-projects')?.addEventListener('click', loadBootstrap);

    $('project-modal-submit')?.addEventListener('click', async () => {
      const name = $('modal-project-name')?.value?.trim();
      if (!name) {
        showToast('Enter a project name.', 'warning');
        return;
      }
      try {
        const res = await fetch('/api/projects', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            name,
            category: $('modal-project-category').value,
            aspect_preset: $('modal-project-format').value,
          }),
        });
        const data = await res.json();
        if (!res.ok || !data.ok) throw new Error(data.error || 'Create failed');
        state.currentProject = data.project;
        if ($('current-project-name')) $('current-project-name').textContent = data.project.name;
        if ($('export-format')) $('export-format').value = data.project.aspect_preset;
        $('modal-project-name').value = '';
        closeProjectModal();
        await loadBootstrap();
        showToast(`Created project "${data.project.name}"`, 'success');
      } catch (err) {
        showToast(err.message, 'error');
      }
    });
  }

  // Bootstrap & Real Dashboard Data
  async function loadBootstrap() {
    try {
      const res = await fetch('/api/bootstrap');
      const data = await res.json();
      state.bootstrap = data;

      const gpu = data.gpu || {};
      if ($('gpu-name')) $('gpu-name').textContent = gpu.name || 'CPU Mode';
      if ($('gpu-vram')) $('gpu-vram').textContent = gpu.available ? `${gpu.vram_pct}% VRAM` : 'CPU';
      if ($('gpu-bar')) $('gpu-bar').style.width = `${gpu.available ? Math.max(8, gpu.vram_pct) : 10}%`;
      if ($('gpu-dot')) $('gpu-dot').style.background = gpu.available ? 'var(--success)' : 'var(--warning)';

      if ($('dash-gpu')) $('dash-gpu').textContent = gpu.available ? `${gpu.name} (${gpu.vram_total_mb} MB)` : 'CPU Mode';
      if ($('dash-disk')) $('dash-disk').textContent = data.disk?.detail || '--';
      if ($('dash-nvenc')) $('dash-nvenc').textContent = data.encoders?.h264_nvenc ? 'h264_nvenc Ready' : 'libx264 CPU';

      if ($('landing-devi-img') && data.devi_hero) $('landing-devi-img').src = data.devi_hero;

      renderProjects(data.projects || []);
      renderExports(data.exports || []);
      renderAvatars(data.avatars || []);
      renderBrollLibrary(data.broll_library || []);
      renderProviders(data.providers || []);
      renderQueue(data.render_queue || []);
      populateSelects(data);
      renderVoiceState(data.voice_status, data.voice_models || []);
      renderHealthTable(data.health, data.disk, data.hf_cache, data.encoders);
    } catch (err) {
      showToast(`Backend connection error: ${err.message}`, 'error');
    }
  }

  function renderProjects(projects) {
    const dashList = $('dashboard-projects-list');
    const landingList = $('landing-projects-list');

    if (landingList) {
      if (!projects.length) {
        landingList.innerHTML = `<span>No saved projects yet — click "Create New Project" to start.</span>`;
      } else {
        landingList.innerHTML = projects.slice(0, 4).map((p) => `
          <button type="button" class="px-3 py-1.5 rounded-lg text-left cursor-pointer transition-colors" style="background: rgba(244,197,66,0.12); border: 1px solid rgba(244,197,66,0.28); color: #FFF9EC;" onclick="window.__openProject('${escapeHtml(p.id)}')">
            ${escapeHtml(p.name)}
          </button>
        `).join('');
      }
    }

    if (dashList) {
      if (!projects.length) {
        dashList.innerHTML = `<p class="text-[12.5px]" style="color:var(--text-muted)">No projects yet. Click "Create New Project" above.</p>`;
      } else {
        dashList.innerHTML = projects.map((p) => `
          <div class="flex items-center justify-between gap-2 p-2.5 rounded-xl" style="background:var(--surface-mid); border:1px solid var(--outline-variant);">
            <div class="min-w-0">
              <div class="font-semibold text-[13px] truncate">${escapeHtml(p.name)}</div>
              <div class="text-[11px] font-mono-num" style="color:var(--text-muted);">${escapeHtml(p.category || '')} · ${escapeHtml((p.updated_at || '').slice(0, 10))}</div>
            </div>
            <button type="button" class="btn-secondary !py-1 !px-2.5 text-[11px]" onclick="window.__openProject('${escapeHtml(p.id)}')">Open</button>
          </div>
        `).join('');
      }
    }
  }

  window.__openProject = (pid) => loadProjectIntoWorkspace(pid);

  function renderProviders(providers) {
    const el = $('providers-status-list');
    if (!el) return;
    el.innerHTML = providers.map((pr) => `
      <div class="p-3 rounded-xl flex items-center justify-between gap-3" style="background:var(--surface-mid); border:1px solid var(--outline-variant);">
        <div>
          <div class="font-semibold text-[13px]">${escapeHtml(pr.name)}</div>
          <div class="text-[11.5px]" style="color:var(--text-muted);">${escapeHtml(pr.detail)}</div>
        </div>
        <span class="font-mono-num text-[11px] font-semibold" style="color:${pr.available ? 'var(--success)' : 'var(--warning)'};">${pr.available ? 'READY' : 'SETUP'}</span>
      </div>
    `).join('');
  }

  function populateSelects(data) {
    const trSel = $('broll-transition');
    if (trSel && Array.isArray(data.transitions)) {
      trSel.innerHTML = data.transitions.map((t) => `<option value="${escapeHtml(t)}">${escapeHtml(t)}</option>`).join('');
    }
    const fontSel = $('cap-font');
    if (fontSel && Array.isArray(data.fonts)) {
      fontSel.innerHTML = data.fonts.map((f) => `<option value="${escapeHtml(f)}">${escapeHtml(f)}</option>`).join('');
    }
    const presetSel = $('export-preset');
    const presets = data.export_presets?.presets || {};
    if (presetSel) {
      presetSel.innerHTML = Object.entries(presets)
        .map(([k, v]) => `<option value="${escapeHtml(k)}" ${k === 'reel_nvenc' ? 'selected' : ''}>${escapeHtml(k)} — ${escapeHtml(v.description || '')}</option>`)
        .join('');
    }
  }

  function renderExports(exportsList) {
    const dashGrid = $('dashboard-exports-grid');
    const gallery = $('export-gallery-list');

    if (dashGrid) {
      if (!exportsList.length) {
        dashGrid.innerHTML = `<p class="text-[12.5px]" style="color:var(--text-muted)">No exported videos yet.</p>`;
      } else {
        dashGrid.innerHTML = exportsList.slice(0, 5).map((ex) => `
          <div class="flex items-center justify-between gap-2 p-2 rounded-xl" style="background:var(--surface-mid); border:1px solid var(--outline-variant);">
            <div class="min-w-0">
              <div class="font-mono-num text-[11.5px] font-semibold truncate">${escapeHtml(ex.filename)}</div>
              <div class="font-mono-num text-[10.5px]" style="color:var(--text-muted);">${ex.size_mb} MB · ${escapeHtml(ex.modified)}</div>
            </div>
            <a href="${escapeHtml(ex.url)}" download="${escapeHtml(ex.filename)}" class="btn-secondary !py-1 !px-2 text-[11px]">Save</a>
          </div>
        `).join('');
      }
    }

    if (gallery) {
      if (!exportsList.length) {
        gallery.innerHTML = `<p class="text-[13px]" style="color:var(--text-muted)">No renders yet.</p>`;
      } else {
        gallery.innerHTML = exportsList.map((ex) => `
          <div class="flex items-center justify-between gap-3 p-2.5 rounded-xl" style="background:var(--surface-mid); border:1px solid var(--outline-variant);">
            <div class="min-w-0">
              <div class="font-mono-num text-[12px] font-semibold truncate">${escapeHtml(ex.filename)}</div>
              <div class="font-mono-num text-[11px]" style="color:var(--text-muted);">${ex.size_mb} MB · ${escapeHtml(ex.modified)}</div>
            </div>
            <div class="flex items-center gap-2 shrink-0">
              <button type="button" class="btn-secondary !py-1 !px-2.5 text-[11px]" onclick="window.__previewExport('${escapeHtml(ex.url)}')">Play</button>
              <a href="${escapeHtml(ex.url)}" download="${escapeHtml(ex.filename)}" class="btn-secondary !py-1 !px-2.5 text-[11px]">Save</a>
            </div>
          </div>
        `).join('');
      }
    }
  }

  window.__previewExport = (url) => {
    const vid = $('export-preview-video');
    if (vid) {
      vid.src = url;
      vid.classList.remove('hidden');
      vid.play().catch(() => {});
    }
  };

  function renderAvatars(avatars) {
    const grid = $('avatar-packs-grid');
    if (!grid) return;
    if (!avatars.length) {
      grid.innerHTML = `<p class="text-[13px]" style="color:var(--text-muted)">No avatar packs found in assets/avatars/.</p>`;
      return;
    }
    grid.innerHTML = avatars.map((av) => {
      const selected = av.id === state.selectedAvatarPack;
      return `
        <div class="studio-card studio-card-interactive avatar-pack-card ${selected ? 'ring-2 ring-amber-400' : ''}" data-avatar-id="${escapeHtml(av.id)}">
          <div class="flex items-center gap-3">
            <img src="${escapeHtml(av.thumbnail)}" alt="${escapeHtml(av.name)}" class="w-16 h-16 rounded-xl object-cover border" style="border-color:var(--outline-variant);">
            <div>
              <div class="font-headline text-[18px] font-bold">${escapeHtml(av.name)}</div>
              <div class="font-mono-num text-[11px]" style="color:var(--gold-primary);">${av.expressions.length} expressions · Rhubarb ready</div>
            </div>
          </div>
        </div>
      `;
    }).join('');

    grid.querySelectorAll('.avatar-pack-card').forEach((card) => {
      card.addEventListener('click', () => {
        state.selectedAvatarPack = card.dataset.avatarId;
        renderAvatars(avatars);
        if ($('tl-v2')) $('tl-v2').textContent = `${state.selectedAvatarPack} · Lip-Sync Ready`;
        showToast(`Selected avatar: ${state.selectedAvatarPack}`, 'success');
      });
    });
  }

  function renderBrollLibrary(items) {
    const grid = $('broll-library-grid');
    if (!grid) return;
    if (!items.length) {
      grid.innerHTML = `<p class="text-[12.5px] col-span-full" style="color:var(--text-muted)">assets/broll/ is empty. Upload clips above.</p>`;
      return;
    }
    grid.innerHTML = items.map((it) => `
      <div class="rounded-xl p-2" style="background:var(--surface-mid); border:1px solid var(--outline-variant);">
        ${it.kind === 'image'
          ? `<img src="${escapeHtml(it.url)}" alt="${escapeHtml(it.filename)}" class="w-full h-24 object-cover rounded-lg">`
          : `<video src="${escapeHtml(it.url)}" muted preload="metadata" class="w-full h-24 object-cover rounded-lg bg-black"></video>`}
        <div class="font-mono-num text-[11px] truncate mt-1.5">${escapeHtml(it.filename)}</div>
      </div>
    `).join('');
  }

  function renderVoiceState(vs, models) {
    if ($('voice-engine-badge')) {
      $('voice-engine-badge').textContent = vs?.env_ready ? 'RVC v2 Ready' : 'RVC Env Setup Needed';
      $('voice-engine-badge').title = vs?.env_detail || '';
    }
    const sel = $('voice-model-select');
    if (sel) {
      if (!models.length) {
        sel.innerHTML = `<option value="">No models imported yet</option>`;
      } else {
        sel.innerHTML = models.map((m) => `<option value="${escapeHtml(m.id)}">${escapeHtml(m.display_name || m.id)}</option>`).join('');
      }
    }
  }

  function renderHealthTable(health, disk, hfCache, encoders) {
    const tbody = $('health-table-body');
    if (!tbody || !health) return;
    const labels = [
      ['ffmpeg', 'FFmpeg'],
      ['ffprobe', 'FFprobe'],
      ['rhubarb', 'Rhubarb Lip Sync'],
      ['node', 'Node.js'],
      ['remotion', 'Remotion Local CLI'],
      ['faster_whisper', 'faster-whisper'],
      ['ctranslate2', 'CTranslate2'],
      ['numpy', 'NumPy'],
    ];
    const rows = labels.map(([k, label]) => {
      const item = health[k] || {};
      const ok = !!item.ok;
      return `
        <tr class="border-b" style="border-color:var(--outline-variant);">
          <td class="py-2 pr-4 font-semibold">${label}</td>
          <td class="py-2 pr-4 font-mono-num font-semibold" style="color:${ok ? 'var(--success)' : 'var(--warning)'};">${ok ? 'OK' : 'Fallback'}</td>
          <td class="py-2 font-mono-num text-[12px]" style="color:var(--text-muted);">${escapeHtml(item.detail || '')}</td>
        </tr>
      `;
    });
    rows.push(`
      <tr class="border-b" style="border-color:var(--outline-variant);">
        <td class="py-2 pr-4 font-semibold">H.264 Encoders</td>
        <td class="py-2 pr-4 font-mono-num font-semibold" style="color:var(--success);">OK</td>
        <td class="py-2 font-mono-num text-[12px]" style="color:var(--text-muted);">NVENC=${!!encoders?.h264_nvenc} · libx264=${!!encoders?.libx264}</td>
      </tr>
      <tr>
        <td class="py-2 pr-4 font-semibold">Storage &amp; Cache</td>
        <td class="py-2 pr-4 font-mono-num font-semibold" style="color:${disk?.ok ? 'var(--success)' : 'var(--error)'};">${disk?.ok ? 'OK' : 'Low'}</td>
        <td class="py-2 font-mono-num text-[12px]" style="color:var(--text-muted);">${escapeHtml(disk?.detail || '')} · ${escapeHtml(hfCache || '')}</td>
      </tr>
    `);
    tbody.innerHTML = rows.join('');
  }

  // Render Queue
  function renderQueue(jobs) {
    const list = $('render-queue-list');
    const activeCount = jobs.filter((j) => j.status === 'running' || j.status === 'queued').length;
    if ($('dash-active-jobs')) $('dash-active-jobs').textContent = String(activeCount);
    if ($('render-status-text')) $('render-status-text').textContent = activeCount ? `${activeCount} Rendering` : 'Queue Idle';
    if ($('render-status-dot')) $('render-status-dot').style.background = activeCount ? 'var(--warning)' : 'var(--success)';

    if (!list) return;
    if (!jobs.length) {
      list.innerHTML = `<p class="text-[13px]" style="color:var(--text-muted);">No render jobs queued yet.</p>`;
      return;
    }

    list.innerHTML = jobs.map((j) => {
      const color = j.status === 'completed' ? 'var(--success)' : (j.status === 'failed' || j.status === 'cancelled' ? 'var(--error)' : 'var(--gold-primary)');
      return `
        <div class="p-3.5 rounded-xl space-y-2" style="background:var(--surface-mid); border:1px solid var(--outline-variant);">
          <div class="flex flex-wrap items-center justify-between gap-2">
            <div>
              <span class="font-semibold text-[13.5px]">${escapeHtml(j.title)}</span>
              <span class="font-mono-num text-[11px] ml-2" style="color:var(--text-muted);">${escapeHtml(j.id)} · ${escapeHtml(j.format)}</span>
            </div>
            <div class="flex items-center gap-2">
              <span class="font-mono-num text-[11.5px] font-bold uppercase" style="color:${color};">${escapeHtml(j.status)} (${j.progress}%)</span>
              ${(j.status === 'running' || j.status === 'queued') ? `<button type="button" class="btn-secondary !py-1 !px-2 text-[11px]" onclick="window.__cancelJob('${escapeHtml(j.id)}')">Cancel</button>` : ''}
              ${j.output_url ? `<a href="${escapeHtml(j.output_url)}" download="${escapeHtml(j.filename || 'reel.mp4')}" class="btn-primary !py-1 !px-2.5 text-[11px]">Download</a>` : ''}
            </div>
          </div>
          <div class="w-full h-1.5 rounded-full overflow-hidden" style="background:var(--surface-highest);">
            <div class="h-full transition-all duration-300" style="width:${j.progress}%; background:${color};"></div>
          </div>
          <div class="font-mono-num text-[11px]" style="color:var(--text-muted);">${escapeHtml(j.stage || '')}${j.error ? ' — ' + escapeHtml(j.error) : ''}</div>
        </div>
      `;
    }).join('');
  }

  window.__cancelJob = async (id) => {
    await fetch(`/api/render/${encodeURIComponent(id)}/cancel`, { method: 'POST' });
    pollRenderQueue();
  };

  async function pollRenderQueue() {
    try {
      const res = await fetch('/api/render/queue');
      const data = await res.json();
      if (data.ok) {
        renderQueue(data.jobs || []);
        if (Array.isArray(data.exports)) renderExports(data.exports);
        const active = (data.jobs || []).some((j) => j.status === 'running' || j.status === 'queued');
        if (!active && state.queueTimer) {
          clearInterval(state.queueTimer);
          state.queueTimer = null;
        }
      }
    } catch (_) {}
  }

  function startQueuePolling() {
    pollRenderQueue();
    if (!state.queueTimer) {
      state.queueTimer = setInterval(pollRenderQueue, 2000);
    }
  }

  // Editor & Timeline
  function initEditor() {
    const fileInput = $('editor-media-file');
    const dropzone = $('editor-dropzone');
    const handleFile = (file) => {
      if (!file) return;
      state.activeFile = file;
      if ($('editor-file-label')) $('editor-file-label').textContent = `Selected: ${file.name} (${(file.size / (1024 * 1024)).toFixed(2)} MB)`;
    };

    fileInput?.addEventListener('change', (e) => handleFile(e.target.files?.[0]));
    dropzone?.addEventListener('dragover', (e) => { e.preventDefault(); dropzone.classList.add('dragover'); });
    dropzone?.addEventListener('dragleave', () => dropzone.classList.remove('dragover'));
    dropzone?.addEventListener('drop', (e) => {
      e.preventDefault();
      dropzone.classList.remove('dragover');
      handleFile(e.dataTransfer?.files?.[0]);
    });

    $('toggle-safe-zone-overlay')?.addEventListener('change', (e) => {
      $('stage-safe-zones')?.classList.toggle('hidden', !e.target.checked);
    });
    $('render-hook-title')?.addEventListener('input', (e) => {
      if ($('stage-hook-preview')) $('stage-hook-preview').textContent = e.target.value.trim() || 'DIVINE AI STUDIO';
    });
    $('stage-play-btn')?.addEventListener('click', () => {
      const player = state.isAudioOnly ? $('stage-audio') : $('stage-video');
      if (!player || !player.src) return;
      if (player.paused) player.play().catch(() => {});
      else player.pause();
    });

    const syncTime = (player) => {
      if (!player) return;
      const cur = player.currentTime || 0;
      const dur = player.duration || state.durationS || 0;
      if ($('stage-timecode')) $('stage-timecode').textContent = `${fmtTime(cur)} / ${fmtTime(dur)}`;
      const capEl = $('stage-caption-preview');
      if (capEl && state.words.length) {
        const active = state.words.filter((w) => cur >= w.start && cur <= w.end + 0.15);
        if (active.length) {
          const idx = state.words.indexOf(active[0]);
          capEl.textContent = state.words.slice(Math.max(0, idx), idx + 3).map((w) => w.word).join(' ');
        } else {
          capEl.textContent = '';
        }
      }
    };
    $('stage-video')?.addEventListener('timeupdate', () => syncTime($('stage-video')));
    $('stage-audio')?.addEventListener('timeupdate', () => syncTime($('stage-audio')));

    $('btn-prepare')?.addEventListener('click', async () => {
      if (!state.activeFile) {
        showToast('Select or drop a voice note or video first.', 'warning');
        return;
      }
      const btn = $('btn-prepare');
      btn.disabled = true;
      if ($('prep-logs')) $('prep-logs').textContent = 'Running silence trim & faster-whisper...';
      try {
        const fd = new FormData();
        fd.append('media_file', state.activeFile);
        fd.append('do_trim', $('prep-do-trim').checked ? 'true' : 'false');
        fd.append('noise_db', $('prep-noise-db').value);
        fd.append('min_silence', $('prep-min-silence').value);
        fd.append('padding_s', $('prep-padding').value);
        fd.append('whisper_model', $('prep-whisper-model').value);
        fd.append('language', $('prep-language').value);
        fd.append('caption_script', $('prep-caption-script').value);
        fd.append('initial_prompt', $('prep-initial-prompt').value);

        const res = await fetch('/api/prepare', { method: 'POST', body: fd });
        const data = await res.json();
        if (!res.ok || !data.ok) throw new Error(data.error || 'Prepare failed');

        applyPreparedMedia(data);
        if ($('prep-logs')) $('prep-logs').textContent = data.logs || 'Done!';
        showToast(`Prepared & transcribed ${state.words.length} words!`, 'success');
      } catch (err) {
        if ($('prep-logs')) $('prep-logs').textContent = `Error: ${err.message}`;
        showToast(err.message, 'error');
      } finally {
        btn.disabled = false;
      }
    });

    // Real FFmpeg Trim & Color Adjustments
    $('btn-ed-trim')?.addEventListener('click', async () => {
      if (!state.preparedMediaPath) { showToast('Prepare media first.', 'warning'); return; }
      try {
        const res = await fetch('/api/editor/trim', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            media_path: state.preparedMediaPath,
            start_s: Number($('ed-trim-start').value || 0),
            end_s: Number($('ed-trim-end').value || 5),
          }),
        });
        const data = await res.json();
        if (!res.ok || !data.ok) throw new Error(data.error || 'Trim failed');
        state.preparedMediaPath = data.media_path;
        state.preparedMediaUrl = data.media_url;
        state.durationS = data.duration_s;
        loadStagePlayer();
        showToast(`Clip trimmed to ${data.duration_s}s`, 'success');
      } catch (err) {
        showToast(err.message, 'error');
      }
    });

    $('btn-ed-adjust')?.addEventListener('click', async () => {
      if (!state.preparedMediaPath || state.isAudioOnly) {
        showToast('Prepare a video clip first.', 'warning');
        return;
      }
      try {
        const res = await fetch('/api/editor/adjust', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            media_path: state.preparedMediaPath,
            brightness: Number($('ed-bright').value || 0),
            contrast: Number($('ed-contrast').value || 1),
            saturation: Number($('ed-sat').value || 1),
          }),
        });
        const data = await res.json();
        if (!res.ok || !data.ok) throw new Error(data.error || 'Adjust failed');
        state.preparedMediaPath = data.media_path;
        state.preparedMediaUrl = data.media_url;
        loadStagePlayer();
        showToast('Color adjustments applied!', 'success');
      } catch (err) {
        showToast(err.message, 'error');
      }
    });
  }

  function applyPreparedMedia(data) {
    state.preparedMediaPath = data.prepared_path;
    state.preparedMediaUrl = data.media_url;
    state.isAudioOnly = !!data.is_audio_only;
    state.durationS = data.duration_s || 0;
    state.words = data.words || [];
    state.transcriptJson = data.transcript_json || '[]';
    if ($('subs-editor')) $('subs-editor').value = data.lines_text || '';
    updateTranscriptStats();
    if ($('timeline-duration-badge')) $('timeline-duration-badge').textContent = `${state.durationS.toFixed(2)}s · 30 FPS`;
    if ($('tl-v1')) $('tl-v1').textContent = state.isAudioOnly ? 'Audio-only (Avatar / B-Roll)' : `Video (${state.durationS.toFixed(1)}s)`;
    if ($('tl-t1')) $('tl-t1').textContent = `${state.words.length} caption words synced`;
    if ($('tl-a1')) $('tl-a1').textContent = `Prepared Audio (${state.durationS.toFixed(1)}s)`;
    loadStagePlayer();
    saveCurrentProjectState();
  }

  function loadStagePlayer() {
    const vid = $('stage-video');
    const aud = $('stage-audio');
    const placeholder = $('stage-audio-placeholder');
    if (state.isAudioOnly) {
      vid?.classList.add('hidden');
      placeholder?.classList.remove('hidden');
      aud?.classList.remove('hidden');
      if (aud) aud.src = state.preparedMediaUrl;
    } else {
      placeholder?.classList.add('hidden');
      aud?.classList.add('hidden');
      vid?.classList.remove('hidden');
      if (vid) vid.src = state.preparedMediaUrl;
    }
  }

  function updateTranscriptStats() {
    const text = $('subs-editor')?.value || '';
    const lines = text.split('\n').map((l) => l.trim()).filter(Boolean);
    const est = lines.filter((l) => l.includes('[est]')).length;
    if ($('subs-word-count')) $('subs-word-count').textContent = String(lines.length);
    if ($('subs-est-count')) $('subs-est-count').textContent = String(est);
  }

  function initTranscription() {
    $('subs-editor')?.addEventListener('input', updateTranscriptStats);
    $('btn-switch-script')?.addEventListener('click', async () => {
      try {
        const res = await fetch('/api/subtitles/switch_script', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            transcript_json: state.transcriptJson,
            caption_script: $('subs-script-select').value,
            edited_lines: $('subs-editor').value,
          }),
        });
        const data = await res.json();
        if (!res.ok || !data.ok) throw new Error(data.error || 'Switch failed');
        $('subs-editor').value = data.lines_text;
        updateTranscriptStats();
        if ($('subs-status-note')) $('subs-status-note').textContent = data.note;
        showToast(data.note, 'success');
      } catch (err) {
        showToast(err.message, 'error');
      }
    });
  }

  // Spiritual Character Studio
  function initSpiritualStudio() {
    $('btn-sp-gen-voice')?.addEventListener('click', async () => {
      const text = $('sp-tts-text')?.value?.trim();
      if (!text) { showToast('Enter Hindi/Hinglish text first.', 'warning'); return; }
      const btn = $('btn-sp-gen-voice');
      btn.disabled = true;
      try {
        const res = await fetch('/api/voice/tts', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ text, preset: $('sp-tts-preset').value }),
        });
        const data = await res.json();
        if (!res.ok || !data.ok) throw new Error(data.error || 'TTS failed');
        state.preparedMediaPath = data.audio_path;
        state.preparedMediaUrl = data.audio_url;
        state.isAudioOnly = true;
        state.durationS = data.duration_s;
        state.selectedAvatarPack = 'devi';
        const p = $('sp-voice-player');
        if (p) { p.src = data.audio_url; p.classList.remove('hidden'); }
        $('btn-sp-transcribe').disabled = false;
        $('btn-sp-render').disabled = false;
        if ($('sp-status-msg')) $('sp-status-msg').textContent = `${data.message} Ready for captions & Devi render.`;
        showToast(data.message, 'success');
      } catch (err) {
        showToast(err.message, 'error');
      } finally {
        btn.disabled = false;
      }
    });

    $('btn-sp-transcribe')?.addEventListener('click', async () => {
      if (!state.preparedMediaUrl) return;
      const btn = $('btn-sp-transcribe');
      btn.disabled = true;
      try {
        const blob = await (await fetch(state.preparedMediaUrl)).blob();
        const fd = new FormData();
        fd.append('media_file', new File([blob], 'devi_voice.wav', { type: 'audio/wav' }));
        fd.append('do_trim', 'false');
        fd.append('whisper_model', 'small');
        fd.append('language', 'hi');
        fd.append('caption_script', 'roman_hinglish');
        const res = await fetch('/api/prepare', { method: 'POST', body: fd });
        const data = await res.json();
        if (!res.ok || !data.ok) throw new Error(data.error || 'Transcription failed');
        applyPreparedMedia(data);
        if ($('sp-status-msg')) $('sp-status-msg').textContent = `Generated ${state.words.length} synced caption words.`;
        showToast(`Generated ${state.words.length} captions!`, 'success');
      } catch (err) {
        showToast(err.message, 'error');
      } finally {
        btn.disabled = false;
      }
    });

    $('btn-sp-render')?.addEventListener('click', async () => {
      if (!state.preparedMediaPath) return;
      state.selectedAvatarPack = 'devi';
      if ($('render-mode')) $('render-mode').value = '2D Anime Avatar (Local Lip-Sync)';
      if ($('render-hook-title') && $('sp-hook-title')?.value) $('render-hook-title').value = $('sp-hook-title').value;
      if ($('export-filename') && $('sp-output-name')?.value) $('export-filename').value = $('sp-output-name').value;
      if ($('export-engine')) $('export-engine').value = 'Remotion Studio (React + Avatar)';
      await queueFinalRender();
      switchView('queue');
    });
  }

  // AI Voice Studio (RVC + Mic + TTS)
  function initVoiceStudio() {
    const bindRange = (id, outId, prefix = '') => {
      const el = $(id);
      el?.addEventListener('input', () => {
        const v = Number(el.value);
        if ($(outId)) $(outId).textContent = `${prefix && v > 0 ? prefix : ''}${el.value}`;
      });
    };
    bindRange('voice-pitch', 'val-pitch', '+');
    bindRange('voice-index-rate', 'val-index');
    bindRange('voice-rms', 'val-rms');
    bindRange('voice-protect', 'val-protect');

    // In-browser Mic Recording
    $('btn-mic-record')?.addEventListener('click', async () => {
      if (state.mediaRecorder && state.mediaRecorder.state === 'recording') {
        state.mediaRecorder.stop();
        return;
      }
      try {
        const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
        state.recordedChunks = [];
        const mr = new MediaRecorder(stream);
        state.mediaRecorder = mr;
        mr.ondataavailable = (e) => { if (e.data.size > 0) state.recordedChunks.push(e.data); };
        mr.onstop = () => {
          stream.getTracks().forEach((t) => t.stop());
          const blob = new Blob(state.recordedChunks, { type: 'audio/webm' });
          const file = new File([blob], 'mic_recording.webm', { type: 'audio/webm' });
          const dt = new DataTransfer();
          dt.items.add(file);
          if ($('voice-input-file')) $('voice-input-file').files = dt.files;
          if ($('voice-orig-player')) $('voice-orig-player').src = URL.createObjectURL(blob);
          if ($('mic-label')) $('mic-label').textContent = 'Record Mic';
          showToast('Mic recording ready!', 'success');
        };
        mr.start();
        if ($('mic-label')) $('mic-label').textContent = 'Stop Recording';
      } catch (err) {
        showToast(`Microphone error: ${err.message}`, 'error');
      }
    });

    $('btn-voice-import')?.addEventListener('click', async () => {
      const name = $('voice-imp-name').value.trim();
      const pth = $('voice-imp-pth').files?.[0];
      if (!name || !pth) { showToast('Enter a model name and choose a .pth file.', 'warning'); return; }
      const fd = new FormData();
      fd.append('model_name', name);
      fd.append('license_note', $('voice-imp-license').value);
      fd.append('pth_file', pth);
      const idx = $('voice-imp-index').files?.[0];
      if (idx) fd.append('index_file', idx);
      try {
        const res = await fetch('/api/voice/import', { method: 'POST', body: fd });
        const data = await res.json();
        if (!res.ok || !data.ok) throw new Error(data.error || 'Import failed');
        renderVoiceState(state.bootstrap?.voice_status, data.models || []);
        showToast(`Imported voice model: ${name}`, 'success');
      } catch (err) {
        showToast(err.message, 'error');
      }
    });

    $('btn-voice-convert')?.addEventListener('click', async () => {
      const modelId = $('voice-model-select').value;
      const inputFile = $('voice-input-file').files?.[0];
      if (!modelId) { showToast('Import or select a voice model first.', 'warning'); return; }
      if (!inputFile && !state.preparedMediaPath) { showToast('Upload/record audio or prepare media first.', 'warning'); return; }
      const btn = $('btn-voice-convert');
      btn.disabled = true;
      try {
        const fd = new FormData();
        fd.append('model_id', modelId);
        fd.append('pitch_shift', $('voice-pitch').value);
        fd.append('index_rate', $('voice-index-rate').value);
        fd.append('rms_mix_rate', $('voice-rms').value);
        fd.append('protect', $('voice-protect').value);
        fd.append('f0_method', $('voice-f0-method').value);
        fd.append('trim_silence_first', $('voice-trim-first').checked ? 'true' : 'false');
        fd.append('prepared_media_path', state.preparedMediaPath || '');
        if (inputFile) fd.append('input_file', inputFile);

        const res = await fetch('/api/voice/convert', { method: 'POST', body: fd });
        const data = await res.json();
        if (!res.ok || !data.ok) throw new Error(data.error || 'Conversion failed');
        state.convertedVoicePath = data.converted_path;
        if (data.source_url) $('voice-orig-player').src = data.source_url;
        $('voice-conv-player').src = data.converted_url;
        $('btn-voice-export').disabled = false;
        $('btn-voice-send-editor').disabled = false;
        if ($('voice-status-msg')) $('voice-status-msg').textContent = data.message;
        showToast(data.message, 'success');
      } catch (err) {
        showToast(err.message, 'error');
      } finally {
        btn.disabled = false;
      }
    });

    $('btn-voice-export')?.addEventListener('click', async () => {
      if (!state.convertedVoicePath) return;
      try {
        const res = await fetch('/api/voice/export', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ converted_path: state.convertedVoicePath }),
        });
        const data = await res.json();
        if (!res.ok || !data.ok) throw new Error(data.error || 'Export failed');
        showToast(data.message, 'success');
      } catch (err) {
        showToast(err.message, 'error');
      }
    });

    $('btn-voice-send-editor')?.addEventListener('click', () => {
      if (!state.convertedVoicePath) return;
      state.preparedMediaPath = state.convertedVoicePath;
      state.isAudioOnly = true;
      showToast('Converted AI voice loaded into pipeline!', 'success');
      switchView('export');
    });

    // Edge-TTS Spiritual Voice
    $('btn-tts-generate')?.addEventListener('click', async () => {
      const text = $('tts-text')?.value?.trim();
      if (!text) { showToast('Enter Hindi or Hinglish text first.', 'warning'); return; }
      const btn = $('btn-tts-generate');
      btn.disabled = true;
      if ($('tts-status-msg')) $('tts-status-msg').textContent = 'Synthesizing spiritual voice...';
      try {
        const res = await fetch('/api/voice/tts', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ text, preset: $('tts-preset').value }),
        });
        const data = await res.json();
        if (!res.ok || !data.ok) throw new Error(data.error || 'TTS failed');
        state.ttsAudioPath = data.audio_path;
        state.ttsAudioUrl = data.audio_url;
        state.ttsDurationS = data.duration_s || 0;
        const player = $('tts-player');
        if (player) { player.src = data.audio_url; player.play().catch(() => {}); }
        const dl = $('btn-tts-download');
        if (dl) {
          dl.href = data.audio_url;
          dl.download = `spiritual_${$('tts-preset').value}.wav`;
          dl.classList.remove('pointer-events-none', 'opacity-45');
        }
        if ($('btn-tts-use')) $('btn-tts-use').disabled = false;
        if ($('tts-status-msg')) $('tts-status-msg').textContent = data.message;
        showToast(data.message, 'success');
      } catch (err) {
        if ($('tts-status-msg')) $('tts-status-msg').textContent = `Error: ${err.message}`;
        showToast(err.message, 'error');
      } finally {
        btn.disabled = false;
      }
    });

    $('btn-tts-use')?.addEventListener('click', () => {
      if (!state.ttsAudioPath) return;
      state.preparedMediaPath = state.ttsAudioPath;
      state.preparedMediaUrl = state.ttsAudioUrl || '';
      state.isAudioOnly = true;
      state.durationS = state.ttsDurationS || 0;
      if ($('tl-a1')) $('tl-a1').textContent = `Spiritual Voice (${state.durationS.toFixed(1)}s)`;
      loadStagePlayer();
      showToast('Spiritual voice loaded into video pipeline!', 'success');
      switchView('export');
    });
  }

  // Text-to-Video & Image-to-Video
  function initGenerators() {
    $('btn-t2v-generate')?.addEventListener('click', async () => {
      const prompt = $('t2v-prompt')?.value?.trim();
      if (!prompt) { showToast('Enter a script or prompt.', 'warning'); return; }
      const btn = $('btn-t2v-generate');
      btn.disabled = true;
      if ($('t2v-status')) $('t2v-status').textContent = 'Generating video...';
      try {
        const res = await fetch('/api/generate/text-to-video', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            prompt,
            provider: $('t2v-provider').value,
            preset: $('t2v-preset').value,
            export_format: $('t2v-format').value,
          }),
        });
        const data = await res.json();
        if (!res.ok || !data.ok) throw new Error(data.error || 'Generation failed');
        const vid = $('t2v-preview');
        if (vid) { vid.src = data.video_url; vid.classList.remove('hidden'); vid.play().catch(() => {}); }
        const dl = $('t2v-download');
        if (dl) { dl.href = data.video_url; dl.classList.remove('hidden'); }
        if ($('t2v-status')) $('t2v-status').textContent = `Generated ${data.duration_s}s video.`;
        showToast('Text-to-Video complete!', 'success');
      } catch (err) {
        if ($('t2v-status')) $('t2v-status').textContent = `Error: ${err.message}`;
        showToast(err.message, 'error');
      } finally {
        btn.disabled = false;
      }
    });

    $('btn-i2v-generate')?.addEventListener('click', async () => {
      const file = $('i2v-file')?.files?.[0];
      if (!file) { showToast('Upload an image first.', 'warning'); return; }
      const btn = $('btn-i2v-generate');
      btn.disabled = true;
      if ($('i2v-status')) $('i2v-status').textContent = 'Animating image...';
      try {
        const fd = new FormData();
        fd.append('image_file', file);
        fd.append('motion_style', $('i2v-motion').value);
        fd.append('duration_s', $('i2v-duration').value);
        fd.append('export_format', $('i2v-format').value);
        const res = await fetch('/api/generate/image-to-video', { method: 'POST', body: fd });
        const data = await res.json();
        if (!res.ok || !data.ok) throw new Error(data.error || 'Animation failed');
        const vid = $('i2v-preview');
        if (vid) { vid.src = data.video_url; vid.classList.remove('hidden'); vid.play().catch(() => {}); }
        const dl = $('i2v-download');
        if (dl) { dl.href = data.video_url; dl.classList.remove('hidden'); }
        if ($('i2v-status')) $('i2v-status').textContent = `Animated ${data.duration_s}s clip.`;
        showToast('Image-to-Video complete!', 'success');
      } catch (err) {
        if ($('i2v-status')) $('i2v-status').textContent = `Error: ${err.message}`;
        showToast(err.message, 'error');
      } finally {
        btn.disabled = false;
      }
    });
  }

  // B-Roll & Mixer
  function initMediaAndMixer() {
    $('render-broll-files')?.addEventListener('change', (e) => {
      const files = Array.from(e.target.files || []);
      if ($('broll-selected-list')) {
        $('broll-selected-list').textContent = files.length
          ? `${files.length} clip(s): ${files.map((f) => f.name).join(', ')}`
          : 'No custom B-roll selected.';
      }
    });

    const bindVal = (id, outId) => {
      $(id)?.addEventListener('input', () => { if ($(outId)) $(outId).textContent = $(id).value; });
    };
    bindVal('mix-music-volume', 'val-bgm-vol');
    bindVal('mix-ducking-intensity', 'val-duck');

    $('btn-audio-preview')?.addEventListener('click', async () => {
      if (!state.preparedMediaPath) { showToast('Prepare media first.', 'warning'); return; }
      const btn = $('btn-audio-preview');
      btn.disabled = true;
      try {
        const fd = new FormData();
        fd.append('prepared_media_path', state.preparedMediaPath);
        fd.append('music_volume', $('mix-music-volume').value);
        fd.append('enable_ducking', $('mix-enable-ducking').checked ? 'true' : 'false');
        fd.append('ducking_intensity', $('mix-ducking-intensity').value);
        fd.append('fade_in_s', $('mix-fade-in').value);
        fd.append('fade_out_s', $('mix-fade-out').value);
        fd.append('sfx_volume', $('mix-sfx-volume')?.value || '0.65');
        fd.append('keep_voice_raw', $('mix-keep-voice-raw').checked ? 'true' : 'false');
        const mf = $('mix-music-file')?.files?.[0];
        const sf = $('mix-sfx-file')?.files?.[0];
        if (mf) fd.append('music_file', mf);
        if (sf) fd.append('sfx_file', sf);

        const res = await fetch('/api/audio/preview', { method: 'POST', body: fd });
        const data = await res.json();
        if (!res.ok || !data.ok) throw new Error(data.error || 'Preview failed');
        $('mix-preview-player').src = data.preview_url;
        $('mix-preview-player').play().catch(() => {});
        if ($('mix-status-msg')) $('mix-status-msg').textContent = data.message;
        showToast('Audio mix preview ready!', 'success');
      } catch (err) {
        showToast(err.message, 'error');
      } finally {
        btn.disabled = false;
      }
    });
  }

  // Export & Render Queue
  async function queueFinalRender() {
    if (!state.preparedMediaPath) {
      showToast('Prepare media or generate a voice first.', 'warning');
      return;
    }
    const fd = new FormData();
    fd.append('prepared_media_path', state.preparedMediaPath);
    fd.append('edited_subtitles_text', $('subs-editor')?.value || '');
    fd.append('transcript_json', state.transcriptJson || '[]');
    fd.append('mode', $('render-mode').value);
    fd.append('avatar_pack', state.selectedAvatarPack);
    fd.append('shot_duration', $('broll-shot-duration')?.value || '3.0');
    fd.append('transition_name', $('broll-transition')?.value || 'fade');
    fd.append('cinematic_zoom', $('broll-cinematic-zoom')?.checked ? 'true' : 'false');
    fd.append('bg_mode', $('render-bg-mode')?.value || 'crop');
    fd.append('music_volume', $('mix-music-volume')?.value || '0.18');
    fd.append('enable_ducking', $('mix-enable-ducking')?.checked ? 'true' : 'false');
    fd.append('ducking_intensity', $('mix-ducking-intensity')?.value || '0.55');
    fd.append('fade_in_s', $('mix-fade-in')?.value || '0.4');
    fd.append('fade_out_s', $('mix-fade-out')?.value || '0.8');
    fd.append('sfx_volume', $('mix-sfx-volume')?.value || '0.65');
    fd.append('keep_voice_raw', $('mix-keep-voice-raw')?.checked ? 'true' : 'false');
    fd.append('hook_title', $('render-hook-title')?.value || '');
    fd.append('font_name', $('cap-font')?.value || 'Arial Black');
    fd.append('font_size', $('cap-size')?.value || '74');
    fd.append('caption_animation', $('cap-anim')?.value || 'pop');
    fd.append('accent_color', $('cap-accent')?.value || '#F4C542');
    fd.append('text_color', $('cap-text-color')?.value || '#FFFFFF');
    fd.append('words_per_chunk', $('cap-words')?.value || '3');
    fd.append('uppercase', $('cap-uppercase')?.checked ? 'true' : 'false');
    fd.append('show_progress', $('cap-progress')?.checked ? 'true' : 'false');
    fd.append('show_safe_zones', $('cap-safe-zones')?.checked ? 'true' : 'false');
    fd.append('render_engine', $('export-engine').value);
    fd.append('export_preset', $('export-preset')?.value || 'reel_nvenc');
    fd.append('export_format', $('export-format').value);
    fd.append('custom_width', $('custom-width')?.value || '1080');
    fd.append('custom_height', $('custom-height')?.value || '1920');
    fd.append('custom_fps', $('custom-fps')?.value || '30');
    fd.append('output_name', $('export-filename')?.value || 'divine_studio_reel');

    const avFile = $('render-avatar-video')?.files?.[0];
    if (avFile) fd.append('avatar_video_file', avFile);
    Array.from($('render-broll-files')?.files || []).forEach((f) => fd.append('broll_files', f));
    const mf = $('mix-music-file')?.files?.[0];
    if (mf) fd.append('music_file', mf);
    const sf = $('mix-sfx-file')?.files?.[0];
    if (sf) fd.append('sfx_file', sf);

    try {
      const res = await fetch('/api/render/start', { method: 'POST', body: fd });
      const data = await res.json();
      if (!res.ok || !data.ok) throw new Error(data.error || 'Could not start render');
      if ($('render-logs')) $('render-logs').textContent = `Queued job ${data.job.id} (${data.job.format}). Tracking in Render Queue...`;
      showToast(`Render job ${data.job.id} started!`, 'success');
      startQueuePolling();
    } catch (err) {
      showToast(err.message, 'error');
    }
  }

  function initExportAndQueue() {
    $('export-format')?.addEventListener('change', (e) => {
      $('custom-res-row')?.classList.toggle('hidden', e.target.value !== 'custom');
    });
    $('btn-render-final')?.addEventListener('click', queueFinalRender);
    $('btn-refresh-queue')?.addEventListener('click', pollRenderQueue);
  }

  function initSettings() {
    $('btn-refresh-health')?.addEventListener('click', async () => {
      await loadBootstrap();
      showToast('System diagnostics refreshed.', 'success');
    });
  }

  // Boot
  document.addEventListener('DOMContentLoaded', () => {
    initLanding();
    initTheme();
    initNavigation();
    initProjects();
    initEditor();
    initTranscription();
    initSpiritualStudio();
    initVoiceStudio();
    initGenerators();
    initMediaAndMixer();
    initExportAndQueue();
    initSettings();
    loadBootstrap();
  });
})();
