/* global refreshLeaderboard, setOfflineMode, startHealthMonitor */
window.addEventListener('load', async () => {
  const waitFor = async (predicate, message) => {
    for (let i = 0; i < 200; i++) {
      if (predicate()) return;
      await new Promise((resolve) => setTimeout(resolve, 25));
    }
    throw new Error(message);
  };

  const banner = () => document.getElementById('offlineBanner');
  const statusText = () => document.getElementById('statusText');
  const bodyRowsText = () =>
    [...document.querySelectorAll('#leaderboardBody tr')]
      .map((row) => row.textContent)
      .join('|');

  const setHealthScenario = async (scenario) => {
    const resp = await originalFetch('/__test__/health-scenario', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(scenario),
    });
    if (!resp.ok) throw new Error('failed to set health scenario');
  };

  const originalFetch = window.fetch.bind(window);
  let fetchMode = 'normal';

  window.fetch = (url, options) => {
    if (fetchMode === 'leaderboard-503' && typeof url === 'string' && url.startsWith('/api/leaderboard?')) {
      return Promise.resolve(new Response('{"error":"unavailable"}', { status: 503 }));
    }
    if (fetchMode === 'health-non-json' && url === '/api/health') {
      return Promise.resolve(
        new Response('<html>503 Service Unavailable</html>', {
          status: 503,
          headers: { 'Content-Type': 'text/html' },
        }),
      );
    }
    if (fetchMode === 'health-network-error' && url === '/api/health') {
      return Promise.reject(new TypeError('Failed to fetch'));
    }
    return originalFetch(url, options);
  };

  try {
    // 1. Wait for initial healthy load + cached leaderboard snapshot.
    await waitFor(
      () => bodyRowsText().includes('Alice') && bodyRowsText().includes('Bob'),
      'initial leaderboard rows',
    );
    await waitFor(() => !document.body.classList.contains('offline'), 'initial online state');

    // 2. Earlier generic 503 puts /phone into offline mode with generic message.
    fetchMode = 'leaderboard-503';
    await refreshLeaderboard().catch(() => {});
    fetchMode = 'normal';
    await waitFor(() => document.body.classList.contains('offline'), 'offline after 503');
    if (!banner().textContent.startsWith('API offline.')) {
      throw new Error(`expected generic banner, got: ${banner().textContent}`);
    }
    if (!statusText().textContent.includes('API offline.')) {
      throw new Error(`expected generic status, got: ${statusText().textContent}`);
    }
    if (!bodyRowsText().includes('Alice') || !bodyRowsText().includes('Bob')) {
      throw new Error('cached leaderboard lost on offline transition');
    }

    // 3. /api/health 503 with schema_incompatible updates banner & status even when already offline,
    //    without leaking internal details or secrets.
    await setHealthScenario({
      ok: false,
      store: 'neon',
      reason: 'schema_incompatible',
      missing_tables: ['player_events'],
      database_url: 'postgres://secret:pass@db.example/prod',
    });
    startHealthMonitor();
    await waitFor(
      () => banner().textContent.includes('schema_incompatible'),
      `schema_incompatible in banner (got: ${banner().textContent})`,
    );
    if (!statusText().textContent.includes('schema_incompatible')) {
      throw new Error(`schema_incompatible missing from status: ${statusText().textContent}`);
    }
    if (!statusText().textContent.includes('Match entry is disabled.')) {
      throw new Error(`match entry disabled note missing: ${statusText().textContent}`);
    }
    for (const forbidden of ['postgres://', 'secret', 'player_events']) {
      if (banner().textContent.includes(forbidden) || statusText().textContent.includes(forbidden)) {
        throw new Error(`leaked internal detail: ${forbidden}`);
      }
    }
    if (!bodyRowsText().includes('Alice') || !bodyRowsText().includes('Bob')) {
      throw new Error('cached leaderboard lost after health reason update');
    }

    // Generic secondary 503 does not overwrite a specific health reason.
    setOfflineMode('API offline.');
    if (!banner().textContent.includes('schema_incompatible')) {
      throw new Error(`specific reason overwritten by generic offline call: ${banner().textContent}`);
    }

    // 4. Other known non-secret reasons update banner and status with their reason code.
    for (const reason of [
      'database_unavailable',
      'data_directory_unavailable',
      'store_unavailable',
    ]) {
      await setHealthScenario({ ok: false, reason });
      startHealthMonitor();
      await waitFor(
        () => banner().textContent.includes(reason),
        `${reason} in banner (got: ${banner().textContent})`,
      );
      if (!statusText().textContent.includes(reason)) {
        throw new Error(`${reason} missing from status: ${statusText().textContent}`);
      }
    }

    // 5. Unknown reason falls back to generic "API offline." without displaying the unknown code.
    await setHealthScenario({ ok: false, reason: 'secret_internal_failure' });
    startHealthMonitor();
    await waitFor(
      () => banner().textContent.startsWith('API offline.'),
      `fallback banner for unknown reason (got: ${banner().textContent})`,
    );
    if (
      banner().textContent.includes('secret_internal_failure') ||
      statusText().textContent.includes('secret_internal_failure')
    ) {
      throw new Error('unknown reason leaked into UI');
    }
    if (statusText().textContent !== 'API offline. Match entry is disabled.') {
      throw new Error(`unexpected fallback status: ${statusText().textContent}`);
    }

    // 6. Missing reason falls back to "API offline.".
    await setHealthScenario({ ok: false, reason: 'schema_incompatible' });
    startHealthMonitor();
    await waitFor(() => banner().textContent.includes('schema_incompatible'), 'reset to schema_incompatible');
    await setHealthScenario({ ok: false });
    startHealthMonitor();
    await waitFor(
      () => banner().textContent.startsWith('API offline.'),
      `fallback banner for missing reason (got: ${banner().textContent})`,
    );

    // 7. Non-JSON 503 response falls back to "API offline.".
    await setHealthScenario({ ok: false, reason: 'database_unavailable' });
    startHealthMonitor();
    await waitFor(() => banner().textContent.includes('database_unavailable'), 'reset to database_unavailable');
    fetchMode = 'health-non-json';
    startHealthMonitor();
    await waitFor(
      () => banner().textContent.startsWith('API offline.'),
      `fallback banner for non-JSON 503 (got: ${banner().textContent})`,
    );
    fetchMode = 'normal';

    // 8. Network error falls back to "API offline.".
    await setHealthScenario({ ok: false, reason: 'store_unavailable' });
    startHealthMonitor();
    await waitFor(() => banner().textContent.includes('store_unavailable'), 'reset to store_unavailable');
    fetchMode = 'health-network-error';
    startHealthMonitor();
    await waitFor(
      () => banner().textContent.startsWith('API offline.'),
      `fallback banner for network error (got: ${banner().textContent})`,
    );
    fetchMode = 'normal';

    // 9. Recovery when /api/health returns 200.
    await setHealthScenario({ ok: true });
    startHealthMonitor();
    await waitFor(() => !document.body.classList.contains('offline'), 'recovery to online');
    if (banner().style.display !== 'none') {
      throw new Error(`expected offline banner hidden after recovery, got: ${banner().style.display}`);
    }
    if (statusText().textContent !== 'API online again.') {
      throw new Error(`unexpected recovery status: ${statusText().textContent}`);
    }

    // 10. Concurrent 503 on another GET does not abort an in-flight /api/health probe.
    await setHealthScenario({ ok: false, reason: 'schema_incompatible' });
    let releaseHealth;
    const delayedHealthGate = new Promise((resolve) => {
      releaseHealth = resolve;
    });
    const prevFetch = window.fetch;
    window.fetch = (url, options) => {
      if (url === '/api/health') {
        return delayedHealthGate.then(() => prevFetch(url, options));
      }
      if (typeof url === 'string' && url.startsWith('/api/leaderboard?')) {
        return Promise.resolve(new Response('{"error":"unavailable"}', { status: 503 }));
      }
      return prevFetch(url, options);
    };
    startHealthMonitor();
    await refreshLeaderboard().catch(() => {});
    await waitFor(() => document.body.classList.contains('offline'), 'concurrent 503 offline');
    releaseHealth();
    window.fetch = prevFetch;
    await waitFor(
      () => banner().textContent.includes('schema_incompatible'),
      `in-flight /api/health aborted by concurrent 503 (got: ${banner().textContent})`,
    );
    if (!statusText().textContent.includes('schema_incompatible')) {
      throw new Error(`status missing schema_incompatible after concurrent 503: ${statusText().textContent}`);
    }

    document.body.dataset.testResult = 'pass';
  } catch (error) {
    document.body.dataset.testResult = `fail: ${error.message}`;
  }
});
