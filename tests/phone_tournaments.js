window.addEventListener('load', async () => {
  const byId = id => document.getElementById(id);
  const waitFor = async (predicate, message) => {
    for (let i = 0; i < 200; i++) {
      if (predicate()) return;
      await new Promise(resolve => setTimeout(resolve, 50));
    }
    throw new Error(message);
  };
  const assert = (condition, message) => {
    if (!condition) throw new Error(message);
  };
  const originalConfirm = window.confirm;
  window.confirm = () => {
    throw new Error('native window.confirm must not be used');
  };
  try {
    const writer = byId('writePin');
    writer.value = 'test-token';
    writer.dispatchEvent(new Event('input'));

    // Top-level workspace nav places Tournaments alongside Match entry
    assert(byId('matchEntryNavBtn') && byId('tournamentNavBtn'), 'top-level nav buttons missing');
    assert(
      byId('matchEntryNavBtn').parentElement === byId('tournamentNavBtn').parentElement,
      'Tournaments should sit beside Match entry in top-level nav',
    );
    byId('tournamentNavBtn').click();

    // Roster counter and filter without losing checked selections
    const players = () => [...byId('tournamentPlayers').querySelectorAll('input')];
    await waitFor(() => players().length === 4, 'player roster');
    const filter = byId('tournamentPlayerFilter');
    assert(filter, 'player filter missing');
    players()[0].click();
    filter.value = 'david';
    filter.dispatchEvent(new Event('input'));
    assert(
      players().filter(input => !input.closest('label').hidden).length === 1,
      'filter should narrow visible player chips',
    );
    filter.value = '';
    filter.dispatchEvent(new Event('input'));
    players().slice(1).forEach(input => input.click());
    assert(
      byId('tournamentRosterCount').textContent.includes('4 selected · 2 teams'),
      'live roster counter missing',
    );

    // Chosen pairs inline duplicate warning blocks preview submission
    const pairing = byId('tournamentPairing');
    pairing.value = 'chosen';
    pairing.dispatchEvent(new Event('change'));
    byId('tournamentKnockout').click();
    const pairSelects = () => [...byId('tournamentPairs').querySelectorAll('select')];
    assert(pairSelects().length === 4, 'expected 4 pair selects');
    pairSelects()[0].value = 'alice';
    pairSelects()[0].dispatchEvent(new Event('change', { bubbles: true }));
    pairSelects()[1].value = 'alice';
    pairSelects()[1].dispatchEvent(new Event('change', { bubbles: true }));
    assert(byId('tournamentPreviewBtn').disabled, 'duplicate pair must disable preview');
    assert(
      byId('tournamentPairsStatus').textContent.toLowerCase().includes('duplicate'),
      `duplicate pair warning missing (got: "${byId('tournamentPairsStatus').textContent}")`,
    );
    pairing.value = 'balanced';
    pairing.dispatchEvent(new Event('change'));
    assert(!byId('tournamentPreviewBtn').disabled, 'balanced pairing should enable preview');

    // Draw preview shows prominent banner and balance summary
    byId('tournamentPreviewBtn').click();
    await waitFor(() => byId('confirmTournamentBtn'), 'draw preview');
    assert(
      byId('tournamentDetail').textContent.includes('Preview only — not yet locked'),
      'preview banner missing',
    );
    assert(byId('tournamentDetail').textContent.includes('Field balance'), 'balance summary missing');
    assert(byId('tournamentDetail').textContent.includes('Lvl '), 'team exposed level missing');

    // Confirm tournament -> active header with Open spectator link and Copy link
    byId('confirmTournamentBtn').click();
    await waitFor(() => byId('tournamentPublicLink'), 'spectator link');
    const link = byId('tournamentPublicLink').href;
    const copyBtn = byId('tournamentCopyLinkBtn');
    assert(copyBtn, 'Copy link button missing');
    copyBtn.click();
    await waitFor(() => byId('tournamentCopyFeedback').textContent.length > 0, 'copy feedback');

    // Anonymous spectator page check
    const spectator = await fetch(link, { credentials: 'omit' });
    if (!spectator.ok || !(await spectator.text()).includes('Knockout stage')) {
      throw new Error('anonymous schedule');
    }

    // Single ready fixture auto-expands with Defense-first display & Swap roles
    const readySection = byId('tournamentDetail').querySelector('.tg-ready-queue');
    assert(readySection, 'Ready to score section missing');
    const form = readySection.querySelector('form');
    assert(form, 'single ready fixture should auto-expand');
    const team1Card = form.querySelector('.tg-score-team--red');
    const rolesBefore = [...team1Card.querySelectorAll('.tg-role-label')].map(el => el.textContent);
    assert(rolesBefore[0] === 'Defense' && rolesBefore[1] === 'Offense', 'Defense must appear before Offense');
    const namesBefore = [...team1Card.querySelectorAll('.tg-role-name')].map(el => el.textContent);
    team1Card.querySelector('.tg-swap-btn').click();
    const namesAfter = [...team1Card.querySelectorAll('.tg-role-name')].map(el => el.textContent);
    assert(
      namesAfter[0] === namesBefore[1] && namesAfter[1] === namesBefore[0],
      'Swap roles must swap Defense and Offense',
    );

    // Inline two-step cancel confirmation (keep tournament) before scoring
    const openCancelBtn = [...byId('tournamentDetail').querySelectorAll('button')]
      .find(button => button.textContent === 'Cancel tournament');
    assert(openCancelBtn, 'Cancel tournament button missing');
    openCancelBtn.click();
    await waitFor(
      () => byId('tournamentDetail').textContent.includes('Keep tournament'),
      'inline cancel confirmation',
    );
    const keepBtn = [...byId('tournamentDetail').querySelectorAll('button')]
      .find(button => button.textContent === 'Keep tournament');
    keepBtn.click();
    assert(
      byId('tournamentDetail').querySelector('.tg-danger-confirm').hidden,
      'Keep tournament should dismiss confirmation',
    );

    // Tap-friendly 0-5 score buttons submit canonical offense-first payload
    let submittedPayload = null;
    const originalFetch = window.fetch;
    window.fetch = async (url, options) => {
      if (typeof url === 'string' && url.endsWith('/result') && options?.method === 'POST') {
        submittedPayload = JSON.parse(options.body);
      }
      return originalFetch(url, options);
    };
    const redBtns = [...form.querySelectorAll('.btn.score.red-team')];
    const blueBtns = [...form.querySelectorAll('.btn.score.blue-team')];
    assert(redBtns.length === 6 && blueBtns.length === 6, 'expected 0-5 score buttons');
    redBtns[5].click();
    blueBtns[2].click();
    form.querySelector('button[type="submit"]').click();
    await waitFor(() => byId('tournamentDetail').textContent.includes('Champion:'), 'champion');
    assert(submittedPayload, 'score payload was not submitted');
    // After Swap roles, Defense is namesAfter[0] and Offense is namesAfter[1] -> API team1 must be [offense, defense]
    assert(
      submittedPayload.team1[0] === namesAfter[1] && submittedPayload.team1[1] === namesAfter[0],
      'submitted team1 must be canonical offense-first',
    );
    assert(submittedPayload.score1 === 5 && submittedPayload.score2 === 2, 'score values mismatch');

    // Public spectator read-only check after scoring
    const scored = await originalFetch(link, { credentials: 'omit' });
    const page = await scored.text();
    if (!page.includes('Champion:') || !page.includes('5 - 2') || page.includes('Save result')) {
      throw new Error('read-only public result');
    }

    // Failed operator refresh hides stale tournament details and shows Retry
    window.fetch = (url, options) => url.startsWith('/api/public/tournaments/')
      ? Promise.resolve(new Response('{"error":"Test refresh failure"}', { status: 500 }))
      : originalFetch(url, options);
    [...byId('tournamentDetail').querySelectorAll('button')]
      .find(button => button.textContent === 'Refresh results').click();
    await waitFor(() => byId('tournamentStatus').textContent.includes('Test refresh failure'), 'refresh error');
    if (byId('tournamentDetail').textContent.includes('Champion:')) throw new Error('stale fixture displayed');
    window.fetch = originalFetch;
    byId('tournamentRetryBtn').click();
    await waitFor(() => byId('tournamentDetail').textContent.includes('Champion:'), 'retry refreshed results');
    document.body.dataset.testResult = 'pass';
  } catch (error) {
    document.body.dataset.testResult = `fail: ${error.message}`;
  } finally {
    window.confirm = originalConfirm;
  }
});
