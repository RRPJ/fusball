// This script runs against the rendered phone page and an isolated local store.
const browserTestMode = new URLSearchParams(location.search).get('test');
const originalFetch = window.fetch;
const submitted = [];
let failuresRemaining = browserTestMode === 'doubles' ? 2 : 0;
let offline = false;
let presenceFails = false;
let heldPresence = null;
window.fetch = async (url, options = {}) => {
  if (offline && url === '/api/health') {
    return new Response('{}', { status: 503 });
  }
  if (String(url).startsWith('/api/presence?')) {
    if (presenceFails) {
      return new Response('{}', { status: 500 });
    }
    if (heldPresence) {
      const released = heldPresence;
      heldPresence = null;
      await released;
      return new Response(JSON.stringify({ items: ['Alice'], match_counts: { Alice: 99 } }), {
        headers: { 'Content-Type': 'application/json' },
      });
    }
  }
  if (url === '/api/matches' && options.method === 'POST') {
    submitted.push({ body: JSON.parse(options.body), key: options.headers.get('Idempotency-Key') });
    if (failuresRemaining) {
      const conflict = failuresRemaining-- === 2;
      return new Response(JSON.stringify({ error: conflict ? 'Writer busy. Try again.' : 'Submit failed.' }), {
        status: conflict ? 409 : 500,
        headers: { 'Content-Type': 'application/json' },
      });
    }
    if (url === '/api/players' && options.method === 'POST') {
      await new Promise(resolve => setTimeout(resolve, 200));
    }
  }
  return originalFetch(url, options);
};

