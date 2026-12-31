window.addEventListener('load', async () => {
  const byId = id => document.getElementById(id);
  const waitFor = async (predicate, message) => {
    for (let i = 0; i < 200; i++) {
      if (predicate()) return;
      await new Promise(resolve => setTimeout(resolve, 50));
    }
    throw new Error(message);
  };
  try {
    const writer = byId('writePin');
    writer.value = 'test-token';
    writer.dispatchEvent(new Event('input'));
    byId('tournamentNavBtn').click();
    const players = () => [...byId('tournamentPlayers').querySelectorAll('input')];
    await waitFor(() => players().length === 4, 'player roster');
    players().forEach(input => input.click());
    byId('tournamentKnockout').click();
    byId('tournamentPreviewBtn').click();
    await waitFor(() => byId('confirmTournamentBtn'), 'draw preview');
    byId('confirmTournamentBtn').click();
    await waitFor(() => byId('tournamentPublicLink'), 'spectator link');
    const link = byId('tournamentPublicLink').href;
    const spectator = await fetch(link, { credentials: 'omit' });
    if (!spectator.ok || !(await spectator.text()).includes('Knockout stage')) {
      throw new Error('anonymous schedule');
    }
    const form = byId('tournamentDetail').querySelector('form');
    form.elements.score1.value = '5';
    form.elements.score2.value = '2';
    form.querySelector('button').click();
    await waitFor(() => byId('tournamentDetail').textContent.includes('Champion:'), 'champion');
    const scored = await fetch(link, { credentials: 'omit' });
    const page = await scored.text();
    if (!page.includes('Champion:') || !page.includes('5 - 2') || page.includes('Save result')) {
      throw new Error('read-only public result');
    }
    const originalFetch = window.fetch;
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
  }
});
