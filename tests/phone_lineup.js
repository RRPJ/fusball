// Lineup buttons and slot taps, run against the rendered phone page and an isolated local store.
const originalFetch = window.fetch;
const requestedUrls = [];
let heldSuggestion = null;
let suggestionAnswered = false;
let suggestionUnavailable = false;
let heldSubmit = null;
window.fetch = async (url, options) => {
  requestedUrls.push(String(url));
  if (url === '/api/matches' && heldSubmit) {
    await heldSubmit;
    heldSubmit = null;
  }
  if (url === '/api/lineup/suggest' && suggestionUnavailable) {
    return new Response('{}', { status: 503 });
  }
  if (url === '/api/lineup/suggest' && heldSuggestion) {
    const released = heldSuggestion;
    heldSuggestion = null;
    const response = await originalFetch(url, options);
    await released;
    suggestionAnswered = true;
    return response;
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
  const selectPlayer = name => {
    const button = presentPlayer(name);
    assert(button, `missing present player ${name}`);
    button.click();
  };
  const slotIds = ['RedDef', 'RedOff', 'BlueDef', 'BlueOff'];
  const tap = slot => byId(`slot${slot}`).click();
  const lineup = () => slotIds.map(slot => byId(`val${slot}`).textContent).join();
  const highlighted = () => slotIds.filter(slot => byId(`slot${slot}`).classList.contains('active')).join();
  const assertSlots = (players, highlight, message) => {
    assert(lineup() === players, `${message}: lineup is ${lineup()}`);
    assert(highlighted() === highlight, `${message}: highlight is "${highlighted()}"`);
  };
  const oddsRequested = (redOff, blueOff) => waitFor(
    () => requestedUrls.some(url => url.startsWith('/api/odds?')
      && url.includes(`red_off=${redOff}`) && url.includes(`blue_off=${blueOff}`)),
    `odds did not update for ${redOff} v ${blueOff}`,
  );
  const visible = id => byId(id).getClientRects().length > 0;
  const rect = id => byId(id).getBoundingClientRect();

  try {
    await waitFor(() => presentPlayer('Alice'), 'players did not load');
    byId('nextBtn').click();

    const buttons = [...byId('lineupActions').querySelectorAll('button')];
    assert(
      buttons.map(button => button.textContent).join() === 'Suggest,Balance teams,Random,Clear',
      `lineup buttons: ${buttons.map(button => button.textContent)}`,
    );
    const otherButtons = [...byId('step2').querySelectorAll('button')]
      .filter(button => !button.closest('.players, #h2hToggleRow, #h2hCard') && !button.classList.contains('slot'));
    assert(otherButtons.length === buttons.length, 'no other lineup buttons may remain');
    assert(rect('slotBlueOff').bottom <= rect('suggestBtn').top, 'buttons must be below the slots');
    assert(byId('suggestBtn').classList.contains('primary'), 'Suggest must be the primary button');
    assert(rect('suggestBtn').bottom <= rect('randomBtn').top, 'Suggest must have its own row');
    assert(rect('randomBtn').top === rect('clearBtn').top, 'small buttons must share a row');
    assert(rect('suggestBtn').width > 2 * rect('randomBtn').width, 'Suggest must be wide');
    assert(document.documentElement.scrollWidth <= innerWidth, 'horizontal overflow');
    assert(!visible('balanceBtn'), 'Balance teams must be hidden in singles');

    byId('stepBtn1').click();
    byId('modeDoubles').click();
    byId('nextBtn').click();
    assert(visible('balanceBtn'), 'Balance teams missing in doubles');
    assert(rect('balanceBtn').top === rect('clearBtn').top, 'all small buttons must share a row');
    assert(byId('balanceBtn').disabled, 'Balance teams needs four players');
    ['Alice', 'Bob', 'Carol'].forEach(selectPlayer);
    assert(byId('balanceBtn').disabled, 'Balance teams needs all four slots');
    selectPlayer('Dave');
    assert(!byId('balanceBtn').disabled, 'Balance teams must be available for a full lineup');
    assert(!byId('suggestBtn').disabled && !byId('randomBtn').disabled, 'Suggest and Random available');

    assertSlots('Alice,Bob,Carol,Dave', '', 'a filled lineup has no highlight');
    tap('RedOff');
    assertSlots('Alice,Bob,Carol,Dave', 'RedOff', 'one tap only highlights');
    tap('RedOff');
    assertSlots('Alice,Bob,Carol,Dave', '', 'tapping again removes the highlight');
    tap('RedDef');
    tap('RedOff');
    assertSlots('Bob,Alice,Carol,Dave', '', 'swap within a team');
    requestedUrls.length = 0;
    tap('RedOff');
    tap('BlueOff');
    assertSlots('Bob,Dave,Carol,Alice', '', 'swap across teams');
    await oddsRequested('dave', 'alice');
    selectPlayer('Eve');
    assertSlots('Bob,Dave,Carol,Alice', '', 'a player tap without a highlight changes nothing');
    assert(byId('statusText').textContent.includes('Tap a slot first'), 'operator not told to tap a slot');
    tap('BlueDef');
    selectPlayer('Eve');
    assertSlots('Bob,Dave,Eve,Alice', '', 'replace a player');
    byId('modeDoubles').click();
    assertSlots('Bob,Dave,Eve,Alice', '', 'choosing the mode keeps a full lineup unhighlighted');

    const scoreButton = (team, value) => [...byId(`score${team}`).querySelectorAll('button')][value];
    scoreButton('Red', 5).click();
    scoreButton('Blue', 3).click();
    byId('clearBtn').click();
    const empty = 'Tap a player,Tap a player,Tap a player,Tap a player';
    assertSlots(empty, 'RedDef', 'Clear empties the slots');
    assert(scoreButton('Red', 5).classList.contains('active'), 'Clear must keep the red score');
    assert(scoreButton('Blue', 3).classList.contains('active'), 'Clear must keep the blue score');
    tap('BlueOff');
    assertSlots(empty, 'BlueOff', 'tapping an empty slot only selects it');
    tap('RedDef');
    selectPlayer('Alice');
    assertSlots('Alice,Tap a player,Tap a player,Tap a player', 'RedOff', 'highlight moves on');
    tap('BlueDef');
    selectPlayer('Bob');
    tap('RedDef');
    assertSlots('Alice,Tap a player,Bob,Tap a player', 'RedDef', 'a filled slot is not swapped with an empty one');
    tap('BlueOff');
    assertSlots('Alice,Tap a player,Bob,Tap a player', 'BlueOff', 'an empty slot takes over the highlight');

    byId('clearBtn').click();
    byId('stepBtn1').click();
    byId('modeSingles').click();
    byId('nextBtn').click();
    selectPlayer('Alice');
    selectPlayer('Bob');
    const singles = (red, blue) => `Optional in singles,${red},Optional in singles,${blue}`;
    assertSlots(singles('Alice', 'Bob'), '', 'filled singles lineup');
    requestedUrls.length = 0;
    tap('RedOff');
    tap('BlueOff');
    assertSlots(singles('Bob', 'Alice'), '', 'swap in singles');
    await oddsRequested('bob', 'alice');

    const status = () => byId('statusText').textContent;
    const click = async (id, message) => {
      byId(id).click();
      await waitFor(() => status().includes(message), `missing "${message}", status is "${status()}"`);
    };
    const picked = () => lineup().split(',').sort().join();
    const assertFullDoubles = message => {
      assert(new Set(lineup().split(',')).size === 4 && !lineup().includes('Tap a player'), `${message}: ${lineup()}`);
      assert(highlighted() === '', `${message}: highlight is "${highlighted()}"`);
    };
    byId('stepBtn1').click();
    byId('modeDoubles').click();
    byId('nextBtn').click();
    byId('clearBtn').click();
    await click('suggestBtn', 'Suggested lineup assigned');
    assertFullDoubles('Suggest');
    byId('clearBtn').click();
    await click('randomBtn', 'Random lineup assigned');
    assertFullDoubles('Random');
    byId('clearBtn').click();
    ['Alice', 'Bob', 'Carol', 'Dave'].forEach(selectPlayer);
    await click('balanceBtn', 'Teams balanced');
    assertFullDoubles('Balance teams');
    assert(picked() === 'Alice,Bob,Carol,Dave', `Balance teams must keep the players: ${picked()}`);

    byId('clearBtn').click();
    let releaseSuggestion;
    heldSuggestion = new Promise(resolve => { releaseSuggestion = resolve; });
    byId('suggestBtn').click();
    selectPlayer('Eve');
    const edited = 'Eve,Tap a player,Tap a player,Tap a player';
    releaseSuggestion();
    await waitFor(() => suggestionAnswered, 'suggestion was not answered');
    await new Promise(resolve => setTimeout(resolve, 100));
    assertSlots(edited, 'RedOff', 'a late suggestion must not overwrite a hand edit');

    ['Bob', 'Carol', 'Dave'].forEach(selectPlayer);
    const handPicked = lineup();
    for (const name of ['Dave', 'Eve']) {
      [...byId('presentPlayersPanel').querySelectorAll('.demote')]
        .find(button => button.title === `Mark ${name} away`).click();
      await waitFor(() => status() === `${name} marked away.`, `${name} not marked away`);
    }
    assertSlots(handPicked, '', 'players leaving must not change the lineup');
    assert(byId('suggestBtn').disabled && byId('randomBtn').disabled, 'too few present players');
    assert(byId('presenceStatus').textContent.includes('3 present player'), byId('presenceStatus').textContent);
    [...byId('awayPlayersPanel').querySelectorAll('button')].find(button => button.textContent === 'Dave').click();
    await waitFor(() => status() === 'Dave marked present.', `Dave not marked present: ${status()}`);
    assertSlots(handPicked, '', 'players arriving must not change the lineup');
    assert(!byId('suggestBtn').disabled && !byId('randomBtn').disabled, 'Suggest and Random available again');
    assert(!/\bactive\b/i.test(byId('step2').textContent), 'Players step must say present, not active');

    const pause = () => new Promise(resolve => setTimeout(resolve, 100));
    const scoreIsEmpty = () => !byId('scoreRed').querySelector('.active') && !byId('scoreBlue').querySelector('.active');
    const submit = async () => {
      byId('nextBtn').click();
      scoreButton('Red', 5).click();
      scoreButton('Blue', 3).click();
      byId('nextBtn').click();
      byId('submitBtn').click();
      await waitFor(() => byId('step2').classList.contains('active'), `submit did not finish: ${status()}`);
      assert(scoreIsEmpty(), 'score must reset after a submit');
    };
    const assertSubmitReported = () => assert(status().startsWith('Result submitted.'), `submit not reported: ${status()}`);

    await submit();
    await waitFor(() => !lineup().includes('Tap a player'), 'no suggestion after submit');
    assertFullDoubles('suggestion after submit');
    assert(picked() === 'Alice,Bob,Carol,Dave', `suggested from present players: ${picked()}`);
    assertSubmitReported();

    suggestionAnswered = false;
    heldSuggestion = new Promise(resolve => { releaseSuggestion = resolve; });
    await submit();
    assertSlots(empty, 'RedDef', 'previous lineup must be replaced');
    selectPlayer('Alice');
    releaseSuggestion();
    await waitFor(() => suggestionAnswered, 'suggestion was not answered');
    await pause();
    assertSlots('Alice,Tap a player,Tap a player,Tap a player', 'RedOff', 'late suggestion after submit');

    ['Bob', 'Carol', 'Dave'].forEach(selectPlayer);
    suggestionUnavailable = true;
    await submit();
    await pause();
    assertSlots(empty, 'RedDef', 'failed suggestion leaves the slots empty');
    assertSubmitReported();
    assert(!document.body.classList.contains('offline'), 'a failed suggestion must not end match entry');
    suggestionUnavailable = false;

    ['Alice', 'Bob', 'Carol', 'Dave'].forEach(selectPlayer);
    [...byId('presentPlayersPanel').querySelectorAll('.demote')]
      .find(button => button.title === 'Mark Dave away').click();
    await waitFor(() => status() === 'Dave marked away.', 'Dave not marked away');
    requestedUrls.length = 0;
    await submit();
    await waitFor(() => requestedUrls.includes('/api/lineup/suggest'), 'suggestion not requested');
    await pause();
    assertSlots(empty, 'RedDef', 'too few present players leaves the slots empty');
    assertSubmitReported();

    [...byId('awayPlayersPanel').querySelectorAll('button')].find(button => button.textContent === 'Dave').click();
    await waitFor(() => status() === 'Dave marked present.', `Dave not marked present: ${status()}`);
    await click('suggestBtn', 'Suggested lineup assigned');
    let releaseSubmit;
    heldSubmit = new Promise(resolve => { releaseSubmit = resolve; });
    const submitted = submit();
    byId('stepBtn2').click();
    tap('RedDef');
    byId('stepBtn1').click();
    byId('modeDoubles').click();
    requestedUrls.length = 0;
    releaseSubmit();
    await submitted;
    assert(requestedUrls.includes('/api/lineup/suggest'), 'a tap that changes nothing must not cancel the suggestion');
    await waitFor(() => !lineup().includes('Tap a player'), 'no suggestion after a submit with stray taps');

    byId('clearBtn').click();
    heldSuggestion = new Promise(resolve => { releaseSuggestion = resolve; });
    byId('suggestBtn').click();
    byId('modeDoubles').click();
    releaseSuggestion();
    await waitFor(() => status().includes('Suggested lineup assigned'), 'picking the same mode discarded a suggestion');

    byId('clearBtn').click();
    byId('stepBtn1').click();
    const profile = [...byId('leaderboardBody').querySelectorAll('button')]
      .find(button => button.textContent.includes('Alice'));
    profile.click();
    const openH2H = () => [...byId('leaderboardBody').querySelectorAll('button')]
      .find(button => button.textContent === 'Open H2H');
    await waitFor(openH2H, 'Open H2H missing');
    openH2H().click();
    const shown = lineup();
    assert(highlighted() === '', `Open H2H fills the lineup, highlight is "${highlighted()}"`);
    tap('BlueOff');
    assertSlots(shown, 'BlueOff', 'one tap after Open H2H must not swap');

    document.body.dataset.testResult = 'pass';
  } catch (error) {
    document.body.dataset.testResult = `fail: ${error.message}`;
  }
});
