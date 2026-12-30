(() => {
  const VALID_SYSTEMS = new Set(['trueskill', 'elo']);
  const VALID_SCOPES = new Set(['all', 'this_quarter', 'this_month', 'this_week']);
  const VALID_MODES = new Set(['all', 'singles', 'doubles']);
  const VALID_SERIES = new Set(['total', 'offense', 'defense']);
  const VALID_TABS = new Set(['latest', 'upsets', 'swings', 'thrillers', 'shutouts']);
  const SYSTEM_LABELS = {trueskill: 'TrueSkill', elo: 'Elo'};
  const SCOPE_LABELS = {all: 'All time', this_quarter: 'This quarter', this_month: 'This month', this_week: 'This week'};
  const MODE_LABELS = {all: 'All modes', singles: 'Singles', doubles: 'Doubles'};
  const SERIES_COLORS = ['#7a2e1d', '#1f5a4a', '#284b7a', '#a86510', '#6b3b6e'];
  const DAY_LABELS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];
  const MAX_SELECTED_PLAYERS = 5;

  const esc = value => String(value ?? '').replace(/[&<>"']/g, ch => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[ch]));
  const pct = (value, decimals = 1) => `${(Number(value || 0) * 100).toFixed(decimals)}%`;
  const signed = (value, decimals = 2, isInt = false) => {
    const num = Number(value || 0);
    const body = isInt ? String(Math.round(num)) : num.toFixed(decimals);
    return `${num >= 0 ? '+' : ''}${body}`;
  };
  const fmtRating = (value, sys) => {
    if (value === null || value === undefined) return '—';
    return sys === 'elo' ? String(Math.round(Number(value))) : Number(value).toFixed(2);
  };
  const fmtDelta = (value, sys) => signed(value, 2, sys === 'elo');
  const shortDate = ts => (ts ? String(ts).slice(0, 10) : 'n/a');

  const params = new URLSearchParams(window.location.search);
  const initialSinglePlayer = (params.get('player') || '').trim().toLowerCase();
  const initialPlayersParam = [...new Set(
    (params.get('players') || '')
      .split(',')
      .map(p => p.trim().toLowerCase())
      .filter(Boolean)
  )].slice(0, MAX_SELECTED_PLAYERS);

  const state = {
    system: VALID_SYSTEMS.has(params.get('system')) ? params.get('system') : 'trueskill',
    scope: VALID_SCOPES.has(params.get('scope')) ? params.get('scope') : 'all',
    mode: VALID_MODES.has(params.get('mode')) ? params.get('mode') : 'all',
    series: VALID_SERIES.has(params.get('series')) ? params.get('series') : 'total',
    tab: VALID_TABS.has(params.get('tab')) ? params.get('tab') : 'latest',
    selectedPlayers: initialPlayersParam.length
      ? initialPlayersParam
      : (initialSinglePlayer ? [initialSinglePlayer] : []),
    explicitPlayerSelection: initialPlayersParam.length > 0 || Boolean(initialSinglePlayer),
    h2h1: (params.get('h2h1') || '').trim().toLowerCase(),
    h2h2: (params.get('h2h2') || '').trim().toLowerCase(),
    sortKey: 'peak_rating',
    sortDir: 'desc',
    data: null,
    h2hData: null,
    requestVersion: 0,
    h2hVersion: 0,
  };

  const els = {
    systemButtons: [...document.querySelectorAll('[data-system]')],
    scopeButtons: [...document.querySelectorAll('[data-scope]')],
    modeButtons: [...document.querySelectorAll('[data-mode]')],
    seriesButtons: [...document.querySelectorAll('[data-series]')],
    tabButtons: [...document.querySelectorAll('[data-notable-tab]')],
    sortButtons: [...document.querySelectorAll('.sort-th')],
    jumpLinks: [...document.querySelectorAll('[data-section-link]')],
    status: document.getElementById('statsStatus'),
    retryBtn: document.getElementById('statsRetryBtn'),
    errorBanner: document.getElementById('statsError'),
    kpiGrid: document.getElementById('kpiGrid'),
    volumeSubtitle: document.getElementById('volumeSubtitle'),
    volumeChart: document.getElementById('volumeChart'),
    scorelineChart: document.getElementById('scorelineChart'),
    rhythmSubtitle: document.getElementById('rhythmSubtitle'),
    rhythmChart: document.getElementById('rhythmChart'),
    trajectoryCaption: document.getElementById('trajectoryCaption'),
    trajectoryModeNote: document.getElementById('trajectoryModeNote'),
    playerPickerCount: document.getElementById('playerPickerCount'),
    playerPicker: document.getElementById('playerPicker'),
    trajectoryChart: document.getElementById('trajectoryChart'),
    breakdownBody: document.getElementById('breakdownBody'),
    duosContainer: document.getElementById('duosContainer'),
    rivalriesContainer: document.getElementById('rivalriesContainer'),
    h2hP1: document.getElementById('h2hP1'),
    h2hP2: document.getElementById('h2hP2'),
    h2hSwapBtn: document.getElementById('h2hSwapBtn'),
    h2hStatus: document.getElementById('h2hStatus'),
    h2hRetryBtn: document.getElementById('h2hRetryBtn'),
    h2hError: document.getElementById('h2hError'),
    h2hResult: document.getElementById('h2hResult'),
    recordsGrid: document.getElementById('recordsGrid'),
    notableList: document.getElementById('notableList'),
    tooltip: document.getElementById('chartTooltip'),
  };

  function syncUrl() {
    const next = new URLSearchParams();
    next.set('system', state.system);
    next.set('scope', state.scope);
    next.set('mode', state.mode);
    if (state.series !== 'total') next.set('series', state.series);
    if (state.tab !== 'latest') next.set('tab', state.tab);
    if (state.explicitPlayerSelection && state.selectedPlayers.length === 1) {
      next.set('player', state.selectedPlayers[0]);
    } else if (state.explicitPlayerSelection && state.selectedPlayers.length > 1) {
      next.set('players', state.selectedPlayers.join(','));
    }
    if (state.h2h1 && state.h2h2 && state.h2h1 !== state.h2h2) {
      next.set('h2h1', state.h2h1);
      next.set('h2h2', state.h2h2);
    }
    const query = next.toString();
    const target = `${window.location.pathname}${query ? `?${query}` : ''}${window.location.hash}`;
    try {
      window.history.replaceState(null, '', target);
    } catch (_) { /* Ignore restricted history contexts (e.g., file:// tests). */ }
  }

  function updateControls() {
    els.systemButtons.forEach(btn => {
      const active = btn.dataset.system === state.system;
      btn.classList.toggle('active', active);
      btn.setAttribute('aria-pressed', String(active));
    });
    els.scopeButtons.forEach(btn => {
      const active = btn.dataset.scope === state.scope;
      btn.classList.toggle('active', active);
      btn.setAttribute('aria-pressed', String(active));
    });
    els.modeButtons.forEach(btn => {
      const active = btn.dataset.mode === state.mode;
      btn.classList.toggle('active', active);
      btn.setAttribute('aria-pressed', String(active));
    });
    els.seriesButtons.forEach(btn => {
      const active = btn.dataset.series === state.series;
      btn.classList.toggle('active', active);
      btn.setAttribute('aria-pressed', String(active));
    });
    els.tabButtons.forEach(btn => {
      const active = btn.dataset.notableTab === state.tab;
      btn.classList.toggle('active', active);
      btn.setAttribute('aria-selected', String(active));
    });
    els.sortButtons.forEach(btn => {
      const th = btn.closest('th');
      if (!th) return;
      if (btn.dataset.sort === state.sortKey) {
        th.setAttribute('aria-sort', state.sortDir === 'asc' ? 'ascending' : 'descending');
      } else {
        th.removeAttribute('aria-sort');
      }
    });
  }

  /* Tooltip helpers for interactive SVG charts */
  function showTooltip(event, html) {
    const tip = els.tooltip;
    tip.innerHTML = html;
    tip.hidden = false;
    const rect = tip.getBoundingClientRect();
    let x = (event.clientX ?? 0) + 14;
    let y = (event.clientY ?? 0) + 14;
    if (event.type === 'focus' && event.target && event.target.getBoundingClientRect) {
      const targetRect = event.target.getBoundingClientRect();
      x = targetRect.left + targetRect.width / 2;
      y = targetRect.top - rect.height - 8;
    }
    if (x + rect.width > window.innerWidth - 10) x = Math.max(10, window.innerWidth - rect.width - 10);
    if (y + rect.height > window.innerHeight - 10) y = Math.max(10, (event.clientY ?? 100) - rect.height - 14);
    if (y < 8) y = 8;
    tip.style.left = `${x}px`;
    tip.style.top = `${y}px`;
  }

  function hideTooltip() {
    els.tooltip.hidden = true;
  }

  function bindChartTooltips(container) {
    container.querySelectorAll('[data-tip]').forEach(node => {
      const renderTip = ev => showTooltip(ev, node.dataset.tip);
      node.addEventListener('mouseenter', renderTip);
      node.addEventListener('mousemove', renderTip);
      node.addEventListener('focus', renderTip);
      node.addEventListener('click', renderTip);
      node.addEventListener('mouseleave', hideTooltip);
      node.addEventListener('blur', hideTooltip);
    });
  }

  async function getJson(url) {
    const response = await fetch(url, {cache: 'no-store'});
    if (!response.ok) {
      let detail = `Service error (${response.status})`;
      try {
        const body = await response.json();
        if (body && body.error) detail = `${detail}: ${body.error}`;
      } catch (_) { /* Keep status error. */ }
      throw new Error(detail);
    }
    return response.json();
  }

  /* Pillar 1: KPIs + Volume + Scorelines + Local Play Rhythm */
  function renderOverview(data) {
    const o = data.overview || {};
    const pred = o.prediction_accuracy || {};
    const predValue = pred.accuracy === null || pred.accuracy === undefined
      ? '—'
      : pct(pred.accuracy, 1);
    const predSub = pred.predicted_matches
      ? `${pred.correct}/${pred.predicted_matches} favorites won (${pred.toss_ups || 0} even toss-ups excluded)`
      : 'No non-even matches yet';
    const splitSub = `${o.singles_matches || 0} singles (${pct(o.singles_pct, 0)}) · ${o.doubles_matches || 0} doubles (${pct(o.doubles_pct, 0)})`;

    els.kpiGrid.innerHTML = [
      {label: 'Total matches', value: esc(o.total_matches || 0), sub: splitSub},
      {label: 'Active players', value: esc(o.active_players || 0), sub: `${SCOPE_LABELS[state.scope]} · ${MODE_LABELS[state.mode]}`},
      {label: 'Shutouts (5-0)', value: esc(o.shutouts?.count || 0), sub: `${pct(o.shutouts?.pct, 1)} of matches`},
      {label: 'Thrillers (5-4)', value: esc(o.thrillers?.count || 0), sub: `${pct(o.thrillers?.pct, 1)} of matches`},
      {label: 'Avg goal margin', value: Number(o.avg_goal_margin || 0).toFixed(2), sub: 'Goals separating winner & loser'},
      {label: `${SYSTEM_LABELS[state.system]} accuracy`, value: predValue, sub: predSub},
    ].map(card => `
      <div class="kpi-card">
        <span class="kpi-label">${esc(card.label)}</span>
        <span class="kpi-value">${card.value}</span>
        <span class="kpi-sub">${esc(card.sub)}</span>
      </div>
    `).join('');

    renderVolumeChart(data.volume || {granularity: 'month', buckets: []});
    renderScorelineChart(data.scorelines || []);
    renderRhythmChart(data.match_timestamps || []);
  }

  function renderVolumeChart(volume) {
    const buckets = volume.buckets || [];
    const granLabel = {day: 'Daily buckets', week: 'Weekly buckets', month: 'Monthly buckets'}[volume.granularity] || 'Time buckets';
    els.volumeSubtitle.textContent = `${granLabel} · singles vs. doubles breakdown on hover.`;

    if (!buckets.length) {
      els.volumeChart.innerHTML = '<div class="chart-empty">No matches in this filter window yet.</div>';
      return;
    }

    const W = 520, H = 220, pad = {top: 16, right: 16, bottom: 40, left: 38};
    const plotW = W - pad.left - pad.right;
    const plotH = H - pad.top - pad.bottom;
    const maxVal = Math.max(1, ...buckets.map(b => Number(b.total || 0)));
    const slotW = plotW / buckets.length;
    const barW = Math.max(8, Math.min(36, slotW * 0.68));
    const labelStep = Math.max(1, Math.ceil(buckets.length / 8));

    const yTicks = [0, Math.ceil(maxVal / 2), maxVal];
    const grid = yTicks.map(tick => {
      const y = pad.top + plotH - (tick / maxVal) * plotH;
      return `
        <line x1="${pad.left}" y1="${y}" x2="${W - pad.right}" y2="${y}" stroke="#e2d3b8" stroke-width="1" />
        <text x="${pad.left - 6}" y="${y + 4}" text-anchor="end" font-size="10" fill="#675642">${tick}</text>
      `;
    }).join('');

    const bars = buckets.map((b, i) => {
      const total = Number(b.total || 0);
      const singles = Number(b.singles || 0);
      const doubles = Number(b.doubles || 0);
      const cx = pad.left + slotW * i + slotW / 2;
      const x = cx - barW / 2;
      const totalH = (total / maxVal) * plotH;
      const doublesH = (doubles / maxVal) * plotH;
      const singlesH = totalH - doublesH;
      const yTop = pad.top + plotH - totalH;
      const tip = esc(`<strong>${esc(b.label)}</strong> (${esc(b.key)})<br>${total} matches · ${doubles} doubles · ${singles} singles`);
      const showLabel = i % labelStep === 0 || i === buckets.length - 1;
      return `
        <g tabindex="0" data-tip="${tip}" aria-label="${esc(b.label)}: ${total} matches">
          <rect x="${x}" y="${yTop + singlesH}" width="${barW}" height="${Math.max(0, doublesH)}" fill="#513827" rx="1" />
          <rect x="${x}" y="${yTop}" width="${barW}" height="${Math.max(0, singlesH)}" fill="#b3823d" rx="1" />
          ${showLabel ? `<text x="${cx}" y="${H - 12}" text-anchor="middle" font-size="10" fill="#5d4731">${esc(b.label)}</text>` : ''}
        </g>
      `;
    }).join('');

    els.volumeChart.innerHTML = `
      <svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Match volume over time bar chart">
        ${grid}
        <line x1="${pad.left}" y1="${pad.top + plotH}" x2="${W - pad.right}" y2="${pad.top + plotH}" stroke="#b9a17c" stroke-width="1.2" />
        ${bars}
        <g transform="translate(${W - 148}, 6)" font-size="10" fill="#5d4731">
          <rect x="0" y="0" width="9" height="9" fill="#513827" /><text x="13" y="8">Doubles</text>
          <rect x="68" y="0" width="9" height="9" fill="#b3823d" /><text x="81" y="8">Singles</text>
        </g>
      </svg>
    `;
    bindChartTooltips(els.volumeChart);
  }

  function renderScorelineChart(scorelines) {
    const total = scorelines.reduce((acc, item) => acc + Number(item.count || 0), 0);
    if (!total) {
      els.scorelineChart.innerHTML = '<div class="chart-empty">No scorelines recorded in this filter window yet.</div>';
      return;
    }

    const W = 520, rowH = 34, pad = {top: 12, right: 86, bottom: 12, left: 54};
    const H = pad.top + pad.bottom + scorelines.length * rowH;
    const maxCount = Math.max(1, ...scorelines.map(s => Number(s.count || 0)));
    const barMaxW = W - pad.left - pad.right;

    const rows = scorelines.map((item, i) => {
      const y = pad.top + i * rowH;
      const count = Number(item.count || 0);
      const w = (count / maxCount) * barMaxW;
      const fill = item.scoreline === '5-0' ? '#7a2e1d' : item.scoreline === '5-4' ? '#1f5a4a' : '#7b5832';
      const tip = esc(`<strong>${esc(item.scoreline)}</strong><br>${count} matches (${pct(item.pct, 1)})`);
      return `
        <g tabindex="0" data-tip="${tip}" aria-label="Scoreline ${esc(item.scoreline)}: ${count} matches (${pct(item.pct, 1)})">
          <text x="${pad.left - 8}" y="${y + 20}" text-anchor="end" font-size="12" font-weight="700" fill="#35251e">${esc(item.scoreline)}</text>
          <rect x="${pad.left}" y="${y + 6}" width="${barMaxW}" height="20" fill="#efe3cb" rx="2" />
          <rect x="${pad.left}" y="${y + 6}" width="${Math.max(count ? 3 : 0, w)}" height="20" fill="${fill}" rx="2" />
          <text x="${pad.left + barMaxW + 8}" y="${y + 20}" font-size="11" font-weight="700" fill="#4f3a25">${count} (${pct(item.pct, 0)})</text>
        </g>
      `;
    }).join('');

    els.scorelineChart.innerHTML = `
      <svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Scoreline distribution chart">
        ${rows}
      </svg>
    `;
    bindChartTooltips(els.scorelineChart);
  }

  function renderRhythmChart(timestamps) {
    let tz = 'local time';
    try {
      tz = Intl.DateTimeFormat().resolvedOptions().timeZone || 'local time';
    } catch (_) { /* Fallback label. */ }
    els.rhythmSubtitle.textContent = `Day-of-week × hour-of-day match heatmap rendered in ${tz}.`;

    if (!timestamps.length) {
      els.rhythmChart.innerHTML = '<div class="chart-empty">No match timestamps in this filter window yet.</div>';
      return;
    }

    // 7 days (Mon=0..Sun=6) × 24 hours in viewer's browser local timezone.
    const grid = Array.from({length: 7}, () => Array(24).fill(0));
    let maxCell = 0;
    timestamps.forEach(ts => {
      const date = new Date(ts);
      if (Number.isNaN(date.getTime())) return;
      const dayIdx = (date.getDay() + 6) % 7; // Mon=0 .. Sun=6
      const hour = date.getHours();
      grid[dayIdx][hour] += 1;
      if (grid[dayIdx][hour] > maxCell) maxCell = grid[dayIdx][hour];
    });

    if (maxCell === 0) {
      els.rhythmChart.innerHTML = '<div class="chart-empty">No valid timestamps available.</div>';
      return;
    }

    const cellW = 24, cellH = 22, gap = 3;
    const pad = {top: 24, right: 16, bottom: 26, left: 46};
    const W = pad.left + pad.right + 24 * (cellW + gap);
    const H = pad.top + pad.bottom + 7 * (cellH + gap);

    const colorFor = count => {
      if (!count) return '#efe4cd';
      const ratio = count / maxCell;
      if (ratio < 0.25) return '#dfc08b';
      if (ratio < 0.5) return '#c28b42';
      if (ratio < 0.75) return '#8d4c23';
      return '#4a2515';
    };

    const hourLabels = [0, 3, 6, 9, 12, 15, 18, 21].map(h => {
      const x = pad.left + h * (cellW + gap) + cellW / 2;
      return `<text x="${x}" y="15" text-anchor="middle" font-size="10" fill="#675642">${String(h).padStart(2, '0')}:00</text>`;
    }).join('');

    let cells = '';
    for (let d = 0; d < 7; d++) {
      const y = pad.top + d * (cellH + gap);
      cells += `<text x="${pad.left - 8}" y="${y + 15}" text-anchor="end" font-size="11" font-weight="700" fill="#5d4731">${DAY_LABELS[d]}</text>`;
      for (let h = 0; h < 24; h++) {
        const count = grid[d][h];
        const x = pad.left + h * (cellW + gap);
        const hLabel = `${String(h).padStart(2, '0')}:00–${String((h + 1) % 24).padStart(2, '0')}:00`;
        const tip = esc(`<strong>${DAY_LABELS[d]} ${hLabel}</strong><br>${count} match${count === 1 ? '' : 'es'} (${esc(tz)})`);
        cells += `<rect x="${x}" y="${y}" width="${cellW}" height="${cellH}" rx="2" fill="${colorFor(count)}" stroke="#e3d5ba" stroke-width="0.6" tabindex="0" data-tip="${tip}" aria-label="${DAY_LABELS[d]} ${hLabel}: ${count} matches" />`;
      }
    }

    els.rhythmChart.innerHTML = `
      <svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Play rhythm heatmap by day of week and local hour">
        ${hourLabels}
        ${cells}
        <text x="${pad.left}" y="${H - 6}" font-size="10" fill="#675642">Less active</text>
        <rect x="${pad.left + 64}" y="${H - 15}" width="12" height="10" fill="#efe4cd" stroke="#cbb591" />
        <rect x="${pad.left + 80}" y="${H - 15}" width="12" height="10" fill="#dfc08b" />
        <rect x="${pad.left + 96}" y="${H - 15}" width="12" height="10" fill="#c28b42" />
        <rect x="${pad.left + 112}" y="${H - 15}" width="12" height="10" fill="#8d4c23" />
        <rect x="${pad.left + 128}" y="${H - 15}" width="12" height="10" fill="#4a2515" />
        <text x="${pad.left + 146}" y="${H - 6}" font-size="10" fill="#675642">Peak (${maxCell})</text>
      </svg>
    `;
    bindChartTooltips(els.rhythmChart);
  }

  /* Pillar 2: Multi-player Chronological Trajectory + Sortable Player Breakdown */
  function reconcileSelectedPlayers(trajectories) {
    const available = new Set((trajectories.players || []).map(p => p.player_id));
    state.selectedPlayers = [...new Set(
      state.selectedPlayers.filter(id => available.has(id))
    )].slice(0, MAX_SELECTED_PLAYERS);
    if (!state.selectedPlayers.length) {
      state.selectedPlayers = (trajectories.default_players || []).slice(0, MAX_SELECTED_PLAYERS);
      state.explicitPlayerSelection = false;
    }
  }

  function renderTrajectory(data) {
    const traj = data.trajectories || {players: [], default_players: [], series: {}};
    reconcileSelectedPlayers(traj);

    const seriesLabel = {total: 'Total', offense: 'Offense', defense: 'Defense'}[state.series];
    const unitNote = state.system === 'elo'
      ? 'full-history Elo observed in the selected period (integer-rounded)'
      : 'TrueSkill exposed level (mu − 3·sigma)';
    els.trajectoryCaption.textContent = `${seriesLabel} rating · ${unitNote} · chronological calendar axis across all in-scope matches.`;

    if (state.mode !== 'all') {
      els.trajectoryModeNote.hidden = false;
      els.trajectoryModeNote.textContent = `Showing unified ratings at ${state.mode} matches only — ratings remain shared across singles and doubles rather than replayed in isolation.`;
    } else {
      els.trajectoryModeNote.hidden = true;
    }

    const playersMeta = traj.players || [];
    els.playerPickerCount.textContent = playersMeta.length
      ? `Selected ${state.selectedPlayers.length}/${Math.min(MAX_SELECTED_PLAYERS, playersMeta.length)} players (click chips to compare 1–5)`
      : 'No active players in this filter window.';

    els.playerPicker.innerHTML = playersMeta.map(p => {
      const idx = state.selectedPlayers.indexOf(p.player_id);
      const selected = idx !== -1;
      const color = selected ? SERIES_COLORS[idx % SERIES_COLORS.length] : '#c5b192';
      const disableAdd = !selected && state.selectedPlayers.length >= MAX_SELECTED_PLAYERS;
      const disableRemove = selected && state.selectedPlayers.length === 1;
      return `
        <button type="button" class="player-chip${selected ? ' selected' : ''}" data-pick-player="${esc(p.player_id)}" aria-pressed="${selected}" ${disableAdd || disableRemove ? 'disabled' : ''}>
          <span class="swatch" style="background:${color}"></span>
          <span>${esc(p.name)}${state.system === 'elo' && !p.qualified ? ` (Provisional ${esc(p.match_count)}/20)` : ''}</span>
        </button>
      `;
    }).join('');

    els.playerPicker.querySelectorAll('[data-pick-player]').forEach(btn => {
      btn.addEventListener('click', () => {
        const pid = btn.dataset.pickPlayer;
        const idx = state.selectedPlayers.indexOf(pid);
        if (idx !== -1) {
          if (state.selectedPlayers.length > 1) state.selectedPlayers.splice(idx, 1);
        } else if (state.selectedPlayers.length < MAX_SELECTED_PLAYERS) {
          state.selectedPlayers.push(pid);
        }
        state.explicitPlayerSelection = true;
        syncUrl();
        renderTrajectory(state.data);
      });
    });

    const selectedSeries = state.selectedPlayers
      .map((pid, idx) => {
        const meta = playersMeta.find(p => p.player_id === pid);
        const pts = (traj.series?.[pid] || [])
          .map(pt => ({...pt, ms: Date.parse(pt.timestamp), val: Number(pt[state.series])}))
          .filter(pt => !Number.isNaN(pt.ms) && !Number.isNaN(pt.val));
        return {pid, name: meta ? meta.name : pid, color: SERIES_COLORS[idx % SERIES_COLORS.length], pts};
      })
      .filter(s => s.pts.length > 0);

    if (!selectedSeries.length) {
      els.trajectoryChart.innerHTML = '<div class="chart-empty">No rating history points in this filter window yet.</div>';
      return;
    }

    const allPts = selectedSeries.flatMap(s => s.pts);
    let minX = Math.min(...allPts.map(p => p.ms));
    let maxX = Math.max(...allPts.map(p => p.ms));
    if (minX === maxX) {
      minX -= 86400000;
      maxX += 86400000;
    }
    let minY = Math.min(...allPts.map(p => p.val));
    let maxY = Math.max(...allPts.map(p => p.val));
    const ySpan = Math.max(state.system === 'elo' ? 20 : 1.0, maxY - minY);
    minY -= ySpan * 0.1;
    maxY += ySpan * 0.1;

    const W = 860, H = 300, pad = {top: 18, right: 24, bottom: 40, left: 56};
    const plotW = W - pad.left - pad.right;
    const plotH = H - pad.top - pad.bottom;
    const xOf = ms => pad.left + ((ms - minX) / (maxX - minX)) * plotW;
    const yOf = val => pad.top + plotH - ((val - minY) / (maxY - minY)) * plotH;

    const yTickCount = 5;
    let yGrid = '';
    for (let i = 0; i <= yTickCount; i++) {
      const val = minY + (i / yTickCount) * (maxY - minY);
      const y = yOf(val);
      const label = state.system === 'elo' ? String(Math.round(val)) : val.toFixed(1);
      yGrid += `
        <line x1="${pad.left}" y1="${y}" x2="${W - pad.right}" y2="${y}" stroke="#e2d3b8" stroke-width="1" />
        <text x="${pad.left - 8}" y="${y + 4}" text-anchor="end" font-size="10.5" fill="#675642">${label}</text>
      `;
    }

    const xTickCount = 5;
    let xTicks = '';
    for (let i = 0; i <= xTickCount; i++) {
      const ms = minX + (i / xTickCount) * (maxX - minX);
      const x = xOf(ms);
      const label = new Date(ms).toISOString().slice(0, 10);
      xTicks += `
        <line x1="${x}" y1="${pad.top + plotH}" x2="${x}" y2="${pad.top + plotH + 5}" stroke="#b9a17c" />
        <text x="${x}" y="${H - 12}" text-anchor="middle" font-size="10.5" fill="#5d4731">${label}</text>
      `;
    }

    const linesAndDots = selectedSeries.map(s => {
      const pointsAttr = s.pts.map(p => `${xOf(p.ms).toFixed(1)},${yOf(p.val).toFixed(1)}`).join(' ');
      const circles = s.pts.map(p => {
        const cx = xOf(p.ms).toFixed(1);
        const cy = yOf(p.val).toFixed(1);
        const tip = esc(
          `<strong>${esc(s.name)}</strong> · ${esc(shortDate(p.timestamp))}<br>` +
          `${seriesLabel}: <strong>${esc(fmtRating(p.val, state.system))}</strong><br>` +
          `${p.won ? 'Win' : 'Loss'} ${esc(p.score)} (${esc(p.mode)})`
        );
        return `<circle cx="${cx}" cy="${cy}" r="${s.pts.length > 40 ? 3 : 4.2}" fill="${s.color}" stroke="#fdf8ee" stroke-width="1.3" tabindex="0" data-tip="${tip}" aria-label="${esc(s.name)} on ${esc(shortDate(p.timestamp))}: ${esc(fmtRating(p.val, state.system))}" />`;
      }).join('');
      return `
        <polyline fill="none" stroke="${s.color}" stroke-width="2.4" stroke-linejoin="round" stroke-linecap="round" points="${pointsAttr}" />
        ${circles}
      `;
    }).join('');

    els.trajectoryChart.innerHTML = `
      <svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Multi-player chronological rating trajectory chart">
        ${yGrid}
        <line x1="${pad.left}" y1="${pad.top + plotH}" x2="${W - pad.right}" y2="${pad.top + plotH}" stroke="#b9a17c" stroke-width="1.2" />
        ${xTicks}
        ${linesAndDots}
      </svg>
    `;
    bindChartTooltips(els.trajectoryChart);
  }

  function sortValueForRow(row, key) {
    if (key === 'name') return String(row.name || '').toLowerCase();
    if (key === 'doubles_offense') return row.doubles_offense?.games ? Number(row.doubles_offense.win_rate) : -1;
    if (key === 'doubles_defense') return row.doubles_defense?.games ? Number(row.doubles_defense.win_rate) : -1;
    if (key === 'singles') return Number(row.singles?.games || 0);
    return Number(row[key] ?? -1e9);
  }

  function fmtSplit(split) {
    if (!split || !split.games) return '—';
    return `${split.wins}–${split.losses} (${pct(split.win_rate, 0)})`;
  }

  function renderBreakdown(data) {
    const rows = [...(data.player_breakdown || [])];
    if (!rows.length) {
      els.breakdownBody.innerHTML = '<tr><td colspan="11">No active players in this filter window yet.</td></tr>';
      return;
    }

    rows.sort((a, b) => {
      const av = sortValueForRow(a, state.sortKey);
      const bv = sortValueForRow(b, state.sortKey);
      let cmp =
        typeof av === 'string' && typeof bv === 'string'
          ? av.localeCompare(bv)
          : Number(av) - Number(bv);
      if (cmp === 0) cmp = String(a.player_id).localeCompare(String(b.player_id));
      return state.sortDir === 'asc' ? cmp : -cmp;
    });

    els.breakdownBody.innerHTML = rows.map(row => {
      const gdClass = row.avg_goal_diff > 0 ? 'pos' : row.avg_goal_diff < 0 ? 'neg' : '';
      const clutchTotal = (row.clutch_wins || 0) + (row.clutch_losses || 0);
      const clutchText = clutchTotal ? `${row.clutch_wins}–${row.clutch_losses}` : '—';
      return `
        <tr>
          <td><button type="button" class="table-player-btn" data-focus-player="${esc(row.player_id)}">${esc(row.name)}</button>${state.system === 'elo' && !row.qualified ? ` <span>Provisional ${esc(row.match_count)}/20</span>` : ''}</td>
          <td>${esc(row.games)}</td>
          <td>${esc(row.wins)}–${esc(row.losses)}</td>
          <td>${pct(row.win_rate, 1)}</td>
          <td class="${gdClass}">${signed(row.avg_goal_diff, 2)}</td>
          <td>${esc(fmtSplit(row.doubles_offense))}</td>
          <td>${esc(fmtSplit(row.doubles_defense))}</td>
          <td>${esc(row.singles?.wins || 0)}–${esc(row.singles?.losses || 0)} / ${esc(row.doubles?.wins || 0)}–${esc(row.doubles?.losses || 0)}</td>
          <td>${esc(row.shutouts_won)} / ${esc(row.shutouts_suffered)}</td>
          <td>${esc(clutchText)}</td>
          <td>${esc(fmtRating(row.peak_rating, state.system))}</td>
        </tr>
      `;
    }).join('');

    els.breakdownBody.querySelectorAll('[data-focus-player]').forEach(btn => {
      btn.addEventListener('click', () => {
        const pid = btn.dataset.focusPlayer;
        if (!state.selectedPlayers.includes(pid)) {
          if (state.selectedPlayers.length >= MAX_SELECTED_PLAYERS) state.selectedPlayers.pop();
          state.selectedPlayers.unshift(pid);
          state.explicitPlayerSelection = true;
          syncUrl();
          renderTrajectory(state.data);
        }
        document.getElementById('players')?.scrollIntoView({behavior: 'smooth'});
      });
    });
  }

  /* Pillar 3: Duos, Rivalries & Interactive H2H */
  function renderDuos(data) {
    const duos = data.duos || {available: false, min_matches: 3};
    if (!duos.available) {
      els.duosContainer.innerHTML = `<div class="info-note">${esc(duos.note || 'Doubles duos are unavailable when filtering to singles matches only.')}</div>`;
      return;
    }

    const emptyMsg = `Not enough matches yet (min ${duos.min_matches || 3})`;
    const renderBoard = (title, items, statFn) => `
      <div class="board-card">
        <h4>${esc(title)}</h4>
        ${items && items.length ? items.map(item => `
          <div class="board-row">
            <div class="board-main">
              <div class="board-title">${esc(item.names.join(' & '))}</div>
              <div class="sub">${esc(item.wins)}–${esc(item.losses)} in ${esc(item.matches)} matches · Exp ${pct(item.avg_expected_win_prob, 0)}</div>
            </div>
            <div class="board-stat">${statFn(item)}</div>
          </div>
        `).join('') : `<div class="sub">${esc(emptyMsg)}</div>`}
      </div>
    `;

    els.duosContainer.innerHTML = `
      <div class="cards-three">
        ${renderBoard('Best win rate', duos.best_win_rate, item => pct(item.win_rate, 1))}
        ${renderBoard('Most played', duos.most_played, item => `${esc(item.matches)} games`)}
        ${renderBoard('Duo synergy', duos.best_synergy, item => {
          const val = Number(item.synergy || 0) * 100;
          const cls = val >= 0 ? 'pos' : 'neg';
          return `<span class="${cls}">${val >= 0 ? '+' : ''}${val.toFixed(1)}%</span>`;
        })}
      </div>
    `;
  }

  function renderRivalries(data) {
    const riv = data.rivalries || {min_matches: 3, most_played: [], closest: [], most_lopsided: []};
    const emptyMsg = `Not enough matches yet (min ${riv.min_matches || 3})`;

    const renderBoard = (title, items, statFn) => `
      <div class="board-card">
        <h4>${esc(title)}</h4>
        ${items && items.length ? items.map(item => `
          <div class="board-row">
            <div class="board-main">
              <div class="board-title">${esc(item.p1_name)} vs ${esc(item.p2_name)}</div>
              <div class="sub">${esc(item.p1_wins)}–${esc(item.p2_wins)} in ${esc(item.matches)} meetings</div>
            </div>
            <div>
              <div class="board-stat">${statFn(item)}</div>
              <button type="button" class="btn small rivalry-inspect" data-inspect-p1="${esc(item.p1)}" data-inspect-p2="${esc(item.p2)}">H2H</button>
            </div>
          </div>
        `).join('') : `<div class="sub">${esc(emptyMsg)}</div>`}
      </div>
    `;

    els.rivalriesContainer.innerHTML = `
      ${renderBoard('Most played', riv.most_played, item => `${esc(item.matches)} meetings`)}
      ${renderBoard('Closest rivalries', riv.closest, item => item.leader ? `${esc(item.leader_wins)}–${esc(item.trailer_wins)}` : `Tied ${esc(item.p1_wins)}–${esc(item.p2_wins)}`)}
      ${renderBoard('Most lopsided', riv.most_lopsided, item => `${pct(item.dominance, 0)}`)}
    `;

    els.rivalriesContainer.querySelectorAll('[data-inspect-p1]').forEach(btn => {
      btn.addEventListener('click', () => {
        state.h2h1 = btn.dataset.inspectP1;
        state.h2h2 = btn.dataset.inspectP2;
        els.h2hP1.value = state.h2h1;
        els.h2hP2.value = state.h2h2;
        syncUrl();
        loadH2H();
        els.h2hP1.scrollIntoView({behavior: 'smooth', block: 'center'});
      });
    });
  }

  function populateH2HSelectors(data) {
    const players = (data.trajectories?.players || []).slice().sort((a, b) => a.name.localeCompare(b.name));
    const options = players.map(p => `<option value="${esc(p.player_id)}">${esc(p.name)}</option>`).join('');
    if (players.length < 2) {
      ++state.h2hVersion;
      state.h2h1 = '';
      state.h2h2 = '';
      els.h2hP1.innerHTML = '<option value="">Need at least 2 players</option>';
      els.h2hP2.innerHTML = '<option value="">Need at least 2 players</option>';
      els.h2hP1.disabled = true;
      els.h2hP2.disabled = true;
      els.h2hSwapBtn.disabled = true;
      els.h2hError.hidden = true;
      els.h2hRetryBtn.hidden = true;
      els.h2hStatus.textContent = 'Not enough active players in this filter window for H2H comparison.';
      els.h2hResult.innerHTML = '';
      return;
    }

    els.h2hP1.disabled = false;
    els.h2hP2.disabled = false;
    els.h2hSwapBtn.disabled = false;
    els.h2hP1.innerHTML = options;
    els.h2hP2.innerHTML = options;

    const validIds = new Set(players.map(p => p.player_id));
    if (!validIds.has(state.h2h1) || !validIds.has(state.h2h2) || state.h2h1 === state.h2h2) {
      const topRivalry = data.rivalries?.most_played?.[0];
      if (topRivalry && validIds.has(topRivalry.p1) && validIds.has(topRivalry.p2)) {
        state.h2h1 = topRivalry.p1;
        state.h2h2 = topRivalry.p2;
      } else {
        state.h2h1 = players[0].player_id;
        state.h2h2 = players[1].player_id;
      }
    }
    els.h2hP1.value = state.h2h1;
    els.h2hP2.value = state.h2h2;
    loadH2H();
  }

  function showH2HError(message) {
    els.h2hResult.innerHTML = '';
    els.h2hStatus.textContent = 'Head-to-head unavailable.';
    els.h2hError.hidden = false;
    els.h2hError.textContent = message;
    els.h2hRetryBtn.hidden = false;
  }

  async function loadH2H() {
    const req = ++state.h2hVersion;
    els.h2hError.hidden = true;
    els.h2hRetryBtn.hidden = true;
    if (!state.h2h1 || !state.h2h2 || state.h2h1 === state.h2h2) {
      els.h2hStatus.textContent = 'Select two distinct players to compare head-to-head.';
      els.h2hResult.innerHTML = '';
      return;
    }
    els.h2hStatus.textContent = 'Loading head-to-head matchup...';
    if (!navigator.onLine) {
      showH2HError('Offline: unable to load head-to-head comparison. Reconnect and click Retry.');
      return;
    }
    try {
      const query = new URLSearchParams({
        p1: state.h2h1,
        p2: state.h2h2,
        scope: state.scope,
        system: state.system,
        mode: state.mode,
      }).toString();
      const h2h = await getJson(`/api/public/h2h?${query}`);
      if (req !== state.h2hVersion) return;
      state.h2hData = h2h;
      els.h2hStatus.textContent = `${h2h.p1_name} vs ${h2h.p2_name} (${SYSTEM_LABELS[state.system]} · ${SCOPE_LABELS[state.scope]} · ${MODE_LABELS[state.mode]})`;
      renderH2H(h2h);
    } catch (error) {
      if (req !== state.h2hVersion) return;
      showH2HError(navigator.onLine ? `Could not load head-to-head matchup. ${error.message}` : 'Offline: unable to load head-to-head comparison. Reconnect and click Retry.');
    }
  }

  function renderH2H(h2h) {
    const opp = h2h.as_opponents || {};
    const part = h2h.as_partners || {};

    const oppMeetings = (opp.recent_meetings || []).map(m => `
      <div class="h2h-meeting">
        <strong>${esc(shortDate(m.timestamp))}</strong> · ${esc(m.mode)} ·
        ${esc(m.team1.join(' + '))} <strong>${esc(m.score1)}–${esc(m.score2)}</strong> ${esc(m.team2.join(' + '))}
        <span class="sub">(${esc(h2h.p1_name)} odds ${pct(m.p1_win_prob, 0)})</span>
      </div>
    `).join('') || '<div class="sub">No opponent meetings in this filter window.</div>';

    const partMeetings = (part.recent_meetings || []).map(m => `
      <div class="h2h-meeting">
        <strong>${esc(shortDate(m.timestamp))}</strong> · ${m.won ? 'W' : 'L'} <strong>${esc(m.score_for)}–${esc(m.score_against)}</strong> ·
        ${esc(m.team.join(' + '))} vs ${esc(m.opponents.join(' + '))}
        <span class="sub">(odds ${pct(m.win_prob, 0)})</span>
      </div>
    `).join('') || `<div class="sub">${state.mode === 'singles' ? 'Partnerships apply to doubles matches only.' : 'No matches played together in this filter window.'}</div>`;

    els.h2hResult.innerHTML = `
      <div class="h2h-panel">
        <h4>As opponents</h4>
        <div class="h2h-headline">${esc(h2h.p1_name)} ${esc(opp.p1_wins || 0)} – ${esc(opp.p2_wins || 0)} ${esc(h2h.p2_name)}</div>
        <div class="h2h-metrics">
          <span>${esc(opp.matches || 0)} meetings</span>
          <span>1v1: ${esc(opp.singles?.p1_wins || 0)}–${esc(opp.singles?.p2_wins || 0)}</span>
          <span>2v2: ${esc(opp.doubles?.p1_wins || 0)}–${esc(opp.doubles?.p2_wins || 0)}</span>
          <span>GD (${esc(h2h.p1_name)}): ${signed(opp.goal_diff || 0, 0, true)}</span>
          <span>Shutouts: ${esc(opp.p1_shutouts || 0)}–${esc(opp.p2_shutouts || 0)}</span>
          <span>5-4 Thrillers: ${esc(opp.p1_thriller_wins || 0)}–${esc(opp.p2_thriller_wins || 0)}</span>
        </div>
        ${oppMeetings}
      </div>
      <div class="h2h-panel">
        <h4>As doubles partners</h4>
        <div class="h2h-headline">${esc(part.wins || 0)}–${esc(part.losses || 0)} together (${part.matches ? pct(part.win_rate, 1) : '—'})</div>
        <div class="h2h-metrics">
          <span>${esc(part.matches || 0)} matches</span>
          <span>GD: ${signed(part.goal_diff || 0, 0, true)}</span>
          <span>Synergy: ${part.matches ? signed((part.synergy || 0) * 100, 1) + '%' : '—'}</span>
        </div>
        ${partMeetings}
      </div>
    `;
  }

  /* Pillar 4: Hall of Records & Notable Matches */
  function renderRecords(data) {
    const r = data.hall_of_records || {};
    const sys = state.system;
    const sample = item => `${item.wins}–${item.losses}, ${item.games} match${item.games === 1 ? '' : 'es'}`;

    const cards = [
      {
        title: 'Longest Win Streak',
        item: r.longest_win_streak,
        empty: 'No winning streak recorded yet',
        render: it => ({holder: it.name, figure: `${it.value} consecutive wins`, meta: sample(it)}),
      },
      {
        title: 'Biggest Upset',
        item: r.biggest_upset,
        empty: 'No upset recorded in this scope yet',
        render: it => ({
          holder: it.winner_team.join(' + '),
          figure: `${pct(it.win_prob, 1)} pre-match odds`,
          meta: `Beat ${it.loser_team.join(' + ')} (${it.score}) on ${shortDate(it.timestamp)}`,
        }),
      },
      {
        title: 'Giant Killer',
        item: r.giant_killer,
        empty: 'No underdog wins under 40% odds yet',
        render: it => ({holder: it.name, figure: `${it.value} upset win${it.value === 1 ? '' : 's'} (<40% odds)`, meta: `Avg odds ${pct(it.avg_win_prob, 1)} · ${sample(it)}`}),
      },
      {
        title: 'Biggest Rating Gain',
        item: r.biggest_rating_gain,
        empty: 'No positive single-match gain yet',
        render: it => ({holder: it.name, figure: `${fmtDelta(it.value, sys)} in one match`, meta: `Score ${it.score} on ${shortDate(it.timestamp)} · ${sample(it)}`}),
      },
      {
        title: 'Shutout King',
        item: r.shutout_king,
        empty: 'No 5-0 shutouts recorded yet',
        render: it => ({holder: it.name, figure: `${it.value} shutout win${it.value === 1 ? '' : 's'} (5-0)`, meta: sample(it)}),
      },
      {
        title: 'Clutch Player',
        item: r.clutch_player,
        empty: 'Not enough matches yet (min 5)',
        render: it => ({holder: it.name, figure: `${pct(it.value, 1)} in 5-4 thrillers`, meta: `${it.clutch_wins}–${it.clutch_losses} (${it.clutch_games} thrillers) · ${sample(it)}`}),
      },
      {
        title: 'Ironman',
        item: r.ironman,
        empty: 'No matches recorded yet',
        render: it => ({holder: it.name, figure: `${it.value} match${it.value === 1 ? '' : 'es'} played`, meta: sample(it)}),
      },
      {
        title: 'Goal Machine',
        item: r.goal_machine,
        empty: 'Not enough matches yet (min 5)',
        render: it => ({holder: it.name, figure: `${signed(it.value, 2)} avg goal diff`, meta: sample(it)}),
      },
      {
        title: 'Biggest Riser',
        item: r.biggest_riser,
        empty: 'No net rating gain in this scope yet',
        render: it => ({holder: it.name, figure: `${fmtDelta(it.value, sys)} net gain`, meta: sample(it)}),
      },
      {
        title: 'Peak Rating',
        item: r.peak_rating,
        empty: 'No matches recorded yet',
        render: it => ({holder: it.name, figure: `${fmtRating(it.value, sys)} peak`, meta: `Reached ${shortDate(it.timestamp)} · ${sample(it)}`}),
      },
    ];

    els.recordsGrid.innerHTML = cards.map(card => {
      if (!card.item) {
        return `
          <article class="record-card empty">
            <span class="record-kicker">${esc(card.title)}</span>
            <span class="record-meta">${esc(card.empty)}</span>
          </article>
        `;
      }
      const view = card.render(card.item);
      return `
        <article class="record-card">
          <span class="record-kicker">${esc(card.title)}</span>
          <span class="record-holder">${esc(view.holder)}</span>
          <span class="record-figure">${esc(view.figure)}</span>
          <span class="record-meta">${esc(view.meta)}</span>
        </article>
      `;
    }).join('');
  }

  function renderNotableMatches(data) {
    const items = data.notable_matches?.[state.tab] || [];
    const sys = state.system;
    if (!items.length) {
      els.notableList.innerHTML = '<div class="chart-empty">No matches qualify for this tab in the active filter window.</div>';
      return;
    }

    els.notableList.innerHTML = items.map(match => {
      const t1Win = match.winner_side === 1;
      const t2Win = match.winner_side === 2;
      const deltas = (match.deltas || []).map(d => {
        const cls = Number(d.total) >= 0 ? 'pos' : 'neg';
        return `<span>${esc(d.name)} <strong class="${cls}">${esc(fmtDelta(d.total, sys))}</strong></span>`;
      }).join('');
      return `
        <article class="match-card">
          <div class="match-card-top">
            <span><span class="mode-badge">${esc(match.mode)}</span> · ${esc(shortDate(match.timestamp))}</span>
            <span>Winner odds: <strong>${pct(match.winner_win_prob, 1)}</strong></span>
          </div>
          <div class="match-scoreline">
            <div class="match-team${t1Win ? ' winner' : ''}">${esc(match.team1.join(' + '))}</div>
            <div class="match-score">${esc(match.score1)}–${esc(match.score2)}</div>
            <div class="match-team right${t2Win ? ' winner' : ''}">${esc(match.team2.join(' + '))}</div>
          </div>
          <div class="match-deltas">${deltas}</div>
        </article>
      `;
    }).join('');
  }

  function renderAll(data) {
    renderOverview(data);
    renderTrajectory(data);
    renderBreakdown(data);
    renderDuos(data);
    renderRivalries(data);
    populateH2HSelectors(data);
    renderRecords(data);
    renderNotableMatches(data);
    syncUrl();
  }

  function showError(message) {
    ++state.h2hVersion;
    els.errorBanner.hidden = false;
    els.errorBanner.textContent = message;
    els.retryBtn.hidden = false;
    els.status.textContent = 'Stats unavailable.';
  }

  async function refresh() {
    updateControls();
    syncUrl();
    els.errorBanner.hidden = true;
    els.retryBtn.hidden = true;

    if (!navigator.onLine) {
      showError('Offline: unable to load statistics. Reconnect and click Retry.');
      return;
    }

    const req = ++state.requestVersion;
    els.status.textContent = `Loading ${SYSTEM_LABELS[state.system]} stats (${SCOPE_LABELS[state.scope]}, ${MODE_LABELS[state.mode]})...`;

    try {
      const query = new URLSearchParams({
        scope: state.scope,
        system: state.system,
        mode: state.mode,
      }).toString();
      const data = await getJson(`/api/public/analytics?${query}`);
      if (req !== state.requestVersion) return;
      state.data = data;
      els.status.textContent = `Live stats: ${SYSTEM_LABELS[state.system]} · ${SCOPE_LABELS[state.scope]} · ${MODE_LABELS[state.mode]}.`;
      renderAll(data);
    } catch (error) {
      if (req !== state.requestVersion) return;
      showError(navigator.onLine ? `Could not load stats. ${error.message}` : 'Offline: unable to load statistics. Reconnect and click Retry.');
    }
  }

  /* Bind controls */
  els.systemButtons.forEach(btn => btn.addEventListener('click', () => {
    state.system = btn.dataset.system;
    refresh();
  }));
  els.scopeButtons.forEach(btn => btn.addEventListener('click', () => {
    state.scope = btn.dataset.scope;
    refresh();
  }));
  els.modeButtons.forEach(btn => btn.addEventListener('click', () => {
    state.mode = btn.dataset.mode;
    refresh();
  }));
  els.seriesButtons.forEach(btn => btn.addEventListener('click', () => {
    state.series = btn.dataset.series;
    updateControls();
    syncUrl();
    if (state.data) renderTrajectory(state.data);
  }));
  els.tabButtons.forEach(btn => btn.addEventListener('click', () => {
    state.tab = btn.dataset.notableTab;
    updateControls();
    syncUrl();
    if (state.data) renderNotableMatches(state.data);
  }));
  els.sortButtons.forEach(btn => btn.addEventListener('click', () => {
    const key = btn.dataset.sort;
    if (state.sortKey === key) {
      state.sortDir = state.sortDir === 'desc' ? 'asc' : 'desc';
    } else {
      state.sortKey = key;
      state.sortDir = key === 'name' ? 'asc' : 'desc';
    }
    updateControls();
    if (state.data) renderBreakdown(state.data);
  }));
  els.h2hP1.addEventListener('change', () => {
    state.h2h1 = els.h2hP1.value;
    syncUrl();
    loadH2H();
  });
  els.h2hP2.addEventListener('change', () => {
    state.h2h2 = els.h2hP2.value;
    syncUrl();
    loadH2H();
  });
  els.h2hSwapBtn.addEventListener('click', () => {
    const tmp = state.h2h1;
    state.h2h1 = state.h2h2;
    state.h2h2 = tmp;
    els.h2hP1.value = state.h2h1;
    els.h2hP2.value = state.h2h2;
    syncUrl();
    loadH2H();
  });
  els.retryBtn.addEventListener('click', refresh);
  els.h2hRetryBtn.addEventListener('click', loadH2H);

  /* Sticky section jump highlight */
  els.jumpLinks.forEach(link => link.addEventListener('click', () => {
    els.jumpLinks.forEach(a => a.classList.toggle('active', a === link));
  }));
  if ('IntersectionObserver' in window) {
    const observer = new IntersectionObserver(entries => {
      entries.forEach(entry => {
        if (entry.isIntersecting) {
          const id = entry.target.id;
          els.jumpLinks.forEach(a => a.classList.toggle('active', a.dataset.sectionLink === id));
        }
      });
    }, {rootMargin: '-25% 0px -65% 0px'});
    ['overview', 'players', 'duos-rivalries', 'records'].forEach(id => {
      const section = document.getElementById(id);
      if (section) observer.observe(section);
    });
  }

  window.addEventListener('offline', () => {
    ++state.requestVersion;
    ++state.h2hVersion;
    showError('Offline: unable to load statistics. Reconnect and click Retry.');
  });
  window.addEventListener('online', refresh);

  refresh();
})();