window.addEventListener('load', async () => {
  const byId = id => document.getElementById(id);
  const assert = (condition, message) => { if (!condition) throw new Error(message); };
  const waitFor = async (predicate, message) => {
    for (let i = 0; i < 200; i++) {
      if (predicate()) return;
      await new Promise(resolve => setTimeout(resolve, 50));
    }
    throw new Error(message);
  };
  const presentPlayer = name => [...byId('presentPlayersPanel').querySelectorAll('button')]
    .find(node => node.querySelector('.player-name')?.textContent === name);
  const todayCount = name => presentPlayer(name)?.querySelector('.today-count')?.textContent;
  const selectPlayer = name => {
    const button = presentPlayer(name);
    assert(button, `missing present player ${name}`);
    button.click();
  };
  const score = (team, value) => [...byId(`score${team}`).querySelectorAll('button')]
    .find(button => button.textContent === String(value)).click();
  // Both runs share one store, so the doubles run starts after the singles match.
  const expectedCounts = browserTestMode === 'doubles'
    ? { before: '1 today', alice: '2 today', carol: '1 today' }
    : { before: '0 today', alice: '1 today', carol: '0 today' };
  try {
    await waitFor(() => byId('presentPlayersPanel').textContent.includes('Alice'), 'players did not load');
    await waitFor(() => todayCount('Alice') === expectedCounts.before, 'count missing before submit');
    assert(document.documentElement.scrollWidth <= innerWidth, 'horizontal overflow');
    byId('modeSingles').focus();
    assert(document.activeElement === byId('modeSingles'), 'mode must be keyboard focusable');
    assert(getComputedStyle(byId('modeSingles')).outlineStyle !== 'none', 'focus must be visible');
    if (browserTestMode === 'doubles') byId('modeDoubles').click();
    byId('nextBtn').click();
    assert(byId('nextBtn').disabled, 'incomplete lineup should block progress');
    if (browserTestMode === 'doubles') {
      ['Alice', 'Bob', 'Carol', 'Dave'].forEach(selectPlayer);
      assert(byId('valRedDef').textContent === 'Alice' && byId('valRedOff').textContent === 'Bob', 'red positions');
      assert(byId('valBlueDef').textContent === 'Carol' && byId('valBlueOff').textContent === 'Dave', 'blue positions');
      byId('slotRedDef').click();
      byId('slotRedOff').click();
      assert(byId('valRedDef').textContent === 'Bob' && byId('valRedOff').textContent === 'Alice', 'swap positions');
      byId('slotRedDef').click();
      byId('slotRedOff').click();
      byId('clearBtn').click();
      assert(byId('nextBtn').disabled, 'clear lineup should block progress');
      ['Alice', 'Bob', 'Carol', 'Dave'].forEach(selectPlayer);
    } else {
      ['Alice', 'Bob'].forEach(selectPlayer);
    }
    byId('nextBtn').click();
    score('Red', 3);
    score('Blue', 3);
    assert(byId('nextBtn').disabled, 'tied score should block progress');
    score('Red', 5);
    assert(!byId('nextBtn').disabled, 'finished score should allow review');
    byId('nextBtn').click();
    const review = byId('reviewText').textContent;
    assert(review.includes('Final Score: 5 - 3'), 'score missing from review');
    if (browserTestMode === 'doubles') {
      assert(review.includes('Alice + Bob') && review.includes('Carol + Dave'), 'review must show defense first');
    }
    byId('writePin').value = 'test-token';
    if (browserTestMode === 'doubles') {
      for (const message of ['Writer busy. Try again.', 'Submit failed.']) {
        byId('submitBtn').click();
        await waitFor(() => byId('statusText').textContent === message, `missing ${message}`);
        assert(byId('statusText').getClientRects().length > 0, 'submission error is not visible');
        assert(!byId('submitBtn').disabled, 'retry unavailable');
        assert(byId('reviewText').textContent === review, 'a failed submit must keep lineup and score');
      }
    }
    byId('submitBtn').click();
    await waitFor(() => byId('statusText').textContent.includes('Result submitted.'), 'submission did not succeed');
    await waitFor(() => byId('step2').classList.contains('active'), 'did not return to players');
    const last = submitted[submitted.length - 1];
    assert(last.key, 'idempotency key missing');
    assert(JSON.stringify(last.body.team1) === JSON.stringify(browserTestMode === 'doubles' ? ['bob', 'alice'] : ['alice']), 'red payload order');
    assert(JSON.stringify(last.body.team2) === JSON.stringify(browserTestMode === 'doubles' ? ['dave', 'carol'] : ['bob']), 'blue payload order');
    await waitFor(() => todayCount('Alice') === expectedCounts.alice, 'count did not update after submit');
    assert(todayCount('Carol') === expectedCounts.carol, 'wrong count for Carol');
    if (browserTestMode === 'singles') {
      // The suggestion counts the match just submitted, so it picks the two who sat out.
      const picked = () => [byId('valRedOff').textContent, byId('valBlueOff').textContent].sort().join();
      await waitFor(() => picked() === 'Carol,Dave', `no suggestion of the players who sat out: ${picked()}`);
    }
    presenceFails = true;
    byId('stepBtn2').click();
    await waitFor(() => todayCount('Alice') === undefined, 'stale count shown after failed refresh');
    assert(presentPlayer('Alice'), 'failed refresh must keep present players');
    presenceFails = false;
    let releaseHeldPresence;
    heldPresence = new Promise(resolve => { releaseHeldPresence = resolve; });
    byId('stepBtn2').click();
    byId('stepBtn2').click();
    await waitFor(() => todayCount('Alice') === expectedCounts.alice, 'count did not recover');
    releaseHeldPresence();
    await new Promise(resolve => setTimeout(resolve, 100));
    assert(todayCount('Alice') === expectedCounts.alice, 'older presence response overwrote newer counts');
    byId('stepBtn1').click();
    const aliceRow = [...byId('leaderboardBody').querySelectorAll('tr')]
      .find(row => row.textContent.includes('Alice'));
    assert(aliceRow, 'refreshed standings missing player');
    const profileButton = [...aliceRow.querySelectorAll('button')]
      .find(button => button.textContent.includes('Alice'));
    assert(profileButton, 'player profile must have a keyboard-accessible control');
    profileButton.focus();
    assert(document.activeElement === profileButton, 'player profile control must be focusable');
    assert(getComputedStyle(profileButton).outlineStyle !== 'none', 'profile focus must be visible');
    profileButton.click();
    const matches = browserTestMode === 'doubles' ? '2 matches' : '1 match';
    await waitFor(() => byId('leaderboardBody').textContent.includes(matches), 'updated player profile missing match');
    assert(byId('adminNavBtn').getClientRects().length === 0, 'legacy operator must not see corrections');
    const newName = browserTestMode === 'singles' ? 'Alicia' : 'Alison';
    byId('newPlayerName').value = '';
    byId('addPlayerBtn').click();
    assert(byId('addPlayerStatus').textContent.includes('Enter a player name'), 'empty player validation missing');
    byId('newPlayerName').value = newName;
    byId('addPlayerBtn').click();
    assert(byId('addPlayerStatus').textContent.includes('Adding player'), 'add progress missing');
    assert(byId('addPlayerBtn').disabled, 'add button must prevent duplicate submissions');
    await waitFor(() => byId('addPlayerStatus').textContent.includes(`Added ${newName}`), 'add success missing');
    await waitFor(() => byId('leaderboardBody').textContent.includes(newName), 'added player missing from standings');
    await waitFor(() => !byId('addPlayerBtn').disabled, 'add button did not recover');
    const newPlayerButton = [...byId('leaderboardBody').querySelectorAll('button')]
      .find(button => button.textContent === newName);
    newPlayerButton.click();
    await waitFor(() => byId('leaderboardBody').textContent.includes('0 matches'), 'new player profile missing');
    assert(newPlayerButton.getAttribute('aria-expanded') === 'true', 'profile expansion not announced');
    assert(newPlayerButton.closest('tr').nextElementSibling.textContent.includes(newName), 'wrong player profile');
    newPlayerButton.click();
    assert(newPlayerButton.getAttribute('aria-expanded') === 'false', 'profile collapse not announced');
    for (const [id, label] of [['sortAtkBtn', 'Offense'], ['sortDefBtn', 'Defense'], ['sortFormBtn', 'Form'], ['sortStreakBtn', 'Streak'], ['sortTotalBtn', 'Total']]) {
      byId(id).click();
      assert(byId('lbMetricHeader').textContent === label, `${label} selection missing`);
      assert(byId(id).getAttribute('aria-pressed') === 'true', `${label} selection not announced`);
    }
    for (const id of ['filterThisQuarterBtn', 'filterThisMonthBtn', 'filterThisWeekBtn', 'filterAllBtn']) {
      byId(id).click();
      assert(byId(id).getAttribute('aria-pressed') === 'true', 'period selection not announced');
    }
    byId('filterThisMonthBtn').click();
    byId('sortImprovedBtn').click();
    assert(byId('lbMetricHeader').textContent === 'Improved', 'improved selection missing');
    byId('filterAllBtn').click();
    assert(byId('sortImprovedBtn').disabled, 'improved must be unavailable for all time');
    // Verify Rating system selector (TrueSkill default -> Elo -> TrueSkill) and snapshot isolation.
    assert(byId('systemTrueSkillBtn').getAttribute('aria-pressed') === 'true', 'TrueSkill should be default');
    byId('systemEloBtn').click();
    const expectedAliceElo = browserTestMode === 'doubles' ? '1526' : '1518';
    await waitFor(() => byId('leaderboardBody').textContent.includes(expectedAliceElo), 'elo standings did not load');
    assert(byId('systemEloBtn').getAttribute('aria-pressed') === 'true', 'Elo selection not announced');
    assert(!byId('leaderboardBody').textContent.includes(newName), 'unplayed player should be omitted in Elo');
    assert(byId('leaderboardBody').textContent.includes('Provisional'), 'provisional section missing');
    assert(byId('leaderboardBody').textContent.includes('No qualified players'), 'empty ranked section missing');
    assert(byId('leaderboardBody').textContent.includes('/20 matches'), 'match progress missing');
    const eloAliceRow = [...byId('leaderboardBody').querySelectorAll('tr')]
      .find(row => row.textContent.includes('Alice'));
    assert(eloAliceRow && eloAliceRow.lastElementChild.textContent === expectedAliceElo, 'elo whole-number rating');
    assert(eloAliceRow.firstElementChild.textContent.trim() === '', 'provisional player must not be ranked');
    eloAliceRow.querySelector('button').click();
    const expectedEloProfileDelta = browserTestMode === 'doubles' ? 'Off +0 Def +18' : 'Off +18 Def +18';
    await waitFor(() => byId('leaderboardBody').textContent.includes(expectedEloProfileDelta), 'elo profile whole-number delta missing');
    assert(!byId('leaderboardBody').textContent.includes('+18.0'), 'elo profile delta must not show decimals');
    assert(byId('leaderboardBody').textContent.includes('full-history Elo'), 'Elo profile basis missing');
    byId('sortImprovedBtn').click();
    assert(byId('filterThisWeekBtn').getAttribute('aria-pressed') === 'true', 'Elo Improved should default to week');
    byId('filterThisMonthBtn').click();
    const expectedEloImproved = browserTestMode === 'doubles' ? '+26' : '+18';
    await waitFor(() => byId('leaderboardBody').textContent.includes(expectedEloImproved), 'elo improved missing');
    await waitFor(() => {
      const saved = JSON.parse(localStorage.getItem('fusball_leaderboard_snapshot') || '{}').bySystem?.elo;
      return saved?.metric === 'improved' && saved.scope === 'this_month' && saved.stats;
    }, 'elo improved snapshot not saved');
    const improvedEloSnapshot = JSON.parse(localStorage.getItem('fusball_leaderboard_snapshot')).bySystem.elo;
    byId('filterAllBtn').click();
    await waitFor(() => byId('leaderboardBody').textContent.includes(expectedAliceElo), 'elo all-time return missing');
    byId('systemTrueSkillBtn').click();
    await waitFor(() => byId('leaderboardBody').textContent.includes(newName), 'TrueSkill standings did not restore');
    byId('newPlayerName').value = newName;
    byId('addPlayerBtn').click();
    await waitFor(() => byId('addPlayerStatus').classList.contains('bad'), 'duplicate player failure missing');
    offline = true;
    await waitFor(() => document.body.classList.contains('offline'), 'offline state not shown');
    assert(byId('offlineBanner').getClientRects().length > 0, 'offline banner not visible');
    assert(byId('stickyBar').getClientRects().length === 0, 'match entry available offline');
    assert(byId('leaderboardBody').textContent.includes('Alice'), 'cached leaderboard missing');
    assert(byId('leaderboardBody').textContent.includes(newName), 'cached TrueSkill snapshot missing unplayed player');
    const savedSnapshots = JSON.parse(localStorage.getItem('fusball_leaderboard_snapshot'));
    savedSnapshots.bySystem.elo = improvedEloSnapshot;
    localStorage.setItem('fusball_leaderboard_snapshot', JSON.stringify(savedSnapshots));
    byId('systemEloBtn').click();
    assert(byId('leaderboardBody').textContent.includes(expectedEloImproved), 'cached Elo Improved missing');
    assert(byId('filterThisMonthBtn').getAttribute('aria-pressed') === 'true', 'cached Elo period missing');
    assert(!byId('leaderboardBody').textContent.includes(newName), 'offline Elo snapshot mixed TrueSkill data');
    byId('systemTrueSkillBtn').click();
    assert(byId('leaderboardBody').textContent.includes(newName), 'offline TrueSkill snapshot lost');
    delete savedSnapshots.bySystem.elo.qualificationVersion;
    localStorage.setItem('fusball_leaderboard_snapshot', JSON.stringify(savedSnapshots));
    byId('systemEloBtn').click();
    assert(byId('leaderboardBody').textContent.includes('Leaderboard unavailable'), 'old Elo snapshot must be unavailable');
    assert(byId('offlineBanner').textContent.includes('unavailable'), 'offline banner must not claim a missing snapshot');
    byId('systemTrueSkillBtn').click();
    // Dropping the Elo cache entry and switching to Elo offline must not leak TrueSkill rows.
    const rawSnapshot = JSON.parse(localStorage.getItem('fusball_leaderboard_snapshot') || '{}');
    if (rawSnapshot.bySystem) delete rawSnapshot.bySystem.elo;
    localStorage.setItem('fusball_leaderboard_snapshot', JSON.stringify(rawSnapshot));
    byId('systemEloBtn').click();
    assert(byId('leaderboardBody').textContent.includes('Leaderboard unavailable'), 'missing Elo snapshot leaked TrueSkill rows');
    document.body.dataset.testResult = 'pass';
  } catch (error) {
    document.body.dataset.testResult = `fail: ${error.message}`;
  }
});
