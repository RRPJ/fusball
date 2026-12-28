// Clerk is a boundary stub; all player deletion operations use the isolated application store.
const originalFetch = window.fetch;
const deleteRequests = [];
window.fetch = async (url, options = {}) => {
  if (String(url).startsWith('/api/admin/players/') && String(url).endsWith('/delete') && options.method === 'POST') {
    deleteRequests.push({
      url: String(url),
      body: JSON.parse(options.body),
      key: options.headers.get('Idempotency-Key'),
    });
  }
  return originalFetch(url, options);
};

window.addEventListener('load', async () => {
  const byId = (id) => document.getElementById(id);
  const assert = (condition, message) => { if (!condition) throw new Error(message); };
  const waitFor = async (predicate, message) => {
    for (let i = 0; i < 200; i++) {
      if (predicate()) return;
      await new Promise((resolve) => setTimeout(resolve, 50));
    }
    throw new Error(message);
  };

  try {
    await waitFor(() => byId('managedAuthStatus').textContent.includes('Signed in'), 'sign-in missing');
    await waitFor(() => byId('adminNavBtn').getClientRects().length > 0, 'admin nav missing');

    // Pick Target into a lineup slot before deleting to verify Undo cannot resurrect them
    byId('stepBtn2').click();
    await waitFor(
      () => Array.from(byId('presentPlayersPanel').querySelectorAll('.player-name')).some((b) => b.textContent.trim() === 'Target'),
      'Target missing from present players before deletion',
    );
    Array.from(byId('presentPlayersPanel').querySelectorAll('.player-name'))
      .find((b) => b.textContent.trim() === 'Target')
      .click();
    assert(byId('valRedOff').textContent.trim() === 'Target', 'Target was not assigned to Red Offense');

    byId('adminNavBtn').click();

    await waitFor(() => byId('adminTabPlayersBtn') !== null, 'Players tab button missing');
    byId('adminTabPlayersBtn').click();

    await waitFor(
      () => byId('adminPlayersList') && byId('adminPlayersList').querySelectorAll('button[data-player-name]').length === 4,
      'admin players list did not load 4 players',
    );

    const renderedNames = Array.from(
      byId('adminPlayersList').querySelectorAll('button[data-player-name]'),
    ).map((btn) => btn.dataset.playerName);
    assert(renderedNames[0] === 'idle', `expected zero-match player idle first, got ${renderedNames.join(',')}`);
    assert(byId('adminPlayersList').textContent.includes('Never played'), 'zero-match label missing');

    // Open impact preview for target
    byId('adminPlayersList').querySelector('button[data-player-name="target"]').click();
    await waitFor(
      () => byId('adminPlayerDeletePreview') && byId('adminPlayerDeletePreview').textContent.includes('Alice'),
      'deletion preview did not render affected players',
    );
    const previewText = byId('adminPlayerDeletePreview').textContent;
    assert(previewText.includes('Target'), 'preview missing target player');
    assert(previewText.includes('1 active'), 'preview missing active match count');

    // Short reason must be rejected before calling delete endpoint
    byId('adminDeleteReasonInput').value = 'no';
    byId('adminDeleteConfirmCheckbox').checked = true;
    byId('adminConfirmDeleteBtn').click();
    assert(byId('adminPlayersStatus').textContent.includes('at least 3'), 'reason validation missing');
    assert(deleteRequests.length === 0, 'short reason must not send delete request');

    // Missing explicit confirmation must be rejected
    byId('adminDeleteReasonInput').value = 'Inactive player cleanup';
    byId('adminDeleteConfirmCheckbox').checked = false;
    byId('adminConfirmDeleteBtn').click();
    assert(byId('adminPlayersStatus').textContent.toLowerCase().includes('confirm'), 'confirmation validation missing');
    assert(deleteRequests.length === 0, 'unconfirmed delete must not send request');

    // Confirm and delete
    byId('adminDeleteConfirmCheckbox').checked = true;
    byId('adminConfirmDeleteBtn').click();
    await waitFor(
      () => byId('adminPlayersStatus').textContent.includes('Deleted Target'),
      'delete success status missing',
    );
    await waitFor(
      () => !byId('adminPlayersList').querySelector('button[data-player-name="target"]'),
      'deleted player still shown in admin players list',
    );

    assert(deleteRequests.length === 1, 'expected exactly one delete request');
    assert(Boolean(deleteRequests[0].key), 'Idempotency-Key missing');
    assert(deleteRequests[0].body.reason === 'Inactive player cleanup', 'reason mismatch');
    assert(Boolean(deleteRequests[0].body.expected_state_hash), 'expected_state_hash missing');

    // Leaderboard and player pickers refreshed without Target
    assert(!byId('leaderboardBody').textContent.includes('Target'), 'deleted player still in leaderboard');
    assert(!byId('presentPlayersPanel').textContent.includes('Target'), 'deleted player still in present players');
    assert(!byId('awayPlayersPanel').textContent.includes('Target'), 'deleted player still in away players');

    // Matches tab refreshed without deleted target match
    byId('adminTabMatchesBtn').click();
    await waitFor(
      () => byId('adminMatchesList').children.length === 1,
      'admin matches list did not refresh after player deletion',
    );
    assert(!byId('adminMatchesList').textContent.includes('target'), 'deleted match still shown in admin matches');

    // Lineup Undo must not resurrect the deleted player
    byId('stepBtn2').click();
    assert(byId('valRedOff').textContent.trim() !== 'Target', 'deleted player remained in Red Offense');
    byId('undoBtn').click();
    assert(byId('valRedOff').textContent.trim() !== 'Target', 'Undo resurrected deleted player');

    document.body.dataset.testResult = 'pass';
  } catch (error) {
    document.body.dataset.testResult = `fail: ${error.message}`;
  }
});
