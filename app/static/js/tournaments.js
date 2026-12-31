window.attachTournamentPanel = function (apiFetch, makeKey, onRatedMatch) {
  const byId = id => document.getElementById(id);
  const setup = byId('tournamentSetup');
  const home = byId('tournamentHome');
  const detail = byId('tournamentDetail');
  const roster = byId('tournamentPlayers');
  const rosterCount = byId('tournamentRosterCount');
  const playerFilter = byId('tournamentPlayerFilter');
  const pairing = byId('tournamentPairing');
  const pairs = byId('tournamentPairs');
  const pairsStatus = byId('tournamentPairsStatus');
  const group = byId('tournamentGroup');
  const knockout = byId('tournamentKnockout');
  const qualifiers = byId('tournamentQualifiers');
  const status = byId('tournamentStatus');
  const retry = byId('tournamentRetryBtn');
  const workspace = byId('tournamentWorkspace');
  let formats = {};
  let pending = false;
  let actionVersion = 0;
  let homeVersion = 0;
  let detailVersion = 0;
  let activeId = null;

  const STATUS_ORDER = { ongoing: 0, completed: 1, cancelled: 2 };

  function node(tag, text, className) {
    const element = document.createElement(tag);
    if (text !== undefined && text !== null) element.textContent = text;
    if (className) element.className = className;
    return element;
  }

  function button(text, action, id, className = 'btn small') {
    const element = node('button', text, className);
    element.type = 'button';
    if (id) element.id = id;
    element.addEventListener('click', () => run(action));
    return element;
  }

  function badge(state) {
    const label = state ? state.charAt(0).toUpperCase() + state.slice(1) : '';
    return node('span', label, `tg-badge tg-badge--${state}`);
  }

  function formatSummary(view) {
    if (view.group_stage && view.knockout_stage) {
      return `Group + knockout · ${view.qualifiers} advance per group`;
    }
    return view.group_stage ? 'Group stage only' : 'Knockout stage only';
  }

  function balanceLabel(spread) {
    if (spread <= 1.5) return 'Very even field';
    if (spread <= 3.0) return 'Balanced field';
    return 'Wide spread';
  }

  function renderBalanceBar(spread) {
    if (spread === null || spread === undefined) return null;
    const bar = node('div', undefined, 'tg-balance-bar');
    bar.append(
      node('strong', 'Field balance:'),
      node('span', `${spread.toFixed(2)} lvl spread between highest and lowest team average exposed TrueSkill level`),
      node('span', balanceLabel(spread), 'tg-badge'),
    );
    return bar;
  }

  function formatDate(iso) {
    if (!iso) return '';
    const date = new Date(iso);
    return Number.isNaN(date.getTime())
      ? iso
      : date.toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' });
  }

  function setStatus(message, failed = false) {
    status.textContent = message;
    status.classList.toggle('bad', failed);
    retry.hidden = true;
    retry.onclick = null;
  }

  function showError(error, action) {
    setStatus(error.message, true);
    retry.hidden = false;
    retry.onclick = () => run(action);
  }

  async function run(action) {
    if (pending) return;
    const version = ++actionVersion;
    const current = () => version === actionVersion;
    pending = true;
    workspace.inert = true;
    setStatus('');
    try {
      await action(current);
    } catch (error) {
      if (current()) showError(error, action);
    } finally {
      if (current()) {
        pending = false;
        workspace.inert = false;
      }
    }
  }

  function invalidate() {
    actionVersion += 1;
    homeVersion += 1;
    detailVersion += 1;
    pending = false;
    workspace.inert = false;
    setup.hidden = true;
    byId('tournamentList').replaceChildren();
    detail.hidden = true;
    detail.replaceChildren();
    setStatus('');
  }

  async function request(url, options = {}) {
    const response = await apiFetch(url, options);
    if (response.status === 204) return null;
    const payload = await response.json().catch(() => null);
    if (!response.ok) throw new Error(payload?.error || `Tournament request failed (${response.status}).`);
    if (payload === null) throw new Error('The server returned an invalid tournament response.');
    return payload;
  }

  function post(url, body, key) {
    const headers = { 'Content-Type': 'application/json' };
    if (key) headers['Idempotency-Key'] = key;
    return request(url, { method: 'POST', headers, body: JSON.stringify(body) });
  }

  function selectedNames() {
    return [...roster.querySelectorAll('input:checked')].map(input => input.value);
  }

  function applyRosterFilter() {
    const query = playerFilter.value.trim().toLowerCase();
    for (const chip of roster.querySelectorAll('.tg-player-chip')) {
      const name = chip.dataset.player.toLowerCase();
      chip.hidden = Boolean(query) && !name.includes(query);
    }
  }

  function pick(names, labelText, current = '') {
    const label = node('label', labelText, 'tg-field');
    const select = node('select');
    select.required = true;
    for (const name of ['', ...names]) {
      const option = node('option', name || 'Choose player');
      option.value = name;
      select.append(option);
    }
    if (names.includes(current)) select.value = current;
    label.append(select);
    return { label, select };
  }

  function validatePairs(names) {
    if (pairing.value !== 'chosen' || pairs.hidden) {
      pairsStatus.hidden = true;
      pairsStatus.textContent = '';
      pairsStatus.className = 'tg-pairs-status';
      return true;
    }
    const chosen = [...pairs.querySelectorAll('select')].map(select => select.value).filter(Boolean);
    const counts = new Map();
    for (const name of chosen) counts.set(name, (counts.get(name) || 0) + 1);
    const duplicates = [...counts.entries()].filter(([, count]) => count > 1).map(([name]) => name);
    const unassigned = names.filter(name => !counts.has(name));
    pairsStatus.hidden = false;
    if (duplicates.length) {
      pairsStatus.className = 'tg-pairs-status bad';
      pairsStatus.textContent = `Duplicate player selection: ${duplicates.join(', ')}. Each player must appear once.`;
      return false;
    }
    if (unassigned.length) {
      pairsStatus.className = 'tg-pairs-status';
      pairsStatus.textContent = `Unassigned (${unassigned.length}): ${unassigned.join(', ')}`;
      return false;
    }
    pairsStatus.className = 'tg-pairs-status ok';
    pairsStatus.textContent = 'All selected players are assigned to unique pairs.';
    return true;
  }

  function updateSetup(rebuildPairs = false) {
    const names = selectedNames();
    const teamsCount = names.length / 2;
    rosterCount.textContent = names.length % 2 === 0 && names.length > 0
      ? `${names.length} selected · ${teamsCount} ${teamsCount === 1 ? 'team' : 'teams'}`
      : `${names.length} selected`;
    const format = formats[teamsCount];
    const previous = qualifiers.value;
    const combined = group.checked && knockout.checked;
    qualifiers.replaceChildren();
    for (const count of combined && format ? format.qualifiers : []) {
      const option = node('option', String(count));
      option.value = String(count);
      qualifiers.append(option);
    }
    if ([...qualifiers.options].some(option => option.value === previous)) qualifiers.value = previous;
    byId('tournamentQualifiersLabel').hidden = !qualifiers.length;
    const options = format ? [
      format.group && 'Group only',
      format.knockout && 'Knockout only',
      format.qualifiers.length && `Group + knockout (${format.qualifiers.join(' or ')} advancing per group)`,
    ].filter(Boolean) : [];
    byId('tournamentFormats').textContent = format
      ? `Formats without byes for ${teamsCount} teams: ${options.join('; ')}.`
      : 'Choose an even roster of 4 to 16 players to see the available formats.';
    const formatValid = Boolean(format && (combined
      ? qualifiers.length > 0
      : (group.checked && format.group) || (knockout.checked && format.knockout)));
    pairs.hidden = pairing.value !== 'chosen' || !format;
    if (rebuildPairs) {
      const chosen = [...pairs.querySelectorAll('select')].map(select => select.value);
      pairs.replaceChildren();
      if (!pairs.hidden) {
        for (let index = 0; index < names.length; index += 2) {
          const team = index / 2 + 1;
          const row = node('div', undefined, 'tg-pair-row');
          row.append(node('div', `Team ${team}`, 'tg-pair-row-title'));
          const selects = node('div', undefined, 'tg-pair-selects');
          selects.append(
            pick(names, 'Player 1', chosen[index]).label,
            pick(names, 'Player 2', chosen[index + 1]).label,
          );
          row.append(selects);
          pairs.append(row);
        }
      }
    }
    const pairsValid = validatePairs(names);
    byId('tournamentPreviewBtn').disabled = !(formatValid && pairsValid);
  }

  async function openHome() {
    const version = ++homeVersion;
    detailVersion += 1;
    activeId = null;
    detail.hidden = true;
    detail.replaceChildren();
    home.hidden = false;
    const list = byId('tournamentList');
    let options;
    let items;
    try {
      options = await request('/api/tournaments/setup', { writeAccess: true });
      if (version !== homeVersion) return;
      ({ items } = await request('/api/tournaments', { writeAccess: true }));
    } catch (error) {
      if (version === homeVersion) {
        setup.hidden = true;
        list.replaceChildren();
        showError(error, openHome);
      }
      return;
    }
    if (version !== homeVersion) return;
    const checked = selectedNames();
    formats = options.formats;
    roster.replaceChildren();
    for (const name of options.players) {
      const label = node('label', undefined, 'tg-player-chip');
      label.dataset.player = name;
      const input = node('input');
      input.type = 'checkbox';
      input.value = name;
      input.checked = checked.includes(name);
      label.append(input, node('span', name));
      roster.append(label);
    }
    applyRosterFilter();
    setup.hidden = false;
    updateSetup(true);

    list.replaceChildren();
    if (!items.length) {
      list.append(node('li', 'No confirmed tournaments yet.', 'muted'));
      return;
    }
    const sorted = [...items].sort((a, b) => {
      const rankDiff = (STATUS_ORDER[a.status] ?? 9) - (STATUS_ORDER[b.status] ?? 9);
      if (rankDiff !== 0) return rankDiff;
      return (b.confirmed_at || '').localeCompare(a.confirmed_at || '');
    });
    for (const item of sorted) {
      const row = node('li');
      const card = node('button', undefined, `tg-summary-card tg-summary-card--${item.status}`);
      card.type = 'button';
      const teams = new Map(item.teams.map(team => [team.id, team.players.join(' + ')]));
      const top = node('div', undefined, 'tg-summary-top');
      top.append(badge(item.status), node('span', formatDate(item.confirmed_at), 'tg-summary-meta'));
      const meta = node(
        'div',
        `${formatSummary(item)} · ${item.teams.length} teams · ${item.teams.length * 2} players`,
        'tg-summary-meta',
      );
      card.append(top, meta);
      if (item.champion && teams.has(item.champion)) {
        card.append(node('div', `Champion: ${teams.get(item.champion)}`, 'tg-summary-champion'));
      }
      card.append(
        node('div', item.teams.flatMap(team => team.players).join(', '), 'tg-summary-players'),
      );
      card.addEventListener('click', () => run(() => resume(item.id)));
      row.append(card);
      list.append(row);
    }
  }

  function buildMatchSide(teamId, scoreValue, isWinner, teamName) {
    const side = node(
      'div',
      undefined,
      `tg-match-side${isWinner ? ' tg-team--winner' : ''}${!teamId ? ' tg-team--tbd' : ''}`,
    );
    side.append(
      node('span', teamName(teamId), 'tg-match-side-name'),
      node('span', scoreValue !== null && scoreValue !== undefined ? String(scoreValue) : '–', 'tg-match-side-score'),
    );
    return side;
  }

  function buildFixtureCard(fixture, teamName) {
    const classes = ['tg-fixture', `tg-fixture--${fixture.state}`];
    if (fixture.stage === 'decider') classes.push('tg-fixture--decider');
    const card = node('article', undefined, classes.join(' '));
    const head = node('div', undefined, 'tg-fixture-head');
    head.append(node('span', fixture.label, 'tg-fixture-label'), badge(fixture.state));
    const teamsBox = node('div', undefined, 'tg-match-teams');
    const score = fixture.score;
    teamsBox.append(
      buildMatchSide(fixture.team1, score ? score[0] : null, fixture.winner === fixture.team1 && fixture.team1 !== null, teamName),
      buildMatchSide(fixture.team2, score ? score[1] : null, fixture.winner === fixture.team2 && fixture.team2 !== null, teamName),
    );
    card.append(head, teamsBox);
    if (score) card.append(node('div', `${score[0]} - ${score[1]}`, 'tg-match-score-line'));
    return card;
  }

  function addScoring(container, view, fixture, teams) {
    const form = node('form', undefined, 'tg-score-entry');
    const t1 = teams.get(fixture.team1);
    const t2 = teams.get(fixture.team2);
    // Default offense-first pair order, displayed visually as Defense first, Offense second.
    const roles = {
      1: { offense: t1.players[0], defense: t1.players[1] },
      2: { offense: t2.players[0], defense: t2.players[1] },
    };
    const scores = { 1: null, 2: null };
    const hint = node('p', 'Pick both teams’ scores (0–5, no ties).', 'tg-score-hint');
    const save = node('button', 'Save result', 'btn primary');
    save.type = 'submit';
    save.disabled = true;

    function updateValidation() {
      if (scores[1] === null || scores[2] === null) {
        hint.textContent = 'Pick both teams’ scores (0–5, no ties).';
        hint.className = 'tg-score-hint';
        save.disabled = true;
      } else if (scores[1] === scores[2]) {
        hint.textContent = 'Scores cannot be tied.';
        hint.className = 'tg-score-hint bad';
        save.disabled = true;
      } else {
        hint.textContent = `Ready to save: ${scores[1]} - ${scores[2]}`;
        hint.className = 'tg-score-hint';
        save.disabled = false;
      }
    }

    function buildTeamScorer(index, colorClass, label) {
      const box = node('div', undefined, `tg-score-team tg-score-team--${colorClass}`);
      const head = node('div', undefined, 'tg-score-team-head');
      head.append(node('span', label, 'tg-score-team-title'));
      const swapBtn = node('button', 'Swap roles', 'btn small tg-swap-btn');
      swapBtn.type = 'button';
      head.append(swapBtn);

      const rolesRow = node('div', undefined, 'tg-roles');
      const defBox = node('div', undefined, 'tg-role-box');
      const defName = node('span', roles[index].defense, 'tg-role-name');
      defBox.append(node('span', 'Defense', 'tg-role-label'), defName);
      const offBox = node('div', undefined, 'tg-role-box');
      const offName = node('span', roles[index].offense, 'tg-role-name');
      offBox.append(node('span', 'Offense', 'tg-role-label'), offName);
      rolesRow.append(defBox, offBox);

      swapBtn.addEventListener('click', () => {
        const previousOffense = roles[index].offense;
        roles[index].offense = roles[index].defense;
        roles[index].defense = previousOffense;
        defName.textContent = roles[index].defense;
        offName.textContent = roles[index].offense;
      });

      const scoreRow = node('div', undefined, 'tg-score-buttons');
      const buttons = [];
      for (let value = 0; value <= 5; value += 1) {
        const scoreBtn = node('button', String(value), `btn score ${colorClass}-team`);
        scoreBtn.type = 'button';
        scoreBtn.setAttribute('aria-pressed', 'false');
        scoreBtn.addEventListener('click', () => {
          scores[index] = value;
          for (const [idx, btn] of buttons.entries()) {
            const active = idx === value;
            btn.classList.toggle('active', active);
            btn.setAttribute('aria-pressed', String(active));
          }
          updateValidation();
        });
        buttons.push(scoreBtn);
        scoreRow.append(scoreBtn);
      }

      box.append(head, rolesRow, scoreRow);
      return box;
    }

    let signature;
    let key;
    form.append(
      buildTeamScorer(1, 'red', 'Team 1'),
      buildTeamScorer(2, 'blue', 'Team 2'),
      hint,
      save,
    );
    container.append(form);

    form.addEventListener('submit', event => {
      event.preventDefault();
      if (save.disabled) return;
      run(async current => {
        const payload = {
          team1: [roles[1].offense, roles[1].defense],
          team2: [roles[2].offense, roles[2].defense],
          score1: scores[1],
          score2: scores[2],
        };
        const nextSignature = JSON.stringify(payload);
        if (signature !== nextSignature) {
          key = makeKey();
          signature = nextSignature;
        }
        await post(`/api/tournaments/${view.id}/fixtures/${fixture.id}/result`, payload, key);
        const rated = onRatedMatch();
        if (current()) {
          save.disabled = true;
          if (await resume(view.id) && current()) setStatus('Result saved and rated.');
        }
        await rated;
      });
    });
  }

  function renderReadyQueue(view, teams, teamName) {
    const readyFixtures = view.fixtures.filter(fixture => fixture.state === 'ready');
    if (view.status !== 'ongoing' || !readyFixtures.length) return null;

    const section = node('section', undefined, 'tg-subsection tg-ready-queue');
    const heading = node('h4', 'Ready to score');
    heading.append(node('span', String(readyFixtures.length), 'tg-badge tg-badge--ready'));
    section.append(heading);

    const autoExpand = readyFixtures.length === 1;
    const panels = [];

    for (const fixture of readyFixtures) {
      const card = buildFixtureCard(fixture, teamName);
      const panel = node('div');
      panel.hidden = !autoExpand;
      addScoring(panel, view, fixture, teams);

      if (!autoExpand) {
        const toggle = node('button', 'Enter score', 'tg-accordion-toggle');
        toggle.type = 'button';
        toggle.setAttribute('aria-expanded', 'false');
        const chevron = node('span', '▼');
        chevron.setAttribute('aria-hidden', 'true');
        toggle.append(chevron);
        panels.push({ toggle, panel, chevron });
        toggle.addEventListener('click', () => {
          const opening = panel.hidden;
          for (const entry of panels) {
            entry.panel.hidden = true;
            entry.toggle.setAttribute('aria-expanded', 'false');
            entry.chevron.textContent = '▼';
          }
          if (opening) {
            panel.hidden = false;
            toggle.setAttribute('aria-expanded', 'true');
            chevron.textContent = '▲';
          }
        });
        card.append(toggle);
      }
      card.append(panel);
      section.append(card);
    }
    return section;
  }

  function renderStandings(view, teamName) {
    const groupEntries = Object.entries(view.groups);
    if (!groupEntries.length) return null;
    const qualifyCount = view.knockout_stage ? view.qualifiers : 1;
    const wrap = node('div', undefined, `tg-groups-grid${groupEntries.length > 1 ? ' tg-groups-grid--two' : ''}`);

    for (const [label, rows] of groupEntries) {
      const section = node('section', undefined, 'tg-subsection');
      const hasDecider = rows.some(row => row.needs_decider);
      const heading = node('h4', `Group ${label} standings`);
      if (hasDecider) {
        heading.append(node('span', 'Pending Decider', 'tg-badge tg-badge--decider'));
      } else {
        heading.append(
          node(
            'span',
            view.knockout_stage ? `Top ${view.qualifiers} advance` : '1st place wins',
            'tg-section-note',
          ),
        );
      }
      section.append(heading);

      const tableWrap = node('div', undefined, 'tg-table-wrap');
      const table = node('table', undefined, 'tg-standings-table');
      const thead = node('thead');
      const headRow = node('tr');
      const rankTh = node('th', '#');
      rankTh.setAttribute('aria-label', 'Rank');
      const teamTh = node('th', 'Team', 'tg-col-team');
      headRow.append(rankTh, teamTh);
      for (const [shortLabel, title] of [['P', 'Played'], ['W', 'Wins'], ['GD', 'Goal difference'], ['GF', 'Goals for']]) {
        const th = node('th');
        const abbr = node('abbr', shortLabel);
        abbr.title = title;
        th.append(abbr);
        headRow.append(th);
      }
      thead.append(headRow);

      const tbody = node('tbody');
      rows.forEach((row, index) => {
        const tr = node('tr');
        if (row.advances) tr.classList.add('tg-row--advancing');
        if (row.needs_decider) tr.classList.add('tg-row--decider');
        const teamTd = node('td', undefined, 'tg-col-team');
        const teamCell = node('div', undefined, 'tg-team-cell');
        teamCell.append(node('span', teamName(row.team), 'tg-team-cell-name'));
        if (row.needs_decider) {
          teamCell.append(node('span', 'Decider', 'tg-inline-tag tg-inline-tag--decider'));
        } else if (row.tied) {
          teamCell.append(node('span', 'Tied', 'tg-inline-tag tg-inline-tag--tie'));
        } else if (row.advances) {
          teamCell.append(node('span', view.knockout_stage ? 'Q' : '1st', 'tg-inline-tag tg-inline-tag--advance'));
        }
        teamTd.append(teamCell);
        const gd = row.goal_difference > 0 ? `+${row.goal_difference}` : String(row.goal_difference);
        tr.append(
          node('td', String(row.rank)),
          teamTd,
          node('td', String(row.played), 'tg-num'),
          node('td', String(row.wins), 'tg-num tg-num-wins'),
          node('td', gd, 'tg-num'),
          node('td', String(row.goals_for), 'tg-num'),
        );
        tbody.append(tr);

        if (index + 1 === qualifyCount && index + 1 < rows.length) {
          const cutoff = node('tr', undefined, 'tg-cutoff');
          const cell = node(
            'td',
            view.knockout_stage ? `Qualification cutoff (top ${qualifyCount} advance)` : 'Champion cutoff (1st place wins)',
          );
          cell.colSpan = 6;
          cutoff.append(cell);
          tbody.append(cutoff);
        }
      });
      table.append(thead, tbody);
      tableWrap.append(table);
      section.append(tableWrap);
      wrap.append(section);
    }
    return wrap;
  }

  function renderBracket(view, teamName) {
    const knockoutFixtures = view.fixtures.filter(fixture => fixture.stage === 'knockout');
    if (!knockoutFixtures.length) return null;

    const section = node('section', undefined, 'tg-subsection');
    section.append(node('h4', 'Knockout stage'));
    const bracket = node('div', undefined, 'tg-bracket');

    for (const [size, title] of [[4, 'Quarterfinals'], [2, 'Semifinals'], [1, 'Final']]) {
      const matches = knockoutFixtures.filter(fixture => fixture.round === size);
      if (!matches.length) continue;
      const round = node('div', undefined, `tg-bracket-round${size === 1 ? ' tg-bracket-round--final' : ''}`);
      round.append(node('h5', title, 'tg-bracket-round-title'));
      const pairsWrap = node('div', undefined, 'tg-bracket-pairs');
      for (let i = 0; i < matches.length; i += 2) {
        const pairBox = node('div', undefined, 'tg-bracket-pair');
        for (const fixture of matches.slice(i, i + 2)) {
          const card = buildFixtureCard(fixture, teamName);
          card.classList.add('tg-bracket-match');
          pairBox.append(card);
        }
        pairsWrap.append(pairBox);
      }
      round.append(pairsWrap);
      bracket.append(round);
    }

    const champRound = node('div', undefined, 'tg-bracket-round tg-bracket-round--champion');
    champRound.append(node('h5', 'Champion', 'tg-bracket-round-title'));
    const champWrap = node('div', undefined, 'tg-bracket-champion-wrap');
    const champBox = node('div', undefined, `tg-bracket-champion${view.champion ? '' : ' tg-bracket-champion--empty'}`);
    champBox.append(
      node('span', view.champion ? 'Winner' : (view.status === 'cancelled' ? 'Cancelled' : 'TBD'), 'tg-bracket-champion-label'),
      node('span', view.champion ? teamName(view.champion) : (view.status === 'cancelled' ? 'No champion' : 'To be decided'), 'tg-bracket-champion-name'),
    );
    champWrap.append(champBox);
    champRound.append(champWrap);
    bracket.append(champRound);

    section.append(bracket);
    return section;
  }

  function renderDrawOrder(view, teams, teamName) {
    const section = node('section', undefined, 'tg-subsection');
    section.append(node('h4', 'Draw order & seeding'));
    const list = node('ul', undefined, 'tg-draw-list');
    view.placement.forEach((teamId, index) => {
      const item = node('li', undefined, 'tg-draw-item');
      const left = node('div', undefined, 'tg-draw-item-left');
      left.append(node('span', `#${index + 1}`, 'tg-seed-tag'), node('span', teamName(teamId), 'tg-draw-name'));
      item.append(left);
      const level = teams.get(teamId)?.average_level;
      if (level !== null && level !== undefined) {
        item.append(node('span', `Lvl ${level.toFixed(2)}`, 'tg-level-pill'));
      }
      list.append(item);
    });
    section.append(list);
    const balance = renderBalanceBar(view.balance_spread);
    if (balance) section.append(balance);
    return section;
  }

  async function copySpectatorLink(url, feedbackEl) {
    let copied = false;
    try {
      if (navigator.clipboard && navigator.clipboard.writeText) {
        let timerId;
        const write = Promise.resolve(navigator.clipboard.writeText(url));
        // Prevent an unhandled rejection if writeText fails after the timeout wins.
        write.catch(() => {});
        const timeout = new Promise((_, reject) => {
          timerId = setTimeout(() => reject(new Error('Clipboard timeout')), 500);
        });
        try {
          await Promise.race([write, timeout]);
          copied = true;
        } finally {
          clearTimeout(timerId);
        }
      }
    } catch {
      copied = false;
    }
    if (!copied) {
      const helper = node('textarea');
      helper.value = url;
      helper.setAttribute('readonly', '');
      helper.style.position = 'fixed';
      helper.style.opacity = '0';
      document.body.append(helper);
      helper.select();
      try {
        copied = document.execCommand('copy');
      } catch {
        copied = false;
      }
      helper.remove();
    }
    feedbackEl.textContent = copied ? 'Link copied!' : 'Copy unavailable — open link to share.';
  }

  function renderCancelPanel(view) {
    const zone = node('section', undefined, 'tg-danger-zone');
    zone.append(
      node('h4', 'Cancel tournament'),
      node('p', 'Stop this tournament permanently without declaring a champion.', 'muted'),
    );
    const trigger = node('button', 'Cancel tournament', 'btn small tg-btn-danger-outline');
    trigger.type = 'button';
    const confirmBox = node('div', undefined, 'tg-danger-confirm');
    confirmBox.hidden = true;
    confirmBox.append(
      node('p', 'Cancellation is permanent. Existing results stay rated, and no champion will be declared.'),
    );
    const actions = node('div', undefined, 'tg-actions-row');
    const keepBtn = node('button', 'Keep tournament', 'btn small');
    keepBtn.type = 'button';
    const confirmBtn = button('Cancel permanently', async current => {
      const cancelled = await post(`/api/tournaments/${view.id}/cancel`, { confirm: true });
      if (current()) render(cancelled);
    }, undefined, 'btn small tg-btn-danger');
    actions.append(keepBtn, confirmBtn);
    confirmBox.append(actions);

    trigger.addEventListener('click', () => {
      trigger.hidden = true;
      confirmBox.hidden = false;
      keepBtn.focus();
    });
    keepBtn.addEventListener('click', () => {
      confirmBox.hidden = true;
      trigger.hidden = false;
      trigger.focus();
    });
    zone.append(trigger, confirmBox);
    return zone;
  }

  function render(view) {
    home.hidden = true;
    detail.hidden = false;
    const draft = view.status === 'draft';
    activeId = draft ? null : view.id;
    const teams = new Map(view.teams.map(team => [team.id, team]));
    const teamName = id => teams.get(id)?.players.join(' + ') || 'To be decided';
    detail.replaceChildren();

    if (draft) {
      const banner = node('div', undefined, 'tg-preview-banner');
      banner.append(
        badge('draft'),
        node('strong', 'Preview only — not yet locked'),
        node('p', 'Review teams, draw order, and average skill balance. Confirm to lock this tournament.'),
      );
      const actions = node('div', undefined, 'tg-actions-row');
      actions.append(
        button('Confirm tournament', async current => {
          const confirmed = await post(`/api/tournaments/${view.id}/confirm`, {});
          if (current()) render(confirmed);
        }, 'confirmTournamentBtn', 'btn primary'),
        button('Back & discard preview', async current => {
          await request(`/api/tournaments/${view.id}/preview`, { method: 'DELETE' });
          if (current()) {
            detail.hidden = true;
            detail.replaceChildren();
            home.hidden = false;
          }
        }, undefined, 'btn small'),
      );
      banner.append(actions);
      detail.append(banner);
    } else {
      const header = node('div', undefined, `tg-detail-header tg-detail-header--${view.status}`);
      const topRow = node('div', undefined, 'tg-summary-top');
      topRow.append(badge(view.status), node('span', formatDate(view.confirmed_at), 'tg-summary-meta'));
      header.append(topRow, node('h3', `Tournament`, 'tg-detail-title'), node('p', formatSummary(view), 'tg-summary-meta'));
      if (view.champion) {
        header.append(node('p', `Champion: ${teamName(view.champion)}`, 'tg-summary-champion'));
      } else if (view.status === 'cancelled') {
        header.append(node('p', 'Cancelled permanently. Existing results remain rated. No champion was declared.', 'muted'));
      }
      const actions = node('div', undefined, 'tg-actions-row');
      const link = node('a', 'Open spectator page', 'btn primary');
      link.id = 'tournamentPublicLink';
      link.href = `/tournaments/${view.id}`;
      const feedback = node('span', '', 'tg-copy-feedback');
      feedback.id = 'tournamentCopyFeedback';
      feedback.setAttribute('aria-live', 'polite');
      const copyBtn = node('button', 'Copy link', 'btn small');
      copyBtn.type = 'button';
      copyBtn.id = 'tournamentCopyLinkBtn';
      copyBtn.addEventListener('click', () => copySpectatorLink(link.href, feedback));
      actions.append(
        link,
        copyBtn,
        button('Refresh results', () => resume(view.id)),
        button('Back to tournaments', openHome),
      );
      header.append(actions, feedback);
      detail.append(header);
    }

    const readyQueue = renderReadyQueue(view, teams, teamName);
    if (readyQueue) detail.append(readyQueue);

    const standings = renderStandings(view, teamName);
    if (standings) detail.append(standings);

    const deciders = view.fixtures.filter(fixture => fixture.stage === 'decider');
    if (deciders.length) {
      const deciderSection = node('section', undefined, 'tg-subsection');
      deciderSection.append(
        node('h4', 'Deciders'),
        node('p', 'Decider scores resolve a group tie without changing original group totals.', 'tg-decider-note'),
      );
      const grid = node('div', undefined, 'tg-fixtures-grid');
      for (const fixture of deciders) grid.append(buildFixtureCard(fixture, teamName));
      deciderSection.append(grid);
      detail.append(deciderSection);
    }

    const bracket = renderBracket(view, teamName);
    if (bracket) detail.append(bracket);

    const groupFixtures = view.fixtures.filter(fixture => fixture.stage === 'group');
    if (groupFixtures.length) {
      const groupSection = node('section', undefined, 'tg-subsection');
      groupSection.append(node('h4', 'Group stage matches'));
      const grid = node('div', undefined, 'tg-fixtures-grid');
      for (const fixture of groupFixtures) grid.append(buildFixtureCard(fixture, teamName));
      groupSection.append(grid);
      detail.append(groupSection);
    }

    detail.append(renderDrawOrder(view, teams, teamName));

    if (view.status === 'ongoing') {
      detail.append(renderCancelPanel(view));
    }
  }

  async function resume(id) {
    const version = ++detailVersion;
    homeVersion += 1;
    activeId = id;
    detail.hidden = true;
    detail.replaceChildren();
    home.hidden = true;
    try {
      const view = await request(`/api/public/tournaments/${id}`);
      if (version !== detailVersion) return false;
      if (view.id !== id) throw new Error('The server returned a different tournament.');
      render(view);
      return true;
    } catch (error) {
      if (version === detailVersion) showError(error, () => resume(id));
      return false;
    }
  }

  playerFilter.addEventListener('input', applyRosterFilter);
  roster.addEventListener('change', () => updateSetup(true));
  pairing.addEventListener('change', () => updateSetup(true));
  pairs.addEventListener('change', () => updateSetup(false));
  group.addEventListener('change', () => updateSetup(false));
  knockout.addEventListener('change', () => updateSetup(false));
  byId('tournamentRefreshBtn').addEventListener('click', () => run(openHome));
  setup.addEventListener('submit', event => {
    event.preventDefault();
    run(async current => {
      const chosen = [...pairs.querySelectorAll('select')].map(select => select.value);
      const manualPairs = [];
      for (let i = 0; i < chosen.length; i += 2) manualPairs.push(chosen.slice(i, i + 2));
      const draft = await post('/api/tournaments/preview', {
        players: selectedNames(),
        pairing: pairing.value,
        pairs: manualPairs,
        placement: byId('tournamentPlacement').value,
        group_stage: group.checked,
        knockout_stage: knockout.checked,
        qualifiers: Number(qualifiers.value),
      });
      if (current()) render(draft);
    });
  });
  return {
    open: () => run(activeId ? () => resume(activeId) : openHome),
    invalidate,
  };
};
