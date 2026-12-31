window.attachTournamentPanel = function (apiFetch, makeKey, onRatedMatch) {
  const byId = id => document.getElementById(id);
  const setup = byId('tournamentSetup');
  const home = byId('tournamentHome');
  const detail = byId('tournamentDetail');
  const roster = byId('tournamentPlayers');
  const pairing = byId('tournamentPairing');
  const pairs = byId('tournamentPairs');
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

  function node(tag, text, className) {
    const element = document.createElement(tag);
    if (text !== undefined) element.textContent = text;
    if (className) element.className = className;
    return element;
  }

  function button(text, action, id) {
    const element = node('button', text, 'btn small');
    element.type = 'button';
    if (id) element.id = id;
    element.addEventListener('click', () => run(action));
    return element;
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

  function pick(names, labelText, current = '') {
    const label = node('label', `${labelText} `);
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

  function updateSetup(rebuildPairs = false) {
    const names = selectedNames();
    const format = formats[names.length / 2];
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
      ? `Formats without byes for ${names.length / 2} teams: ${options.join('; ')}.`
      : 'Choose an even roster of 4 to 16 players to see the available formats.';
    const valid = format && (combined ? qualifiers.length > 0
      : (group.checked && format.group) || (knockout.checked && format.knockout));
    byId('tournamentPreviewBtn').disabled = !valid;
    pairs.hidden = pairing.value !== 'chosen' || !format;
    if (!rebuildPairs) return;
    const chosen = [...pairs.querySelectorAll('select')].map(select => select.value);
    pairs.replaceChildren();
    if (!pairs.hidden) {
      for (let index = 0; index < names.length; index += 2) {
        const row = node('div', undefined, 'row');
        const team = index / 2 + 1;
        row.append(
          pick(names, `Team ${team}, player 1`, chosen[index]).label,
          pick(names, `Team ${team}, player 2`, chosen[index + 1]).label,
        );
        pairs.append(row);
      }
    }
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
      const label = node('label');
      const input = node('input');
      input.type = 'checkbox';
      input.value = name;
      input.checked = checked.includes(name);
      label.append(input, ` ${name}`);
      roster.append(label);
    }
    setup.hidden = false;
    updateSetup(true);
    list.replaceChildren();
    if (!items.length) list.append(node('li', 'No confirmed tournaments yet.'));
    for (const item of items) {
      const row = node('li');
      const date = new Date(item.confirmed_at).toLocaleString();
      const players = item.teams.flatMap(team => team.players).join(', ');
      row.append(button(`${date} - ${item.status}`, () => resume(item.id)), ` ${players}`);
      list.append(row);
    }
  }

  function addScoring(row, view, fixture, teams) {
    const form = node('form', undefined, 'tournament-form');
    const one = pick(teams.get(fixture.team1).players, 'Team 1 offense', teams.get(fixture.team1).players[0]);
    const two = pick(teams.get(fixture.team2).players, 'Team 2 offense', teams.get(fixture.team2).players[0]);
    const score = index => {
      const label = node('label', `Team ${index} score `);
      const input = node('input');
      input.type = 'number';
      input.name = `score${index}`;
      input.min = '0';
      input.max = '5';
      input.required = true;
      label.append(input);
      return { label, input };
    };
    const score1 = score(1);
    const score2 = score(2);
    const save = node('button', 'Save result', 'btn primary');
    let signature;
    let key;
    form.append(one.label, two.label, score1.label, score2.label, save);
    row.append(form);
    form.addEventListener('submit', event => {
      event.preventDefault();
      run(async current => {
        const lineup = (team, offense) => [offense, teams.get(team).players.find(name => name !== offense)];
        const payload = {
          team1: lineup(fixture.team1, one.select.value),
          team2: lineup(fixture.team2, two.select.value),
          score1: score1.input.valueAsNumber,
          score2: score2.input.valueAsNumber,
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

  function render(view) {
    home.hidden = true;
    detail.hidden = false;
    const draft = view.status === 'draft';
    activeId = draft ? null : view.id;
    const teams = new Map(view.teams.map(team => [team.id, team]));
    const teamName = id => teams.get(id)?.players.join(' + ') || 'To be decided';
    detail.replaceChildren(
      node('h3', draft ? 'Draw preview' : `Tournament: ${view.status}`),
      node('p', view.champion ? `Champion: ${teamName(view.champion)}` : ''),
    );
    if (draft) {
      detail.append(node('p', 'Confirm to lock these teams, placements, and stages.'));
      detail.append(
        button('Confirm tournament', async current => {
          const confirmed = await post(`/api/tournaments/${view.id}/confirm`, {});
          if (current()) render(confirmed);
        }, 'confirmTournamentBtn'),
        button('Back to setup (discard preview)', async current => {
          await request(`/api/tournaments/${view.id}/preview`, { method: 'DELETE' });
          if (current()) {
            detail.hidden = true;
            detail.replaceChildren();
            home.hidden = false;
          }
        }),
      );
    } else {
      const link = node('a', 'Public spectator link');
      link.id = 'tournamentPublicLink';
      link.href = `/tournaments/${view.id}`;
      const links = node('div', undefined, 'row');
      links.append(link, button('Refresh results', () => resume(view.id)), button('Back to tournaments', openHome));
      if (view.status === 'ongoing') {
        links.append(button('Cancel tournament', async current => {
          if (!window.confirm('Cancel permanently? Existing results will stay rated and no winner will be declared.')) return;
          const cancelled = await post(`/api/tournaments/${view.id}/cancel`, { confirm: true });
          if (current()) render(cancelled);
        }));
      }
      detail.append(links);
    }
    const format = view.group_stage
      ? (view.knockout_stage ? `Groups then knockout - ${view.qualifiers} advancing per group` : 'Group stage only')
      : 'Knockout stage only';
    detail.append(node('p', format), node('h4', 'Teams'));
    const rosterList = node('ol');
    for (const team of view.placement) rosterList.append(node('li', teamName(team)));
    detail.append(rosterList);
    for (const [label, rows] of Object.entries(view.groups)) {
      detail.append(node('h4', `Group ${label} standings`));
      const standings = node('ul');
      for (const entry of rows) {
        standings.append(node('li', `${entry.rank}. ${teamName(entry.team)}: ${entry.wins} wins, ${entry.goal_difference} goal difference, ${entry.goals_for} goals for`));
      }
      detail.append(standings);
    }
    for (const [stage, title] of [['group', 'Group stage'], ['decider', 'Deciders'], ['knockout', 'Knockout stage']]) {
      const fixtures = view.fixtures.filter(fixture => fixture.stage === stage);
      if (!fixtures.length) continue;
      detail.append(node('h4', title));
      for (const fixture of fixtures) {
        const row = node('div', undefined, 'review-card');
        const result = fixture.score ? `: ${fixture.score.join(' - ')}` : '';
        row.append(node('p', `${fixture.label}: ${teamName(fixture.team1)} vs ${teamName(fixture.team2)}${result}`));
        if (view.status === 'ongoing' && !fixture.score && fixture.team1 && fixture.team2) {
          addScoring(row, view, fixture, teams);
        }
        detail.append(row);
      }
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

  roster.addEventListener('change', () => updateSetup(true));
  pairing.addEventListener('change', () => updateSetup(true));
  group.addEventListener('change', () => updateSetup());
  knockout.addEventListener('change', () => updateSetup());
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
