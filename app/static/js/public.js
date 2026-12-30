(() => {
  const cacheKey = 'fusball_public_leaderboard_snapshot_v2';
  const labels = {total: 'Total', offense: 'Offense', defense: 'Defense', form: 'Form', streak: 'Streak', improved: 'Improved'};
  const periods = {all: 'All time', this_quarter: 'This quarter', this_month: 'This month', this_week: 'This week'};
  const systems = {trueskill: 'TrueSkill', elo: 'Elo'};
  const metricButtons = [...document.querySelectorAll('[data-metric]')];
  const periodButtons = [...document.querySelectorAll('[data-scope]')];
  const systemButtons = [...document.querySelectorAll('[data-system]')];
  const body = document.getElementById('leaderboardBody');
  const status = document.getElementById('status');
  let metric = 'total', scope = 'all', system = 'trueskill', snapshot = null, stale = false, version = 0;

  const esc = value => String(value ?? '').replace(/[&<>"']/g, ch => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[ch]));
  const statsRequired = value => ['form', 'streak', 'improved'].includes(value);
  const formatRating = (value, activeSystem = system) => activeSystem === 'elo' ? String(Math.round(Number(value || 0))) : String(value);
  const isValidSnapshot = saved =>
    saved && labels[saved.metric] && periods[saved.scope] && systems[saved.system] &&
    !(saved.metric === 'improved' && saved.scope === 'all') &&
    (saved.system !== 'elo' || saved.qualificationVersion === 1) &&
    Array.isArray(saved.items) && saved.stats && typeof saved.stats === 'object';
  const readCache = (activeSystem = system) => {
    try {
      const raw = JSON.parse(localStorage.getItem(cacheKey));
      if (!raw || typeof raw !== 'object') return null;
      if (raw.bySystem && typeof raw.bySystem === 'object') {
        const saved = raw.bySystem[activeSystem];
        return isValidSnapshot(saved) && saved.system === activeSystem ? saved : null;
      }
      if (activeSystem === 'trueskill') {
        const candidate = {...raw, system: raw.system || 'trueskill'};
        return isValidSnapshot(candidate) && candidate.system === 'trueskill' ? candidate : null;
      }
    } catch (_) { /* Storage is optional. */ }
    return null;
  };
  const saveCache = data => {
    try {
      let existing = {};
      try {
        const parsed = JSON.parse(localStorage.getItem(cacheKey));
        if (parsed && parsed.bySystem && typeof parsed.bySystem === 'object') {
          existing = parsed.bySystem;
        } else if (parsed && typeof parsed === 'object') {
          const legacy = {...parsed, system: parsed.system || 'trueskill'};
          if (isValidSnapshot(legacy)) existing[legacy.system] = legacy;
        }
      } catch (_) { /* Ignore malformed prior data. */ }
      localStorage.setItem(cacheKey, JSON.stringify({bySystem: {...existing, [data.system]: data}}));
    } catch (_) { /* Storage is optional. */ }
  };
  function controls() {
    systemButtons.forEach(button => {
      button.classList.toggle('active', button.dataset.system === system);
      button.setAttribute('aria-pressed', String(button.dataset.system === system));
      button.disabled = stale;
    });
    metricButtons.forEach(button => {
      button.classList.toggle('active', button.dataset.metric === metric);
      button.setAttribute('aria-pressed', String(button.dataset.metric === metric));
      button.disabled = stale || (system !== 'elo' && button.dataset.metric === 'improved' && scope === 'all');
    });
    periodButtons.forEach(button => {
      button.classList.toggle('active', button.dataset.scope === scope);
      button.setAttribute('aria-pressed', String(button.dataset.scope === scope));
      button.disabled = stale || (system === 'elo' && metric !== 'improved' && button.dataset.scope !== 'all');
    });
    document.getElementById('metricHeader').textContent = labels[metric];
    document.getElementById('hint').textContent = metric === 'improved'
      ? (system === 'elo' ? 'Improved: net change in full-history Elo during the selected period.' : 'Improved: delta on all-time leaderboard baseline.')
      : '';
  }
  function formKey(data) {
    const raw = data && typeof data.recent_form_5 === 'string'
      ? data.recent_form_5.toUpperCase().replace(/[^WL]/g, '').slice(-5)
      : '';
    let score = null;
    if (data && typeof data.form_score === 'number' && Number.isFinite(data.form_score)) {
      score = data.form_score;
    } else if (data && data.form_score !== null && raw.length > 0) {
      const wins = [...raw].filter(ch => ch === 'W').length;
      score = Math.round(((wins + 0.5 * (5 - raw.length)) / 5) * 1000) / 1000;
    }
    return {active: score !== null, score: score ?? -1, padded: raw.padStart(5, '\u00b7'), played: raw.length};
  }
  function compareForm(a, b, stats) {
    const fa = formKey(stats[a.player_id]);
    const fb = formKey(stats[b.player_id]);
    if (fa.active !== fb.active) return fb.active ? 1 : -1;
    if (fa.active) {
      if (fb.score !== fa.score) return fb.score - fa.score;
      const rank = ch => ch === 'W' ? 2 : ch === 'L' ? 0 : 1;
      for (let i = 4; i >= 0; i--) {
        const diff = rank(fb.padded[i]) - rank(fa.padded[i]);
        if (diff !== 0) return diff;
      }
      if (fb.played !== fa.played) return fb.played - fa.played;
    }
    return Number(a.position || 999) - Number(b.position || 999);
  }
  function sortValue(row, stats) {
    const data = stats[row.player_id] || {};
    if (metric === 'offense') return Number(row.offense_level || 0);
    if (metric === 'defense') return Number(row.defense_level || 0);
    if (metric === 'streak') return Number(data.streak || 0);
    if (metric === 'improved') return Number(data.improved || 0);
    return Number(row.level || 0);
  }
  function metricValue(row, stats, activeSystem = system) {
    const data = stats[row.player_id];
    if (statsRequired(metric) && !data) return '—';
    if (metric === 'form') return data.recent_form_5 ? esc(data.recent_form_5) : '—';
    if (metric === 'streak') return esc(data.streak);
    if (metric === 'improved') {
      const value = activeSystem === 'elo' ? Math.round(Number(data.improved || 0)) : data.improved;
      return `${Number(value) >= 0 ? '+' : ''}${esc(value)}`;
    }
    const raw = metric === 'offense' ? row.offense_level : metric === 'defense' ? row.defense_level : row.level;
    return esc(formatRating(raw, activeSystem));
  }
  function render() {
    controls();
    if (!snapshot) {
      body.innerHTML = '<tr><td colspan="3">Leaderboard unavailable.</td></tr>';
      return;
    }
    const activeSystem = snapshot.system || system;
    const rows = [...snapshot.items].filter(row =>
      activeSystem !== 'elo' || metric !== 'improved' || Boolean(snapshot.stats[row.player_id])
    ).sort((a, b) =>
      metric === 'form'
        ? compareForm(a, b, snapshot.stats)
        : sortValue(b, snapshot.stats) - sortValue(a, snapshot.stats) || Number(a.position || 999) - Number(b.position || 999)
    );
    const renderRows = (items, provisional = false) => items.map((row, i) =>
      `<tr><td>${provisional ? '' : i + 1}</td><td><button class="btn small profile-link" type="button" ${stale ? 'disabled' : ''} data-player="${esc(row.player_id)}">${esc(row.name)}</button><div class="sub">Off&nbsp;${esc(formatRating(row.offense_level, activeSystem))} · Def&nbsp;${esc(formatRating(row.defense_level, activeSystem))}${provisional ? ` · Elo ${esc(row.level)} · ${esc(row.match_count)}/20 matches` : ''}</div></td><td>${metricValue(row, snapshot.stats, activeSystem)}</td></tr>`
    ).join('');
    if (activeSystem === 'elo') {
      const ranked = rows.filter(row => row.qualified);
      const provisional = rows.filter(row => !row.qualified);
      body.innerHTML = '<tr><th colspan="3">Ranked</th></tr>' +
        (ranked.length ? renderRows(ranked) : '<tr><td colspan="3">No qualified players.</td></tr>') +
        '<tr><th colspan="3">Provisional</th></tr>' + renderRows(provisional, true);
    } else {
      body.innerHTML = rows.length ? renderRows(rows) : '<tr><td colspan="3">No players found.</td></tr>';
    }
    body.querySelectorAll('.profile-link').forEach(button => button.addEventListener('click', () => openProfile(button)));
  }
  function fail(message) {
    stale = true;
    snapshot = readCache(system);
    if (snapshot) {
      metric = snapshot.metric;
      scope = snapshot.scope;
      system = snapshot.system;
      status.textContent = `${message} Stale saved leaderboard: ${labels[metric]}, ${periods[scope]} (${systems[system]}, saved ${snapshot.savedAt}). Player profiles require a connection. Retry when the service is available.`;
    } else {
      status.textContent = `${message} Leaderboard unavailable; no saved snapshot. Player profiles require a connection. Retry when the service is available.`;
    }
    render();
  }
  async function getJson(url) {
    const response = await fetch(url, {cache: 'no-store'});
    if (!response.ok) throw new Error(`Service error (${response.status}).`);
    return response.json();
  }
  async function refresh() {
    const request = ++version;
    if (!navigator.onLine) { fail('Offline.'); return; }
    stale = false;
    controls();
    body.innerHTML = '<tr><td colspan="3">Loading standings...</td></tr>';
    status.textContent = 'Loading standings...';
    try {
      const query = `scope=${encodeURIComponent(scope)}&system=${encodeURIComponent(system)}`;
      const leaderboardQuery = `scope=${system === 'elo' ? 'all' : encodeURIComponent(scope)}&system=${encodeURIComponent(system)}`;
      const requests = [getJson(`/api/public/leaderboard?limit=50&${leaderboardQuery}`)];
      if (statsRequired(metric)) requests.push(getJson(`/api/public/stats?${query}`));
      const [data, stats = {}] = await Promise.all(requests);
      if (request !== version) return;
      snapshot = {metric, scope, system, items: data.items, stats, qualificationVersion: 1, savedAt: new Date().toLocaleString()};
      stale = false;
      saveCache(snapshot);
      status.textContent = `Live leaderboard: ${labels[metric]}, ${periods[scope]} (${systems[system]}).`;
      render();
    } catch (error) {
      if (request !== version) return;
      fail(navigator.onLine ? `Could not refresh leaderboard. ${error.message}` : 'Offline.');
    }
  }
  function card(label, item) {
    if (!item) return `<div class="profile-card"><div class="label">${label}</div><div class="value">No data yet</div></div>`;
    return `<div class="profile-card"><div class="label">${label}</div><div class="value">${esc(item.player)}</div><div class="subvalue">${esc(item.wins)}-${esc(item.losses)}${item.draws ? ` (${esc(item.draws)}D)` : ''} in ${esc(item.matches)} matches</div></div>`;
  }
  const delta = (value, activeSystem = system) => {
    const number = Number(value || 0);
    const formatted = activeSystem === 'elo' ? String(Math.round(number)) : number.toFixed(1);
    return `${number >= 0 ? '+' : ''}${formatted}`;
  };
  function profileHtml(data, activeSystem = system) {
    const s = data.summary || {}, trend = data.trend || {};
    const matches = (data.recent_matches || []).map(match =>
      `<div class="recent-match"><div class="kv">${match.won ? 'W' : 'L'} ${esc((match.timestamp || '?').slice(0, 10))} <strong>${esc(match.score_for)}-${esc(match.score_against)}</strong></div><div class="sub">${esc(match.team.join(' + '))} vs ${esc(match.opponents.join(' + '))}</div><div class="kv">Off ${delta(match.delta.offense, activeSystem)} Def ${delta(match.delta.defense, activeSystem)}</div></div>`
    ).join('') || '<div class="kv">No matches recorded yet.</div>';
    return `<div class="profile-panel"><div class="profile-header"><div><div class="profile-title">${esc(data.player)}</div><div class="profile-meta">${esc(s.wins || 0)}-${esc((s.games || 0) - (s.wins || 0))} in ${esc(s.games || 0)} matches · ${Math.round((s.win_rate || 0) * 100)}% win rate</div></div><div class="profile-header-actions"><div class="profile-meta">Form ${esc(s.recent_form_5 || 'No recent form')}</div><a class="btn small profile-stats-link" href="/stats?player=${encodeURIComponent(data.player)}">View full stats</a></div></div><div class="profile-cards"><div class="profile-card"><div class="label">Current Streak</div><div class="value">${s.streak ? `${esc(s.streak)} straight wins` : 'No current streak'}</div><div class="subvalue">Last match ${esc(s.last_match ? s.last_match.slice(0, 10) : 'n/a')}</div></div>${card('Best Partner', data.best_partner)}${card('Toughest Opponent', data.toughest_opponent)}</div><div class="trend-row"><div class="trend-pill"><div class="label">Offense Trend</div><div class="value">${delta(trend.offense, activeSystem)}</div></div><div class="trend-pill"><div class="label">Defense Trend</div><div class="value">${delta(trend.defense, activeSystem)}</div></div></div><div><div class="profile-meta">Recent Matches</div>${matches}</div></div>`;
  }
  async function openProfile(button) {
    if (stale || !navigator.onLine) { fail('Offline.'); return; }
    const row = button.closest('tr');
    if (row.nextElementSibling?.classList.contains('expand-row')) { row.nextElementSibling.remove(); return; }
    body.querySelectorAll('.expand-row').forEach(el => el.remove());
    const expanded = document.createElement('tr');
    expanded.className = 'expand-row';
    expanded.innerHTML = '<td colspan="3" class="expand-panel">Loading player profile...</td>';
    row.after(expanded);
    const selectedScope = scope, selectedSystem = system, request = version;
    try {
      const data = await getJson(`/api/public/player/${encodeURIComponent(button.dataset.player)}/profile?scope=${encodeURIComponent(selectedScope)}&system=${encodeURIComponent(selectedSystem)}&recent_limit=5`);
      if (request === version && !stale && expanded.isConnected) {
        const basis = selectedSystem === 'elo'
          ? `<div class="profile-meta">${data.qualified ? 'Qualified' : `Provisional · ${esc(data.match_count)}/20 matches`} · Changes show full-history Elo observed in the selected period.</div>`
          : '';
        expanded.firstElementChild.innerHTML = profileHtml(data, selectedSystem)
          .replace('<div class="profile-panel">', `<div class="profile-panel">${basis}`);
      }
    } catch (error) {
      if (request !== version) return;
      fail(navigator.onLine ? `Could not load player profile. ${error.message}` : 'Offline.');
    }
  }
  systemButtons.forEach(button => button.addEventListener('click', () => {
    system = button.dataset.system;
    if (system === 'elo' && metric !== 'improved') scope = 'all';
    refresh();
  }));
  metricButtons.forEach(button => button.addEventListener('click', () => {
    metric = button.dataset.metric;
    if (system === 'elo') scope = metric === 'improved' ? (scope === 'all' ? 'this_week' : scope) : 'all';
    refresh();
  }));
  periodButtons.forEach(button => button.addEventListener('click', () => {
    scope = button.dataset.scope;
    if (scope === 'all' && metric === 'improved') metric = 'total';
    refresh();
  }));
  const retry = document.createElement('button');
  retry.className = 'btn small';
  retry.type = 'button';
  retry.textContent = 'Retry connection';
  retry.addEventListener('click', refresh);
  status.after(retry);
  window.addEventListener('offline', () => { ++version; fail('Offline.'); });
  window.addEventListener('online', refresh);
  refresh();
})();
